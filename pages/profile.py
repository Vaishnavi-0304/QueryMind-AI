"""My Profile page for QueryMind AI."""

from __future__ import annotations

from typing import Any, Dict

import streamlit as st

from components.ui_components import (
    load_user_databases_cached,
    render_metric_card,
    render_page_header,
)
from services.auth_service import delete_user_account, update_profile_name
from services.history_service import count_user_queries
from services.session_store import mark_restore_attempted, queue_session_cookie_clear
from utils.helpers import format_date_short, get_display_name, pluralize
from utils.security import mask_identifier


def render(auth_user: Dict[str, Any]) -> None:
    render_page_header(
        title="My Profile",
        subtitle="Manage your QueryMind AI account details and workspace stats.",
        user=auth_user,
    )

    access_token = auth_user["access_token"]
    refresh_token = auth_user.get("refresh_token", "")
    user_id = auth_user["user_id"]

    _, _, databases = load_user_databases_cached(auth_user, force_refresh=False)
    counts = count_user_queries(access_token, user_id)

    # Stats row
    executed_count = int(counts.get("executed", counts["success"] + counts["error"]))
    c1, c2, c3, c4 = st.columns(4, gap="medium")
    with c1:
        render_metric_card("Uploaded Databases", len(databases), f"{pluralize(len(databases), 'database')} stored")
    with c2:
        render_metric_card("Total Queries", executed_count, f"{counts['success']:,} succeeded")
    with c3:
        render_metric_card("Member Since", format_date_short(auth_user.get("created_at")), "Account created")
    with c4:
        render_metric_card("Account ID", mask_identifier(user_id, 4), "Isolated workspace")

    st.markdown("<div style='height:1.2rem;'></div>", unsafe_allow_html=True)

    with st.container(border=True):
        st.markdown("### Profile Information")
        with st.form("profile_update_form"):
            new_name = st.text_input(
                "Full Name",
                value=auth_user.get("full_name") or get_display_name(auth_user),
            )
            st.text_input(
                "Email Address",
                value=auth_user.get("email", ""),
                disabled=True,
            )
            st.text_input(
                "Account Created",
                value=format_date_short(auth_user.get("created_at")),
                disabled=True,
            )
            saved = st.form_submit_button("Save Changes", type="primary")
            if saved:
                with st.spinner("Updating your profile..."):
                    ok, msg = update_profile_name(
                        access_token=access_token,
                        refresh_token=refresh_token,
                        user_id=user_id,
                        new_full_name=new_name,
                    )
                if ok:
                    updated = dict(auth_user)
                    updated["full_name"] = new_name.strip()
                    st.session_state["auth_user"] = updated
                    st.success(msg)
                    st.rerun()
                else:
                    st.error(msg)

    st.markdown("<div style='height:1.1rem;'></div>", unsafe_allow_html=True)

    # Account Data Deletion (SEC 11) — requires explicit two-step confirmation
    with st.container(border=True):
        st.markdown("### Delete Account & Personal Data")
        st.caption(
            "Permanently delete your uploaded database files, database metadata, query history, "
            "and profile data. This action is irreversible."
        )

        if not st.session_state.get("_show_delete_account_confirm"):
            if st.button("Delete My Account", key="profile_start_delete", type="secondary"):
                st.session_state["_show_delete_account_confirm"] = True
                st.rerun()
        else:
            st.error(
                "**Warning: This action cannot be undone.** Deleting your account permanently removes "
                "all of your uploaded files from private storage, your query history, and your profile."
            )
            ack = st.checkbox(
                "I understand that this deletion is permanent and irreversible.",
                key="profile_delete_ack",
            )
            typed = st.text_input(
                "Type DELETE to confirm",
                placeholder="DELETE",
                key="profile_delete_phrase",
            )
            c_del, c_cancel, _ = st.columns([1.6, 1.0, 2.4])
            with c_del:
                confirm_clicked = st.button(
                    "Permanently Delete My Account",
                    type="primary",
                    key="profile_confirm_delete",
                    disabled=not (ack and typed.strip() == "DELETE"),
                    use_container_width=True,
                )
            with c_cancel:
                if st.button("Cancel", key="profile_cancel_delete", use_container_width=True):
                    st.session_state.pop("_show_delete_account_confirm", None)
                    st.session_state.pop("profile_delete_ack", None)
                    st.session_state.pop("profile_delete_phrase", None)
                    st.rerun()

            if confirm_clicked:
                with st.spinner("Deleting your files, history, and account data..."):
                    ok, msg, _ = delete_user_account(access_token, refresh_token, user_id)
                if ok:
                    for key in list(st.session_state.keys()):
                        del st.session_state[key]
                    try:
                        st.query_params.pop("page", None)
                    except Exception:
                        pass
                    mark_restore_attempted()
                    queue_session_cookie_clear()
                    st.session_state["public_view"] = "landing"
                    st.session_state["_account_deleted_notice"] = msg
                    st.rerun()
                else:
                    st.error(msg)
