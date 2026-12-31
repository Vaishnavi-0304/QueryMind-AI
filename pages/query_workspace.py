"""AI SQL Query Workspace page — core feature of QueryMind AI."""

from __future__ import annotations

import html
import re
import sqlite3
from typing import Any, Dict

import pandas as pd
import plotly.express as px
import streamlit as st

from components.ui_components import (
    build_export_filename,
    clear_database_scoped_state,
    get_db_bytes_cache,
    load_user_databases_cached,
    render_active_db_selector,
    render_empty_state,
    render_page_header,
    result_matches_database,
    set_active_database,
)
from services.ai_service import PROVIDER_NAMES, generate_sql, get_configured_providers
from services.database_service import fetch_database_bytes
from services.history_service import list_user_history, save_query_history
from services.schema_service import (
    format_schema_for_ai,
    generate_example_questions,
    inspect_sqlite_schema,
)
from services.sql_service import execute_readonly_query, format_sql_query, validate_sql
from utils.chart_recommender import recommend_charts
from utils.helpers import df_to_csv_bytes, pluralize, truncate_text
from utils.security import (
    check_rate_limit,
    detect_sensitive_columns,
    format_user_error,
    get_max_result_rows,
    redact_secrets,
)
from utils.validators import validate_question


def _normalize_sql_for_compare(sql: str | None) -> str:
    """Normalize whitespace and trailing semicolons to detect meaningful SQL edits."""
    if not sql:
        return ""
    return re.sub(r"\s+", " ", str(sql).strip().rstrip(";").strip()).lower()


def _is_manual_history_label(question: str | None) -> bool:
    """Return True if a stored history label represents manual or edited SQL."""
    text = (question or "").strip()
    return text.startswith(("Manually edited SQL:", "Custom SQL:"))


def _resolve_execution_metadata(
    executed_sql: str,
    last_res: Dict[str, Any] | None,
    question_text: str,
    default_prefix: str = "Custom SQL",
) -> Dict[str, str]:
    """
    Determine accurate history metadata for a SQL execution or manual save:
    - Unmodified AI SQL keeps the original question, AI explanation, and provider.
    - Manually edited AI SQL is labeled with the executed SQL and preserves the
      original AI question separately inside the explanation.
    - Direct SQL without AI context is labeled with the executed SQL snippet.
    """
    cleaned_sql = executed_sql.strip()
    norm_exec = _normalize_sql_for_compare(cleaned_sql)
    snippet = truncate_text(cleaned_sql, 90)

    if isinstance(last_res, dict):
        source = last_res.get("source", "")
        ai_sql = last_res.get("ai_sql") or (last_res.get("sql") if source == "ai" else "")
        ai_question = (last_res.get("ai_question") or "").strip()
        if not ai_question and source == "ai":
            candidate_q = (last_res.get("question") or "").strip()
            if not _is_manual_history_label(candidate_q):
                ai_question = candidate_q

        norm_ai = _normalize_sql_for_compare(ai_sql)
        norm_last = _normalize_sql_for_compare(last_res.get("sql"))

        # Case 1: Executed SQL matches unmodified AI-generated SQL
        if norm_ai and norm_exec == norm_ai:
            return {
                "question": ai_question or (question_text or "").strip() or f"{default_prefix}: {snippet}",
                "explanation": last_res.get("explanation") or "Executed AI-generated read-only SQL query.",
                "provider": last_res.get("provider") or "AI",
                "source": "ai",
                "ai_sql": ai_sql,
                "ai_question": ai_question,
            }

        # Case 2: User previously ran AI SQL, then manually edited it
        if norm_ai and norm_exec != norm_ai:
            explanation = "Executed manually edited SQL (modified from the original AI-generated query)."
            if ai_question:
                explanation = f"{explanation}\nOriginal AI question: {ai_question}"
            return {
                "question": f"Manually edited SQL: {snippet}",
                "explanation": explanation,
                "provider": "Manual SQL",
                "source": "edited_ai",
                "ai_sql": ai_sql,
                "ai_question": ai_question,
            }

        # Case 3: Re-running an already manual/custom SQL query unchanged
        if source == "manual" and norm_last and norm_exec == norm_last:
            return {
                "question": f"{default_prefix}: {snippet}",
                "explanation": last_res.get("explanation") or "Executed validated read-only SQL query.",
                "provider": "Manual SQL",
                "source": "manual",
                "ai_sql": "",
                "ai_question": "",
            }

    # Case 4: Direct manual SQL with no matching AI-generated query
    return {
        "question": f"{default_prefix}: {snippet}",
        "explanation": "Executed validated read-only SQL query.",
        "provider": "Manual SQL",
        "source": "manual",
        "ai_sql": "",
        "ai_question": "",
    }


def _apply_reuse_payload() -> None:
    """Hydrate workspace controls if the user clicked 'Reuse' from Dashboard or History."""
    payload = st.session_state.pop("reuse_payload", None)
    if not isinstance(payload, dict):
        return
    if payload.get("database_id"):
        set_active_database(payload["database_id"], clear_selectors=True)
    else:
        clear_database_scoped_state(clear_selectors=False)

    reused_q = payload.get("question", "")
    reused_sql = payload.get("sql", "") or ""
    is_manual = _is_manual_history_label(reused_q)
    st.session_state["ws_question_input"] = "" if is_manual else reused_q
    st.session_state["ws_sql_editor"] = reused_sql
    st.session_state["ws_last_result"] = {
        "question": reused_q,
        "sql": reused_sql or None,
        "explanation": payload.get("explanation", ""),
        "provider": payload.get("provider", "Reused"),
        "source": "manual" if is_manual else ("ai" if reused_sql else ""),
        "ai_sql": "" if is_manual else reused_sql,
        "ai_question": "" if is_manual else reused_q,
        "df": None,
        "truncated": False,
        "elapsed_ms": 0,
        "database_id": payload.get("database_id"),
        "database_name": payload.get("database_name", ""),
        "executed": False,
    }


def _ensure_unique_chart_columns(df: pd.DataFrame) -> pd.DataFrame:
    """Return a copy with clean RangeIndex and unique string column names for Plotly."""
    clean = df.reset_index(drop=True).copy()
    seen: dict[str, int] = {}
    unique_cols: list[str] = []
    for raw_col in clean.columns:
        base = str(raw_col)
        count = seen.get(base, 0)
        if count == 0:
            unique_cols.append(base)
        else:
            candidate = f"{base}_{count + 1}"
            while candidate in seen:
                count += 1
                candidate = f"{base}_{count + 1}"
            unique_cols.append(candidate)
            seen[candidate] = 1
        seen[base] = count + 1
    clean.columns = unique_cols
    return clean


def _render_quick_chart(df: pd.DataFrame, database_id: str) -> None:
    """Render an automatic interactive Plotly chart with smart recommendations."""
    if df.empty or len(df.columns) < 2:
        st.info("Need at least 2 columns and 1 row to build a visualization.")
        return

    chart_df = _ensure_unique_chart_columns(df)
    numeric_cols = chart_df.select_dtypes(include="number").columns.tolist()
    all_cols = chart_df.columns.tolist()
    if not numeric_cols:
        st.info("No numeric columns detected in the query result to plot.")
        return

    recs = recommend_charts(chart_df)
    default_type = "Bar"
    default_x = next((c for c in all_cols if c not in numeric_cols), all_cols[0])
    default_y = numeric_cols[0]
    if recs:
        top = recs[0]
        if top["chart_type"] in ("Bar", "Line", "Scatter", "Pie"):
            default_type = top["chart_type"]
        if top["x_col"] in all_cols:
            default_x = top["x_col"]
        if top["y_col"] in numeric_cols:
            default_y = top["y_col"]
        st.caption(f"Recommended chart: **{top['chart_type']}** — {top['reason']}")

    chart_options = ["Bar", "Line", "Scatter", "Pie"]
    c1, c2, c3 = st.columns(3)
    with c1:
        chart_type = st.selectbox(
            "Chart Type",
            chart_options,
            index=chart_options.index(default_type),
            key=f"ws_chart_type_{database_id}",
        )
    with c2:
        x_col = st.selectbox(
            "X-Axis / Category",
            all_cols,
            index=all_cols.index(default_x),
            key=f"ws_chart_x_{database_id}",
        )
    with c3:
        y_col = st.selectbox(
            "Y-Axis / Value",
            numeric_cols,
            index=numeric_cols.index(default_y),
            key=f"ws_chart_y_{database_id}",
        )

    plot_df = chart_df.head(50).reset_index(drop=True)
    try:
        if chart_type == "Bar":
            fig = px.bar(plot_df, x=x_col, y=y_col, template="plotly_dark", color_discrete_sequence=["#3B82F6"])
        elif chart_type == "Line":
            fig = px.line(plot_df, x=x_col, y=y_col, markers=True, template="plotly_dark", color_discrete_sequence=["#06B6D4"])
        elif chart_type == "Scatter":
            fig = px.scatter(plot_df, x=x_col, y=y_col, template="plotly_dark", color_discrete_sequence=["#8B5CF6"])
        else:
            fig = px.pie(plot_df.head(15), names=x_col, values=y_col, template="plotly_dark", hole=0.4)

        fig.update_layout(
            paper_bgcolor="rgba(0,0,0,0)",
            plot_bgcolor="rgba(13,20,36,0.55)",
            margin=dict(l=20, r=20, t=35, b=20),
        )
        st.plotly_chart(fig, use_container_width=True)
    except Exception as exc:
        st.warning(f"Could not render chart: {exc}")


def render(auth_user: Dict[str, Any]) -> None:
    _apply_reuse_payload()

    render_page_header(
        title="Query Workspace",
        subtitle="Ask questions in plain English, review AI-generated SQL, and execute safely in read-only mode.",
        user=auth_user,
    )

    access_token = auth_user["access_token"]
    user_id = auth_user["user_id"]

    ok_dbs, err_dbs, databases = load_user_databases_cached(auth_user, force_refresh=False)
    if not ok_dbs and err_dbs:
        st.error(err_dbs)
        return

    if not databases:
        render_empty_state(
            "⚡",
            "Upload a database to start querying",
            "Query Workspace connects directly to your uploaded SQLite databases or CSV datasets. Upload one first to ask natural language questions.",
        )
        if st.button("Upload Your First Database →", type="primary"):
            st.session_state["current_page"] = "databases"
            st.rerun()
        return

    configured_providers = get_configured_providers()
    if not configured_providers:
        st.warning(
            "**AI Service Not Configured:** Add an AI API key to Streamlit Secrets "
            "to enable natural-language SQL generation. You can still write and run read-only SQL manually below."
        )

    # Top controls: Database selector + Provider preference + Quick reuse
    ctrl1, ctrl2, ctrl3 = st.columns([2.0, 1.3, 1.7])
    with ctrl1:
        selected_db = render_active_db_selector(
            databases, key="ws_db_selector", label="Active Database"
        )
    with ctrl2:
        provider_choice = st.selectbox(
            "AI Provider",
            options=["Auto (Fallback)"] + list(PROVIDER_NAMES),
            index=0,
            help="Automatically selects an available AI provider, or choose a specific one.",
            key="ws_provider_choice",
        )
    with ctrl3:
        _, _, recent_hist = list_user_history(access_token, user_id, limit=15)
        hist_options = ["— Reuse a previous query —"] + [
            f"{truncate_text(h.get('question', ''), 48)} ({h.get('database_name', '')})"
            for h in recent_hist
        ]
        chosen_hist = st.selectbox("Quick Reuse", options=hist_options, index=0, key="ws_quick_reuse")
        if chosen_hist != "— Reuse a previous query —":
            chosen_idx = hist_options.index(chosen_hist) - 1
            item = recent_hist[chosen_idx]
            if st.button("Load Selected Query", key="ws_load_reuse_btn", use_container_width=True):
                st.session_state["reuse_payload"] = {
                    "database_id": item.get("database_id"),
                    "database_name": item.get("database_name", ""),
                    "question": item.get("question", ""),
                    "sql": item.get("generated_sql", "") or "",
                    "explanation": item.get("explanation", ""),
                    "provider": item.get("provider", "Reused"),
                }
                st.rerun()

    if not selected_db:
        return

    # Defense-in-depth: never allow a result missing database_id or belonging to another DB to remain visible
    stale_res = st.session_state.get("ws_last_result")
    if stale_res is not None and not result_matches_database(stale_res, selected_db["id"]):
        clear_database_scoped_state(clear_selectors=False)

    with st.spinner("Connecting to your database..."):
        ok_bytes, err_bytes, db_bytes = fetch_database_bytes(
            access_token, user_id, selected_db, cache=get_db_bytes_cache()
        )
    if not ok_bytes or not db_bytes:
        st.error(err_bytes or "Unable to load selected database.")
        return

    try:
        schema = inspect_sqlite_schema(db_bytes, selected_db.get("database_name", "Database"))
    except Exception as exc:
        st.error(format_user_error(exc, context="database"))
        return

    schema_text = format_schema_for_ai(schema)
    allowed_tables = schema["table_names"]
    example_questions = generate_example_questions(schema, limit=4)

    all_schema_cols = [c["name"] for t in schema.get("tables", []) for c in t.get("columns", [])]
    sensitive_found = sorted(set(detect_sensitive_columns(all_schema_cols)))
    if sensitive_found:
        st.caption(
            "Sensitive-looking column names detected (best-effort heuristic): "
            f"{', '.join(sensitive_found[:6])}. Only schema metadata and your question are sent for AI SQL generation—"
            "avoid placing secrets or personal records in questions."
        )

    # Split main workspace & compact live schema rail
    main_col, schema_col = st.columns([2.25, 1.0], gap="large")

    with main_col:
        st.markdown("#### Ask a Question in Natural Language")
        pending_q = st.session_state.pop("_pending_ws_question", None)
        if pending_q is not None:
            st.session_state["ws_question_input"] = pending_q
        question_text = st.text_area(
            "Natural language question",
            label_visibility="collapsed",
            height=110,
            max_chars=2000,
            placeholder="e.g., Show the top 5 categories by total amount...",
            key="ws_question_input",
        )

        # Suggested dynamic questions generated from this database's REAL schema
        if example_questions:
            st.markdown(
                "<div style='font-size:0.78rem; color:#94A3B8; font-weight:600; margin-bottom:6px;'>"
                "SUGGESTED QUESTIONS FOR THIS DATABASE</div>",
                unsafe_allow_html=True,
            )
            ex_cols = st.columns(2)
            for idx, ex_q in enumerate(example_questions):
                with ex_cols[idx % 2]:
                    if st.button(
                        truncate_text(ex_q, 54),
                        key=f"ws_ex_{selected_db['id']}_{idx}",
                        use_container_width=True,
                    ):
                        st.session_state["_pending_ws_question"] = ex_q
                        st.rerun()

        st.markdown("<div style='height:0.5rem;'></div>", unsafe_allow_html=True)

        run_ai_btn, gen_only_btn = st.columns([1.4, 1.2])
        with run_ai_btn:
            clicked_generate_and_run = st.button(
                "⚡ Generate SQL & Execute",
                type="primary",
                use_container_width=True,
                key="ws_btn_gen_run",
            )
        with gen_only_btn:
            clicked_generate_only = st.button(
                "✨ Generate SQL Only",
                use_container_width=True,
                key="ws_btn_gen_only",
            )

        if clicked_generate_and_run or clicked_generate_only:
            valid_q, q_err = validate_question(question_text)
            if not valid_q:
                st.error(q_err)
            else:
                limit_err = check_rate_limit(
                    st.session_state,
                    bucket_key="ai_sql",
                    user_id=user_id,
                    label="AI query",
                )
                if limit_err:
                    st.warning(limit_err)
                else:
                    preferred = None if provider_choice == "Auto (Fallback)" else provider_choice
                    with st.spinner("Generating validated SQL from your database schema..."):
                        try:
                            ai_result = generate_sql(
                                question=question_text.strip(),
                                schema_text=schema_text,
                                allowed_tables=allowed_tables,
                                preferred_provider=preferred,
                            )
                            gen_sql = ai_result.get("sql")
                            explanation = ai_result.get("explanation", "")
                            provider_used = ai_result.get("provider", "")

                            st.session_state["ws_sql_editor"] = gen_sql or ""

                            if gen_sql is None:
                                st.session_state["ws_last_result"] = {
                                    "question": question_text.strip(),
                                    "sql": None,
                                    "explanation": explanation,
                                    "provider": provider_used,
                                    "source": "ai",
                                    "ai_sql": "",
                                    "ai_question": question_text.strip(),
                                    "df": None,
                                    "truncated": False,
                                    "elapsed_ms": 0,
                                    "database_id": selected_db["id"],
                                    "database_name": selected_db["database_name"],
                                    "executed": False,
                                }
                                save_query_history(
                                    access_token=access_token,
                                    user_id=user_id,
                                    database_id=selected_db["id"],
                                    database_name=selected_db["database_name"],
                                    question=question_text.strip(),
                                    generated_sql=None,
                                    explanation=explanation,
                                    provider=provider_used,
                                    execution_status="no_sql",
                                )
                            elif clicked_generate_and_run:
                                try:
                                    df, truncated, elapsed_ms = execute_readonly_query(
                                        db_bytes=db_bytes,
                                        query=gen_sql,
                                        allowed_tables=allowed_tables,
                                    )
                                    st.session_state["ws_last_result"] = {
                                        "question": question_text.strip(),
                                        "sql": gen_sql,
                                        "explanation": explanation,
                                        "provider": provider_used,
                                        "source": "ai",
                                        "ai_sql": gen_sql,
                                        "ai_question": question_text.strip(),
                                        "df": df,
                                        "truncated": truncated,
                                        "elapsed_ms": elapsed_ms,
                                        "database_id": selected_db["id"],
                                        "database_name": selected_db["database_name"],
                                        "executed": True,
                                    }
                                    save_query_history(
                                        access_token=access_token,
                                        user_id=user_id,
                                        database_id=selected_db["id"],
                                        database_name=selected_db["database_name"],
                                        question=question_text.strip(),
                                        generated_sql=gen_sql,
                                        explanation=explanation,
                                        provider=provider_used,
                                        execution_status="success",
                                        result_df=df,
                                        execution_ms=elapsed_ms,
                                    )
                                except (ValueError, sqlite3.DatabaseError) as exec_err:
                                    err_msg = format_user_error(exec_err, context="sql")
                                    st.session_state.pop("ws_last_result", None)
                                    st.error(err_msg)
                                    save_query_history(
                                        access_token=access_token,
                                        user_id=user_id,
                                        database_id=selected_db["id"],
                                        database_name=selected_db["database_name"],
                                        question=question_text.strip(),
                                        generated_sql=gen_sql,
                                        explanation=f"{explanation} [Execution error: {err_msg}]",
                                        provider=provider_used,
                                        execution_status="error",
                                    )
                            else:
                                st.session_state["ws_last_result"] = {
                                    "question": question_text.strip(),
                                    "sql": gen_sql,
                                    "explanation": explanation,
                                    "provider": provider_used,
                                    "source": "ai",
                                    "ai_sql": gen_sql,
                                    "ai_question": question_text.strip(),
                                    "df": None,
                                    "truncated": False,
                                    "elapsed_ms": 0,
                                    "database_id": selected_db["id"],
                                    "database_name": selected_db["database_name"],
                                    "executed": False,
                                }
                                st.success("SQL generated! Review it below and click **Run SQL** to execute.")
                        except Exception as exc:
                            st.error(format_user_error(exc, context="AI service"))

    # Right Schema Reference Rail
    with schema_col:
        with st.container(border=True):
            st.markdown(
                f"""
                <div style="display:flex; justify-content:space-between; align-items:center; margin-bottom:8px;">
                    <strong style="color:#F8FAFC;">Live Schema</strong>
                    <span class="qm-badge qm-badge-info">{pluralize(schema['table_count'], 'Table')}</span>
                </div>
                """,
                unsafe_allow_html=True,
            )
            for tbl in schema["tables"][:12]:
                r_lbl = pluralize(tbl["row_count"], "row") if isinstance(tbl.get("row_count"), int) else ""
                with st.expander(f"{tbl['name']} ({len(tbl['columns'])})", expanded=False):
                    for col in tbl["columns"]:
                        tag = ""
                        if col["is_pk"]:
                            tag = '<span class="qm-badge qm-badge-pk">PK</span>'
                        elif col["is_fk"]:
                            tag = '<span class="qm-badge qm-badge-fk">FK</span>'
                        st.markdown(
                            f'<div style="display:flex; justify-content:space-between; font-size:0.8rem; padding:2px 0;">'
                            f'<span style="color:#E2E8F0;">{html.escape(col["name"])}</span>'
                            f'<span style="color:#64748B;">{html.escape(col["type"])} {tag}</span>'
                            f'</div>',
                            unsafe_allow_html=True,
                        )
                    if r_lbl:
                        st.caption(r_lbl)

    st.markdown('<div class="qm-divider"></div>', unsafe_allow_html=True)

    # SQL Editor & Formatting/Copy/Clear Actions (UI 03 & UI 04)
    last_res = st.session_state.get("ws_last_result")
    pending_sql = st.session_state.pop("_pending_ws_sql", None)
    if pending_sql is not None:
        st.session_state["ws_sql_editor"] = pending_sql
    st.session_state.setdefault("ws_sql_editor", "")

    st.markdown(
        '<div class="qm-sql-editor-label">'
        "<span>SQL Query Editor · Read-Only SELECT</span>"
        "<span style='color:#64748B;font-weight:500;'>SQLite Dialect</span>"
        "</div>",
        unsafe_allow_html=True,
    )
    sql_editor_value = st.text_area(
        "SQL Query Editor (Read-Only SELECT Only)",
        label_visibility="collapsed",
        height=145,
        placeholder="SELECT * FROM your_table LIMIT 10;",
        key="ws_sql_editor",
    )

    if sql_editor_value.strip():
        with st.expander("Syntax-Highlighted SQL Preview (Click top-right icon to Copy SQL)", expanded=False):
            st.markdown('<div class="qm-sql-preview-wrap">', unsafe_allow_html=True)
            st.code(sql_editor_value.strip(), language="sql")
            st.markdown("</div>", unsafe_allow_html=True)

    act_run, act_fmt, act_clear, act_save, _ = st.columns([1.2, 1.15, 1.1, 1.3, 1.25])
    with act_run:
        clicked_run_manual = st.button("▶ Run SQL", type="primary", use_container_width=True, key="ws_run_manual")
    with act_fmt:
        clicked_format_sql = st.button("✨ Format SQL", use_container_width=True, key="ws_format_sql")
    with act_clear:
        clicked_clear_sql = st.button("✕ Clear Editor", use_container_width=True, key="ws_clear_sql")
    with act_save:
        clicked_save_manual = st.button("💾 Save to History", use_container_width=True, key="ws_save_manual")

    if clicked_format_sql:
        fmt_ok, fmt_out = format_sql_query(sql_editor_value)
        if fmt_ok:
            st.session_state["_pending_ws_sql"] = fmt_out
            st.toast("SQL formatted cleanly (not executed).", icon="✨")
            st.rerun()
        else:
            st.warning(format_user_error(fmt_out, context="sql"))

    if clicked_clear_sql:
        st.session_state["_pending_ws_sql"] = ""
        st.rerun()

    if clicked_run_manual:
        ok_sql, sql_err = validate_sql(sql_editor_value, allowed_tables=allowed_tables)
        if not ok_sql:
            st.error(f"SQL Safety Check Blocked Query: {sql_err}")
        else:
            with st.spinner("Executing read-only SQL query..."):
                try:
                    df, truncated, elapsed_ms = execute_readonly_query(
                        db_bytes=db_bytes,
                        query=sql_editor_value,
                        allowed_tables=allowed_tables,
                    )
                    meta = _resolve_execution_metadata(
                        executed_sql=sql_editor_value,
                        last_res=last_res,
                        question_text=question_text,
                        default_prefix="Custom SQL",
                    )
                    st.session_state["ws_last_result"] = {
                        "question": meta["question"],
                        "sql": sql_editor_value.strip(),
                        "explanation": meta["explanation"],
                        "provider": meta["provider"],
                        "source": meta["source"],
                        "ai_sql": meta["ai_sql"],
                        "ai_question": meta["ai_question"],
                        "df": df,
                        "truncated": truncated,
                        "elapsed_ms": elapsed_ms,
                        "database_id": selected_db["id"],
                        "database_name": selected_db["database_name"],
                        "executed": True,
                    }
                    save_query_history(
                        access_token=access_token,
                        user_id=user_id,
                        database_id=selected_db["id"],
                        database_name=selected_db["database_name"],
                        question=meta["question"],
                        generated_sql=sql_editor_value.strip(),
                        explanation=meta["explanation"],
                        provider=meta["provider"],
                        execution_status="success",
                        result_df=df,
                        execution_ms=elapsed_ms,
                    )
                    last_res = st.session_state["ws_last_result"]
                except (ValueError, sqlite3.DatabaseError) as exec_err:
                    st.session_state.pop("ws_last_result", None)
                    st.error(format_user_error(exec_err, context="sql"))

    if clicked_save_manual:
        if not sql_editor_value.strip():
            st.warning("Nothing to save — enter or generate a SQL query first.")
        else:
            df_to_save = (
                last_res.get("df")
                if last_res
                and last_res.get("executed")
                and _normalize_sql_for_compare(last_res.get("sql"))
                == _normalize_sql_for_compare(sql_editor_value)
                else None
            )
            meta = _resolve_execution_metadata(
                executed_sql=sql_editor_value,
                last_res=last_res,
                question_text=question_text,
                default_prefix="Custom SQL",
            )
            ok_save, save_err, _ = save_query_history(
                access_token=access_token,
                user_id=user_id,
                database_id=selected_db["id"],
                database_name=selected_db["database_name"],
                question=meta["question"],
                generated_sql=sql_editor_value.strip(),
                explanation=meta["explanation"],
                provider=meta["provider"],
                execution_status="success" if df_to_save is not None else "no_sql",
                result_df=df_to_save,
                execution_ms=int((last_res or {}).get("elapsed_ms") or 0) if df_to_save is not None else 0,
            )
            if ok_save:
                st.success("Query saved to your personal history!")
            else:
                st.error(save_err)

    # Results Section — strictly verify result belongs to the active database
    last_res = st.session_state.get("ws_last_result")
    if not last_res:
        return
    if not result_matches_database(last_res, selected_db["id"]):
        st.session_state.pop("ws_last_result", None)
        return

    active_db_id = str(selected_db["id"])
    st.markdown("### Query Results")
    if last_res.get("sql"):
        with st.container(border=True):
            source_label = "Executed SQL (Manually Edited)" if last_res.get("source") == "edited_ai" else "Formatted SQL"
            st.markdown(
                f"<div style='margin-bottom:8px;'><strong>{source_label}</strong></div>",
                unsafe_allow_html=True,
            )
            # Native st.code provides a built-in one-click Copy button
            st.code(last_res["sql"], language="sql")
            if last_res.get("explanation"):
                st.markdown(f"**Explanation:** {last_res['explanation']}")
    else:
        st.info(last_res.get("explanation") or "No SQL could be generated for that question.")

    result_df = last_res.get("df")
    if isinstance(result_df, pd.DataFrame) and last_res.get("executed") is True:
        m1, m2, m3 = st.columns(3)
        with m1:
            st.metric("Rows Returned", f"{len(result_df):,}")
        with m2:
            st.metric("Columns", len(result_df.columns))
        with m3:
            st.metric("Execution Time", f"{last_res.get('elapsed_ms', 0)} ms")

        if last_res.get("truncated"):
            st.caption(
                f"Showing the first {get_max_result_rows():,} rows for performance and safety."
            )

        res_tab_table, res_tab_chart = st.tabs(["📋 Result Table", "📊 Quick Chart"])
        with res_tab_table:
            if result_df.empty:
                render_empty_state(
                    "🔍",
                    "No matching rows returned",
                    "Your query executed successfully, but no records matched the criteria. Try broadening your filters.",
                )
            st.dataframe(result_df, use_container_width=True, hide_index=True, height=380)
            # Validate active database ID before generating CSV export or full-screen modal
            if result_matches_database(last_res, active_db_id):
                export_name = build_export_filename(
                    selected_db.get("database_name", "querymind"),
                    suffix="results",
                    ext="csv",
                )
                dl_col, fs_col, _ = st.columns([1.5, 1.4, 2.1])
                with dl_col:
                    try:
                        csv_bytes = df_to_csv_bytes(result_df)
                        st.download_button(
                            label="⬇ Download Results as CSV",
                            data=csv_bytes,
                            file_name=export_name,
                            mime="text/csv",
                            key=f"ws_download_csv_{active_db_id}",
                            use_container_width=True,
                        )
                    except Exception as exp_err:
                        st.error(format_user_error(exp_err, context="export"))
                with fs_col:
                    if st.button(
                        "⛶ Full-Screen Results",
                        key=f"ws_fullscreen_{active_db_id}",
                        use_container_width=True,
                    ):
                        _show_fullscreen_results(
                            df=result_df,
                            sql_text=last_res.get("sql", ""),
                            database_name=selected_db.get("database_name", "Database"),
                            export_name=export_name,
                            elapsed_ms=int(last_res.get("elapsed_ms", 0)),
                            truncated=bool(last_res.get("truncated")),
                        )
        with res_tab_chart:
            if result_matches_database(last_res, active_db_id):
                _render_quick_chart(result_df, database_id=active_db_id)


@st.dialog("Query Results — Full-Screen View", width="large")
def _show_fullscreen_results(
    df: pd.DataFrame,
    sql_text: str,
    database_name: str,
    export_name: str,
    elapsed_ms: int,
    truncated: bool,
) -> None:
    """Expanded modal table viewer for comfortable inspection on Streamlit Community Cloud."""
    st.caption(
        f"Database: **{database_name}** · {pluralize(len(df), 'row')} · "
        f"{pluralize(len(df.columns), 'column')} · {elapsed_ms} ms"
        + (" · (truncated to safety limit)" if truncated else "")
    )
    if sql_text:
        st.code(sql_text, language="sql")
    st.dataframe(df, use_container_width=True, hide_index=True, height=540)
    try:
        st.download_button(
            label="⬇ Download CSV",
            data=df_to_csv_bytes(df),
            file_name=export_name,
            mime="text/csv",
            key="ws_fullscreen_download_csv",
        )
    except Exception as exp_err:
        st.error(format_user_error(exp_err, context="export"))
