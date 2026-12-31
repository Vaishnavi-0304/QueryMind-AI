"""Authenticated sidebar navigation for QueryMind AI."""

from __future__ import annotations

import html
from typing import Any, Callable, Dict

import streamlit as st

from components.ui_components import render_brand_html
from utils.helpers import get_display_name

NAV_ITEMS = [
    ("dashboard", "📊  Dashboard"),
    ("query_workspace", "⚡  Query Workspace"),
    ("databases", "🗄️  My Databases"),
    ("schema_explorer", "🧩  Schema Explorer"),
    ("history", "🕘  Query History"),
    ("insights", "📈  Analytics / Insights"),
    ("profile", "👤  My Profile"),
]


def render_sidebar(user: Dict[str, Any], on_logout: Callable[[], None]) -> str:
    """Render the professional 8-item SaaS sidebar and return the active page key."""
    current_page = st.session_state.get("current_page", "dashboard")
    valid_pages = {key for key, _ in NAV_ITEMS}
    if current_page not in valid_pages:
        current_page = "dashboard"
        st.session_state["current_page"] = current_page

    with st.sidebar:
        st.markdown(render_brand_html(compact=False), unsafe_allow_html=True)
        st.markdown('<div class="qm-divider"></div>', unsafe_allow_html=True)

        # Compact account card
        display_name = html.escape(get_display_name(user))
        email = html.escape(str(user.get("email", "")))
        st.markdown(
            f"""
            <div style="padding:10px 12px; border-radius:12px;
                        background:rgba(15,23,42,0.75); border:1px solid rgba(148,163,184,0.14);
                        margin-bottom:14px;">
                <div style="font-size:0.7rem; color:#94A3B8; text-transform:uppercase;
                            letter-spacing:0.1em; font-weight:700;">Workspace</div>
                <div style="font-size:0.93rem; font-weight:700; color:#F8FAFC;
                            margin-top:2px; white-space:nowrap; overflow:hidden;
                            text-overflow:ellipsis;">{display_name}</div>
                <div style="font-size:0.76rem; color:#94A3B8; white-space:nowrap;
                            overflow:hidden; text-overflow:ellipsis;">{email}</div>
            </div>
            """,
            unsafe_allow_html=True,
        )

        # Primary navigation items (7 pages)
        for page_key, label in NAV_ITEMS:
            is_active = current_page == page_key
            if st.button(
                label,
                key=f"nav_{page_key}",
                type="primary" if is_active else "secondary",
                use_container_width=True,
            ):
                if current_page != page_key:
                    st.session_state["current_page"] = page_key
                    try:
                        st.query_params["page"] = page_key
                    except Exception:
                        pass
                    st.rerun()

        st.markdown('<div class="qm-divider"></div>', unsafe_allow_html=True)

        # 8th item: Logout
        if st.button("🚪  Logout", key="nav_logout", use_container_width=True):
            on_logout()

        st.markdown(
            """
            <div style="margin-top:1.5rem; font-size:0.72rem; color:#94A3B8; line-height:1.5;">
                <div style="color:#34D399; font-weight:700; margin-bottom:2px;">
                    ● Read-Only SQL Shield Active
                </div>
                Every query is AST-validated and isolated strictly to your account.
            </div>
            """,
            unsafe_allow_html=True,
        )

    return st.session_state["current_page"]
