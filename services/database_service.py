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
    upload_database_file_from_path,
)
from services.supabase_service import create_user_client
from utils.helpers import pluralize
from utils.security import (
    CSV_INGEST_CHUNK_ROWS,
    MAX_CACHED_DB_BYTES,
    check_upload_memory_headroom,
    format_user_error,
    get_display_upload_limit_mb,
    get_max_upload_bytes,
    make_unique_identifier,
    quote_identifier,
    sanitize_filename,
    sanitize_sql_identifier,
)
from utils.validators import (
    detect_file_type,
    is_safe_upload_filename,
    parse_csv_bytes,
    preview_csv_file,
    validate_database_name,
    validate_sqlite_bytes,
    validate_sqlite_file,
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


def _sanitize_columns(raw_columns: List[Any]) -> Tuple[List[str], Dict[str, str]]:
    """Sanitize and deduplicate CSV column headers safely for SQLite."""
    import re

    used_cols: set[str] = set()
    new_columns: List[str] = []
    orig_to_new: Dict[str, str] = {}
    for raw_col in raw_columns:
        col_base = sanitize_sql_identifier(str(raw_col), fallback="column")
        col_clean = re.sub(r"[^a-zA-Z0-9_]+", "_", str(raw_col)).strip("_").lower()
        if not col_clean or col_clean[0].isdigit():
            col_clean = f"col_{col_clean}" if col_clean else col_base
        if col_clean.startswith("sqlite_"):
            col_clean = f"c_{col_clean}"
        unique_col = make_unique_identifier(col_clean[:64], used_cols)
        used_cols.add(unique_col)
        new_columns.append(unique_col)
        orig_to_new[str(raw_col)] = unique_col
    return new_columns, orig_to_new


def build_sqlite_to_file_from_csv_paths(
    csv_items: List[Tuple[str, str]],
    progress_callback=None,
) -> Tuple[bool, str, str | None, int, List[Dict[str, Any]]]:
    """
    Stream one or more CSV files on disk into a single SQLite database file on disk
    using chunked pandas reads (bounded memory) and strict size validation.
    Never silently truncates or alters source rows.
    Returns (success, error_message, sqlite_file_path, output_size_bytes, table_summaries).
    """
    if not csv_items:
        return False, "Please upload at least one CSV file.", None, 0, []

    max_bytes = get_max_upload_bytes()
    total_raw_size = 0
    for orig_filename, file_path in csv_items:
        safe_ok, safe_err = is_safe_upload_filename(orig_filename)
        if not safe_ok:
            return False, safe_err, None, 0, []
        if detect_file_type(orig_filename) != "csv":
            return False, f"'{orig_filename}' is not a valid .csv file.", None, 0, []
        if not file_path or not os.path.exists(file_path):
            return False, f"'{orig_filename}' could not be read from temporary storage.", None, 0, []
        fsize = os.path.getsize(file_path)
        if fsize == 0:
            return False, f"'{orig_filename}' is empty.", None, 0, []
        if fsize > max_bytes:
            return (
                False,
                f"'{orig_filename}' exceeds the maximum upload size ({get_display_upload_limit_mb()} MB per file).",
                None,
                0,
                [],
            )
        total_raw_size += fsize

    if total_raw_size > max_bytes * 2:
        return (
            False,
            f"Combined CSV uploads exceed the allowed limit ({get_display_upload_limit_mb() * 2} MB).",
            None,
            0,
            [],
        )

    mem_ok, mem_err = check_upload_memory_headroom(max(total_raw_size // 2, 1), factor=1.5)
    if not mem_ok:
        return False, mem_err, None, 0, []

    tmp_path = None
    table_summaries: List[Dict[str, Any]] = []
    used_tables: set[str] = set()

    try:
        with tempfile.NamedTemporaryFile(suffix=".sqlite", delete=False) as tmp:
            tmp_path = tmp.name

        conn = sqlite3.connect(tmp_path)
        try:
            total_files = len(csv_items)
            for idx, (orig_filename, file_path) in enumerate(csv_items, start=1):
                # Validate encoding & binary header without loading entire file
                prev_ok, prev_err, _, _, encoding = preview_csv_file(
                    orig_filename, file_path, sample_rows=5, infer_rows=1000
                )
                if not prev_ok:
                    conn.close()
                    if os.path.exists(tmp_path):
                        os.remove(tmp_path)
                    return False, prev_err, None, 0, []

                base_table = sanitize_sql_identifier(orig_filename, fallback="dataset")
                table_name = make_unique_identifier(base_table, used_tables)
                used_tables.add(table_name)

                row_total = 0
                new_columns: List[str] = []
                table_created = False

                for chunk in pd.read_csv(
                    file_path,
                    encoding=encoding,
                    chunksize=CSV_INGEST_CHUNK_ROWS,
                    low_memory=True,
                ):
                    if chunk.empty and not table_created:
                        conn.close()
                        if os.path.exists(tmp_path):
                            os.remove(tmp_path)
                        return False, f"'{orig_filename}' contains no data rows.", None, 0, []

                    if not table_created:
                        new_columns, _ = _sanitize_columns(list(chunk.columns))
                        col_types = {
                            new_columns[i]: _infer_sqlite_type(chunk.iloc[:, i])
                            for i in range(len(new_columns))
                        }
                        cols_sql = ", ".join(
                            f"{quote_identifier(col)} {col_types[col]}" for col in new_columns
                        )
                        conn.execute(f"CREATE TABLE {quote_identifier(table_name)} ({cols_sql})")
                        table_created = True

                    chunk.columns = new_columns
                    chunk.to_sql(table_name, conn, if_exists="append", index=False)
                    row_total += len(chunk)

                    if callable(progress_callback):
                        progress_callback(idx, total_files, orig_filename, row_total)

                conn.commit()
                table_summaries.append(
                    {
                        "source_file": orig_filename,
                        "table_name": table_name,
                        "rows": int(row_total),
                        "columns": len(new_columns),
                    }
                )
        finally:
            try:
                conn.close()
            except Exception:
                pass

        out_size = os.path.getsize(tmp_path)
        if out_size > max_bytes:
            os.remove(tmp_path)
            return (
                False,
                f"Converted SQLite database ({out_size // (1024 * 1024)} MB) exceeds the maximum upload size "
                f"({get_display_upload_limit_mb()} MB per file). No file was uploaded or truncated.",
                None,
                0,
                [],
            )

        return True, "", tmp_path, out_size, table_summaries
    except Exception as exc:
        if tmp_path and os.path.exists(tmp_path):
            try:
                os.remove(tmp_path)
            except OSError:
                pass
        return False, format_user_error(exc, context="database"), None, 0, []


def build_sqlite_from_csvs(
    csv_files: List[Tuple[str, bytes]],
) -> Tuple[bool, str, bytes | None, List[Dict[str, Any]]]:
    """
    Convert one or more uploaded CSV byte payloads into a single SQLite database binary.
    Delegates to chunked streaming conversion to minimize memory usage.
    Returns (success, error_message, sqlite_bytes, table_summaries).
    """
    if not csv_files:
        return False, "Please upload at least one CSV file.", None, []

    tmp_csv_paths: List[str] = []
    sqlite_tmp_path: str | None = None
    try:
        items: List[Tuple[str, str]] = []
        for orig_filename, content in csv_files:
            # Keep exact byte-level validation & write to temp file
            ok_c, err_c, _ = parse_csv_bytes(orig_filename, content)
            if not ok_c:
                return False, err_c, None, []
            with tempfile.NamedTemporaryFile(suffix=".csv", delete=False) as tf:
                tf.write(content)
                tmp_csv_paths.append(tf.name)
                items.append((orig_filename, tf.name))

        ok, err, sqlite_tmp_path, _, summaries = build_sqlite_to_file_from_csv_paths(items)
        if not ok or not sqlite_tmp_path:
            return False, err, None, []

        with open(sqlite_tmp_path, "rb") as fh:
            sqlite_bytes = fh.read()
        return True, "", sqlite_bytes, summaries
    except Exception as exc:
        return False, format_user_error(exc, context="database"), None, []
    finally:
        for p in tmp_csv_paths:
            if os.path.exists(p):
                try:
                    os.remove(p)
                except OSError:
                    pass
        if sqlite_tmp_path and os.path.exists(sqlite_tmp_path):
            try:
                os.remove(sqlite_tmp_path)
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
        return False, format_user_error(exc, context="database"), []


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
        return False, format_user_error(exc, context="database"), None


def upload_sqlite_database_from_path(
    access_token: str,
    user_id: str,
    database_name: str,
    filename: str,
    file_path: str,
) -> Tuple[bool, str, Dict[str, Any] | None]:
    """Validate on disk, stream-upload to Supabase Storage, and persist metadata for a SQLite DB."""
    ok, err = validate_database_name(database_name)
    if not ok:
        return False, err, None

    ok, err, table_count = validate_sqlite_file(filename, file_path)
    if not ok:
        return False, err, None

    file_size = os.path.getsize(file_path)
    db_id = str(uuid.uuid4())
    safe_name = sanitize_filename(filename)
    storage_path = build_storage_path(user_id, db_id, safe_name)

    up_ok, up_err = upload_database_file_from_path(
        access_token=access_token,
        storage_path=storage_path,
        file_path=file_path,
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
        "file_size": file_size,
        "table_count": table_count,
    }

    try:
        client = create_user_client(access_token)
        resp = client.table("uploaded_databases").insert(metadata).execute()
        record = (resp.data or [metadata])[0]
        return True, f"Database '{database_name.strip()}' uploaded successfully ({pluralize(table_count, 'table')} detected).", record
    except Exception as exc:
        delete_database_file(access_token, storage_path, user_id)
        return False, format_user_error(exc, context="database"), None


def upload_csv_files_from_paths(
    access_token: str,
    user_id: str,
    database_name: str,
    csv_items: List[Tuple[str, str]],
    progress_callback=None,
) -> Tuple[bool, str, Dict[str, Any] | None, List[Dict[str, Any]]]:
    """Stream CSV file(s) from disk into SQLite, stream-upload to Storage, and persist metadata."""
    ok, err = validate_database_name(database_name)
    if not ok:
        return False, err, None, []

    ok, err, sqlite_path, out_size, summaries = build_sqlite_to_file_from_csv_paths(
        csv_items, progress_callback=progress_callback
    )
    if not ok or not sqlite_path:
        return False, err, None, []

    try:
        db_id = str(uuid.uuid4())
        safe_name = sanitize_filename(f"{database_name.strip()}.sqlite")
        if not safe_name.endswith(".sqlite"):
            safe_name = f"{safe_name}.sqlite"
        storage_path = build_storage_path(user_id, db_id, safe_name)

        up_ok, up_err = upload_database_file_from_path(
            access_token=access_token,
            storage_path=storage_path,
            file_path=sqlite_path,
            user_id=user_id,
            content_type="application/x-sqlite3",
        )
        if not up_ok:
            return False, up_err, None, []

        metadata = {
            "id": db_id,
            "user_id": user_id,
            "database_name": database_name.strip(),
            "file_name": safe_name,
            "file_type": "csv",
            "storage_path": storage_path,
            "file_size": out_size,
            "table_count": len(summaries),
        }

        try:
            client = create_user_client(access_token)
            resp = client.table("uploaded_databases").insert(metadata).execute()
            record = (resp.data or [metadata])[0]
            return (
                True,
                f"Converted {pluralize(len(summaries), 'CSV file')} into '{database_name.strip()}' and uploaded successfully.",
                record,
                summaries,
            )
        except Exception as exc:
            delete_database_file(access_token, storage_path, user_id)
            return False, format_user_error(exc, context="database"), None, []
    finally:
        if sqlite_path and os.path.exists(sqlite_path):
            try:
                os.remove(sqlite_path)
            except OSError:
                pass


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
        return True, f"Database '{database_name.strip()}' uploaded successfully ({pluralize(table_count, 'table')} detected).", record
    except Exception as exc:
        # Roll back storage object if DB insert fails
        delete_database_file(access_token, storage_path, user_id)
        return False, format_user_error(exc, context="database"), None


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
            f"Dataset '{database_name.strip()}' uploaded with {pluralize(len(summaries), 'queryable SQL table')}.",
            record,
            summaries,
        )
    except Exception as exc:
        delete_database_file(access_token, storage_path, user_id)
        return False, format_user_error(exc, context="database"), None, []


def fetch_database_bytes(
    access_token: str,
    user_id: str,
    db_record: Dict[str, Any],
    cache: Dict[str, Any] | None = None,
) -> Tuple[bool, str, bytes | None]:
    """
    Download database bytes from Supabase Storage after verifying ownership.
    Uses an optional per-session in-memory cache keyed by database_id and validated
    against user_id, storage_path, and file_size so stale or mismatched bytes can
    never be returned for another database or user.
    """
    if not db_record or str(db_record.get("user_id")) != str(user_id):
        return False, "Access denied: database does not belong to your account.", None

    db_id = str(db_record.get("id", "")).strip()
    storage_path = str(db_record.get("storage_path", "")).strip()
    file_size = db_record.get("file_size")
    if not db_id or not storage_path:
        return False, "Invalid database metadata.", None

    if cache is not None and db_id in cache:
        entry = cache[db_id]
        if (
            isinstance(entry, dict)
            and str(entry.get("user_id")) == str(user_id)
            and str(entry.get("database_id")) == db_id
            and str(entry.get("storage_path")) == storage_path
            and entry.get("file_size") == file_size
            and isinstance(entry.get("bytes"), (bytes, bytearray))
        ):
            return True, "", bytes(entry["bytes"])
        # Evict mismatched or unverified cache entry
        cache.pop(db_id, None)

    ok, err, data = download_database_file(access_token, storage_path, user_id)
    if ok and data is not None and cache is not None and len(data) <= MAX_CACHED_DB_BYTES:
        # Keep memory cache bounded (max 3 databases <= 25 MB each per session)
        if len(cache) >= 3:
            oldest_key = next(iter(cache))
            cache.pop(oldest_key, None)
        cache[db_id] = {
            "user_id": str(user_id),
            "database_id": db_id,
            "storage_path": storage_path,
            "file_size": file_size,
            "bytes": bytes(data),
        }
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
        return False, format_user_error(exc, context="database")
