"""Formatting and data snapshot helpers for QueryMind AI."""

from __future__ import annotations

import json
import math
from datetime import datetime, timezone
from typing import Any

import pandas as pd


def format_bytes(size: int | float | None) -> str:
    """Format byte sizes cleanly (e.g., 1.4 MB)."""
    if not size or size <= 0:
        return "0 B"
    units = ("B", "KB", "MB", "GB")
    idx = min(int(math.log(size, 1024)), len(units) - 1)
    value = size / (1024**idx)
    return f"{value:.1f} {units[idx]}" if idx > 0 else f"{int(value)} B"


def format_timestamp(ts: str | datetime | None) -> str:
    """Format ISO timestamps into a readable UTC string."""
    if not ts:
        return "—"
    if isinstance(ts, datetime):
        dt = ts
    else:
        raw = str(ts).strip().replace("Z", "+00:00")
        try:
            dt = datetime.fromisoformat(raw)
        except ValueError:
            return str(ts)[:19].replace("T", " ")
    if dt.tzinfo is not None:
        dt = dt.astimezone(timezone.utc)
    return dt.strftime("%b %d, %Y · %H:%M UTC")


def format_date_short(ts: str | datetime | None) -> str:
    """Format ISO timestamps into a short date."""
    if not ts:
        return "—"
    try:
        dt = ts if isinstance(ts, datetime) else datetime.fromisoformat(str(ts).replace("Z", "+00:00"))
        return dt.strftime("%b %d, %Y")
    except ValueError:
        return str(ts)[:10]


def build_result_snapshot(df: pd.DataFrame | None, max_rows: int = 25, max_bytes: int = 45000) -> dict[str, Any] | None:
    """
    Create a compact JSON-serializable snapshot of query results for history persistence.
    Safely caps rows and payload size so PostgreSQL stays fast and lightweight.
    """
    if df is None:
        return None

    preview = df.head(max_rows).copy()
    # Replace NaN/Inf with None for strict JSON compliance
    try:
        payload_json = preview.to_json(orient="split", date_format="iso", index=False)
        parsed = json.loads(payload_json)
    except Exception:
        parsed = {
            "columns": [str(c) for c in preview.columns],
            "data": [[None if pd.isna(v) else str(v) for v in row] for row in preview.itertuples(index=False, name=None)],
        }

    snapshot = {
        "columns": parsed.get("columns", []),
        "rows": parsed.get("data", []),
        "total_rows": int(len(df)),
        "truncated": bool(len(df) > max_rows),
    }

    encoded = json.dumps(snapshot, ensure_ascii=False)
    while len(encoded.encode("utf-8")) > max_bytes and len(snapshot["rows"]) > 1:
        snapshot["rows"] = snapshot["rows"][: max(1, len(snapshot["rows"]) // 2)]
        snapshot["truncated"] = True
        encoded = json.dumps(snapshot, ensure_ascii=False)

    if len(encoded.encode("utf-8")) > max_bytes:
        snapshot["rows"] = []
        snapshot["truncated"] = True

    return snapshot


def snapshot_to_dataframe(snapshot: dict[str, Any] | None) -> pd.DataFrame | None:
    """Convert a stored query_history result_snapshot back into a DataFrame."""
    if not isinstance(snapshot, dict):
        return None
    columns = snapshot.get("columns")
    rows = snapshot.get("rows")
    if not isinstance(columns, list) or not isinstance(rows, list):
        return None
    try:
        return pd.DataFrame(rows, columns=columns)
    except Exception:
        return None


def df_to_csv_bytes(df: pd.DataFrame) -> bytes:
    """Serialize a DataFrame to UTF-8 CSV bytes for download."""
    return df.to_csv(index=False).encode("utf-8")


def pluralize(count: int | float, singular: str, plural: str | None = None) -> str:
    """Format a count with proper singular/plural wording (e.g., '1 query' / '2 queries')."""
    n = int(count or 0)
    if plural is None:
        if singular.endswith("y") and len(singular) > 1 and singular[-2].lower() not in "aeiou":
            plural = singular[:-1] + "ies"
        elif singular.endswith(("s", "x", "z", "ch", "sh")):
            plural = singular + "es"
        else:
            plural = singular + "s"
    word = singular if n == 1 else plural
    return f"{n:,} {word}"


def truncate_text(text: str, limit: int = 80) -> str:
    """Truncate long text with an ellipsis."""
    cleaned = " ".join(str(text or "").split())
    if len(cleaned) <= limit:
        return cleaned
    return cleaned[: limit - 1].rstrip() + "…"


def get_display_name(user: dict[str, Any] | None) -> str:
    """Resolve the best display name for an authenticated user."""
    if not user:
        return "User"
    name = (user.get("full_name") or "").strip()
    if name:
        return name
    email = (user.get("email") or "").strip()
    if email and "@" in email:
        return email.split("@", 1)[0].replace(".", " ").title()
    return "User"
