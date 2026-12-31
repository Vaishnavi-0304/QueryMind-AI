"""Hardened SQL validation and read-only SQLite execution engine for QueryMind AI."""

from __future__ import annotations

import os
import sqlite3
import tempfile
import time
from pathlib import Path
from typing import Iterable, Set, Tuple

import pandas as pd
import sqlglot
from sqlglot import exp
from sqlglot.errors import SqlglotError

from utils.security import (
    DEFAULT_MAX_SQL_LENGTH,
    get_max_result_rows,
    get_query_timeout_seconds,
)

# Forbidden SQLGlot AST node types anywhere inside the parsed query
FORBIDDEN_AST_NODES = tuple(
    node
    for node in (
        getattr(exp, "Insert", None),
        getattr(exp, "Update", None),
        getattr(exp, "Delete", None),
        getattr(exp, "Drop", None),
        getattr(exp, "Alter", None),
        getattr(exp, "Create", None),
        getattr(exp, "Attach", None),
        getattr(exp, "Detach", None),
        getattr(exp, "Pragma", None),
        getattr(exp, "Command", None),
        getattr(exp, "Transaction", None),
        getattr(exp, "Commit", None),
        getattr(exp, "Rollback", None),
        getattr(exp, "Merge", None),
        getattr(exp, "TruncateTable", None),
        getattr(exp, "LoadData", None),
        getattr(exp, "Set", None),
    )
    if node is not None
)

# Safe read-only SQLite functions (preserved & thoughtfully expanded from original sql_utils.py)
ALLOWED_SQL_FUNCTIONS: Set[str] = {
    "count",
    "sum",
    "avg",
    "min",
    "max",
    "total",
    "group_concat",
    "round",
    "abs",
    "ceil",
    "ceiling",
    "floor",
    "mod",
    "lower",
    "upper",
    "length",
    "trim",
    "ltrim",
    "rtrim",
    "substr",
    "substring",
    "replace",
    "instr",
    "printf",
    "coalesce",
    "ifnull",
    "nullif",
    "iif",
    "typeof",
    "cast",
    "date",
    "time",
    "datetime",
    "julianday",
    "strftime",
    "unixepoch",
    "like",
    "glob",
    "row_number",
    "rank",
    "dense_rank",
    "ntile",
    "lag",
    "lead",
    "first_value",
    "last_value",
    "json_extract",
    "json_array_length",
}

FORBIDDEN_TABLE_PREFIXES = ("sqlite_",)


def format_sql_query(query: str) -> Tuple[bool, str]:
    """
    Pretty-format a single SQLite query using SQLGlot while preserving query semantics.
    Does NOT execute the query. Returns (success, formatted_sql_or_error_message).
    """
    if not isinstance(query, str) or not query.strip():
        return False, "Enter a SQL query first to format it."

    try:
        statements = sqlglot.parse(query.strip(), read="sqlite")
        non_empty = [stmt for stmt in statements if stmt is not None]
        if len(non_empty) != 1:
            return False, "Please enter a single SQL statement to format."
        formatted = non_empty[0].sql(dialect="sqlite", pretty=True)
        return True, formatted
    except SqlglotError as exc:
        return False, f"Could not format SQL due to a syntax issue: {exc}"


def validate_sql(
    query: str,
    allowed_tables: Iterable[str] | None = None,
) -> Tuple[bool, str]:
    """
    Validate that a SQL string is a single, read-only SELECT (or WITH ... SELECT)
    statement, contains zero DML/DDL nodes, avoids SQLite internal tables, and
    only references tables present in the selected database schema.
    """
    if not isinstance(query, str) or not query.strip():
        return False, "SQL query is empty."

    cleaned = query.strip()
    if len(cleaned) > DEFAULT_MAX_SQL_LENGTH:
        return False, f"SQL query exceeds the maximum allowed length ({DEFAULT_MAX_SQL_LENGTH:,} chars)."

    try:
        statements = sqlglot.parse(cleaned, read="sqlite")
    except SqlglotError as exc:
        return False, f"SQL syntax error: {exc}"

    # Filter out trailing empty statements produced by a harmless final semicolon
    non_empty = [stmt for stmt in statements if stmt is not None]
    if len(non_empty) != 1:
        return False, "Only a single SQL SELECT statement is allowed."

    root = non_empty[0]

    # Root must be SELECT (WITH CTEs parse as Select) or UNION/INTERSECT/EXCEPT over SELECTs
    allowed_roots = (exp.Select, exp.Union, exp.Intersect, exp.Except)
    if not isinstance(root, allowed_roots):
        return False, "Only read-only SELECT queries are permitted."

    # Reject any forbidden DDL/DML/PRAGMA/ATTACH node anywhere in the AST
    if FORBIDDEN_AST_NODES:
        for node in root.walk():
            if isinstance(node, FORBIDDEN_AST_NODES):
                return False, f"Blocked unsafe SQL operation: {node.__class__.__name__.upper()}."

    # Collect CTE alias names so we don't reject them during table allowlist checks
    cte_names: Set[str] = {
        cte.alias_or_name.lower()
        for cte in root.find_all(exp.CTE)
        if cte.alias_or_name
    }

    allowed_lower = {t.lower() for t in allowed_tables} if allowed_tables is not None else None

    for table in root.find_all(exp.Table):
        tbl_name = (table.name or "").strip()
        if not tbl_name:
            continue
        tbl_lower = tbl_name.lower()

        if tbl_lower in cte_names:
            continue

        # Block attached database qualifiers (e.g. otherdb.users)
        db_qualifier = (table.db or "").strip().lower()
        if db_qualifier and db_qualifier != "main":
            return False, f"Cross-database reference '{db_qualifier}.{tbl_name}' is not allowed."

        if tbl_lower.startswith(FORBIDDEN_TABLE_PREFIXES):
            return False, f"Access to internal SQLite table '{tbl_name}' is blocked."

        if allowed_lower is not None and tbl_lower not in allowed_lower:
            return (
                False,
                f"Table '{tbl_name}' does not exist in the selected database.",
            )

    return True, ""


def _build_authorizer(allowed_tables_lower: Set[str]):
    """Build a strict SQLite authorizer callback scoped dynamically to the active database."""

    def authorize_query(action, arg1, arg2, db_name, source):
        if action == sqlite3.SQLITE_SELECT:
            return sqlite3.SQLITE_OK

        if action == sqlite3.SQLITE_READ:
            if arg1 and arg1.lower() in allowed_tables_lower:
                if db_name in ("main", None):
                    return sqlite3.SQLITE_OK
            return sqlite3.SQLITE_DENY

        if action == sqlite3.SQLITE_FUNCTION:
            if arg2 and arg2.lower() in ALLOWED_SQL_FUNCTIONS:
                return sqlite3.SQLITE_OK
            return sqlite3.SQLITE_DENY

        # Allow internal CTE/recursive scan operations safely without granting writes
        if action == getattr(sqlite3, "SQLITE_RECURSIVE", -1):
            return sqlite3.SQLITE_OK

        return sqlite3.SQLITE_DENY

    return authorize_query


def _fetch_user_table_names(db_path: str) -> Set[str]:
    """Read non-internal table and view names from the database before installing authorizer."""
    conn = sqlite3.connect(f"{Path(db_path).resolve().as_uri()}?mode=ro", uri=True)
    try:
        cur = conn.cursor()
        cur.execute(
            """
            SELECT name FROM sqlite_master
            WHERE type IN ('table', 'view')
              AND name NOT LIKE 'sqlite_%'
            """
        )
        return {str(row[0]) for row in cur.fetchall()}
    finally:
        conn.close()


def execute_readonly_query(
    db_bytes: bytes,
    query: str,
    allowed_tables: Iterable[str] | None = None,
    max_rows: int | None = None,
    timeout_seconds: int | None = None,
) -> Tuple[pd.DataFrame, bool, int]:
    """
    Execute a validated read-only SQL query against an uploaded SQLite database binary.
    Returns (dataframe, was_truncated, elapsed_ms).
    """
    if not db_bytes:
        raise ValueError("Selected database content is empty.")

    configured_limit = get_max_result_rows()
    if max_rows is None:
        row_limit = configured_limit
    else:
        row_limit = max(1, min(int(max_rows), configured_limit))

    configured_timeout = get_query_timeout_seconds()
    if timeout_seconds is None:
        timeout_sec = configured_timeout
    else:
        timeout_sec = max(1, min(int(timeout_seconds), 30))

    tmp_path = None
    conn = None
    try:
        with tempfile.NamedTemporaryFile(suffix=".sqlite", delete=False) as tmp:
            tmp.write(db_bytes)
            tmp_path = tmp.name

        discovered_tables = _fetch_user_table_names(tmp_path)
        if not discovered_tables:
            raise ValueError("The selected database contains no queryable tables.")

        # Validate SQL against actual database tables (intersected with supplied allowlist if any)
        effective_tables = (
            discovered_tables & set(allowed_tables)
            if allowed_tables is not None
            else discovered_tables
        )
        ok, error_msg = validate_sql(query, allowed_tables=effective_tables)
        if not ok:
            raise ValueError(error_msg)

        allowed_lower = {t.lower() for t in effective_tables}

        db_uri = f"{Path(tmp_path).resolve().as_uri()}?mode=ro"
        conn = sqlite3.connect(db_uri, uri=True)

        # Enforce strict SQLite limits and authorizer
        conn.setlimit(sqlite3.SQLITE_LIMIT_SQL_LENGTH, DEFAULT_MAX_SQL_LENGTH)
        conn.setlimit(sqlite3.SQLITE_LIMIT_LENGTH, 2_000_000)
        conn.set_authorizer(_build_authorizer(allowed_lower))

        started = time.monotonic()
        deadline = started + timeout_sec

        def check_timeout():
            return int(time.monotonic() >= deadline)

        conn.set_progress_handler(check_timeout, 200)

        cursor = conn.cursor()
        cursor.execute(query.strip())

        if cursor.description is None:
            return pd.DataFrame(), False, round((time.monotonic() - started) * 1000)

        columns = [str(col[0]) for col in cursor.description]
        fetched = cursor.fetchmany(row_limit + 1)
        truncated = len(fetched) > row_limit
        rows = fetched[:row_limit]
        elapsed_ms = round((time.monotonic() - started) * 1000)

        return pd.DataFrame(rows, columns=columns), truncated, elapsed_ms
    finally:
        if conn is not None:
            try:
                conn.close()
            except Exception:
                pass
        if tmp_path and os.path.exists(tmp_path):
            try:
                os.remove(tmp_path)
            except OSError:
                pass
