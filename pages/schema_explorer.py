"""Dynamic Schema Explorer page for QueryMind AI."""

from __future__ import annotations

import html
from typing import Any, Dict

import pandas as pd
import streamlit as st

from components.er_diagram import render_er_diagram
from components.ui_components import (
    get_db_bytes_cache,
    load_user_databases_cached,
    render_active_db_selector,
    render_empty_state,
    render_metric_card,
    render_page_header,
)
from services.database_service import fetch_database_bytes
from services.schema_service import infer_potential_relationships, inspect_sqlite_schema
from utils.helpers import pluralize
from utils.security import format_user_error


def render(auth_user: Dict[str, Any]) -> None:
    render_page_header(
        title="Schema Explorer",
        subtitle="Dynamically inspect tables, columns, data types, keys, relationships, and row counts.",
        user=auth_user,
    )

    ok, err, databases = load_user_databases_cached(auth_user, force_refresh=False)
    if not ok and err:
        st.error(err)
        return

    if not databases:
        render_empty_state(
            "🧩",
            "No database selected",
            "Upload a SQLite database or CSV dataset in My Databases to inspect its live schema here.",
        )
        if st.button("Go to My Databases →", type="primary"):
            st.session_state["current_page"] = "databases"
            st.rerun()
        return

    selected_db = render_active_db_selector(
        databases, key="schema_db_selector", label="Select Database to Inspect"
    )
    if not selected_db:
        return

    with st.spinner("Loading database schema..."):
        ok_bytes, err_bytes, db_bytes = fetch_database_bytes(
            auth_user["access_token"],
            auth_user["user_id"],
            selected_db,
            cache=get_db_bytes_cache(),
        )
    if not ok_bytes or not db_bytes:
        st.error(err_bytes or "Could not download the selected database file.")
        return

    try:
        schema = inspect_sqlite_schema(db_bytes, selected_db.get("database_name", "Database"))
    except Exception as exc:
        st.error(format_user_error(exc, context="database"))
        return

    relationships = infer_potential_relationships(schema)

    # Overview Metrics
    c1, c2, c3, c4 = st.columns(4, gap="medium")
    with c1:
        render_metric_card("Tables / Views", schema["table_count"], selected_db.get("database_name", ""))
    with c2:
        render_metric_card("Total Columns", schema["total_columns"], "Across all tables")
    with c3:
        render_metric_card("Total Rows", f"{schema['total_rows']:,}", "Live row count")
    with c4:
        render_metric_card("Relationships", len(relationships), "Explicit & inferred FKs")

    st.markdown("<div style='height:1.1rem;'></div>", unsafe_allow_html=True)

    # Filter tables
    search_table = st.text_input(
        "Filter tables or columns",
        placeholder="Search by table or column name...",
        key="schema_search",
    ).strip().lower()

    tables = schema.get("tables", [])
    if search_table:
        tables = [
            t
            for t in tables
            if search_table in t["name"].lower()
            or any(search_table in col["name"].lower() for col in t["columns"])
        ]

    tab_tables, tab_er, tab_rels = st.tabs(["📋 Tables & Columns", "🕸️ Interactive ER Diagram", "🔗 Relationships"])

    with tab_er:
        show_inferred = st.checkbox(
            "Show inferred column-name matches (dashed purple lines)",
            value=False,
            key=f"er_show_inferred_{selected_db['id']}",
            help="Off by default so only explicit database foreign keys are drawn.",
        )
        render_er_diagram(
            schema=schema,
            relationships=relationships,
            include_inferred=show_inferred,
            height=520,
        )
        if not schema.get("relationships") and not show_inferred:
            st.caption(
                "No explicit foreign key constraints were declared in this database. "
                "Tables are still shown cleanly without inventing relationships."
            )

    with tab_tables:
        if not tables:
            st.info("No tables match your filter.")
        for idx, tbl in enumerate(tables):
            tbl_name = html.escape(tbl["name"])
            row_label = pluralize(tbl["row_count"], "row") if isinstance(tbl.get("row_count"), int) else "row count n/a"
            col_count = len(tbl["columns"])
            type_label = tbl["type"].upper()

            with st.expander(
                f"{tbl['name']}   ·   {type_label}   ·   {pluralize(col_count, 'column')}   ·   {row_label}",
                expanded=(idx < 3),
            ):
                col_rows = []
                for col in tbl["columns"]:
                    badges = []
                    if col["is_pk"]:
                        badges.append("PK")
                    if col["is_fk"]:
                        badges.append(f"FK → {col['references']}" if col["references"] else "FK")
                    col_rows.append(
                        {
                            "Column": col["name"],
                            "Data Type": col["type"],
                            "Key": ", ".join(badges) if badges else "—",
                            "Not Null": "Yes" if col["not_null"] else "No",
                            "Default": str(col["default"]) if col["default"] is not None else "—",
                        }
                    )
                st.dataframe(pd.DataFrame(col_rows), use_container_width=True, hide_index=True)

    with tab_rels:
        if not relationships:
            render_empty_state(
                "🔗",
                "No relationships detected",
                "This database does not declare explicit foreign keys or matching key columns. Single-table and custom JOIN queries are still supported.",
            )
        else:
            rel_df = pd.DataFrame(
                [
                    {
                        "From Table": r["from_table"],
                        "From Column": r["from_column"],
                        "To Table": r["to_table"],
                        "To Column": r["to_column"],
                        "Detection": "Explicit FK" if r.get("kind") == "explicit" else "Inferred Match",
                    }
                    for r in relationships
                ]
            )
            st.dataframe(rel_df, use_container_width=True, hide_index=True)

            st.markdown("#### Visual Relationship Map")
            edges_html = ""
            for r in relationships:
                kind_badge = (
                    '<span class="qm-badge qm-badge-success">FK</span>'
                    if r.get("kind") == "explicit"
                    else '<span class="qm-badge qm-badge-info">INFERRED</span>'
                )
                edges_html += (
                    f'<div class="qm-schema-col">'
                    f'<span><strong>{html.escape(r["from_table"])}</strong>.'
                    f'<code style="color:#67E8F9;">{html.escape(r["from_column"])}</code></span>'
                    f'<span style="color:#64748B;">⟶</span>'
                    f'<span><strong>{html.escape(r["to_table"])}</strong>.'
                    f'<code style="color:#FBBF24;">{html.escape(r["to_column"])}</code></span>'
                    f'{kind_badge}'
                    f'</div>'
                )
            st.markdown(edges_html, unsafe_allow_html=True)
