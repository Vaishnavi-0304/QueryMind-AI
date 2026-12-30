"""Input and uploaded file validation utilities for QueryMind AI."""

from __future__ import annotations

import io
import os
import re
import sqlite3
import tempfile
from typing import Tuple

import pandas as pd

from utils.security import DEFAULT_MAX_QUESTION_LENGTH, get_max_upload_bytes

ALLOWED_SQLITE_EXTENSIONS = {".db", ".sqlite", ".sqlite3"}
ALLOWED_CSV_EXTENSIONS = {".csv"}
ALLOWED_EXTENSIONS = ALLOWED_SQLITE_EXTENSIONS | ALLOWED_CSV_EXTENSIONS

SQLITE_MAGIC_HEADER = b"SQLite format 3\x00"
EMAIL_REGEX = re.compile(r"^[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,}$")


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


def validate_sqlite_bytes(filename: str, content: bytes) -> Tuple[bool, str, int]:
    """
    Validate a SQLite database upload by extension, size, magic header,
    and table readability. Returns (is_valid, error_message, table_count).
    """
    if detect_file_type(filename) != "sqlite":
        return False, "Unsupported file extension. Allowed: .db, .sqlite, .sqlite3", 0

    max_bytes = get_max_upload_bytes()
    if not content:
        return False, "The uploaded file is empty.", 0
    if len(content) > max_bytes:
        return False, f"File exceeds the maximum allowed size ({max_bytes // (1024 * 1024)} MB).", 0

    if len(content) < 100 or content[:16] != SQLITE_MAGIC_HEADER:
        return False, "Invalid SQLite file content (missing SQLite 3 header).", 0

    tmp_path = None
    try:
        with tempfile.NamedTemporaryFile(suffix=".sqlite", delete=False) as tmp:
            tmp.write(content)
            tmp_path = tmp.name

        conn = sqlite3.connect(f"file:{tmp_path}?mode=ro", uri=True)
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
    finally:
        if tmp_path and os.path.exists(tmp_path):
            try:
                os.remove(tmp_path)
            except OSError:
                pass


def parse_csv_bytes(filename: str, content: bytes) -> Tuple[bool, str, pd.DataFrame | None]:
    """
    Validate and parse uploaded CSV bytes with encoding fallback.
    Returns (is_valid, error_message, dataframe).
    """
    if detect_file_type(filename) != "csv":
        return False, f"'{filename}' is not a valid .csv file.", None

    max_bytes = get_max_upload_bytes()
    if not content:
        return False, f"'{filename}' is empty.", None
    if len(content) > max_bytes:
        return (
            False,
            f"'{filename}' exceeds the maximum allowed size ({max_bytes // (1024 * 1024)} MB).",
            None,
        )

    # Reject obvious binary files (null bytes inside first 4KB)
    if b"\x00" in content[:4096]:
        return False, f"'{filename}' does not appear to be a valid text CSV file.", None

    last_error = ""
    for encoding in ("utf-8-sig", "utf-8", "latin-1"):
        try:
            df = pd.read_csv(io.BytesIO(content), encoding=encoding, low_memory=False)
            if df.columns.empty:
                return False, f"'{filename}' has no columns.", None
            if len(df) == 0:
                return False, f"'{filename}' contains no data rows.", None
            return True, "", df
        except Exception as exc:
            last_error = str(exc)

    return False, f"Could not parse '{filename}' as CSV: {last_error}", None
