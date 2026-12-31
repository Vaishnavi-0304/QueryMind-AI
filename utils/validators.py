"""Input and uploaded file validation utilities for QueryMind AI."""

from __future__ import annotations

import io
import os
import re
import sqlite3
import tempfile
from typing import Tuple

import pandas as pd

from utils.security import (
    CSV_INGEST_CHUNK_ROWS,
    DEFAULT_MAX_QUESTION_LENGTH,
    STREAM_CHUNK_BYTES,
    get_display_upload_limit_mb,
    get_max_upload_bytes,
)

ALLOWED_SQLITE_EXTENSIONS = {".db", ".sqlite", ".sqlite3"}
ALLOWED_CSV_EXTENSIONS = {".csv"}
ALLOWED_EXTENSIONS = ALLOWED_SQLITE_EXTENSIONS | ALLOWED_CSV_EXTENSIONS

SQLITE_MAGIC_HEADER = b"SQLite format 3\x00"
EMAIL_REGEX = re.compile(r"^[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,}$")
SUSPICIOUS_EXTENSIONS = {
    ".exe", ".dll", ".bat", ".cmd", ".ps1", ".sh", ".py", ".php", ".js",
    ".vbs", ".msi", ".jar", ".scr", ".com", ".htm", ".html", ".svg",
}
VALID_SQLITE_PAGE_SIZES = {512, 1024, 2048, 4096, 8192, 16384, 32768, 65536}
MAX_CSV_COLUMNS = 500


def is_safe_upload_filename(filename: str) -> Tuple[bool, str]:
    """Reject path traversal, control characters, and disguised double extensions."""
    raw = str(filename or "")
    if not raw.strip():
        return False, "Filename is missing."
    if "\x00" in raw or any(ord(ch) < 32 for ch in raw):
        return False, "Filename contains invalid control characters."
    if ".." in raw or "/" in raw or "\\" in raw:
        return False, "Filename contains disallowed path traversal characters."

    base = os.path.basename(raw)
    parts = base.lower().split(".")
    if len(parts) >= 3:
        for intermediate in parts[1:-1]:
            if f".{intermediate}" in SUSPICIOUS_EXTENSIONS:
                return False, f"Suspicious filename pattern detected: '{base}'."
    return True, ""


def validate_email(email: str) -> Tuple[bool, str]:
    cleaned = (email or "").strip()
    if not cleaned:
        return False, "Please enter your email address."
    if len(cleaned) > 254 or not EMAIL_REGEX.match(cleaned):
        return False, "Please enter a valid email address."
    return True, ""


def validate_password(password: str, min_length: int = 8) -> Tuple[bool, str]:
    if not password:
        return False, "Please enter a password."
    if len(password) < min_length:
        return False, f"Password must be at least {min_length} characters long."
    if len(password) > 128:
        return False, "Password must be 128 characters or fewer."
    return True, ""


def validate_registration_form(
    full_name: str, email: str, password: str, confirm_password: str
) -> Tuple[bool, str]:
    name = (full_name or "").strip()
    if len(name) < 2:
        return False, "Please enter your full name (at least 2 characters)."
    if len(name) > 100:
        return False, "Full name must be 100 characters or fewer."

    ok, msg = validate_email(email)
    if not ok:
        return False, msg

    ok, msg = validate_password(password, min_length=8)
    if not ok:
        return False, msg

    if password != confirm_password:
        return False, "Passwords do not match."

    return True, ""


def validate_question(question: str) -> Tuple[bool, str]:
    text = (question or "").strip()
    if not text:
        return False, "Please enter a natural language question."
    if len(text) > DEFAULT_MAX_QUESTION_LENGTH:
        return (
            False,
            f"Question must be {DEFAULT_MAX_QUESTION_LENGTH:,} characters or fewer.",
        )
    return True, ""


def validate_database_name(name: str) -> Tuple[bool, str]:
    cleaned = (name or "").strip()
    if len(cleaned) < 2:
        return False, "Database name must be at least 2 characters."
    if len(cleaned) > 80:
        return False, "Database name must be 80 characters or fewer."
    return True, ""


def detect_file_type(filename: str) -> str | None:
    ext = os.path.splitext(filename or "")[1].lower()
    if ext in ALLOWED_SQLITE_EXTENSIONS:
        return "sqlite"
    if ext in ALLOWED_CSV_EXTENSIONS:
        return "csv"
    return None


def write_uploaded_to_tempfile(
    file_obj,
    suffix: str = ".sqlite",
    max_bytes: int | None = None,
) -> Tuple[bool, str, str | None, int]:
    """
    Stream a file-like upload object (e.g., Streamlit UploadedFile) to a temporary
    file in fixed chunks, enforcing max_bytes during transfer so oversized files
    fail fast without truncating or exhausting RAM.
    Returns (ok, error_message, temp_path, bytes_written).
    """
    limit = get_max_upload_bytes() if max_bytes is None else int(max_bytes)
    tmp_path = None
    total = 0
    try:
        try:
            file_obj.seek(0)
        except Exception:
            pass
        with tempfile.NamedTemporaryFile(suffix=suffix, delete=False) as tmp:
            tmp_path = tmp.name
            while True:
                chunk = file_obj.read(STREAM_CHUNK_BYTES)
                if not chunk:
                    break
                total += len(chunk)
                if total > limit:
                    tmp.close()
                    try:
                        os.remove(tmp_path)
                    except OSError:
                        pass
                    display_limit_mb = (
                        get_display_upload_limit_mb()
                        if max_bytes is None
                        else max(1, limit // (1024 * 1024))
                    )
                    return (
                        False,
                        f"File exceeds the maximum upload size ({display_limit_mb} MB per file).",
                        None,
                        total,
                    )
                tmp.write(chunk)
        if total == 0:
            try:
                os.remove(tmp_path)
            except OSError:
                pass
            return False, "The uploaded file is empty.", None, 0
        return True, "", tmp_path, total
    except Exception:
        if tmp_path and os.path.exists(tmp_path):
            try:
                os.remove(tmp_path)
            except OSError:
                pass
        return False, "The upload was interrupted before completing. Please try again.", None, total


def validate_sqlite_file(filename: str, file_path: str) -> Tuple[bool, str, int]:
    """
    Validate a SQLite database on disk by filename safety, extension, size,
    magic header, page-size header, PRAGMA quick_check, and table readability
    without duplicating the entire database file in RAM.
    Returns (is_valid, error_message, table_count).
    """
    safe_ok, safe_err = is_safe_upload_filename(filename)
    if not safe_ok:
        return False, safe_err, 0

    if detect_file_type(filename) != "sqlite":
        return False, "Unsupported file extension. Allowed: .db, .sqlite, .sqlite3", 0

    if not file_path or not os.path.exists(file_path):
        return False, "The uploaded file could not be read.", 0

    max_bytes = get_max_upload_bytes()
    file_size = os.path.getsize(file_path)
    if file_size == 0:
        return False, "The uploaded file is empty.", 0
    if file_size > max_bytes:
        return False, f"File exceeds the maximum upload size ({get_display_upload_limit_mb()} MB per file).", 0

    with open(file_path, "rb") as fh:
        header = fh.read(100)

    if len(header) < 100 or header[:16] != SQLITE_MAGIC_HEADER:
        return False, "Invalid SQLite file content (missing SQLite 3 header).", 0

    # Verify SQLite header page size field (bytes 16-17, big-endian; 1 means 65536)
    raw_page_size = int.from_bytes(header[16:18], byteorder="big")
    page_size = 65536 if raw_page_size == 1 else raw_page_size
    if page_size not in VALID_SQLITE_PAGE_SIZES:
        return False, "Invalid SQLite file header (unsupported page size).", 0

    try:
        conn = sqlite3.connect(f"file:{file_path}?mode=ro", uri=True)
        try:
            cur = conn.cursor()
            cur.execute("PRAGMA quick_check;")
            check_result = cur.fetchone()
            if not check_result or str(check_result[0]).lower() != "ok":
                return False, "The uploaded SQLite database failed integrity verification.", 0

            cur.execute(
                """
                SELECT COUNT(*) FROM sqlite_master
                WHERE type IN ('table', 'view')
                  AND name NOT LIKE 'sqlite_%'
                """
            )
            table_count = int(cur.fetchone()[0])
        finally:
            conn.close()

        if table_count == 0:
            return False, "This SQLite database does not contain any user tables or views.", 0

        return True, "", table_count
    except sqlite3.DatabaseError:
        return False, "The file could not be opened as a valid SQLite database.", 0


def validate_sqlite_bytes(filename: str, content: bytes) -> Tuple[bool, str, int]:
    """
    Validate a SQLite database upload by filename safety, extension, size,
    magic header, page-size header, PRAGMA integrity, and table readability.
    Returns (is_valid, error_message, table_count).
    """
    safe_ok, safe_err = is_safe_upload_filename(filename)
    if not safe_ok:
        return False, safe_err, 0

    if detect_file_type(filename) != "sqlite":
        return False, "Unsupported file extension. Allowed: .db, .sqlite, .sqlite3", 0

    max_bytes = get_max_upload_bytes()
    if not content:
        return False, "The uploaded file is empty.", 0
    if len(content) > max_bytes:
        return False, f"File exceeds the maximum upload size ({get_display_upload_limit_mb()} MB per file).", 0

    tmp_path = None
    try:
        with tempfile.NamedTemporaryFile(suffix=".sqlite", delete=False) as tmp:
            tmp.write(content)
            tmp_path = tmp.name
        return validate_sqlite_file(filename, tmp_path)
    finally:
        if tmp_path and os.path.exists(tmp_path):
            try:
                os.remove(tmp_path)
            except OSError:
                pass


def _has_disallowed_binary_signature(sample: bytes) -> bool:
    head = sample[:16]
    return (
        b"\x00" in sample[:4096]
        or head.startswith(SQLITE_MAGIC_HEADER)
        or head.startswith((b"PK\x03\x04", b"%PDF-", b"\x89PNG\r\n\x1a\n", b"\x7fELF", b"MZ"))
    )


def preview_csv_file(
    filename: str,
    file_path: str,
    sample_rows: int = 10,
    infer_rows: int = 2000,
) -> Tuple[bool, str, pd.DataFrame | None, int, str]:
    """
    Validate and preview a CSV file on disk with bounded memory:
    reads only the first 4 KiB for binary checks and up to `infer_rows` for
    type inference & preview, then counts total rows using streaming chunks.
    Returns (is_valid, error_message, preview_df, total_rows, encoding).
    """
    safe_ok, safe_err = is_safe_upload_filename(filename)
    if not safe_ok:
        return False, safe_err, None, 0, ""

    if detect_file_type(filename) != "csv":
        return False, f"'{filename}' is not a valid .csv file.", None, 0, ""

    if not file_path or not os.path.exists(file_path):
        return False, f"'{filename}' could not be read.", None, 0, ""

    max_bytes = get_max_upload_bytes()
    file_size = os.path.getsize(file_path)
    if file_size == 0:
        return False, f"'{filename}' is empty.", None, 0, ""
    if file_size > max_bytes:
        return (
            False,
            f"'{filename}' exceeds the maximum upload size ({get_display_upload_limit_mb()} MB per file).",
            None,
            0,
            "",
        )

    with open(file_path, "rb") as fh:
        sample = fh.read(4096)
    if _has_disallowed_binary_signature(sample):
        return False, f"'{filename}' does not appear to be a valid text CSV file.", None, 0, ""

    last_error = ""
    for encoding in ("utf-8-sig", "utf-8", "latin-1"):
        try:
            preview_df = pd.read_csv(
                file_path,
                encoding=encoding,
                nrows=max(sample_rows, infer_rows),
                low_memory=True,
            )
            if preview_df.columns.empty:
                return False, f"'{filename}' has no columns.", None, 0, ""
            if len(preview_df.columns) > MAX_CSV_COLUMNS:
                return False, f"'{filename}' has too many columns (max {MAX_CSV_COLUMNS}).", None, 0, ""
            if len(preview_df) == 0:
                return False, f"'{filename}' contains no data rows.", None, 0, ""

            # Fast row count without loading entire CSV DataFrame into RAM
            if len(preview_df) < max(sample_rows, infer_rows):
                total_rows = int(len(preview_df))
            else:
                total_rows = 0
                for chunk in pd.read_csv(
                    file_path,
                    encoding=encoding,
                    usecols=[0],
                    chunksize=CSV_INGEST_CHUNK_ROWS,
                    low_memory=True,
                ):
                    total_rows += len(chunk)

            return True, "", preview_df, total_rows, encoding
        except Exception as exc:
            last_error = str(exc)

    return False, f"Could not parse '{filename}' as CSV: {last_error}", None, 0, ""


def parse_csv_bytes(filename: str, content: bytes) -> Tuple[bool, str, pd.DataFrame | None]:
    """
    Validate and parse uploaded CSV bytes with filename safety, binary/signature checks,
    column bounds, and encoding fallback.
    Returns (is_valid, error_message, dataframe).
    """
    safe_ok, safe_err = is_safe_upload_filename(filename)
    if not safe_ok:
        return False, safe_err, None

    if detect_file_type(filename) != "csv":
        return False, f"'{filename}' is not a valid .csv file.", None

    max_bytes = get_max_upload_bytes()
    if not content:
        return False, f"'{filename}' is empty.", None
    if len(content) > max_bytes:
        return (
            False,
            f"'{filename}' exceeds the maximum upload size ({get_display_upload_limit_mb()} MB per file).",
            None,
        )

    # Reject obvious binary files (SQLite, ZIP, PDF, PNG, ELF, PE, null bytes)
    if _has_disallowed_binary_signature(content[:4096]):
        return False, f"'{filename}' does not appear to be a valid text CSV file.", None

    last_error = ""
    for encoding in ("utf-8-sig", "utf-8", "latin-1"):
        try:
            df = pd.read_csv(io.BytesIO(content), encoding=encoding, low_memory=False)
            if df.columns.empty:
                return False, f"'{filename}' has no columns.", None
            if len(df.columns) > MAX_CSV_COLUMNS:
                return False, f"'{filename}' has too many columns (max {MAX_CSV_COLUMNS}).", None
            if len(df) == 0:
                return False, f"'{filename}' contains no data rows.", None
            return True, "", df
        except Exception as exc:
            last_error = str(exc)

    return False, f"Could not parse '{filename}' as CSV: {last_error}", None
