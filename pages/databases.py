"""Database upload and management page (SQLite & multi-CSV) for QueryMind AI."""

from __future__ import annotations

import html
import os
import sqlite3
from typing import Any, Dict

import pandas as pd
import streamlit as st

from components.ui_components import (
    get_db_bytes_cache,
    load_user_databases_cached,
    render_empty_state,
    render_page_header,
    set_active_database,
)
from services.database_service import (
    _infer_sqlite_type,
    delete_user_database,
    upload_csv_files_from_paths,
    upload_sqlite_database_from_path,
)
from services.schema_service import inspect_sqlite_file
from utils.helpers import format_bytes, format_timestamp, pluralize
from utils.security import (
    SUPABASE_FREE_PLAN_MAX_MB,
    UPLOAD_MAX_REQUESTS_PER_HOUR,
    UPLOAD_MAX_REQUESTS_PER_MINUTE,
    check_rate_limit,
    check_upload_memory_headroom,
    format_user_error,
    get_display_upload_limit_mb,
    get_max_upload_bytes,
    quote_identifier,
)
from utils.validators import (
    preview_csv_file,
    validate_sqlite_file,
    write_uploaded_to_tempfile,
)


def _sample_sqlite_table_from_file(file_path: str, table_name: str, limit: int = 10) -> pd.DataFrame:
    """Read a bounded read-only sample directly from a SQLite file on disk."""
    conn = sqlite3.connect(f"file:{file_path}?mode=ro", uri=True)
    try:
        cur = conn.cursor()
        cur.execute(f"SELECT * FROM {quote_identifier(table_name)} LIMIT ?", (int(limit),))
        cols = [str(col[0]) for col in (cur.description or [])]
        rows = cur.fetchall()
        return pd.DataFrame(rows, columns=cols)
    finally:
        conn.close()


def _cleanup_paths(*paths: str | None) -> None:
    for p in paths:
        if p and os.path.exists(p):
            try:
                os.remove(p)
            except OSError:
                pass


def render(auth_user: Dict[str, Any]) -> None:
    render_page_header(
        title="My Databases",
        subtitle="Upload, manage, and switch between your private SQLite databases and CSV datasets.",
        user=auth_user,
    )

    access_token = auth_user["access_token"]
    user_id = auth_user["user_id"]
    display_max_mb = get_display_upload_limit_mb()
    max_bytes = get_max_upload_bytes()
    cache = get_db_bytes_cache()

    # Override Streamlit's auto-generated maxUploadSize dropzone subtext so users
    # always see the actual supported limit (50 MB per file on Supabase Free)
    # without altering internal server/streaming configuration.
    st.markdown(
        f"""
        <style>
            .st-key-sqlite_uploader [data-testid="stFileUploaderDropzoneInstructions"] > *,
            .st-key-csv_uploader [data-testid="stFileUploaderDropzoneInstructions"] > * {{
                display: none !important;
            }}
            .st-key-sqlite_uploader [data-testid="stFileUploaderDropzoneInstructions"]::after {{
                content: "{display_max_mb} MB per file • DB, SQLITE, SQLITE3";
                font-size: 0.875rem;
                color: #94A3B8;
                line-height: 1.4;
                white-space: normal;
                display: block;
            }}
            .st-key-csv_uploader [data-testid="stFileUploaderDropzoneInstructions"]::after {{
                content: "{display_max_mb} MB per file • CSV";
                font-size: 0.875rem;
                color: #94A3B8;
                line-height: 1.4;
                white-space: normal;
                display: block;
            }}
        </style>
        """,
        unsafe_allow_html=True,
    )

    st.caption(
        f"Maximum upload size: **{display_max_mb} MB per file**. "
        f"The current Supabase Free plan supports up to {SUPABASE_FREE_PLAN_MAX_MB} MB per individual file."
    )

    upload_tab_sqlite, upload_tab_csv = st.tabs(
        ["🗄️ Upload SQLite Database", "📄 Upload CSV Dataset(s)"]
    )

    # SQLite upload tab with Streaming Temp File + Preview + Confirm + Progress
    with upload_tab_sqlite:
        with st.container(border=True):
            st.markdown(
                f"Upload a SQLite file (`.db`, `.sqlite`, `.sqlite3`, up to **{display_max_mb} MB per file**). "
                "Preview tables, columns, and sample rows before saving privately to Supabase Storage."
            )
            db_file = st.file_uploader(
                "Choose a SQLite file",
                type=["db", "sqlite", "sqlite3"],
                accept_multiple_files=False,
                key="sqlite_uploader",
            )
            db_name = st.text_input(
                "Database Display Name",
                placeholder="e.g., Retail Sales DB (optional — defaults to filename)",
                key="sqlite_db_name_input",
            )

            if db_file is not None:
                chosen_name = (
                    db_name.strip()
                    if db_name.strip()
                    else os.path.splitext(db_file.name)[0].replace("_", " ").title()
                )
                tmp_sqlite_path = None
                try:
                    stream_ok, stream_err, tmp_sqlite_path, file_size = write_uploaded_to_tempfile(
                        db_file, suffix=".sqlite", max_bytes=max_bytes
                    )
                    if not stream_ok or not tmp_sqlite_path:
                        st.error(stream_err)
                    else:
                        if file_size > SUPABASE_FREE_PLAN_MAX_MB * 1024 * 1024:
                            st.warning(
                                f"This file is **{format_bytes(file_size)}**. Maximum upload size: "
                                f"**{display_max_mb} MB per file**. The current Supabase Free plan supports "
                                f"up to {SUPABASE_FREE_PLAN_MAX_MB} MB per individual file."
                            )
                        mem_ok, mem_err = check_upload_memory_headroom(file_size, factor=1.5)
                        if not mem_ok:
                            st.warning(mem_err)

                        is_valid, val_err, tbl_count = validate_sqlite_file(db_file.name, tmp_sqlite_path)
                        if not is_valid:
                            st.error(format_user_error(val_err, context="database"))
                        else:
                            preview_schema = inspect_sqlite_file(tmp_sqlite_path, chosen_name)
                            with st.expander(
                                f"👁 Preview Database: {chosen_name} ({pluralize(tbl_count, 'table')} · {format_bytes(file_size)})",
                                expanded=True,
                            ):
                                pt_names = preview_schema["table_names"]
                                pt_choice = st.selectbox(
                                    "Inspect table sample",
                                    options=pt_names,
                                    key="sqlite_preview_table",
                                )
                                chosen_tbl = next((t for t in preview_schema["tables"] if t["name"] == pt_choice), None)
                                if chosen_tbl:
                                    col_meta = pd.DataFrame(
                                        [
                                            {
                                                "Column": c["name"],
                                                "Type": c["type"],
                                                "Key": "PK" if c["is_pk"] else ("FK" if c["is_fk"] else "—"),
                                            }
                                            for c in chosen_tbl["columns"]
                                        ]
                                    )
                                    st.dataframe(col_meta, use_container_width=True, hide_index=True)
                                    sample_df = _sample_sqlite_table_from_file(tmp_sqlite_path, pt_choice, limit=10)
                                    st.caption(f"Sample rows from `{pt_choice}`:")
                                    st.dataframe(sample_df, use_container_width=True, hide_index=True)

                            c_confirm, c_cancel, _ = st.columns([1.4, 1.0, 2.0])
                            with c_confirm:
                                confirm_sqlite = st.button(
                                    "✅ Confirm & Upload Database",
                                    type="primary",
                                    key="sqlite_confirm_upload",
                                    use_container_width=True,
                                )
                            with c_cancel:
                                if st.button("Cancel", key="sqlite_cancel_upload", use_container_width=True):
                                    st.session_state.pop("sqlite_uploader", None)
                                    st.info("Upload cancelled. No file was saved.")
                                    st.rerun()

                            if confirm_sqlite:
                                up_limit = check_rate_limit(
                                    st.session_state,
                                    bucket_key="db_upload",
                                    user_id=user_id,
                                    max_per_minute=UPLOAD_MAX_REQUESTS_PER_MINUTE,
                                    max_per_hour=UPLOAD_MAX_REQUESTS_PER_HOUR,
                                    label="upload",
                                )
                                if up_limit:
                                    st.warning(up_limit)
                                else:
                                    prog = st.progress(0, text="Preparing SQLite database...")
                                    with st.status("Uploading database securely...", expanded=True) as status:
                                        st.write(f"Step 1/3 · Verifying file integrity ({format_bytes(file_size)})...")
                                        prog.progress(30, text="Validating database structure...")
                                        st.write("Step 2/3 · Streaming file to private Supabase Storage...")
                                        prog.progress(65, text="Uploading to Supabase Storage...")
                                        ok, msg, record = upload_sqlite_database_from_path(
                                            access_token=access_token,
                                            user_id=user_id,
                                            database_name=chosen_name,
                                            filename=db_file.name,
                                            file_path=tmp_sqlite_path,
                                        )
                                        if ok and record:
                                            prog.progress(100, text="Upload complete!")
                                            status.update(label="Database uploaded successfully!", state="complete")
                                            set_active_database(record["id"])
                                            st.session_state.pop("_user_databases", None)
                                            st.success(msg)
                                            st.rerun()
                                        else:
                                            prog.empty()
                                            status.update(label="Upload failed", state="error")
                                            st.error(msg)
                except Exception as exc:
                    st.error(format_user_error(exc, context="database"))
                finally:
                    _cleanup_paths(tmp_sqlite_path)

    # CSV upload tab with Streaming Temp Files + Low-Memory Preview + Chunked Conversion
    with upload_tab_csv:
        with st.container(border=True):
            st.markdown(
                f"Upload **one or multiple CSV files** (up to **{display_max_mb} MB per file**). "
                "Preview columns, inferred data types, and sample rows before saving as queryable SQL tables."
            )
            csv_files = st.file_uploader(
                "Choose CSV file(s)",
                type=["csv"],
                accept_multiple_files=True,
                key="csv_uploader",
            )
            dataset_name = st.text_input(
                "Dataset Name",
                placeholder="e.g., E-Commerce Analytics CSV Bundle",
                key="csv_db_name_input",
            )

            if csv_files:
                chosen_name = (
                    dataset_name.strip()
                    if dataset_name.strip()
                    else (
                        os.path.splitext(csv_files[0].name)[0].replace("_", " ").title()
                        if len(csv_files) == 1
                        else "CSV Dataset Bundle"
                    )
                )
                valid_csvs = True
                parsed_previews = []
                csv_items = []
                temp_csv_paths = []
                total_csv_bytes = 0
                try:
                    for f in csv_files:
                        s_ok, s_err, s_path, s_size = write_uploaded_to_tempfile(
                            f, suffix=".csv", max_bytes=max_bytes
                        )
                        if not s_ok or not s_path:
                            st.error(s_err)
                            valid_csvs = False
                            break
                        temp_csv_paths.append(s_path)
                        total_csv_bytes += s_size
                        ok_c, err_c, preview_df, total_rows, _ = preview_csv_file(
                            f.name, s_path, sample_rows=10, infer_rows=2000
                        )
                        if not ok_c or preview_df is None:
                            st.error(format_user_error(err_c, context="database"))
                            valid_csvs = False
                            break
                        parsed_previews.append((f.name, preview_df, total_rows, s_size))
                        csv_items.append((f.name, s_path))

                    if valid_csvs and parsed_previews:
                        if total_csv_bytes > SUPABASE_FREE_PLAN_MAX_MB * 1024 * 1024:
                            st.warning(
                                f"Combined CSV size is **{format_bytes(total_csv_bytes)}**. Maximum upload size: "
                                f"**{display_max_mb} MB per file**. The current Supabase Free plan supports "
                                f"up to {SUPABASE_FREE_PLAN_MAX_MB} MB per individual converted database file."
                            )
                        with st.expander(
                            f"👁 Preview Dataset: {chosen_name} ({pluralize(len(parsed_previews), 'CSV file')} · {format_bytes(total_csv_bytes)})",
                            expanded=True,
                        ):
                            for fname, df_c, total_rows, f_size in parsed_previews:
                                st.markdown(
                                    f"**`{fname}`** · {pluralize(total_rows, 'row')} · "
                                    f"{pluralize(len(df_c.columns), 'column')} · {format_bytes(f_size)}"
                                )
                                type_rows = pd.DataFrame(
                                    [
                                        {
                                            "Column": str(col),
                                            "Inferred SQL Type": _infer_sqlite_type(df_c[col]),
                                            "Nulls (sample)": int(df_c[col].isna().sum()),
                                        }
                                        for col in df_c.columns
                                    ]
                                )
                                st.dataframe(type_rows, use_container_width=True, hide_index=True)
                                st.caption("Sample rows (first 10):")
                                st.dataframe(df_c.head(10), use_container_width=True, hide_index=True)

                        c_confirm_c, c_cancel_c, _ = st.columns([1.4, 1.0, 2.0])
                        with c_confirm_c:
                            confirm_csv = st.button(
                                "✅ Confirm & Upload CSV Dataset",
                                type="primary",
                                key="csv_confirm_upload",
                                use_container_width=True,
                            )
                        with c_cancel_c:
                            if st.button("Cancel", key="csv_cancel_upload", use_container_width=True):
                                st.session_state.pop("csv_uploader", None)
                                st.info("Upload cancelled. No dataset was saved.")
                                st.rerun()

                        if confirm_csv:
                            up_limit = check_rate_limit(
                                st.session_state,
                                bucket_key="db_upload",
                                user_id=user_id,
                                max_per_minute=UPLOAD_MAX_REQUESTS_PER_MINUTE,
                                max_per_hour=UPLOAD_MAX_REQUESTS_PER_HOUR,
                                label="upload",
                            )
                            if up_limit:
                                st.warning(up_limit)
                            else:
                                prog = st.progress(0, text="Preparing chunked CSV conversion...")
                                with st.status("Converting CSVs & uploading securely...", expanded=True) as status:
                                    st.write("Step 1/3 · Streaming CSV rows into SQLite tables...")

                                    def _on_chunk_progress(file_idx: int, file_count: int, fname: str, rows_done: int) -> None:
                                        base = int(((file_idx - 1) / max(file_count, 1)) * 60)
                                        prog.progress(
                                            min(65, base + 10),
                                            text=f"Converting {fname} ({rows_done:,} rows processed)...",
                                        )

                                    st.write("Step 2/3 · Streaming SQLite database to private Supabase Storage...")
                                    ok, msg, record, summaries = upload_csv_files_from_paths(
                                        access_token=access_token,
                                        user_id=user_id,
                                        database_name=chosen_name,
                                        csv_items=csv_items,
                                        progress_callback=_on_chunk_progress,
                                    )
                                    if ok and record:
                                        prog.progress(100, text="Upload complete!")
                                        status.update(label="Dataset uploaded successfully!", state="complete")
                                        set_active_database(record["id"])
                                        st.session_state.pop("_user_databases", None)
                                        st.session_state["_last_csv_summary"] = summaries
                                        st.success(msg)
                                        st.rerun()
                                    else:
                                        prog.empty()
                                        status.update(label="Upload failed", state="error")
                                        st.error(msg)
                except Exception as exc:
                    st.error(format_user_error(exc, context="database"))
                finally:
                    _cleanup_paths(*temp_csv_paths)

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
                        {pluralize(tables, 'table')} · {size_str} · Uploaded {created}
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
                        set_active_database(db_id)
                        st.rerun()
                with b2:
                    if st.button("Query", key=f"db_query_{db_id}", use_container_width=True):
                        set_active_database(db_id)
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
