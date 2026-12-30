"""AI SQL Query Workspace page — core feature of QueryMind AI."""

from __future__ import annotations

import html
import sqlite3
from typing import Any, Dict

import pandas as pd
import plotly.express as px
import streamlit as st

from components.ui_components import (
    get_db_bytes_cache,
    load_user_databases_cached,
    render_active_db_selector,
    render_empty_state,
    render_page_header,
    render_provider_badge,
)
from services.ai_service import PROVIDER_NAMES, generate_sql, get_configured_providers
from services.database_service import fetch_database_bytes
from services.history_service import list_user_history, save_query_history
from services.schema_service import (
    format_schema_for_ai,
    generate_example_questions,
    inspect_sqlite_schema,
)
from services.sql_service import execute_readonly_query, validate_sql
from utils.helpers import df_to_csv_bytes, truncate_text
from utils.security import check_rate_limit, get_max_result_rows, redact_secrets
from utils.validators import validate_question


def _apply_reuse_payload() -> None:
    """Hydrate workspace controls if the user clicked 'Reuse' from Dashboard or History."""
    payload = st.session_state.pop("reuse_payload", None)
    if not isinstance(payload, dict):
        return
    if payload.get("database_id"):
        st.session_state["active_database_id"] = payload["database_id"]
    st.session_state["ws_question_input"] = payload.get("question", "")
    st.session_state["ws_sql_editor"] = payload.get("sql", "")
    st.session_state["ws_last_result"] = {
        "question": payload.get("question", ""),
        "sql": payload.get("sql", "") or None,
        "explanation": payload.get("explanation", ""),
        "provider": payload.get("provider", "Reused"),
        "df": None,
        "truncated": False,
        "elapsed_ms": 0,
        "database_id": payload.get("database_id"),
        "database_name": payload.get("database_name", ""),
        "executed": False,
    }


def _render_quick_chart(df: pd.DataFrame) -> None:
    """Render an automatic interactive Plotly chart when suitable columns exist."""
    if df.empty or len(df.columns) < 2:
        st.info("Need at least 2 columns and 1 row to build a visualization.")
        return

    numeric_cols = df.select_dtypes(include="number").columns.tolist()
    all_cols = df.columns.tolist()
    if not numeric_cols:
        st.info("No numeric columns detected in the query result to plot.")
        return

    non_numeric = [c for c in all_cols if c not in numeric_cols]
    default_x = non_numeric[0] if non_numeric else all_cols[0]
    default_y = numeric_cols[0]

    c1, c2, c3 = st.columns(3)
    with c1:
        chart_type = st.selectbox("Chart Type", ["Bar", "Line", "Scatter", "Pie"], key="ws_chart_type")
    with c2:
        x_col = st.selectbox("X-Axis / Category", all_cols, index=all_cols.index(default_x), key="ws_chart_x")
    with c3:
        y_col = st.selectbox("Y-Axis / Value", numeric_cols, index=numeric_cols.index(default_y), key="ws_chart_y")

    plot_df = df.head(50)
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
            "**AI Providers Not Configured:** Add at least one of `GEMINI_API_KEY`, "
            "`GROQ_API_KEY`, or `OPENROUTER_API_KEY` to Streamlit Secrets to enable "
            "natural-language SQL generation. You can still write and run read-only SQL manually below."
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
        st.error(f"Could not read schema from database: {exc}")
        return

    schema_text = format_schema_for_ai(schema)
    allowed_tables = schema["table_names"]
    example_questions = generate_example_questions(schema, limit=4)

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
                limit_err = check_rate_limit(st.session_state)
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
                                    err_msg = redact_secrets(str(exec_err))
                                    st.error(f"Query execution blocked or failed: {err_msg}")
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
                                    "df": None,
                                    "truncated": False,
                                    "elapsed_ms": 0,
                                    "database_id": selected_db["id"],
                                    "database_name": selected_db["database_name"],
                                    "executed": False,
                                }
                                st.success("SQL generated! Review it below and click **Run SQL** to execute.")
                        except Exception as exc:
                            st.error(redact_secrets(str(exc)))

    # Right Schema Reference Rail
    with schema_col:
        with st.container(border=True):
            st.markdown(
                f"""
                <div style="display:flex; justify-content:space-between; align-items:center; margin-bottom:8px;">
                    <strong style="color:#F8FAFC;">Live Schema</strong>
                    <span class="qm-badge qm-badge-info">{schema['table_count']} Tables</span>
                </div>
                """,
                unsafe_allow_html=True,
            )
            for tbl in schema["tables"][:12]:
                r_lbl = f"{tbl['row_count']:,} rows" if isinstance(tbl.get("row_count"), int) else ""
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

    # SQL Editor & Manual Read-Only Execution
    last_res = st.session_state.get("ws_last_result")
    st.session_state.setdefault("ws_sql_editor", "")
    sql_editor_value = st.text_area(
        "SQL Query Editor (Read-Only SELECT Only)",
        height=130,
        placeholder="SELECT * FROM your_table LIMIT 10;",
        key="ws_sql_editor",
    )

    act_run, act_save, _ = st.columns([1.2, 1.3, 2.5])
    with act_run:
        clicked_run_manual = st.button("▶ Run SQL", type="primary", use_container_width=True, key="ws_run_manual")
    with act_save:
        clicked_save_manual = st.button("💾 Save to History", use_container_width=True, key="ws_save_manual")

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
                    q_label = (question_text or "").strip() or "Custom SQL query"
                    exp_text = (
                        last_res.get("explanation", "")
                        if last_res and last_res.get("sql") == sql_editor_value.strip()
                        else "Executed validated read-only SQL query."
                    )
                    prov = (
                        last_res.get("provider", "Manual SQL")
                        if last_res and last_res.get("sql") == sql_editor_value.strip()
                        else "Manual SQL"
                    )
                    st.session_state["ws_last_result"] = {
                        "question": q_label,
                        "sql": sql_editor_value.strip(),
                        "explanation": exp_text,
                        "provider": prov,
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
                        question=q_label,
                        generated_sql=sql_editor_value.strip(),
                        explanation=exp_text,
                        provider=prov,
                        execution_status="success",
                        result_df=df,
                        execution_ms=elapsed_ms,
                    )
                    last_res = st.session_state["ws_last_result"]
                except (ValueError, sqlite3.DatabaseError) as exec_err:
                    st.error(f"Query failed: {redact_secrets(str(exec_err))}")

    if clicked_save_manual:
        if not sql_editor_value.strip():
            st.warning("Nothing to save — enter or generate a SQL query first.")
        else:
            df_to_save = (
                last_res.get("df")
                if last_res and last_res.get("executed") and last_res.get("sql") == sql_editor_value.strip()
                else None
            )
            ok_save, save_err, _ = save_query_history(
                access_token=access_token,
                user_id=user_id,
                database_id=selected_db["id"],
                database_name=selected_db["database_name"],
                question=(question_text or "").strip() or "Saved SQL query",
                generated_sql=sql_editor_value.strip(),
                explanation=(last_res or {}).get("explanation", "Saved from Query Workspace."),
                provider=(last_res or {}).get("provider", "Manual SQL"),
                execution_status="success" if df_to_save is not None else "no_sql",
                result_df=df_to_save,
                execution_ms=int((last_res or {}).get("elapsed_ms") or 0),
            )
            if ok_save:
                st.success("Query saved to your personal history!")
            else:
                st.error(save_err)

    # Results Section
    last_res = st.session_state.get("ws_last_result")
    if not last_res:
        return

    st.markdown("### Query Results")
    if last_res.get("sql"):
        with st.container(border=True):
            badge_html = render_provider_badge(last_res.get("provider", ""))
            st.markdown(
                f"<div style='display:flex; justify-content:space-between; align-items:center; margin-bottom:8px;'>"
                f"<strong>Formatted SQL</strong>"
                f"<div>{badge_html}</div>"
                f"</div>",
                unsafe_allow_html=True,
            )
            # Native st.code provides a built-in one-click Copy button
            st.code(last_res["sql"], language="sql")
            if last_res.get("explanation"):
                st.markdown(f"**Explanation:** {last_res['explanation']}")
    else:
        st.info(last_res.get("explanation") or "No SQL could be generated for that question.")

    result_df = last_res.get("df")
    if isinstance(result_df, pd.DataFrame):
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
            st.dataframe(result_df, use_container_width=True, hide_index=True)
            st.download_button(
                label="⬇ Download Results as CSV",
                data=df_to_csv_bytes(result_df),
                file_name="querymind_results.csv",
                mime="text/csv",
                key="ws_download_csv",
            )
        with res_tab_chart:
            _render_quick_chart(result_df)
