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
from utils.chart_recommender import recommend_charts
from utils.security import (
    check_rate_limit,
    detect_sensitive_columns,
    format_user_error,
    get_max_result_rows,
    quote_identifier,
)


def _build_profile_summary(df: pd.DataFrame) -> tuple[str, list[str]]:
    """
    Summarize a DataFrame statistically without exposing raw bulk rows or detected
    sensitive columns to external AI providers.
    Returns (summary_text, excluded_sensitive_columns).
    """
    sensitive_cols = detect_sensitive_columns([str(c) for c in df.columns])
    sensitive_set = set(sensitive_cols)
    safe_cols = [c for c in df.columns if str(c) not in sensitive_set]

    lines = [
        f"Sample rows analyzed: {len(df)}",
        f"Total columns: {len(df.columns)} ({len(sensitive_cols)} excluded as potentially sensitive)",
        f"Missing cells (non-sensitive columns): {int(df[safe_cols].isna().sum().sum()) if safe_cols else 0}",
        "",
        "Columns:",
    ]
    for col in safe_cols[:25]:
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
    return "\n".join(lines), sensitive_cols


def _ensure_unique_columns(df: pd.DataFrame) -> pd.DataFrame:
    """Return a shallow copy with a clean RangeIndex and unique string column names."""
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


def _unique_metric_name(preferred: str, x_col: str, fallback: str = "metric_value") -> str:
    """Guarantee an aggregated metric column name never collides with the group column."""
    if preferred != x_col:
        return preferred
    return fallback if fallback != x_col else f"{preferred}_value"


def _build_grouped_counts(df: pd.DataFrame, x_col: str, preferred_metric: str = "count") -> tuple[pd.DataFrame, str]:
    """Safely compute value counts without reset_index() column/index name collisions."""
    series = df.groupby(x_col, dropna=False).size()
    metric_col = _unique_metric_name(preferred_metric, x_col, fallback="row_count")
    grouped = pd.DataFrame(
        {
            x_col: series.index.to_numpy(),
            metric_col: series.to_numpy(),
        }
    )
    return grouped.sort_values(metric_col, ascending=False), metric_col


def _build_grouped_agg(
    df: pd.DataFrame,
    x_col: str,
    y_col: str,
    agg_key: str,
    preferred_metric: str | None = None,
) -> tuple[pd.DataFrame, str]:
    """Safely aggregate y_col by x_col without reset_index() duplicate-name errors."""
    series = df.groupby(x_col, dropna=False)[y_col].agg(agg_key)
    target = preferred_metric if preferred_metric is not None else y_col
    metric_col = _unique_metric_name(target, x_col, fallback=f"{agg_key}_{y_col}")
    grouped = pd.DataFrame(
        {
            x_col: series.index.to_numpy(),
            metric_col: series.to_numpy(),
        }
    )
    return grouped.sort_values(metric_col, ascending=False), metric_col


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
    active_db_id = str(selected_db["id"])
    if str(st.session_state.get("active_database_id", "")) != active_db_id:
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
        table_name = st.selectbox(
            "Table to Analyze",
            options=table_names,
            key=f"ins_table_selector_{active_db_id}",
        )

    row_cap = get_max_result_rows()
    try:
        df, truncated, _ = execute_readonly_query(
            db_bytes=db_bytes,
            query=f"SELECT * FROM {quote_identifier(table_name)} LIMIT {row_cap}",
            allowed_tables=table_names,
            max_rows=row_cap,
        )
    except Exception as exc:
        st.error(format_user_error(exc, context="sql"))
        return

    if df.empty:
        st.info(f"Table '{table_name}' has no rows to analyze.")
        return

    if truncated:
        st.caption(f"Profiling the first {row_cap:,} rows (configured safety limit).")

    df = _ensure_unique_columns(df)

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

    # Smart Chart Recommendations (UI 11)
    recs = recommend_charts(df)
    if recs:
        rec_text = " · ".join(f"**{r['chart_type']}** ({r['reason']})" for r in recs[:3])
        st.info(f"Recommended charts for `{table_name}`: {rec_text}")

    # Interactive Chart Builder (widget keys scoped to active database and table)
    chart_scope = f"{active_db_id}_{table_name}"
    with st.container(border=True):
        st.markdown("#### Interactive Chart Builder")
        ch1, ch2, ch3, ch4 = st.columns(4)
        with ch1:
            chart_type = st.selectbox(
                "Chart Type",
                ["Bar (Aggregated)", "Histogram", "Line", "Scatter", "Pie / Donut", "Box Plot"],
                key=f"ins_chart_type_{chart_scope}",
            )
        with ch2:
            x_col = st.selectbox("X-Axis / Dimension", all_cols, key=f"ins_x_{chart_scope}")
        with ch3:
            if numeric_cols:
                y_col = st.selectbox("Y-Axis / Metric", numeric_cols, key=f"ins_y_{chart_scope}")
            else:
                y_col = None
                st.selectbox(
                    "Y-Axis / Metric",
                    ["(No numeric columns)"],
                    disabled=True,
                    key=f"ins_y_empty_{chart_scope}",
                )
        with ch4:
            agg_fn = st.selectbox(
                "Aggregation",
                ["Sum", "Mean", "Count", "Min", "Max"],
                key=f"ins_agg_{chart_scope}",
                disabled=(chart_type != "Bar (Aggregated)" and chart_type != "Pie / Donut"),
            )

        try:
            if chart_type == "Bar (Aggregated)":
                if agg_fn == "Count" or y_col is None:
                    grouped, metric_col = _build_grouped_counts(df, x_col, preferred_metric="count")
                    fig = px.bar(
                        grouped.head(25),
                        x=x_col,
                        y=metric_col,
                        title=f"Count by {x_col}",
                        template="plotly_dark",
                        color_discrete_sequence=["#3B82F6"],
                    )
                else:
                    fn = {"Sum": "sum", "Mean": "mean", "Min": "min", "Max": "max"}[agg_fn]
                    grouped, metric_col = _build_grouped_agg(df, x_col, y_col, fn, preferred_metric=y_col)
                    fig = px.bar(
                        grouped.head(25),
                        x=x_col,
                        y=metric_col,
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
                    line_df = df.head(200)
                    fig = px.line(
                        line_df,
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
                    scatter_df = df.head(500)
                    fig = px.scatter(
                        scatter_df,
                        x=x_col,
                        y=y_col,
                        title=f"{y_col} vs {x_col}",
                        template="plotly_dark",
                        color_discrete_sequence=["#06B6D4"],
                    )
                    st.plotly_chart(_style_fig(fig), use_container_width=True)

            elif chart_type == "Pie / Donut":
                if agg_fn == "Count" or y_col is None:
                    vc = df[x_col].astype(str).value_counts().head(10)
                    metric_col = _unique_metric_name("value", x_col, fallback="row_count")
                    grouped = pd.DataFrame({x_col: vc.index.to_numpy(), metric_col: vc.to_numpy()})
                else:
                    fn = {"Sum": "sum", "Mean": "mean", "Min": "min", "Max": "max"}[agg_fn]
                    grouped, metric_col = _build_grouped_agg(df, x_col, y_col, fn, preferred_metric="value")
                    grouped = grouped.head(10)
                fig = px.pie(
                    grouped,
                    names=x_col,
                    values=metric_col,
                    hole=0.45,
                    title=f"Share by {x_col}",
                    template="plotly_dark",
                )
                st.plotly_chart(_style_fig(fig), use_container_width=True)

            elif chart_type == "Box Plot":
                if y_col is None:
                    st.info("Box plot requires a numeric Y-axis column.")
                else:
                    box_df = df.head(500)
                    fig = px.box(
                        box_df,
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
            st.info("Configure an AI API key in Streamlit Secrets to enable AI-generated insights.")
        else:
            ins_key = f"_ai_insights_{selected_db['id']}_{table_name}"
            detected_sensitive = detect_sensitive_columns([str(c) for c in df.columns])
            if detected_sensitive:
                st.caption(
                    "Potentially sensitive columns detected and automatically excluded from external AI summaries "
                    f"(best-effort heuristic): {', '.join(detected_sensitive[:6])}."
                )
            if st.button("Generate AI Insights", type="primary", key="ins_btn_ai"):
                limit_err = check_rate_limit(
                    st.session_state,
                    bucket_key="ai_insights",
                    user_id=auth_user["user_id"],
                    label="AI insights",
                )
                if limit_err:
                    st.warning(limit_err)
                else:
                    with st.spinner("Analyzing statistical profile with AI..."):
                        try:
                            profile_text, _ = _build_profile_summary(df)
                            result = generate_data_insights(
                                dataset_name=selected_db.get("database_name", "Database"),
                                table_name=table_name,
                                profile_summary=profile_text,
                            )
                            st.session_state[ins_key] = result
                        except Exception as exc:
                            st.error(format_user_error(exc, context="AI service"))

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

    hdf = pd.DataFrame(history).reset_index(drop=True)
    hdf["created_dt"] = pd.to_datetime(hdf["created_at"], errors="coerce", utc=True)
    hdf["date"] = hdf["created_dt"].dt.date

    c1, c2 = st.columns(2, gap="medium")
    with c1:
        daily_series = hdf.groupby("date", dropna=True).size()
        daily = pd.DataFrame({"date": daily_series.index.to_numpy(), "queries": daily_series.to_numpy()})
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
        db_counts = hdf["database_name"].fillna("Unknown").value_counts().head(10)
        by_db = pd.DataFrame({"database": db_counts.index.to_numpy(), "queries": db_counts.to_numpy()})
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
        perf_df = hdf.dropna(subset=["created_dt"]).sort_values("created_dt").tail(30).reset_index(drop=True)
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
        status_counts = hdf["execution_status"].fillna("unknown").value_counts()
        by_status = pd.DataFrame({"status": status_counts.index.to_numpy(), "queries": status_counts.to_numpy()})
        fig4 = px.bar(
            by_status,
            x="status",
            y="queries",
            title="Execution Status Breakdown",
            template="plotly_dark",
            color_discrete_sequence=["#10B981"],
        )
        st.plotly_chart(_style_fig(fig4), use_container_width=True)
