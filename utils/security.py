"""Security, secret loading, sanitization, and rate limiting utilities for QueryMind AI."""

from __future__ import annotations

import logging
import os
import re
import threading
import time
from collections import deque
from typing import Any, Dict, List, Tuple

from dotenv import load_dotenv

load_dotenv()

logger = logging.getLogger("querymind")

# Default application limits (can be overridden via Streamlit Secrets or env vars)
DEFAULT_MAX_UPLOAD_MB = 200
MIN_CONFIGURABLE_UPLOAD_MB = 1
MAX_CONFIGURABLE_UPLOAD_MB = 1024
STREAM_CHUNK_BYTES = 1024 * 1024  # 1 MiB streaming chunks
CSV_INGEST_CHUNK_ROWS = 50_000
MAX_CACHED_DB_BYTES = 25 * 1024 * 1024  # Skip caching very large DBs in session RAM

# Informational platform ceilings (for honest warnings/errors — not artificial blockers)
SUPABASE_FREE_PLAN_MAX_MB = 50
STREAMLIT_CLOUD_RAM_MB = 1024

DEFAULT_MAX_RESULT_ROWS = 500
DEFAULT_QUERY_TIMEOUT_SECONDS = 3
DEFAULT_MAX_QUESTION_LENGTH = 2000
DEFAULT_MAX_SQL_LENGTH = 10000

# Process-shared rate limits (survive session refreshes & multiple tabs within an instance)
MAX_REQUESTS_PER_MINUTE = 12
MAX_REQUESTS_PER_HOUR = 120
AUTH_MAX_REQUESTS_PER_MINUTE = 10
AUTH_MAX_REQUESTS_PER_HOUR = 60
UPLOAD_MAX_REQUESTS_PER_MINUTE = 6
UPLOAD_MAX_REQUESTS_PER_HOUR = 40

_SHARED_RATE_BUCKETS: Dict[str, deque[float]] = {}
_SHARED_RATE_LOCK = threading.Lock()

# Heuristic sensitive column name patterns (best-effort; never claimed exhaustive)
_SENSITIVE_COL_PATTERNS = re.compile(
    r"(?:^|[_.\-\s])("
    r"pass(?:word|wd|phrase)?|pwd|secret|token|api[_-]?key|access[_-]?key|private[_-]?key|"
    r"auth[_-]?code|ssn|social[_-]?security|tax[_-]?id|credit[_-]?card|card[_-]?num(?:ber)?|"
    r"cc[_-]?num|cvv|cvc|iban|routing[_-]?num(?:ber)?|bank[_-]?account|account[_-]?num(?:ber)?|"
    r"aadhaar|pan[_-]?num(?:ber)?|bearer"
    r")(?:$|[_.\-\s])",
    re.IGNORECASE,
)

# Heuristic credential/secret value patterns for redaction
_SECRET_VALUE_PATTERNS: Tuple[Tuple[re.Pattern[str], str], ...] = (
    (re.compile(r"\bAIza[0-9A-Za-z\-_]{20,}\b"), "[REDACTED_API_KEY]"),
    (re.compile(r"\bsk-[A-Za-z0-9\-_]{16,}\b"), "[REDACTED_API_KEY]"),
    (re.compile(r"\bgsk_[A-Za-z0-9]{16,}\b"), "[REDACTED_API_KEY]"),
    (re.compile(r"\bsb_secret_[A-Za-z0-9\-_]{12,}\b"), "[REDACTED_SECRET]"),
    (re.compile(r"\beyJ[A-Za-z0-9\-_]{10,}\.[A-Za-z0-9\-_]{10,}\.[A-Za-z0-9\-_]{8,}\b"), "[REDACTED_TOKEN]"),
    (re.compile(r"(?i)\bbearer\s+[A-Za-z0-9\-_.~+/]+=*"), "Bearer [REDACTED_TOKEN]"),
    (re.compile(r"\b(?:\d[ -]*?){13,19}\b"), "[REDACTED_NUMBER]"),
)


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


def get_max_upload_mb() -> int:
    """Return the centralized, configurable per-file upload limit in MiB."""
    return get_int_secret(
        "MAX_UPLOAD_SIZE_MB",
        DEFAULT_MAX_UPLOAD_MB,
        minimum=MIN_CONFIGURABLE_UPLOAD_MB,
        maximum=MAX_CONFIGURABLE_UPLOAD_MB,
    )


def get_max_upload_bytes() -> int:
    return get_max_upload_mb() * 1024 * 1024


def get_display_upload_limit_mb() -> int:
    """Return the user-facing supported per-file upload limit (capped at Supabase Free plan's 50 MB)."""
    return min(get_max_upload_mb(), SUPABASE_FREE_PLAN_MAX_MB)


def get_available_memory_bytes() -> int | None:
    """Best-effort available system RAM check using stdlib only (no new dependencies)."""
    try:
        if os.name == "nt":
            import ctypes

            class _MEMORYSTATUSEX(ctypes.Structure):
                _fields_ = [
                    ("dwLength", ctypes.c_ulong),
                    ("dwMemoryLoad", ctypes.c_ulong),
                    ("ullTotalPhys", ctypes.c_ulonglong),
                    ("ullAvailPhys", ctypes.c_ulonglong),
                    ("ullTotalPageFile", ctypes.c_ulonglong),
                    ("ullAvailPageFile", ctypes.c_ulonglong),
                    ("ullTotalVirtual", ctypes.c_ulonglong),
                    ("ullAvailVirtual", ctypes.c_ulonglong),
                    ("ullAvailExtendedVirtual", ctypes.c_ulonglong),
                ]

            stat = _MEMORYSTATUSEX()
            stat.dwLength = ctypes.sizeof(_MEMORYSTATUSEX)
            if ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(stat)):
                return int(stat.ullAvailPhys)
        elif os.path.exists("/proc/meminfo"):
            with open("/proc/meminfo", "r", encoding="utf-8") as fh:
                for line in fh:
                    if line.startswith("MemAvailable:"):
                        parts = line.split()
                        if len(parts) >= 2:
                            return int(parts[1]) * 1024
    except Exception:
        return None
    return None


def check_upload_memory_headroom(file_size_bytes: int, factor: float = 2.0) -> Tuple[bool, str]:
    """
    Verify available RAM appears sufficient to process a large upload safely.
    Only rejects when memory can be measured reliably and falls below required headroom.
    """
    avail = get_available_memory_bytes()
    if avail is None or file_size_bytes <= 0:
        return True, ""
    required = int(file_size_bytes * factor)
    if avail < required:
        avail_mb = avail // (1024 * 1024)
        req_mb = max(1, required // (1024 * 1024))
        return (
            False,
            f"The server currently has insufficient free memory ({avail_mb} MB available; "
            f"~{req_mb} MB recommended to process this file safely). Try a smaller file or retry shortly.",
        )
    return True, ""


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


def check_rate_limit(
    state: dict[str, Any] | None = None,
    bucket_key: str = "_qm_ai_rate_times",
    *,
    user_id: str | None = None,
    max_per_minute: int = MAX_REQUESTS_PER_MINUTE,
    max_per_hour: int = MAX_REQUESTS_PER_HOUR,
    label: str = "AI",
) -> str | None:
    """
    Enforce thread-safe rate limiting scoped to (bucket_key, user_id) across the
    server process so refreshes or extra tabs cannot easily bypass limits.
    Falls back to session state when no user_id is supplied.
    """
    now = time.monotonic()

    if user_id:
        shared_key = f"{bucket_key}:{user_id}"
        with _SHARED_RATE_LOCK:
            times = _SHARED_RATE_BUCKETS.get(shared_key)
            if times is None:
                times = deque()
                _SHARED_RATE_BUCKETS[shared_key] = times
            while times and now - times[0] >= 3600:
                times.popleft()
            minute_count = sum(now - ts < 60 for ts in times)
            if len(times) >= max_per_hour:
                return f"Hourly {label} request limit reached. Please try again later."
            if minute_count >= max_per_minute:
                return f"Too many {label} requests in a short time. Please wait a moment and try again."
            times.append(now)
        return None

    # Session-scoped fallback (used on unauthenticated screens or legacy callers)
    if state is None:
        return None
    times = state.get(bucket_key)
    if not isinstance(times, deque):
        times = deque()
        state[bucket_key] = times

    while times and now - times[0] >= 3600:
        times.popleft()

    minute_count = sum(now - ts < 60 for ts in times)

    if len(times) >= max_per_hour:
        return f"Hourly {label} request limit reached for this session. Please try again later."

    if minute_count >= max_per_minute:
        return f"Too many {label} requests in a short time. Please wait a moment and try again."

    times.append(now)
    return None


def reset_rate_limit_bucket(bucket_key: str, user_id: str) -> None:
    """Clear a process-shared rate-limit bucket (useful for tests)."""
    with _SHARED_RATE_LOCK:
        _SHARED_RATE_BUCKETS.pop(f"{bucket_key}:{user_id}", None)


def detect_sensitive_columns(columns: List[str] | Tuple[str, ...]) -> List[str]:
    """Return column names matching common sensitive-data patterns (best-effort heuristic)."""
    flagged: List[str] = []
    for col in columns or []:
        name = str(col)
        if _SENSITIVE_COL_PATTERNS.search(name):
            flagged.append(name)
    return flagged


def redact_sensitive_values(text: str) -> str:
    """Scrub obvious credential-like or card-like patterns from outbound text or logs."""
    if not text:
        return ""
    sanitized = redact_secrets(text)
    for pattern, replacement in _SECRET_VALUE_PATTERNS:
        sanitized = pattern.sub(replacement, sanitized)
    return sanitized


def redact_secrets(text: str) -> str:
    """Scrub any accidentally surfaced API keys or secrets from text before display/logging."""
    if not text:
        return ""
    sanitized = str(text)
    for key_name in (
        "GEMINI_API_KEY",
        "GROQ_API_KEY",
        "OPENROUTER_API_KEY",
        "SUPABASE_ANON_KEY",
        "SUPABASE_SERVICE_ROLE_KEY",
        "SESSION_SECRET",
    ):
        secret_val = str(get_secret(key_name, "") or "").strip()
        if len(secret_val) >= 8 and secret_val in sanitized:
            sanitized = sanitized.replace(secret_val, "[REDACTED]")
    return sanitized


def format_user_error(error: Exception | str, context: str = "operation") -> str:
    """
    Log redacted technical error details for debugging and return a clear,
    safe, user-friendly explanation without exposing secrets or internal providers.
    """
    raw = redact_sensitive_values(str(error or ""))
    lower = raw.lower()
    if raw:
        logger.warning("QueryMind %s error: %s", context, raw[:400])

    if "all configured ai providers failed" in lower or ("ai service" in lower and "temporarily unavailable" in lower):
        return "The AI service is temporarily unavailable. Please try again in a moment or write a SQL query directly."
    if "no such table" in lower:
        return "The referenced table does not exist in the selected database. Check Schema Explorer for available tables."
    if "no such column" in lower:
        return "One or more columns in the query do not exist in the selected table. Review the table schema and try again."
    if "syntax error" in lower or "near \"" in lower:
        return "The SQL query has a syntax error. Please check the query wording and try again."
    if "interrupted" in lower or "timeout" in lower or "timed out" in lower:
        if context == "AI service":
            return "The AI service timed out. Please try again in a moment or write a SQL query directly."
        return "The operation took too long and was stopped for safety. Try simplifying your query or adding a LIMIT clause."
    if "not authorized" in lower or "blocked unsafe" in lower or "read-only" in lower:
        return "Only safe, read-only SELECT queries on tables in the selected database are allowed."
    if "access denied" in lower or "permission denied" in lower or "unauthorized" in lower or "jwt" in lower or "401" in lower or "403" in lower:
        return "Your session may have expired or you do not have permission for this action. Please log in again."
    if "rate limit" in lower or "too many requests" in lower or "429" in lower:
        return "Too many requests were sent in a short time. Please wait a moment and try again."
    if "connection" in lower or "network" in lower or "unreachable" in lower or "dns" in lower:
        return "Unable to reach the service right now. Please check your connection and try again."
    if "unsupported" in lower or "extension" in lower or "sqlite 3 header" in lower:
        return "This file format is not supported. Please upload a valid .db, .sqlite, .sqlite3, or .csv file."
    if "not configured" in lower or "api key" in lower or "no ai provider" in lower:
        return "The AI query service is not configured yet. Please run a SQL query directly or check your application secrets."
    if "ai service" in lower:
        return "The AI service is temporarily unavailable. Please try again in a moment or write a SQL query directly."
    if context == "export":
        return "Could not generate the export file. Please re-run the query and try again."
    if context == "sql":
        return "The SQL query could not be executed. Check the table and column names and try again."
    if context == "history":
        return "Unable to update or load your query history right now. Please try again."
    if context == "database":
        return "Unable to access the selected database right now. Please try again."
    if context == "storage":
        return "File storage is temporarily unavailable. Please try again."
    return f"Something went wrong during {context}. Please try again."
