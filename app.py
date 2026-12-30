"""QueryMind AI — Main Streamlit Application Entry Point.

Tagline: ASK. QUERY. DISCOVER.
"""

from __future__ import annotations

import time
from pathlib import Path

import streamlit as st

# Configure page metadata before any other Streamlit calls
ASSETS_DIR = Path(__file__).resolve().parent / "assets"
FAVICON_PATH = ASSETS_DIR / "favicon.png"
st.set_page_config(
    page_title="QueryMind AI — ASK. QUERY. DISCOVER.",
    page_icon=str(FAVICON_PATH) if FAVICON_PATH.exists() else "⚡",
    layout="wide",
    initial_sidebar_state="expanded",
)

from components.auth_ui import render_auth_page
from components.landing_page import render_landing_page
from components.sidebar import render_sidebar
from components.ui_components import inject_css
from pages import (
    dashboard,
    databases,
    history,
    insights,
    profile,
    query_workspace,
    schema_explorer,
)
from services.auth_service import logout_user, refresh_user_session

PAGE_ROUTES = {
    "dashboard": dashboard.render,
    "query_workspace": query_workspace.render,
    "databases": databases.render,
    "schema_explorer": schema_explorer.render,
    "history": history.render,
    "insights": insights.render,
    "profile": profile.render,
}


def _handle_logout() -> None:
    """Sign out cleanly from Supabase and clear all user session state."""
    auth_user = st.session_state.get("auth_user")
    if isinstance(auth_user, dict):
        logout_user(auth_user.get("access_token"), auth_user.get("refresh_token"))

    for key in list(st.session_state.keys()):
        del st.session_state[key]
    st.session_state["public_view"] = "landing"
    st.rerun()


def _ensure_fresh_session() -> dict | None:
    """Return a valid authenticated user dict, refreshing the JWT if near expiry."""
    auth_user = st.session_state.get("auth_user")
    if not isinstance(auth_user, dict) or not auth_user.get("access_token"):
        return None

    expires_at = auth_user.get("expires_at")
    if isinstance(expires_at, (int, float)) and time.time() >= (expires_at - 90):
        refresh_token = auth_user.get("refresh_token")
        if refresh_token:
            refreshed = refresh_user_session(refresh_token)
            if refreshed and refreshed.get("access_token"):
                # Preserve resolved profile full_name if refresh metadata didn't include it
                if not refreshed.get("full_name") and auth_user.get("full_name"):
                    refreshed["full_name"] = auth_user["full_name"]
                st.session_state["auth_user"] = refreshed
                return refreshed
        # Refresh failed — require re-authentication
        st.session_state.pop("auth_user", None)
        st.session_state["public_view"] = "login"
        return None

    return auth_user


def main() -> None:
    inject_css()

    auth_user = _ensure_fresh_session()

    # Unauthenticated visitors only see the public Landing Page or Auth screens
    if not auth_user:
        public_view = st.session_state.get("public_view", "landing")
        if public_view in ("login", "signup", "forgot"):
            render_auth_page(mode=public_view)
        else:
            render_landing_page()
        return

    # Authenticated workspace router
    active_page = render_sidebar(auth_user, on_logout=_handle_logout)
    page_renderer = PAGE_ROUTES.get(active_page, dashboard.render)
    page_renderer(auth_user)


if __name__ == "__main__":
    main()
