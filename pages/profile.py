"""My Profile page for QueryMind AI."""

from __future__ import annotations

from typing import Any, Dict

import streamlit as st

from components.ui_components import (
    load_user_databases_cached,
    render_metric_card,
    render_page_header,
)
from services.auth_service import update_profile_name
from services.history_service import count_user_queries
from utils.helpers import format_date_short, get_display_name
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
    c1, c2, c3, c4 = st.columns(4, gap="medium")
    with c1:
        render_metric_card("Uploaded Databases", len(databases), "Private cloud storage")
    with c2:
        render_metric_card("Total Queries", counts["total"], f"{counts['success']} succeeded")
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
