"""Database upload and management page (SQLite & multi-CSV) for QueryMind AI."""

from __future__ import annotations

import html
import os
from typing import Any, Dict

import streamlit as st

from components.ui_components import (
    get_db_bytes_cache,
    load_user_databases_cached,
    render_empty_state,
    render_page_header,
)
from services.database_service import (
    delete_user_database,
    upload_csv_dataset,
    upload_sqlite_database,
)
from utils.helpers import format_bytes, format_timestamp
from utils.security import get_max_upload_bytes


def render(auth_user: Dict[str, Any]) -> None:
    render_page_header(
        title="My Databases",
        subtitle="Upload, manage, and switch between your private SQLite databases and CSV datasets.",
        user=auth_user,
    )

    access_token = auth_user["access_token"]
    user_id = auth_user["user_id"]
    max_mb = get_max_upload_bytes() // (1024 * 1024)
    cache = get_db_bytes_cache()

    upload_tab_sqlite, upload_tab_csv = st.tabs(
        ["🗄️ Upload SQLite Database", "📄 Upload CSV Dataset(s)"]
    )

    # SQLite upload tab
    with upload_tab_sqlite:
        with st.container(border=True):
            st.markdown(
                f"Upload a SQLite file (`.db`, `.sqlite`, `.sqlite3`, up to **{max_mb} MB**). "
                "Files are verified for valid SQLite structure and stored privately under your account in Supabase Storage."
            )
            with st.form("upload_sqlite_form", clear_on_submit=True):
                db_file = st.file_uploader(
                    "Choose a SQLite file",
                    type=["db", "sqlite", "sqlite3"],
                    accept_multiple_files=False,
                    key="sqlite_uploader",
                )
                db_name = st.text_input(
                    "Database Display Name",
                    placeholder="e.g., Retail Sales DB (optional — defaults to filename)",
                )
                submit_sqlite = st.form_submit_button(
                    "Validate & Upload SQLite Database",
                    type="primary",
                )

                if submit_sqlite:
                    if db_file is None:
                        st.error("Please select a SQLite database file first.")
                    else:
                        chosen_name = (
                            db_name.strip()
                            if db_name.strip()
                            else os.path.splitext(db_file.name)[0].replace("_", " ").title()
                        )
                        raw_bytes = db_file.getvalue()
                        with st.spinner("Validating integrity and uploading securely..."):
                            ok, msg, record = upload_sqlite_database(
                                access_token=access_token,
                                user_id=user_id,
                                database_name=chosen_name,
                                filename=db_file.name,
                                file_bytes=raw_bytes,
                            )
                        if ok and record:
                            st.session_state["active_database_id"] = record["id"]
                            st.session_state.pop("_user_databases", None)
                            st.success(msg)
                            st.rerun()
                        else:
                            st.error(msg)

    # CSV upload tab (supports single or multiple CSVs as queryable SQL tables)
    with upload_tab_csv:
        with st.container(border=True):
            st.markdown(
                f"Upload **one or multiple CSV files** (up to **{max_mb} MB** each). "
                "Each CSV becomes a queryable SQL table with auto-detected columns and types. "
                "Duplicate filenames are renamed safely."
            )
            with st.form("upload_csv_form", clear_on_submit=True):
                csv_files = st.file_uploader(
                    "Choose CSV file(s)",
                    type=["csv"],
                    accept_multiple_files=True,
                    key="csv_uploader",
                )
                dataset_name = st.text_input(
                    "Dataset Name",
                    placeholder="e.g., E-Commerce Analytics CSV Bundle",
                )
                submit_csv = st.form_submit_button(
                    "Convert to SQL Tables & Upload",
                    type="primary",
                )

                if submit_csv:
                    if not csv_files:
                        st.error("Please select at least one CSV file.")
                    else:
                        chosen_name = (
                            dataset_name.strip()
                            if dataset_name.strip()
                            else (
                                os.path.splitext(csv_files[0].name)[0].replace("_", " ").title()
                                if len(csv_files) == 1
                                else "CSV Dataset Bundle"
                            )
                        )
                        payload = [(f.name, f.getvalue()) for f in csv_files]
                        with st.spinner("Parsing CSVs, detecting types, creating SQL tables, and uploading..."):
                            ok, msg, record, summaries = upload_csv_dataset(
                                access_token=access_token,
                                user_id=user_id,
                                database_name=chosen_name,
                                csv_files=payload,
                            )
                        if ok and record:
                            st.session_state["active_database_id"] = record["id"]
                            st.session_state.pop("_user_databases", None)
                            st.session_state["_last_csv_summary"] = summaries
                            st.success(msg)
                            st.rerun()
                        else:
                            st.error(msg)

        last_summary = st.session_state.pop("_last_csv_summary", None)
        if last_summary:
            st.info("Uploaded CSV table mapping:")
            st.dataframe(last_summary, use_container_width=True, hide_index=True)

    st.markdown("<div style='height:1.2rem;'></div>", unsafe_allow_html=True)

    head_l, head_r = st.columns([3, 1], vertical_alignment="center")
    with head_l:
        st.markdown("### Uploaded Databases")
    with head_r:
        if st.button("🔄 Refresh List", key="db_refresh_btn", use_container_width=True):
            load_user_databases_cached(auth_user, force_refresh=True)
            st.rerun()

    ok, err, databases = load_user_databases_cached(auth_user, force_refresh=True)
    if not ok and err:
        st.error(err)
        return

    if not databases:
        render_empty_state(
            "📦",
            "Your database library is empty",
            "Upload your first SQLite database or CSV dataset above. Files persist securely in Supabase Storage across logins and restarts.",
        )
        return

    active_id = st.session_state.get("active_database_id")

    for db in databases:
        db_id = str(db["id"])
        name = html.escape(str(db.get("database_name", "Untitled")))
        file_name = html.escape(str(db.get("file_name", "")))
        file_type = str(db.get("file_type", "sqlite")).upper()
        size_str = format_bytes(db.get("file_size", 0))
        tables = int(db.get("table_count") or 0)
        created = html.escape(format_timestamp(db.get("created_at")))
        is_active = db_id == active_id

        badge_active = (
            '<span class="qm-badge qm-badge-success">ACTIVE</span>' if is_active else ""
        )
        badge_type = (
            '<span class="qm-badge qm-badge-info">SQLITE</span>'
            if file_type == "SQLITE"
            else '<span class="qm-badge qm-badge-purple">CSV → SQL</span>'
        )

        with st.container(border=True):
            info_col, act_col = st.columns([2.6, 1.8], vertical_alignment="center")
            with info_col:
                st.markdown(
                    f"""
                    <div style="display:flex; align-items:center; gap:8px; flex-wrap:wrap;">
                        <span style="font-size:1.05rem; font-weight:700; color:#F8FAFC;">{name}</span>
                        {badge_type}
                        {badge_active}
                    </div>
                    <div style="font-size:0.82rem; color:#94A3B8; margin-top:5px;">
                        File: <code style="color:#CBD5E1;">{file_name}</code> ·
                        {tables} table(s) · {size_str} · Uploaded {created}
                    </div>
                    """,
                    unsafe_allow_html=True,
                )

            with act_col:
                b1, b2, b3 = st.columns(3)
                with b1:
                    if st.button(
                        "Active" if is_active else "Select",
                        key=f"db_select_{db_id}",
                        type="primary" if is_active else "secondary",
                        disabled=is_active,
                        use_container_width=True,
                    ):
                        st.session_state["active_database_id"] = db_id
                        st.rerun()
                with b2:
                    if st.button("Query", key=f"db_query_{db_id}", use_container_width=True):
                        st.session_state["active_database_id"] = db_id
                        st.session_state["current_page"] = "query_workspace"
                        st.rerun()
                with b3:
                    confirm_key = f"_confirm_del_db_{db_id}"
                    if st.session_state.get(confirm_key):
                        if st.button("Confirm", key=f"db_del_ok_{db_id}", type="primary", use_container_width=True):
                            del_ok, del_msg = delete_user_database(access_token, user_id, db_id, cache=cache)
                            st.session_state.pop(confirm_key, None)
                            st.session_state.pop("_user_databases", None)
                            if del_ok:
                                st.success(del_msg)
                                st.rerun()
                            else:
                                st.error(del_msg)
                    else:
                        if st.button("Delete", key=f"db_del_{db_id}", use_container_width=True):
                            st.session_state[confirm_key] = True
                            st.rerun()

            if st.session_state.get(f"_confirm_del_db_{db_id}"):
                st.warning(
                    "Click **Confirm** to permanently remove this database file and metadata. "
                    "(Your past query history entries will be preserved.)"
                )
                if st.button("Cancel deletion", key=f"db_del_cancel_{db_id}"):
                    st.session_state.pop(f"_confirm_del_db_{db_id}", None)
                    st.rerun()
