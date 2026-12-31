"""Personal Query History page strictly isolated per authenticated user."""

from __future__ import annotations

import html
import sqlite3
from datetime import datetime, time, timezone
from typing import Any, Dict

import pandas as pd
import streamlit as st

from components.ui_components import (
    build_export_filename,
    get_db_bytes_cache,
    load_user_databases_cached,
    render_empty_state,
    render_page_header,
    render_status_badge,
)
from services.database_service import fetch_database_bytes
from services.history_service import (
    clear_all_user_history,
    delete_history_entry,
    list_user_history,
    toggle_history_flag,
)
from services.schema_service import inspect_sqlite_schema
from services.sql_service import execute_readonly_query
from utils.helpers import (
    df_to_csv_bytes,
    format_timestamp,
    pluralize,
    snapshot_to_dataframe,
    truncate_text,
)
from utils.security import format_user_error


def render(auth_user: Dict[str, Any]) -> None:
    render_page_header(
        title="Query History",
        subtitle="Your private, persistent query log stored securely in Supabase PostgreSQL.",
        user=auth_user,
    )

    access_token = auth_user["access_token"]
    user_id = auth_user["user_id"]

    _, _, databases = load_user_databases_cached(auth_user, force_refresh=False)
    db_map = {str(d["id"]): d for d in databases}

    # Filter bar (includes Favourites & Pinned filter)
    with st.container(border=True):
        f1, f2, f3, f4, f5 = st.columns([1.6, 1.2, 0.9, 1.0, 1.1])
        with f1:
            search_text = st.text_input(
                "Search history",
                placeholder="Search question, SQL, or database...",
                key="hist_search",
            )
        with f2:
            db_filter_options = ["ALL"] + list(db_map.keys())
            selected_db_filter = st.selectbox(
                "Filter by database",
                options=db_filter_options,
                format_func=lambda x: "All Databases" if x == "ALL" else db_map[x].get("database_name", "Database"),
                key="hist_db_filter",
            )
        with f3:
            status_filter = st.selectbox(
                "Status",
                options=["ALL", "success", "error", "no_sql"],
                format_func=lambda s: "All" if s == "ALL" else s.upper(),
                key="hist_status_filter",
            )
        with f4:
            saved_filter = st.selectbox(
                "Collection",
                options=["ALL", "FAVORITES", "PINNED"],
                format_func=lambda v: {"ALL": "All Queries", "FAVORITES": "★ Favourites", "PINNED": "📌 Pinned"}[v],
                key="hist_saved_filter",
            )
        with f5:
            date_range = st.date_input(
                "Date range",
                value=(),
                key="hist_date_filter",
            )

    start_dt = None
    end_dt = None
    if isinstance(date_range, tuple) and len(date_range) == 2:
        start_dt = datetime.combine(date_range[0], time.min, tzinfo=timezone.utc)
        end_dt = datetime.combine(date_range[1], time.max, tzinfo=timezone.utc)
    elif isinstance(date_range, tuple) and len(date_range) == 1:
        start_dt = datetime.combine(date_range[0], time.min, tzinfo=timezone.utc)
        end_dt = datetime.combine(date_range[0], time.max, tzinfo=timezone.utc)

    ok, err, items = list_user_history(
        access_token=access_token,
        user_id=user_id,
        limit=250,
        database_id=selected_db_filter,
        status_filter=status_filter,
        search=search_text,
        start_date=start_dt,
        end_date=end_dt,
        favorites_only=(saved_filter == "FAVORITES"),
        pinned_only=(saved_filter == "PINNED"),
    )
    if not ok:
        st.error(err)
        return

    # Header bar + Clear All confirmation
    h_left, h_right = st.columns([3.0, 1.3], vertical_alignment="center")
    with h_left:
        st.markdown(f"### Showing {pluralize(len(items), 'history item')}")
    with h_right:
        if items:
            if st.session_state.get("_confirm_clear_all_history"):
                c_yes, c_no = st.columns(2)
                with c_yes:
                    if st.button("Confirm Clear", type="primary", key="hist_clear_yes", use_container_width=True):
                        c_ok, c_msg = clear_all_user_history(access_token, user_id)
                        st.session_state.pop("_confirm_clear_all_history", None)
                        st.session_state.pop("_selected_history_id", None)
                        if c_ok:
                            st.success(c_msg)
                            st.rerun()
                        else:
                            st.error(c_msg)
                with c_no:
                    if st.button("Cancel", key="hist_clear_no", use_container_width=True):
                        st.session_state.pop("_confirm_clear_all_history", None)
                        st.rerun()
            else:
                if st.button("🗑 Clear All History", key="hist_clear_all", use_container_width=True):
                    st.session_state["_confirm_clear_all_history"] = True
                    st.rerun()

    if st.session_state.get("_confirm_clear_all_history"):
        st.warning("This will permanently delete **all** of your personal query history. Are you sure?")

    if not items:
        render_empty_state(
            "🕘",
            "No matching query history",
            "Queries you run in Query Workspace are automatically saved to your personal Supabase history and stay available across logins and app restarts.",
        )
        return

    # History entries list
    for item in items:
        h_id = str(item["id"])
        q_preview = html.escape(truncate_text(item.get("question", ""), 100))
        db_name = html.escape(str(item.get("database_name", "Database")))
        ts = html.escape(format_timestamp(item.get("created_at")))
        status_badge = render_status_badge(item.get("execution_status", ""))
        row_count = int(item.get("result_count") or 0)
        elapsed = int(item.get("execution_ms") or 0)
        is_fav = bool(item.get("is_favorite"))
        is_pin = bool(item.get("is_pinned"))
        pin_tag = '<span class="qm-badge qm-badge-info">📌 PINNED</span> ' if is_pin else ""
        fav_tag = '<span class="qm-badge qm-badge-pk">★ FAV</span> ' if is_fav else ""

        with st.container(border=True):
            top_l, top_r = st.columns([2.6, 2.0], vertical_alignment="center")
            with top_l:
                st.markdown(
                    f"""
                    <div style="font-weight:700; color:#F8FAFC; font-size:0.97rem;">{pin_tag}{fav_tag}{q_preview}</div>
                    <div style="font-size:0.8rem; color:#94A3B8; margin-top:5px;
                                display:flex; flex-wrap:wrap; gap:10px; align-items:center;">
                        {status_badge}
                        <span>🗄️ {db_name}</span>
                        <span>·</span>
                        <span>{pluralize(row_count, 'row')}</span>
                        <span>·</span>
                        <span>{elapsed} ms</span>
                        <span>·</span>
                        <span>{ts}</span>
                    </div>
                    """,
                    unsafe_allow_html=True,
                )

            with top_r:
                b_fav, b_pin, b1, b2, b3 = st.columns([0.7, 0.7, 1.15, 1.05, 1.05])
                is_open = st.session_state.get("_selected_history_id") == h_id
                with b_fav:
                    if st.button(
                        "★" if is_fav else "☆",
                        key=f"hist_fav_{h_id}",
                        help="Remove from favourites" if is_fav else "Add to favourites",
                        use_container_width=True,
                    ):
                        f_ok, f_msg = toggle_history_flag(access_token, user_id, h_id, "is_favorite", not is_fav)
                        if f_ok:
                            st.rerun()
                        else:
                            st.warning(f_msg)
                with b_pin:
                    if st.button(
                        "📌" if is_pin else "📍",
                        key=f"hist_pin_{h_id}",
                        help="Unpin query" if is_pin else "Pin query to top",
                        use_container_width=True,
                    ):
                        p_ok, p_msg = toggle_history_flag(access_token, user_id, h_id, "is_pinned", not is_pin)
                        if p_ok:
                            st.rerun()
                        else:
                            st.warning(p_msg)
                with b1:
                    if st.button(
                        "Hide" if is_open else "Details",
                        key=f"hist_view_{h_id}",
                        type="primary" if is_open else "secondary",
                        use_container_width=True,
                    ):
                        st.session_state["_selected_history_id"] = None if is_open else h_id
                        st.rerun()
                with b2:
                    if st.button("Reuse", key=f"hist_reuse_{h_id}", use_container_width=True):
                        st.session_state["reuse_payload"] = {
                            "database_id": item.get("database_id"),
                            "database_name": item.get("database_name", ""),
                            "question": item.get("question", ""),
                            "sql": item.get("generated_sql", "") or "",
                            "explanation": item.get("explanation", ""),
                            "provider": item.get("provider", "Reused"),
                        }
                        st.session_state["current_page"] = "query_workspace"
                        st.rerun()
                with b3:
                    if st.button("Delete", key=f"hist_del_{h_id}", use_container_width=True):
                        d_ok, d_msg = delete_history_entry(access_token, user_id, h_id)
                        if d_ok:
                            if st.session_state.get("_selected_history_id") == h_id:
                                st.session_state.pop("_selected_history_id", None)
                            st.success(d_msg)
                            st.rerun()
                        else:
                            st.error(d_msg)

            # Expanded details panel
            if st.session_state.get("_selected_history_id") == h_id:
                st.markdown('<div class="qm-divider"></div>', unsafe_allow_html=True)
                q_value = str(item.get("question", "") or "")
                is_manual_sql = q_value.startswith(("Manually edited SQL:", "Custom SQL:"))
                if is_manual_sql:
                    st.markdown(f"**Query Entry:** {q_value}")
                else:
                    st.markdown(f"**Original Question:** {q_value}")
                sql_text = item.get("generated_sql")
                if sql_text:
                    sql_heading = "**Executed SQL:**" if is_manual_sql else "**Generated SQL:**"
                    st.markdown(sql_heading)
                    st.code(sql_text, language="sql")
                if item.get("explanation"):
                    st.markdown(f"**Explanation:** {item.get('explanation')}")

                snap_df = snapshot_to_dataframe(item.get("result_snapshot"))
                if isinstance(snap_df, pd.DataFrame):
                    snap_meta = item.get("result_snapshot") or {}
                    note = (
                        f"Saved snapshot ({len(snap_df):,} of {pluralize(snap_meta.get('total_rows', len(snap_df)), 'row')}):"
                        if snap_meta.get("truncated")
                        else f"Saved result snapshot ({pluralize(len(snap_df), 'row')}):"
                    )
                    st.caption(note)
                    st.dataframe(snap_df, use_container_width=True, hide_index=True)
                    if str(item.get("user_id") or "") == str(user_id):
                        snap_filename = build_export_filename(
                            item.get("database_name", "query_history"),
                            suffix=f"snapshot_{h_id[:8]}",
                            ext="csv",
                        )
                        try:
                            snap_csv = df_to_csv_bytes(snap_df)
                            st.download_button(
                                "⬇ Export Snapshot CSV",
                                data=snap_csv,
                                file_name=snap_filename,
                                mime="text/csv",
                                key=f"hist_dl_{h_id}",
                            )
                        except Exception as exp_err:
                            st.error(format_user_error(exp_err, context="export"))

                db_id = str(item.get("database_id") or "")
                if sql_text and db_id in db_map:
                    target_db = db_map[db_id]
                    if str(target_db.get("user_id")) == str(user_id) and str(target_db.get("id")) == db_id:
                        if st.button(
                            "▶ Re-run Against Live Database",
                            type="primary",
                            key=f"hist_rerun_{h_id}",
                        ):
                            with st.spinner("Re-executing query safely..."):
                                ok_b, err_b, db_bytes = fetch_database_bytes(
                                    access_token, user_id, target_db, cache=get_db_bytes_cache()
                                )
                                if not ok_b or not db_bytes:
                                    st.error(err_b or "Could not load database.")
                                else:
                                    try:
                                        schema = inspect_sqlite_schema(db_bytes, target_db.get("database_name", ""))
                                        live_df, _, live_ms = execute_readonly_query(
                                            db_bytes=db_bytes,
                                            query=sql_text,
                                            allowed_tables=schema["table_names"],
                                        )
                                        st.success(f"Re-executed successfully: {pluralize(len(live_df), 'row')} in {live_ms} ms.")
                                        st.dataframe(live_df, use_container_width=True, hide_index=True)
                                    except (ValueError, sqlite3.DatabaseError) as exec_err:
                                        st.error(format_user_error(exec_err, context="sql"))
                elif sql_text and db_id not in db_map:
                    st.caption("The original database is no longer in your library, so live re-run is unavailable.")
