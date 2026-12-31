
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
from components.legal_pages import render_legal_page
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
from services.session_store import (
    flush_pending_cookie_action,
    mark_restore_attempted,
    queue_session_cookie_clear,
    queue_session_cookie_save,
    read_persisted_refresh_token,
    was_restore_attempted,
)

PUBLIC_LEGAL_PAGES = ("privacy", "terms")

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
    """Sign out cleanly from Supabase, revoke cookie, and clear all user session state."""
    auth_user = st.session_state.get("auth_user")

    if isinstance(auth_user, dict):
        logout_user(
            auth_user.get("access_token"),
            auth_user.get("refresh_token"),
        )

    for key in list(st.session_state.keys()):
        del st.session_state[key]

    try:
        st.query_params.pop("page", None)
    except Exception:
        pass

    # Prevent immediate re-restore from stale cookie on the next pass,
    # and clear it in the browser.
    mark_restore_attempted()
    queue_session_cookie_clear()

    st.session_state["public_view"] = "landing"
    st.rerun()


def _resolve_initial_page() -> str:
    """
    Restore the authenticated user's last requested page from query parameters
    when available, validating strictly against allowed routes.
    """
    current = st.session_state.get("current_page")

    if isinstance(current, str) and current in PAGE_ROUTES:
        return current

    try:
        param_page = st.query_params.get("page")

        if isinstance(param_page, str) and param_page in PAGE_ROUTES:
            st.session_state["current_page"] = param_page
            return param_page
    except Exception:
        pass

    st.session_state["current_page"] = "dashboard"
    return "dashboard"


def _ensure_fresh_session() -> dict | None:
    """
    Return a valid authenticated user dict:
    - Restores session once from the encrypted refresh-token cookie after browser refresh.
    - Automatically refreshes expired/near-expiry JWTs via Supabase Auth.
    - Clears invalid/expired cookies and denies access when refresh fails.
    """
    auth_user = st.session_state.get("auth_user")

    # Cold browser refresh: attempt secure restore from encrypted cookie
    if not isinstance(auth_user, dict) or not auth_user.get("access_token"):

        if not was_restore_attempted():
            mark_restore_attempted()

            cookie_present, refresh_token = read_persisted_refresh_token()

            if refresh_token:
                restored = refresh_user_session(refresh_token)

                if restored and restored.get("access_token"):
                    st.session_state["auth_user"] = restored

                    # Show landing page on a fresh visit,
                    # but preserve workspace on refresh.
                    try:
                        requested_page = st.query_params.get("page")
                    except Exception:
                        requested_page = None

                    if (
                        not isinstance(requested_page, str)
                        or requested_page not in PAGE_ROUTES
                    ):
                        st.session_state["_show_landing_after_restore"] = True

                    # Rotate cookie with newly issued refresh token from Supabase
                    if restored.get("refresh_token"):
                        queue_session_cookie_save(
                            str(restored["refresh_token"])
                        )

                    return restored

            if cookie_present:
                # Expired, revoked, or tampered cookie — clear it and require login
                queue_session_cookie_clear()

                try:
                    st.query_params.pop("page", None)
                except Exception:
                    pass

                st.session_state["public_view"] = "login"

        return None

    # Refresh an expired or near-expiry access token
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

                if refreshed.get("refresh_token"):
                    queue_session_cookie_save(
                        str(refreshed["refresh_token"])
                    )

                return refreshed

        # Refresh failed — clear session & cookie and require re-authentication
        st.session_state.pop("auth_user", None)
        queue_session_cookie_clear()

        try:
            st.query_params.pop("page", None)
        except Exception:
            pass

        st.session_state["public_view"] = "login"
        return None

    return auth_user


def main() -> None:
    inject_css()

    auth_user = _ensure_fresh_session()

    # Public legal pages (accessible anytime, logged in or out)
    requested_param = ""

    try:
        requested_param = str(
            st.query_params.get("page") or ""
        ).strip().lower()
    except Exception:
        requested_param = ""

    if requested_param in PUBLIC_LEGAL_PAGES:
        render_legal_page(requested_param)
        flush_pending_cookie_action()
        return

    # Show the public landing page once after restoring a saved login session.
    if auth_user and st.session_state.pop(
        "_show_landing_after_restore", False
    ):
        render_landing_page()

        if st.button(
            "Open Workspace →",
            key="restored_session_open_workspace",
            type="primary",
            use_container_width=True,
        ):
            st.session_state["current_page"] = "dashboard"
            st.session_state.pop("_show_landing_after_restore", None)
            st.rerun()

        flush_pending_cookie_action()
        return

    # Unauthenticated visitors only see the public Landing Page,
    # Auth, or Legal screens.
    if not auth_user:
        # Never allow private pages to be reached via URL query params while logged out
        try:
            if "page" in st.query_params:
                st.query_params.pop("page", None)
        except Exception:
            pass

        public_view = st.session_state.get("public_view", "landing")

        if public_view in PUBLIC_LEGAL_PAGES:
            render_legal_page(public_view)

        elif public_view in ("login", "signup", "forgot"):
            render_auth_page(mode=public_view)

        else:
            deleted_notice = st.session_state.pop(
                "_account_deleted_notice", None
            )

            if deleted_notice:
                st.success(str(deleted_notice))

            render_landing_page()

        flush_pending_cookie_action()
        return

    # Restore valid route across browser refreshes (only when authenticated)
    resolved_page = _resolve_initial_page()

    try:
        if st.query_params.get("page") != resolved_page:
            st.query_params["page"] = resolved_page
    except Exception:
        pass

    # Authenticated workspace router
    active_page = render_sidebar(
        auth_user,
        on_logout=_handle_logout,
    )

    page_renderer = PAGE_ROUTES.get(active_page, dashboard.render)
    page_renderer(auth_user)

    flush_pending_cookie_action()


if __name__ == "__main__":
    main()
