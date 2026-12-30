"""Security, secret loading, sanitization, and rate limiting utilities for QueryMind AI."""

from __future__ import annotations

import os
import re
import time
from collections import deque
from typing import Any

from dotenv import load_dotenv

load_dotenv()

# Default application limits (can be overridden via Streamlit Secrets or env vars)
DEFAULT_MAX_UPLOAD_MB = 25
DEFAULT_MAX_RESULT_ROWS = 500
DEFAULT_QUERY_TIMEOUT_SECONDS = 3
DEFAULT_MAX_QUESTION_LENGTH = 2000
DEFAULT_MAX_SQL_LENGTH = 10000

# Per-session rate limits (preserved and adapted from original app.py)
MAX_REQUESTS_PER_MINUTE = 12
MAX_REQUESTS_PER_HOUR = 120


def get_secret(key: str, default: Any = "") -> Any:
    """Safely read a secret from Streamlit Secrets first, then environment variables."""
    try:
        import streamlit as st

        if key in st.secrets:
            value = st.secrets[key]
            return value if value is not None else default
    except Exception:
        # Streamlit secrets may not exist outside a Streamlit runtime
        pass

    env_val = os.getenv(key)
    if env_val is not None and env_val != "":
        return env_val
    return default


def get_int_secret(key: str, default: int, minimum: int = 1, maximum: int = 10000) -> int:
    """Read a bounded integer configuration value."""
    raw = get_secret(key, default)
    try:
        value = int(raw)
        return max(minimum, min(maximum, value))
    except (TypeError, ValueError):
        return default


def get_max_upload_bytes() -> int:
    mb = get_int_secret("MAX_UPLOAD_SIZE_MB", DEFAULT_MAX_UPLOAD_MB, minimum=1, maximum=100)
    return mb * 1024 * 1024


def get_max_result_rows() -> int:
    return get_int_secret("MAX_RESULT_ROWS", DEFAULT_MAX_RESULT_ROWS, minimum=10, maximum=5000)


def get_query_timeout_seconds() -> int:
    return get_int_secret("QUERY_TIMEOUT_SECONDS", DEFAULT_QUERY_TIMEOUT_SECONDS, minimum=1, maximum=30)


def sanitize_filename(filename: str) -> str:
    """Strip directory traversal characters and produce a safe storage filename."""
    base = os.path.basename(filename or "database")
    cleaned = re.sub(r"[^a-zA-Z0-9._-]", "_", base).strip("._")
    if not cleaned:
        cleaned = "database"
    return cleaned[:120]


def sanitize_sql_identifier(name: str, fallback: str = "table_data") -> str:
    """Convert a filename or column header into a safe SQLite identifier."""
    stem = os.path.splitext(os.path.basename(name or ""))[0]
    cleaned = re.sub(r"[^a-zA-Z0-9_]+", "_", stem).strip("_").lower()
    if not cleaned or cleaned[0].isdigit():
        cleaned = f"tbl_{cleaned}" if cleaned else fallback
    if cleaned.startswith("sqlite_"):
        cleaned = f"user_{cleaned}"
    return cleaned[:64]


def make_unique_identifier(base: str, existing: set[str]) -> str:
    """Guarantee uniqueness against an existing set of identifiers (case-insensitive)."""
    existing_lower = {item.lower() for item in existing}
    candidate = base
    suffix = 2
    while candidate.lower() in existing_lower:
        candidate = f"{base}_{suffix}"
        suffix += 1
    return candidate


def quote_identifier(identifier: str) -> str:
    """Safely double-quote a SQLite identifier."""
    escaped = str(identifier).replace('"', '""')
    return f'"{escaped}"'


def mask_identifier(value: str, visible: int = 4) -> str:
    """Mask sensitive or internal IDs for display."""
    if not value or len(value) <= visible * 2:
        return value
    return f"{value[:visible]}...{value[-visible:]}"


def check_rate_limit(state: dict[str, Any], bucket_key: str = "_qm_ai_rate_times") -> str | None:
    """
    Enforce a per-session rate limit before calling external AI providers.
    Returns an error message if rate-limited, otherwise None.
    """
    now = time.monotonic()
    times: deque[float] = state.get(bucket_key)
    if not isinstance(times, deque):
        times = deque()
        state[bucket_key] = times

    # Purge entries older than 1 hour
    while times and now - times[0] >= 3600:
        times.popleft()

    minute_count = sum(now - ts < 60 for ts in times)

    if len(times) >= MAX_REQUESTS_PER_HOUR:
        return "Hourly AI query limit reached for this session. Please try again shortly."

    if minute_count >= MAX_REQUESTS_PER_MINUTE:
        return "Too many AI requests in a short time. Please wait a moment and try again."

    times.append(now)
    return None


def redact_secrets(text: str) -> str:
    """Scrub any accidentally surfaced API keys from error messages before displaying."""
    if not text:
        return ""
    sanitized = str(text)
    for key_name in ("GEMINI_API_KEY", "GROQ_API_KEY", "OPENROUTER_API_KEY", "SUPABASE_ANON_KEY"):
        secret_val = str(get_secret(key_name, "") or "").strip()
        if len(secret_val) >= 8 and secret_val in sanitized:
            sanitized = sanitized.replace(secret_val, "[REDACTED]")
    return sanitized
