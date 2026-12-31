"""Dynamic SQLite schema inspection, relationship discovery, and AI prompt formatting."""

from __future__ import annotations

import os
import sqlite3
import tempfile
from typing import Any, Dict, List

from utils.security import quote_identifier


def inspect_sqlite_file(file_path: str, database_name: str = "Database") -> Dict[str, Any]:
    """
    Dynamically inspect all user tables and views directly from a SQLite file on disk
    (avoids duplicating large database binaries in RAM).
    """
    tables: List[Dict[str, Any]] = []
    relationships: List[Dict[str, str]] = []

    conn = sqlite3.connect(f"file:{file_path}?mode=ro", uri=True)
    try:
        cur = conn.cursor()
        cur.execute(
            """
            SELECT name, type
            FROM sqlite_master
            WHERE type IN ('table', 'view')
              AND name NOT LIKE 'sqlite_%'
            ORDER BY type ASC, name ASC
            """
        )
        objects = cur.fetchall()

        for obj_name, obj_type in objects:
            quoted = quote_identifier(obj_name)

            # Columns & PKs
            cur.execute(f"PRAGMA table_info({quoted})")
            col_rows = cur.fetchall()
            columns: List[Dict[str, Any]] = []
            primary_keys: List[str] = []

            for row in col_rows:
                col_name = str(row[1])
                col_type = str(row[2] or "TEXT").upper()
                not_null = bool(row[3])
                default_val = row[4]
                is_pk = int(row[5] or 0) > 0
                if is_pk:
                    primary_keys.append(col_name)
                columns.append(
                    {
                        "name": col_name,
                        "type": col_type,
                        "not_null": not_null,
                        "default": default_val,
                        "is_pk": is_pk,
                        "is_fk": False,
                        "references": "",
                    }
                )

            # Foreign keys
            fks: List[Dict[str, str]] = []
            if obj_type == "table":
                cur.execute(f"PRAGMA foreign_key_list({quoted})")
                fk_rows = cur.fetchall()
                for fk in fk_rows:
                    ref_table = str(fk[2])
                    from_col = str(fk[3])
                    to_col = str(fk[4] or "")
                    ref_label = f"{ref_table}.{to_col}" if to_col else ref_table
                    fks.append(
                        {
                            "from_column": from_col,
                            "to_table": ref_table,
                            "to_column": to_col,
                        }
                    )
                    relationships.append(
                        {
                            "from_table": obj_name,
                            "from_column": from_col,
                            "to_table": ref_table,
                            "to_column": to_col,
                        }
                    )
                    for col in columns:
                        if col["name"] == from_col:
                            col["is_fk"] = True
                            col["references"] = ref_label

            # Row count (safe fallback for expensive views)
            row_count: int | None = None
            try:
                cur.execute(f"SELECT COUNT(*) FROM {quoted}")
                row_count = int(cur.fetchone()[0])
            except sqlite3.DatabaseError:
                row_count = None

            tables.append(
                {
                    "name": obj_name,
                    "type": obj_type,
                    "columns": columns,
                    "primary_keys": primary_keys,
                    "foreign_keys": fks,
                    "row_count": row_count,
                }
            )
    finally:
        conn.close()

    total_columns = sum(len(t["columns"]) for t in tables)
    total_rows = sum(t["row_count"] for t in tables if isinstance(t["row_count"], int))

    return {
        "database_name": database_name,
        "tables": tables,
        "table_names": [t["name"] for t in tables],
        "relationships": relationships,
        "table_count": len(tables),
        "total_columns": total_columns,
        "total_rows": total_rows,
    }


def inspect_sqlite_schema(db_bytes: bytes, database_name: str = "Database") -> Dict[str, Any]:
    """
    Dynamically inspect all user tables and views inside a SQLite database binary.
    Detects columns, types, nullability, defaults, primary keys, foreign keys,
    relationships, and row counts.
    """
    tmp_path = None
    try:
        with tempfile.NamedTemporaryFile(suffix=".sqlite", delete=False) as tmp:
            tmp.write(db_bytes)
            tmp_path = tmp.name
        return inspect_sqlite_file(tmp_path, database_name=database_name)
    finally:
        if tmp_path and os.path.exists(tmp_path):
            try:
                os.remove(tmp_path)
            except OSError:
                pass


def format_schema_for_ai(schema: Dict[str, Any]) -> str:
    """Format an inspected SQLite schema into a crisp, unambiguous prompt block."""
    lines: List[str] = [f"Database: {schema.get('database_name', 'Uploaded SQLite Database')}", ""]

    for table in schema.get("tables", []):
        row_info = f" ({table['row_count']:,} rows)" if isinstance(table.get("row_count"), int) else ""
        lines.append(f"Table: {table['name']}{row_info}")
        lines.append("Columns:")
        for col in table.get("columns", []):
            flags: List[str] = []
            if col.get("is_pk"):
                flags.append("PRIMARY KEY")
            if col.get("is_fk") and col.get("references"):
                flags.append(f"FOREIGN KEY -> {col['references']}")
            flag_str = f" [{', '.join(flags)}]" if flags else ""
            lines.append(f"  - {col['name']} {col['type']}{flag_str}")
        lines.append("")

    relationships = schema.get("relationships", [])
    if relationships:
        lines.append("Relationships:")
        for rel in relationships:
            lines.append(
                f"  - {rel['from_table']}.{rel['from_column']} = {rel['to_table']}.{rel['to_column']}"
            )
        lines.append("")

    return "\n".join(lines).strip()


def generate_example_questions(schema: Dict[str, Any], limit: int = 4) -> List[str]:
    """
    Build beginner-friendly natural-language example questions grounded strictly
    in the selected database's real tables, columns, and relationships.
    """
    tables = [
        t
        for t in schema.get("tables", [])
        if t.get("name")
        and not str(t["name"]).lower().startswith("sqlite_")
        and t.get("columns")
    ]
    if not tables:
        return []

    numeric_types = ("INT", "REAL", "FLOA", "DOUB", "NUM", "DEC")
    date_tokens = ("date", "time", "year", "month", "created", "updated", "timestamp", "hired")
    skip_cat_tokens = ("email", "url", "uuid", "guid", "phone", "hash", "token", "password")

    def _is_id_like(col: Dict[str, Any]) -> bool:
        cname = str(col.get("name", "")).lower()
        return bool(col.get("is_pk") or col.get("is_fk") or cname == "id" or cname.endswith("_id"))

    def _is_date_col(col: Dict[str, Any]) -> bool:
        cname = str(col.get("name", "")).lower()
        ctype = str(col.get("type", "")).upper()
        return "DATE" in ctype or "TIME" in ctype or any(tok in cname for tok in date_tokens)

    def _is_numeric_metric(col: Dict[str, Any]) -> bool:
        ctype = str(col.get("type", "")).upper()
        return any(tok in ctype for tok in numeric_types) and not _is_id_like(col) and not _is_date_col(col)

    def _is_category_col(col: Dict[str, Any]) -> bool:
        cname = str(col.get("name", "")).lower()
        ctype = str(col.get("type", "")).upper()
        if _is_id_like(col) or _is_date_col(col):
            return False
        if any(tok in cname for tok in skip_cat_tokens):
            return False
        return "TEXT" in ctype or "CHAR" in ctype or ctype == ""

    # Prefer the table with the richest columns/rows for primary analytics suggestions
    ranked = sorted(
        tables,
        key=lambda t: (int(t.get("row_count") or 0) > 0, len(t.get("columns", [])), int(t.get("row_count") or 0)),
        reverse=True,
    )

    questions: List[str] = []
    seen_q: set[str] = set()

    def _add(q: str) -> None:
        cleaned = q.strip()
        key = cleaned.lower()
        if cleaned and key not in seen_q:
            seen_q.add(key)
            questions.append(cleaned)

    primary = ranked[0]
    _add(f"Show the first 10 rows from {primary['name']}.")

    # Metric grouped by category (most helpful beginner insight)
    for tbl in ranked:
        num_cols = [c["name"] for c in tbl["columns"] if _is_numeric_metric(c)]
        cat_cols = [c["name"] for c in tbl["columns"] if _is_category_col(c)]
        if num_cols and cat_cols:
            _add(f"Show the total and average {num_cols[0]} by {cat_cols[0]} in {tbl['name']}.")
            break

    # Top-N ranking or date trend
    for tbl in ranked:
        num_cols = [c["name"] for c in tbl["columns"] if _is_numeric_metric(c)]
        date_cols = [c["name"] for c in tbl["columns"] if _is_date_col(c)]
        if num_cols and date_cols:
            _add(f"Show {num_cols[0]} trends over {date_cols[0]} in {tbl['name']}.")
            break
        if num_cols:
            _add(f"Show the top 5 rows with the highest {num_cols[0]} in {tbl['name']}.")
            break

    # Relationship JOIN suggestion (explicit or inferred FKs)
    valid_names = {t["name"] for t in tables}
    rels = [
        r
        for r in infer_potential_relationships(schema)
        if r.get("from_table") in valid_names and r.get("to_table") in valid_names
    ]
    if rels:
        rel = rels[0]
        _add(
            f"Combine {rel['from_table']} and {rel['to_table']} using {rel['from_column']} and count records per {rel['to_table']}."
        )

    # Helpful fallbacks using real table/column names
    for tbl in ranked:
        if len(questions) >= limit:
            break
        cat_cols = [c["name"] for c in tbl["columns"] if _is_category_col(c)]
        if cat_cols:
            _add(f"Count how many rows exist for each {cat_cols[0]} in {tbl['name']}.")
        else:
            _add(f"How many total rows are in {tbl['name']}?")

    if len(questions) < limit:
        _add(f"How many total rows are in {primary['name']}?")

    return questions[:limit]


def infer_potential_relationships(schema: Dict[str, Any]) -> List[Dict[str, str]]:
    """
    Detect explicit foreign keys plus soft heuristic matches (e.g., `<table>_id` matching PK)
    so CSV bundles and SQLite DBs without explicit FK constraints still reveal useful links.
    """
    explicit = [dict(r, kind="explicit") for r in schema.get("relationships", [])]
    seen = {
        (r["from_table"].lower(), r["from_column"].lower(), r["to_table"].lower(), r["to_column"].lower())
        for r in explicit
    }

    pk_lookup: Dict[str, tuple[str, str]] = {}
    for tbl in schema.get("tables", []):
        for pk in tbl.get("primary_keys", []):
            pk_lookup[pk.lower()] = (tbl["name"], pk)
        if not tbl.get("primary_keys"):
            # Soft lookup for `<table_name>_id` or `id`
            for col in tbl.get("columns", []):
                if col["name"].lower() == f"{tbl['name'].lower().rstrip('s')}_id":
                    pk_lookup[col["name"].lower()] = (tbl["name"], col["name"])

    inferred: List[Dict[str, str]] = []
    for tbl in schema.get("tables", []):
        for col in tbl.get("columns", []):
            if col.get("is_pk"):
                continue
            key = col["name"].lower()
            if key in pk_lookup:
                target_table, target_col = pk_lookup[key]
                if target_table.lower() == tbl["name"].lower():
                    continue
                sig = (tbl["name"].lower(), key, target_table.lower(), target_col.lower())
                if sig not in seen:
                    seen.add(sig)
                    inferred.append(
                        {
                            "from_table": tbl["name"],
                            "from_column": col["name"],
                            "to_table": target_table,
                            "to_column": target_col,
                            "kind": "inferred",
                        }
                    )

    return explicit + inferred
