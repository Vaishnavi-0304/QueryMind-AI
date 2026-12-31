"""Persistent per-user query history service backed by Supabase PostgreSQL."""

from __future__ import annotations

from datetime import datetime
from typing import Any, Dict, List, Tuple

import pandas as pd

from services.supabase_service import create_user_client
from utils.helpers import build_result_snapshot
from utils.security import format_user_error


def save_query_history(
    access_token: str,
    user_id: str,
    database_id: str | None,
    database_name: str,
    question: str,
    generated_sql: str | None,
    explanation: str,
    provider: str = "",
    execution_status: str = "success",
    result_df: pd.DataFrame | None = None,
    execution_ms: int = 0,
) -> Tuple[bool, str, Dict[str, Any] | None]:
    """Persist a query execution entry strictly tied to the authenticated user."""
    if not user_id or not access_token:
        return False, "Authentication required to save history.", None

    status = execution_status if execution_status in ("success", "error", "no_sql") else "error"
    snapshot = build_result_snapshot(result_df) if status == "success" and result_df is not None else None
    result_count = int(len(result_df)) if status == "success" and result_df is not None else 0

    payload: Dict[str, Any] = {
        "user_id": user_id,
        "database_id": database_id,
        "database_name": (database_name or "Unknown Database")[:120],
        "question": (question or "").strip()[:2000],
        "generated_sql": generated_sql[:10000] if generated_sql else None,
        "explanation": (explanation or "").strip()[:4000],
        "provider": (provider or "")[:60],
        "execution_status": status,
        "result_count": result_count,
        "execution_ms": max(0, int(execution_ms or 0)),
        "result_snapshot": snapshot,
    }

    try:
        client = create_user_client(access_token)
        resp = client.table("query_history").insert(payload).execute()
        row = (resp.data or [None])[0]
        return True, "", row
    except Exception as exc:
        return False, format_user_error(exc, context="history"), None


def list_user_history(
    access_token: str,
    user_id: str,
    limit: int = 200,
    database_id: str | None = None,
    status_filter: str | None = None,
    search: str | None = None,
    start_date: datetime | None = None,
    end_date: datetime | None = None,
    favorites_only: bool = False,
    pinned_only: bool = False,
) -> Tuple[bool, str, List[Dict[str, Any]]]:
    """Fetch query history belonging strictly to the authenticated user (pinned first, then newest)."""
    if not user_id or not access_token:
        return False, "Authentication required.", []

    base_cols = (
        "id, user_id, database_id, database_name, question, generated_sql, "
        "explanation, provider, execution_status, result_count, execution_ms, "
        "result_snapshot, created_at"
    )
    extended_cols = f"{base_cols}, is_favorite, is_pinned"

    def _run_select(cols: str, include_flag_filters: bool):
        client = create_user_client(access_token)
        query = (
            client.table("query_history")
            .select(cols)
            .eq("user_id", user_id)
        )
        if database_id and database_id != "ALL":
            query = query.eq("database_id", database_id)
        if status_filter and status_filter != "ALL":
            query = query.eq("execution_status", status_filter)
        if start_date is not None:
            query = query.gte("created_at", start_date.isoformat())
        if end_date is not None:
            query = query.lte("created_at", end_date.isoformat())
        if include_flag_filters and favorites_only:
            query = query.eq("is_favorite", True)
        if include_flag_filters and pinned_only:
            query = query.eq("is_pinned", True)
        if include_flag_filters:
            query = query.order("is_pinned", desc=True)
        query = query.order("created_at", desc=True).limit(max(1, min(500, limit)))
        return query.execute().data or []

    try:
        try:
            rows = _run_select(extended_cols, include_flag_filters=True)
        except Exception as col_exc:
            msg = str(col_exc).lower()
            if "is_favorite" in msg or "is_pinned" in msg or "column" in msg:
                # Backward-compatible fallback before schema migration is run
                rows = _run_select(base_cols, include_flag_filters=False)
                for r in rows:
                    r.setdefault("is_favorite", False)
                    r.setdefault("is_pinned", False)
                if favorites_only or pinned_only:
                    rows = []
            else:
                raise

        if search and search.strip():
            term = search.strip().lower()
            rows = [
                r
                for r in rows
                if term in (r.get("question") or "").lower()
                or term in (r.get("generated_sql") or "").lower()
                or term in (r.get("database_name") or "").lower()
                or term in (r.get("explanation") or "").lower()
            ]

        return True, "", rows
    except Exception as exc:
        return False, format_user_error(exc, context="history"), []


def toggle_history_flag(
    access_token: str,
    user_id: str,
    history_id: str,
    field: str,
    value: bool,
) -> Tuple[bool, str]:
    """Toggle is_favorite or is_pinned on a single history entry owned by the authenticated user."""
    if field not in ("is_favorite", "is_pinned"):
        return False, "Invalid history preference field."
    if not user_id or not access_token or not history_id:
        return False, "Invalid request."
    try:
        client = create_user_client(access_token)
        client.table("query_history").update({field: bool(value)}).eq("id", history_id).eq(
            "user_id", user_id
        ).execute()
        return True, ""
    except Exception as exc:
        msg = str(exc).lower()
        if "is_favorite" in msg or "is_pinned" in msg or "column" in msg:
            return (
                False,
                "Please run the latest `supabase/schema.sql` migration in Supabase SQL Editor to enable favourites and pinned queries.",
            )
        return False, format_user_error(exc, context="history")


def count_user_queries(access_token: str, user_id: str) -> Dict[str, int]:
    """
    Return query execution counts for the authenticated user.
    Only rows with execution_status in ('success', 'error') count as executed queries;
    informational / unexecuted ('no_sql') rows are tracked separately so success rate
    reflects actual execution outcomes.
    """
    counts = {"total": 0, "executed": 0, "success": 0, "error": 0, "no_sql": 0}
    if not user_id or not access_token:
        return counts
    try:
        client = create_user_client(access_token)
        resp = (
            client.table("query_history")
            .select("execution_status")
            .eq("user_id", user_id)
            .execute()
        )
        rows = resp.data or []
        counts["total"] = len(rows)
        counts["success"] = sum(1 for r in rows if r.get("execution_status") == "success")
        counts["error"] = sum(1 for r in rows if r.get("execution_status") == "error")
        counts["no_sql"] = sum(1 for r in rows if r.get("execution_status") == "no_sql")
        counts["executed"] = counts["success"] + counts["error"]
    except Exception:
        pass
    return counts


def delete_history_entry(access_token: str, user_id: str, history_id: str) -> Tuple[bool, str]:
    """Delete a single history item owned by the authenticated user."""
    if not user_id or not access_token or not history_id:
        return False, "Invalid request."
    try:
        client = create_user_client(access_token)
        client.table("query_history").delete().eq("id", history_id).eq("user_id", user_id).execute()
        return True, "History entry deleted."
    except Exception as exc:
        return False, format_user_error(exc, context="history")


def clear_all_user_history(access_token: str, user_id: str) -> Tuple[bool, str]:
    """Delete all query history entries owned by the authenticated user."""
    if not user_id or not access_token:
        return False, "Invalid request."
    try:
        client = create_user_client(access_token)
        client.table("query_history").delete().eq("user_id", user_id).execute()
        return True, "All personal query history has been cleared."
    except Exception as exc:
        return False, format_user_error(exc, context="history")
