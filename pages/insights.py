"""Analytics & AI-Powered Data Insights page using Plotly."""

from __future__ import annotations

from typing import Any, Dict

import pandas as pd
import plotly.express as px
import streamlit as st

from components.ui_components import (
    get_db_bytes_cache,
    load_user_databases_cached,
    render_active_db_selector,
    render_empty_state,
    render_metric_card,
    render_page_header,
)
from services.ai_service import generate_data_insights, get_configured_providers
from services.database_service import fetch_database_bytes
from services.history_service import list_user_history
from services.schema_service import inspect_sqlite_schema
from services.sql_service import execute_readonly_query
from utils.security import check_rate_limit, quote_identifier, redact_secrets


def _build_profile_summary(df: pd.DataFrame) -> str:
    """Summarize a DataFrame statistically without exposing raw bulk rows to external AI."""
    lines = [
        f"Sample rows analyzed: {len(df)}",
        f"Total columns: {len(df.columns)}",
        f"Missing cells: {int(df.isna().sum().sum())}",
        f"Duplicate rows: {int(df.duplicated().sum())}",
        "",
        "Columns:",
    ]
    for col in df.columns[:25]:
        dtype = str(df[col].dtype)
        nulls = int(df[col].isna().sum())
        uniq = int(df[col].nunique(dropna=True))
        if pd.api.types.is_numeric_dtype(df[col]):
            series = df[col].dropna()
            if not series.empty:
                lines.append(
                    f"- {col} ({dtype}): min={series.min():.2f}, mean={series.mean():.2f}, "
                    f"max={series.max():.2f}, nulls={nulls}, unique={uniq}"
                )
                continue
        top_vals = df[col].dropna().astype(str).value_counts().head(3).to_dict()
        lines.append(
            f"- {col} ({dtype}): nulls={nulls}, unique={uniq}, top={top_vals}"
        )
    return "\n".join(lines)


def _style_fig(fig):
    fig.update_layout(
        paper_bgcolor="rgba(0,0,0,0)",
        plot_bgcolor="rgba(13,20,36,0.55)",
        font=dict(color="#E2E8F0"),
        margin=dict(l=20, r=20, t=42, b=24),
    )
    return fig


def render(auth_user: Dict[str, Any]) -> None:
    render_page_header(
        title="Analytics & Insights",
        subtitle="Interactive Plotly visualizations, dataset profiling, and AI-powered executive insights.",
        user=auth_user,
    )

    tab_data, tab_usage = st.tabs(["📊 Dataset Explorer & AI Insights", "🕘 My Query Activity"])

    with tab_data:
        _render_dataset_insights(auth_user)

    with tab_usage:
        _render_query_activity(auth_user)


def _render_dataset_insights(auth_user: Dict[str, Any]) -> None:
    ok_dbs, err_dbs, databases = load_user_databases_cached(auth_user, force_refresh=False)
    if not ok_dbs and err_dbs:
        st.error(err_dbs)
        return

    if not databases:
        render_empty_state(
            "📈",
            "No datasets to analyze yet",
            "Upload a SQLite database or CSV dataset first to generate interactive charts and AI insights.",
        )
        return

    c_db, c_tbl = st.columns([2.0, 1.5])
    with c_db:
        selected_db = render_active_db_selector(
            databases, key="ins_db_selector", label="Database"
        )
    if not selected_db:
        return

    with st.spinner("Loading database tables..."):
        ok_b, err_b, db_bytes = fetch_database_bytes(
            auth_user["access_token"],
            auth_user["user_id"],
            selected_db,
            cache=get_db_bytes_cache(),
        )
    if not ok_b or not db_bytes:
        st.error(err_b or "Could not load database.")
        return

    schema = inspect_sqlite_schema(db_bytes, selected_db.get("database_name", "Database"))
    table_names = schema["table_names"]
    if not table_names:
        st.info("No queryable tables found in this database.")
        return

    with c_tbl:
        table_name = st.selectbox("Table to Analyze", options=table_names, key="ins_table_selector")

    try:
        df, truncated, _ = execute_readonly_query(
            db_bytes=db_bytes,
            query=f"SELECT * FROM {quote_identifier(table_name)} LIMIT 1000",
            allowed_tables=table_names,
            max_rows=1000,
        )
    except Exception as exc:
        st.error(f"Could not read table '{table_name}': {redact_secrets(str(exc))}")
        return

    if df.empty:
        st.info(f"Table '{table_name}' has no rows to analyze.")
        return

    if truncated:
        st.caption("Profiling the first 1,000 rows for responsive performance.")

    # KPI Summary
    missing_total = int(df.isna().sum().sum())
    dup_total = int(df.duplicated().sum())
    numeric_cols = df.select_dtypes(include="number").columns.tolist()
    all_cols = df.columns.tolist()

    k1, k2, k3, k4 = st.columns(4, gap="medium")
    with k1:
        render_metric_card("Rows Sampled", f"{len(df):,}", f"Table: {table_name}")
    with k2:
        render_metric_card("Columns", len(all_cols), f"{len(numeric_cols)} numeric")
    with k3:
        render_metric_card("Missing Cells", f"{missing_total:,}", "Across sampled rows")
    with k4:
        render_metric_card("Duplicate Rows", f"{dup_total:,}", "Exact row matches")

    st.markdown("<div style='height:1.1rem;'></div>", unsafe_allow_html=True)

    # Interactive Chart Builder
    with st.container(border=True):
        st.markdown("#### Interactive Chart Builder")
        ch1, ch2, ch3, ch4 = st.columns(4)
        with ch1:
            chart_type = st.selectbox(
                "Chart Type",
                ["Bar (Aggregated)", "Histogram", "Line", "Scatter", "Pie / Donut", "Box Plot"],
                key="ins_chart_type",
            )
        with ch2:
            x_col = st.selectbox("X-Axis / Dimension", all_cols, key="ins_x")
        with ch3:
            if numeric_cols:
                y_col = st.selectbox("Y-Axis / Metric", numeric_cols, key="ins_y")
            else:
                y_col = None
                st.selectbox("Y-Axis / Metric", ["(No numeric columns)"], disabled=True, key="ins_y_empty")
        with ch4:
            agg_fn = st.selectbox(
                "Aggregation",
                ["Sum", "Mean", "Count", "Min", "Max"],
                key="ins_agg",
                disabled=(chart_type != "Bar (Aggregated)" and chart_type != "Pie / Donut"),
            )

        try:
            if chart_type == "Bar (Aggregated)":
                if agg_fn == "Count" or y_col is None:
                    grouped = df.groupby(x_col, dropna=False).size().reset_index(name="count")
                    fig = px.bar(
                        grouped.sort_values("count", ascending=False).head(25),
                        x=x_col,
                        y="count",
                        title=f"Count by {x_col}",
                        template="plotly_dark",
                        color_discrete_sequence=["#3B82F6"],
                    )
                else:
                    fn = {"Sum": "sum", "Mean": "mean", "Min": "min", "Max": "max"}[agg_fn]
                    grouped = df.groupby(x_col, dropna=False)[y_col].agg(fn).reset_index()
                    fig = px.bar(
                        grouped.sort_values(y_col, ascending=False).head(25),
                        x=x_col,
                        y=y_col,
                        title=f"{agg_fn} of {y_col} by {x_col}",
                        template="plotly_dark",
                        color_discrete_sequence=["#06B6D4"],
                    )
                st.plotly_chart(_style_fig(fig), use_container_width=True)

            elif chart_type == "Histogram":
                target = y_col if y_col else x_col
                fig = px.histogram(
                    df,
                    x=target,
                    title=f"Distribution of {target}",
                    template="plotly_dark",
                    color_discrete_sequence=["#8B5CF6"],
                )
                st.plotly_chart(_style_fig(fig), use_container_width=True)

            elif chart_type == "Line":
                if y_col is None:
                    st.info("Line chart requires a numeric Y-axis column.")
                else:
                    fig = px.line(
                        df.head(200),
                        x=x_col,
                        y=y_col,
                        markers=True,
                        title=f"{y_col} over {x_col}",
                        template="plotly_dark",
                        color_discrete_sequence=["#38BDF8"],
                    )
                    st.plotly_chart(_style_fig(fig), use_container_width=True)

            elif chart_type == "Scatter":
                if y_col is None:
                    st.info("Scatter chart requires a numeric Y-axis column.")
                else:
                    fig = px.scatter(
                        df.head(500),
                        x=x_col,
                        y=y_col,
                        title=f"{y_col} vs {x_col}",
                        template="plotly_dark",
                        color_discrete_sequence=["#06B6D4"],
                    )
                    st.plotly_chart(_style_fig(fig), use_container_width=True)

            elif chart_type == "Pie / Donut":
                if agg_fn == "Count" or y_col is None:
                    grouped = df[x_col].astype(str).value_counts().head(10).reset_index()
                    grouped.columns = [x_col, "value"]
                else:
                    fn = {"Sum": "sum", "Mean": "mean", "Min": "min", "Max": "max"}[agg_fn]
                    grouped = df.groupby(x_col, dropna=False)[y_col].agg(fn).reset_index()
                    grouped.columns = [x_col, "value"]
                    grouped = grouped.sort_values("value", ascending=False).head(10)
                fig = px.pie(
                    grouped,
                    names=x_col,
                    values="value",
                    hole=0.45,
                    title=f"Share by {x_col}",
                    template="plotly_dark",
                )
                st.plotly_chart(_style_fig(fig), use_container_width=True)

            elif chart_type == "Box Plot":
                if y_col is None:
                    st.info("Box plot requires a numeric Y-axis column.")
                else:
                    fig = px.box(
                        df.head(500),
                        x=x_col,
                        y=y_col,
                        title=f"{y_col} spread across {x_col}",
                        template="plotly_dark",
                        color_discrete_sequence=["#8B5CF6"],
                    )
                    st.plotly_chart(_style_fig(fig), use_container_width=True)
        except Exception as exc:
            st.warning(f"Could not render chart: {exc}")

    # AI-Powered Data Insights section
    st.markdown("<div style='height:0.6rem;'></div>", unsafe_allow_html=True)
    with st.container(border=True):
        st.markdown("#### ✨ AI-Powered Data Insights")
        st.caption(
            "Generates an executive summary and suggested follow-up questions from aggregated column statistics only."
        )
        if not get_configured_providers():
            st.info("Configure an AI provider key in Streamlit Secrets to enable AI-generated insights.")
        else:
            ins_key = f"_ai_insights_{selected_db['id']}_{table_name}"
            if st.button("Generate AI Insights", type="primary", key="ins_btn_ai"):
                limit_err = check_rate_limit(st.session_state)
                if limit_err:
                    st.warning(limit_err)
                else:
                    with st.spinner("Analyzing statistical profile with AI..."):
                        try:
                            profile_text = _build_profile_summary(df)
                            result = generate_data_insights(
                                dataset_name=selected_db.get("database_name", "Database"),
                                table_name=table_name,
                                profile_summary=profile_text,
                            )
                            st.session_state[ins_key] = result
                        except Exception as exc:
                            st.error(redact_secrets(str(exc)))

            cached_insight = st.session_state.get(ins_key)
            if cached_insight:
                if cached_insight.get("summary"):
                    st.markdown(f"**Overview:** {cached_insight['summary']}")
                if cached_insight.get("insights"):
                    st.markdown("**Key Findings:**")
                    for point in cached_insight["insights"]:
                        st.markdown(f"- {point}")
                if cached_insight.get("suggested_questions"):
                    st.markdown("**Suggested Questions to Ask:**")
                    for i, sq in enumerate(cached_insight["suggested_questions"]):
                        if st.button(f"⚡ {sq}", key=f"ins_ask_{i}_{table_name}"):
                            st.session_state["reuse_payload"] = {
                                "database_id": selected_db["id"],
                                "database_name": selected_db["database_name"],
                                "question": sq,
                                "sql": "",
                                "explanation": "",
                            }
                            st.session_state["current_page"] = "query_workspace"
                            st.rerun()

    # Numeric summary statistics expander
    if numeric_cols:
        with st.expander("📐 Statistical Summary (Numeric Columns)", expanded=False):
            st.dataframe(df[numeric_cols].describe().T, use_container_width=True)


def _render_query_activity(auth_user: Dict[str, Any]) -> None:
    ok, err, history = list_user_history(
        auth_user["access_token"], auth_user["user_id"], limit=300
    )
    if not ok:
        st.error(err)
        return

    if not history:
        render_empty_state(
            "📊",
            "No query activity yet",
            "Once you execute queries in Query Workspace, your personal analytics will appear here.",
        )
        return

    hdf = pd.DataFrame(history)
    hdf["created_dt"] = pd.to_datetime(hdf["created_at"], errors="coerce", utc=True)
    hdf["date"] = hdf["created_dt"].dt.date

    c1, c2 = st.columns(2, gap="medium")
    with c1:
        daily = hdf.groupby("date").size().reset_index(name="queries")
        fig1 = px.bar(
            daily,
            x="date",
            y="queries",
            title="Queries Over Time",
            template="plotly_dark",
            color_discrete_sequence=["#3B82F6"],
        )
        st.plotly_chart(_style_fig(fig1), use_container_width=True)

    with c2:
        by_db = hdf["database_name"].fillna("Unknown").value_counts().head(10).reset_index()
        by_db.columns = ["database", "queries"]
        fig2 = px.pie(
            by_db,
            names="database",
            values="queries",
            hole=0.45,
            title="Queries by Database",
            template="plotly_dark",
        )
        st.plotly_chart(_style_fig(fig2), use_container_width=True)

    c3, c4 = st.columns(2, gap="medium")
    with c3:
        perf_df = hdf.dropna(subset=["created_dt"]).sort_values("created_dt").tail(30)
        fig3 = px.line(
            perf_df,
            x="created_dt",
            y="execution_ms",
            markers=True,
            title="Recent Query Execution Time (ms)",
            template="plotly_dark",
            color_discrete_sequence=["#8B5CF6"],
        )
        fig3.update_xaxes(title_text="Time")
        fig3.update_yaxes(title_text="Duration (ms)")
        st.plotly_chart(_style_fig(fig3), use_container_width=True)

    with c4:
        by_status = hdf["execution_status"].fillna("unknown").value_counts().reset_index()
        by_status.columns = ["status", "queries"]
        fig4 = px.bar(
            by_status,
            x="status",
            y="queries",
            title="Execution Status Breakdown",
            template="plotly_dark",
            color_discrete_sequence=["#10B981"],
        )
        st.plotly_chart(_style_fig(fig4), use_container_width=True)
