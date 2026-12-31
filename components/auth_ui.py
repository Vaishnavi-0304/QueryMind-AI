"""Authentication views (Login, Sign Up, Forgot Password) backed by Supabase Auth."""

from __future__ import annotations

import hashlib

import streamlit as st

from components.ui_components import (
    render_brand_html,
    render_config_warning,
    render_footer_html,
    render_full_logo_html,
)
from services.auth_service import login_user, register_user, send_password_reset
from services.session_store import queue_session_cookie_save
from services.supabase_service import is_supabase_configured
from utils.security import (
    AUTH_MAX_REQUESTS_PER_HOUR,
    AUTH_MAX_REQUESTS_PER_MINUTE,
    check_rate_limit,
)
from utils.validators import validate_email, validate_registration_form


def _check_auth_rate_limit(email: str) -> str | None:
    """Enforce session-scoped and hashed-email process-shared auth rate limits."""
    session_err = check_rate_limit(
        st.session_state,
        bucket_key="_qm_auth_rate_times",
        max_per_minute=AUTH_MAX_REQUESTS_PER_MINUTE,
        max_per_hour=AUTH_MAX_REQUESTS_PER_HOUR,
        label="authentication",
    )
    if session_err:
        return session_err
    normalized = (email or "").strip().lower()
    if normalized:
        email_hash = hashlib.sha256(normalized.encode("utf-8")).hexdigest()[:24]
        return check_rate_limit(
            bucket_key="auth_email",
            user_id=email_hash,
            max_per_minute=AUTH_MAX_REQUESTS_PER_MINUTE,
            max_per_hour=AUTH_MAX_REQUESTS_PER_HOUR,
            label="authentication",
        )
    return None


def _set_authenticated_user(auth_data: dict) -> None:
    st.session_state["auth_user"] = auth_data
    st.session_state["current_page"] = "dashboard"
    st.session_state["public_view"] = "landing"
    st.session_state.pop("_user_databases", None)
    st.session_state.pop("_db_bytes_cache", None)
    st.session_state.pop("active_database_id", None)
    if auth_data.get("refresh_token"):
        queue_session_cookie_save(str(auth_data["refresh_token"]))
    st.rerun()


def render_auth_page(mode: str = "login") -> None:
    """Render Login, Registration, or Forgot Password screens."""
    st.markdown(
        """
        <style>
            [data-testid="stSidebar"] { display: none !important; }
            [data-testid="stSidebarCollapsedControl"],
            [data-testid="stExpandSidebarButton"] { display: none !important; }
        </style>
        """,
        unsafe_allow_html=True,
    )

    top_l, _, top_r = st.columns([3.0, 2.0, 1.4], vertical_alignment="center")
    with top_l:
        st.markdown(render_brand_html(compact=False), unsafe_allow_html=True)
    with top_r:
        if st.button("← Back to Home", key="auth_back_home", use_container_width=True):
            st.session_state["public_view"] = "landing"
            st.rerun()

    st.markdown("<div style='height:1.4rem;'></div>", unsafe_allow_html=True)

    _, center, _ = st.columns([1.0, 1.35, 1.0])
    with center:
        if not is_supabase_configured():
            render_config_warning()

        if mode == "signup":
            _render_signup_card()
        elif mode == "forgot":
            _render_forgot_password_card()
        else:
            _render_login_card()

    st.markdown(render_footer_html(), unsafe_allow_html=True)


def _render_login_card() -> None:
    full_logo = render_full_logo_html(variant="auth")
    st.markdown(
        f"""
        <div class="qm-auth-header">
            {full_logo}
            <h2>Sign in to QueryMind AI</h2>
            <p>Access your private databases, query workspace, and personal history.</p>
        </div>
        """,
        unsafe_allow_html=True,
    )

    with st.container(border=True):
        with st.form("login_form", clear_on_submit=False):
            email = st.text_input("Email Address", placeholder="you@example.com")
            password = st.text_input("Password", type="password", placeholder="Enter your password")
            submitted = st.form_submit_button("Login", type="primary", use_container_width=True)

            if submitted:
                ok_email, err_email = validate_email(email)
                if not ok_email:
                    st.error(err_email)
                elif not password:
                    st.error("Please enter your password.")
                else:
                    auth_limit = _check_auth_rate_limit(email)
                    if auth_limit:
                        st.warning(auth_limit)
                    else:
                        with st.spinner("Signing you in..."):
                            ok, msg, auth_data = login_user(email, password)
                        if ok and auth_data:
                            _set_authenticated_user(auth_data)
                        else:
                            st.error(msg)

        c1, c2 = st.columns(2)
        with c1:
            if st.button("Forgot Password?", key="btn_go_forgot", use_container_width=True):
                st.session_state["public_view"] = "forgot"
                st.rerun()
        with c2:
            if st.button("Create Account", key="btn_go_signup", use_container_width=True):
                st.session_state["public_view"] = "signup"
                st.rerun()


def _render_signup_card() -> None:
    full_logo = render_full_logo_html(variant="auth")
    st.markdown(
        f"""
        <div class="qm-auth-header">
            {full_logo}
            <h2>Create your account</h2>
            <p>Start uploading databases and querying with AI in minutes.</p>
        </div>
        """,
        unsafe_allow_html=True,
    )

    with st.container(border=True):
        with st.form("signup_form", clear_on_submit=False):
            full_name = st.text_input("Full Name", placeholder="Enter your full name")
            email = st.text_input("Email Address", placeholder="you@example.com")
            password = st.text_input(
                "Password",
                type="password",
                placeholder="At least 8 characters",
            )
            confirm_password = st.text_input(
                "Confirm Password",
                type="password",
                placeholder="Re-enter your password",
            )
            submitted = st.form_submit_button(
                "Create Account",
                type="primary",
                use_container_width=True,
            )

            if submitted:
                valid, err_msg = validate_registration_form(
                    full_name, email, password, confirm_password
                )
                if not valid:
                    st.error(err_msg)
                else:
                    auth_limit = _check_auth_rate_limit(email)
                    if auth_limit:
                        st.warning(auth_limit)
                    else:
                        with st.spinner("Creating your workspace..."):
                            ok, msg, auth_data = register_user(full_name, email, password)
                        if ok and auth_data:
                            st.success(msg)
                            _set_authenticated_user(auth_data)
                        elif ok:
                            st.success(msg)
                        else:
                            st.error(msg)

        st.markdown(
            "<div style='text-align:center; font-size:0.85rem; color:#94A3B8; margin:0.4rem 0;'>Already have an account?</div>",
            unsafe_allow_html=True,
        )
        if st.button("Back to Login", key="btn_go_login_from_signup", use_container_width=True):
            st.session_state["public_view"] = "login"
            st.rerun()


def _render_forgot_password_card() -> None:
    full_logo = render_full_logo_html(variant="auth")
    st.markdown(
        f"""
        <div class="qm-auth-header">
            {full_logo}
            <h2>Reset your password</h2>
            <p>Enter your account email and we will send a password reset link.</p>
        </div>
        """,
        unsafe_allow_html=True,
    )

    with st.container(border=True):
        with st.form("forgot_form", clear_on_submit=False):
            email = st.text_input("Email Address", placeholder="you@example.com")
            submitted = st.form_submit_button(
                "Send Reset Link",
                type="primary",
                use_container_width=True,
            )

            if submitted:
                ok_email, err_email = validate_email(email)
                if not ok_email:
                    st.error(err_email)
                else:
                    auth_limit = _check_auth_rate_limit(email)
                    if auth_limit:
                        st.warning(auth_limit)
                    else:
                        with st.spinner("Sending reset link..."):
                            ok, msg = send_password_reset(email)
                        if ok:
                            st.success(msg)
                        else:
                            st.error(msg)

        if st.button("Back to Login", key="btn_go_login_from_forgot", use_container_width=True):
            st.session_state["public_view"] = "login"
            st.rerun()
