"""Uploaded database management service (SQLite & multi-CSV -> SQLite)."""

from __future__ import annotations

import os
import sqlite3
import tempfile
import uuid
from typing import Any, Dict, List, Tuple

import pandas as pd

from services.storage_service import (
    build_storage_path,
    delete_database_file,
    download_database_file,
    upload_database_file,
)
from services.supabase_service import create_user_client
from utils.security import (
    get_max_upload_bytes,
    make_unique_identifier,
    quote_identifier,
    redact_secrets,
    sanitize_filename,
    sanitize_sql_identifier,
)
from utils.validators import (
    parse_csv_bytes,
    validate_database_name,
    validate_sqlite_bytes,
)


def _infer_sqlite_type(series: pd.Series) -> str:
    """Infer clean SQLite column type from a pandas Series."""
    if pd.api.types.is_bool_dtype(series):
        return "INTEGER"
    if pd.api.types.is_integer_dtype(series):
        return "INTEGER"
    if pd.api.types.is_float_dtype(series):
        return "REAL"
    return "TEXT"


def build_sqlite_from_csvs(
    csv_files: List[Tuple[str, bytes]],
) -> Tuple[bool, str, bytes | None, List[Dict[str, Any]]]:
    """
    Convert one or more uploaded CSV files into a single SQLite database in memory.
    Handles duplicate table/column names safely and records inferred types.
    Returns (success, error_message, sqlite_bytes, table_summaries).
    """
    if not csv_files:
        return False, "Please upload at least one CSV file.", None, []

    max_bytes = get_max_upload_bytes()
    total_raw_size = sum(len(data) for _, data in csv_files)
    if total_raw_size > max_bytes * 2:
        return (
            False,
            f"Combined CSV uploads exceed the allowed limit ({(max_bytes * 2) // (1024 * 1024)} MB).",
            None,
            [],
        )

    tmp_path = None
    table_summaries: List[Dict[str, Any]] = []
    used_tables: set[str] = set()

    try:
        with tempfile.NamedTemporaryFile(suffix=".sqlite", delete=False) as tmp:
            tmp_path = tmp.name

        conn = sqlite3.connect(tmp_path)
        try:
            for orig_filename, content in csv_files:
                ok, err, df = parse_csv_bytes(orig_filename, content)
                if not ok or df is None:
                    return False, err, None, []

                base_table = sanitize_sql_identifier(orig_filename, fallback="dataset")
                table_name = make_unique_identifier(base_table, used_tables)
                used_tables.add(table_name)

                # Sanitize and deduplicate column names safely
                used_cols: set[str] = set()
                new_columns: List[str] = []
                col_types: Dict[str, str] = {}
                for raw_col in df.columns:
                    col_base = sanitize_sql_identifier(str(raw_col), fallback="column")
                    # Keep original stem for non-file names (avoid stripping dots in header like "sales.usd")
                    import re

                    col_clean = re.sub(r"[^a-zA-Z0-9_]+", "_", str(raw_col)).strip("_").lower()
                    if not col_clean or col_clean[0].isdigit():
                        col_clean = f"col_{col_clean}" if col_clean else col_base
                    if col_clean.startswith("sqlite_"):
                        col_clean = f"c_{col_clean}"
                    unique_col = make_unique_identifier(col_clean[:64], used_cols)
                    used_cols.add(unique_col)
                    new_columns.append(unique_col)
                    col_types[unique_col] = _infer_sqlite_type(df[raw_col])

                df.columns = new_columns

                # Build explicit CREATE TABLE statement with inferred SQLite types
                cols_sql = ", ".join(
                    f"{quote_identifier(col)} {col_types[col]}" for col in new_columns
                )
                conn.execute(f"CREATE TABLE {quote_identifier(table_name)} ({cols_sql})")

                # Insert records cleanly (convert NaN to None)
                df.to_sql(table_name, conn, if_exists="append", index=False)

                table_summaries.append(
                    {
                        "source_file": orig_filename,
                        "table_name": table_name,
                        "rows": int(len(df)),
                        "columns": len(new_columns),
                    }
                )

            conn.commit()
        finally:
            conn.close()

        with open(tmp_path, "rb") as fh:
            sqlite_bytes = fh.read()

        if len(sqlite_bytes) > max_bytes:
            return (
                False,
                f"Converted SQLite database exceeds the maximum allowed size ({max_bytes // (1024 * 1024)} MB).",
                None,
                [],
            )

        return True, "", sqlite_bytes, table_summaries
    except Exception as exc:
        return False, f"Failed to convert CSV dataset: {redact_secrets(str(exc))[:200]}", None, []
    finally:
        if tmp_path and os.path.exists(tmp_path):
            try:
                os.remove(tmp_path)
            except OSError:
                pass


def list_user_databases(access_token: str, user_id: str) -> Tuple[bool, str, List[Dict[str, Any]]]:
    """List all uploaded database records owned by the authenticated user."""
    if not access_token or not user_id:
        return False, "Authentication required.", []
    try:
        client = create_user_client(access_token)
        resp = (
            client.table("uploaded_databases")
            .select(
                "id, user_id, database_name, file_name, file_type, storage_path, "
                "file_size, table_count, created_at"
            )
            .eq("user_id", user_id)
            .order("created_at", desc=True)
            .execute()
        )
        return True, "", resp.data or []
    except Exception as exc:
        return False, f"Could not load your databases: {redact_secrets(str(exc))[:200]}", []


def get_user_database(
    access_token: str, user_id: str, database_id: str
) -> Tuple[bool, str, Dict[str, Any] | None]:
    """Fetch a single database record verified to belong to the authenticated user."""
    if not access_token or not user_id or not database_id:
        return False, "Invalid database request.", None
    try:
        client = create_user_client(access_token)
        resp = (
            client.table("uploaded_databases")
            .select(
                "id, user_id, database_name, file_name, file_type, storage_path, "
                "file_size, table_count, created_at"
            )
            .eq("id", database_id)
            .eq("user_id", user_id)
            .limit(1)
            .execute()
        )
        rows = resp.data or []
        if not rows:
            return False, "Database not found or access denied.", None
        return True, "", rows[0]
    except Exception as exc:
        return False, f"Could not retrieve database: {redact_secrets(str(exc))[:200]}", None


def upload_sqlite_database(
    access_token: str,
    user_id: str,
    database_name: str,
    filename: str,
    file_bytes: bytes,
) -> Tuple[bool, str, Dict[str, Any] | None]:
    """Validate, upload to Supabase Storage, and persist metadata for a SQLite database."""
    ok, err = validate_database_name(database_name)
    if not ok:
        return False, err, None

    ok, err, table_count = validate_sqlite_bytes(filename, file_bytes)
    if not ok:
        return False, err, None

    db_id = str(uuid.uuid4())
    safe_name = sanitize_filename(filename)
    storage_path = build_storage_path(user_id, db_id, safe_name)

    up_ok, up_err = upload_database_file(
        access_token=access_token,
        storage_path=storage_path,
        file_bytes=file_bytes,
        user_id=user_id,
        content_type="application/x-sqlite3",
    )
    if not up_ok:
        return False, up_err, None

    metadata = {
        "id": db_id,
        "user_id": user_id,
        "database_name": database_name.strip(),
        "file_name": safe_name,
        "file_type": "sqlite",
        "storage_path": storage_path,
        "file_size": len(file_bytes),
        "table_count": table_count,
    }

    try:
        client = create_user_client(access_token)
        resp = client.table("uploaded_databases").insert(metadata).execute()
        record = (resp.data or [metadata])[0]
        return True, f"Database '{database_name.strip()}' uploaded successfully ({table_count} tables detected).", record
    except Exception as exc:
        # Roll back storage object if DB insert fails
        delete_database_file(access_token, storage_path, user_id)
        return False, f"Could not save database metadata: {redact_secrets(str(exc))[:200]}", None


def upload_csv_dataset(
    access_token: str,
    user_id: str,
    database_name: str,
    csv_files: List[Tuple[str, bytes]],
) -> Tuple[bool, str, Dict[str, Any] | None, List[Dict[str, Any]]]:
    """Convert one or multiple CSV files to SQLite, upload to Storage, and record metadata."""
    ok, err = validate_database_name(database_name)
    if not ok:
        return False, err, None, []

    ok, err, sqlite_bytes, summaries = build_sqlite_from_csvs(csv_files)
    if not ok or sqlite_bytes is None:
        return False, err, None, []

    db_id = str(uuid.uuid4())
    db_slug = sanitize_sql_identifier(database_name, fallback="csv_dataset")
    stored_filename = sanitize_filename(f"{db_slug}.sqlite")
    storage_path = build_storage_path(user_id, db_id, stored_filename)

    up_ok, up_err = upload_database_file(
        access_token=access_token,
        storage_path=storage_path,
        file_bytes=sqlite_bytes,
        user_id=user_id,
        content_type="application/x-sqlite3",
    )
    if not up_ok:
        return False, up_err, None, []

    display_file_name = (
        sanitize_filename(csv_files[0][0])
        if len(csv_files) == 1
        else f"{len(csv_files)} CSV files ({stored_filename})"
    )

    metadata = {
        "id": db_id,
        "user_id": user_id,
        "database_name": database_name.strip(),
        "file_name": display_file_name[:120],
        "file_type": "csv",
        "storage_path": storage_path,
        "file_size": len(sqlite_bytes),
        "table_count": len(summaries),
    }

    try:
        client = create_user_client(access_token)
        resp = client.table("uploaded_databases").insert(metadata).execute()
        record = (resp.data or [metadata])[0]
        return (
            True,
            f"Dataset '{database_name.strip()}' uploaded with {len(summaries)} queryable SQL table(s).",
            record,
            summaries,
        )
    except Exception as exc:
        delete_database_file(access_token, storage_path, user_id)
        return False, f"Could not save dataset metadata: {redact_secrets(str(exc))[:200]}", None, []


def fetch_database_bytes(
    access_token: str,
    user_id: str,
    db_record: Dict[str, Any],
    cache: Dict[str, bytes] | None = None,
) -> Tuple[bool, str, bytes | None]:
    """
    Download database bytes from Supabase Storage after verifying ownership.
    Uses an optional per-session in-memory cache so repeated queries stay fast
    without relying on persistent local disk.
    """
    if not db_record or str(db_record.get("user_id")) != str(user_id):
        return False, "Access denied: database does not belong to your account.", None

    db_id = str(db_record.get("id", ""))
    storage_path = str(db_record.get("storage_path", ""))

    if cache is not None and db_id in cache:
        return True, "", cache[db_id]

    ok, err, data = download_database_file(access_token, storage_path, user_id)
    if ok and data is not None and cache is not None:
        # Keep memory cache bounded (max 5 databases cached per session)
        if len(cache) >= 5:
            oldest_key = next(iter(cache))
            cache.pop(oldest_key, None)
        cache[db_id] = data
    return ok, err, data


def delete_user_database(
    access_token: str,
    user_id: str,
    database_id: str,
    cache: Dict[str, bytes] | None = None,
) -> Tuple[bool, str]:
    """Delete a user's database from both Supabase Storage and PostgreSQL."""
    ok, err, record = get_user_database(access_token, user_id, database_id)
    if not ok or not record:
        return False, err or "Database not found."

    storage_path = str(record.get("storage_path", ""))
    if storage_path:
        delete_database_file(access_token, storage_path, user_id)

    try:
        client = create_user_client(access_token)
        client.table("uploaded_databases").delete().eq("id", database_id).eq("user_id", user_id).execute()
        if cache is not None:
            cache.pop(database_id, None)
        return True, f"Deleted '{record.get('database_name', 'database')}'."
    except Exception as exc:
        return False, f"Could not delete database record: {redact_secrets(str(exc))[:200]}"
