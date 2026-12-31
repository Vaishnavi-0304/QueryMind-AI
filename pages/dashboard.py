"""Personal User Dashboard page for QueryMind AI."""

from __future__ import annotations

import html
from typing import Any, Dict

import streamlit as st

from components.ui_components import (
    load_user_databases_cached,
    render_empty_state,
    render_metric_card,
    render_page_header,
    render_status_badge,
    set_active_database,
)
from services.history_service import count_user_queries, list_user_history
from utils.helpers import format_timestamp, get_display_name, pluralize, truncate_text


def render(auth_user: Dict[str, Any]) -> None:
    display_name = get_display_name(auth_user)
    render_page_header(
        title=f"Welcome back, {display_name}",
        subtitle="Your personal QueryMind AI analytics command center.",
        user=auth_user,
    )

    access_token = auth_user["access_token"]
    user_id = auth_user["user_id"]

    # Always pull fresh summary data scoped strictly to the authenticated user
    db_ok, db_err, databases = load_user_databases_cached(auth_user, force_refresh=True)
    if not db_ok and db_err:
        st.error(db_err)

    counts = count_user_queries(access_token, user_id)
    hist_ok, hist_err, recent_history = list_user_history(access_token, user_id, limit=8)
    if not hist_ok and hist_err:
        st.error(hist_err)

    active_db_count = len(databases)
    total_tables = sum(int(d.get("table_count") or 0) for d in databases)
    executed_count = int(counts.get("executed", counts["success"] + counts["error"]))
    success_count = int(counts.get("success", 0))
    error_count = int(counts.get("error", 0))
    success_rate = (
        f"{round((success_count / executed_count) * 100)}%"
        if executed_count > 0
        else "—"
    )

    # Top KPI cards
    c1, c2, c3 = st.columns(3, gap="medium")
    with c1:
        render_metric_card(
            "Uploaded Databases",
            active_db_count,
            f"{pluralize(total_tables, 'queryable table')}" if total_tables else "Upload SQLite or CSV",
        )
    with c2:
        render_metric_card(
            "Queries Executed",
            executed_count,
            f"{pluralize(success_count, 'successful run')} · {error_count:,} failed",
        )
    with c3:
        render_metric_card(
            "Success Rate",
            success_rate,
            f"Based on {pluralize(executed_count, 'executed query')}" if executed_count > 0 else "No executed queries yet",
        )

    st.markdown("<div style='height:1.15rem;'></div>", unsafe_allow_html=True)

    # Quick Actions Bar (UI 02)
    st.markdown("### Quick Actions")
    qa_actions = [
        ("databases", "🗄️ Upload Database", "secondary"),
        ("query_workspace", "⚡ Open Query Workspace", "primary"),
        ("schema_explorer", "🧩 Explore Schema", "secondary"),
        ("history", "🕘 View Query History", "secondary"),
        ("insights", "📈 View Analytics", "secondary"),
    ]
    qa_cols = st.columns(len(qa_actions), gap="small")
    for col, (target_page, label, btn_type) in zip(qa_cols, qa_actions):
        with col:
            if st.button(label, key=f"dash_qa_{target_page}", type=btn_type, use_container_width=True):
                st.session_state["current_page"] = target_page
                try:
                    st.query_params["page"] = target_page
                except Exception:
                    pass
                st.rerun()

    st.markdown("<div style='height:1.35rem;'></div>", unsafe_allow_html=True)

    left_col, right_col = st.columns([1.45, 1.0], gap="large")

    # Recent Queries
    with left_col:
        st.markdown("### Recent Queries")
        if not recent_history:
            render_empty_state(
                "💬",
                "No queries yet",
                "Head to Query Workspace, pick a database, and ask your first question in plain English. All your queries will appear here privately.",
            )
        else:
            for item in recent_history[:5]:
                q_text = html.escape(truncate_text(item.get("question", ""), 95))
                db_name = html.escape(str(item.get("database_name", "Database")))
                ts = html.escape(format_timestamp(item.get("created_at")))
                status_badge = render_status_badge(item.get("execution_status", ""))
                rows = int(item.get("result_count") or 0)

                with st.container(border=True):
                    st.markdown(
                        f"""
                        <div style="display:flex; justify-content:space-between; align-items:flex-start; gap:10px;">
                            <div style="font-weight:700; color:#F1F5F9; font-size:0.95rem;">{q_text}</div>
                            <div style="white-space:nowrap;">{status_badge}</div>
                        </div>
                        <div style="margin-top:6px; font-size:0.8rem; color:#94A3B8; display:flex;
                                    flex-wrap:wrap; gap:10px; align-items:center;">
                            <span>🗄️ {db_name}</span>
                            <span>·</span>
                            <span>{pluralize(rows, 'row')}</span>
                            <span>·</span>
                            <span>{ts}</span>
                        </div>
                        """,
                        unsafe_allow_html=True,
                    )
                    if st.button(
                        "Reuse in Workspace →",
                        key=f"dash_reuse_{item['id']}",
                        use_container_width=False,
                    ):
                        st.session_state["reuse_payload"] = {
                            "database_id": item.get("database_id"),
                            "question": item.get("question", ""),
                            "sql": item.get("generated_sql", "") or "",
                            "explanation": item.get("explanation", ""),
                        }
                        st.session_state["current_page"] = "query_workspace"
                        st.rerun()

            if len(recent_history) > 5:
                if st.button("View Full Query History →", key="dash_more_hist"):
                    st.session_state["current_page"] = "history"
                    st.rerun()

    # Recent Databases / Activity
    with right_col:
        st.markdown("### Your Databases")
        if not databases:
            render_empty_state(
                "🗄️",
                "No databases uploaded yet",
                "Upload a SQLite file (.db, .sqlite, .sqlite3) or CSV datasets to begin discovering insights.",
            )
        else:
            for db in databases[:5]:
                name = html.escape(str(db.get("database_name", "Database")))
                ftype = str(db.get("file_type", "sqlite")).upper()
                tcount = int(db.get("table_count") or 0)
                created = html.escape(format_timestamp(db.get("created_at")))
                is_active = db.get("id") == st.session_state.get("active_database_id")
                active_tag = (
                    '<span class="qm-badge qm-badge-info">ACTIVE</span>'
                    if is_active
                    else ""
                )

                with st.container(border=True):
                    st.markdown(
                        f"""
                        <div style="display:flex; justify-content:space-between; align-items:center;">
                            <div style="font-weight:700; color:#F8FAFC; font-size:0.95rem;">{name}</div>
                            <div>{active_tag}</div>
                        </div>
                        <div style="font-size:0.8rem; color:#94A3B8; margin-top:4px;">
                            {ftype} · {pluralize(tcount, 'table')} · {created}
                        </div>
                        """,
                        unsafe_allow_html=True,
                    )
                    if st.button(
                        "Query This Database",
                        key=f"dash_sel_db_{db['id']}",
                        use_container_width=True,
                    ):
                        set_active_database(db["id"])
                        st.session_state["current_page"] = "query_workspace"
                        st.rerun()
