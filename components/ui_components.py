"""Shared UI components, styling loader, and active-database selector for QueryMind AI."""

from __future__ import annotations

import base64
import html
from functools import lru_cache
from pathlib import Path
from typing import Any, Dict, List, Tuple

import streamlit as st

from services.database_service import list_user_databases
from utils.helpers import get_display_name

ASSETS_DIR = Path(__file__).resolve().parent.parent / "assets"
LOGO_SYMBOL_PATH = ASSETS_DIR / "logo.png"
LOGO_FULL_PATH = ASSETS_DIR / "logo_full.png"
FAVICON_PATH = ASSETS_DIR / "favicon.png"
STYLE_PATH = ASSETS_DIR / "style.css"


@lru_cache(maxsize=4)
def _load_image_data_uri(path_str: str) -> str:
    """Read a local image asset once and return a base64 PNG data URI."""
    path = Path(path_str)
    if not path.exists():
        return ""
    encoded = base64.b64encode(path.read_bytes()).decode("ascii")
    return f"data:image/png;base64,{encoded}"


def inject_css() -> None:
    """Load the custom QueryMind AI stylesheet once per rerun."""
    if STYLE_PATH.exists():
        css = STYLE_PATH.read_text(encoding="utf-8")
        st.markdown(f"<style>{css}</style>", unsafe_allow_html=True)


def render_brand_html(compact: bool = False) -> str:
    """Return consistent HTML markup using the compact local symbol-only QueryMind AI logo."""
    logo_uri = _load_image_data_uri(str(LOGO_SYMBOL_PATH))
    if logo_uri:
        icon_html = f'<img src="{logo_uri}" alt="QueryMind AI" class="qm-logo-symbol" />'
    else:
        icon_html = '<div class="qm-brand-title" style="width:42px;text-align:center;">Q</div>'
    tagline_html = "" if compact else '<div class="qm-brand-tagline">ASK. QUERY. DISCOVER.</div>'
    return (
        '<div class="qm-brand-row">'
        f"{icon_html}"
        "<div>"
        '<div class="qm-brand-title">QueryMind <span>AI</span></div>'
        f"{tagline_html}"
        "</div>"
        "</div>"
    )


def render_full_logo_html(variant: str = "hero") -> str:
    """Return HTML markup for the full local QueryMind AI logo with preserved aspect ratio."""
    full_uri = _load_image_data_uri(str(LOGO_FULL_PATH))
    if not full_uri:
        return render_brand_html(compact=False)
    css_class = "qm-logo-full qm-logo-full-auth" if variant == "auth" else "qm-logo-full qm-logo-full-hero"
    return f'<img src="{full_uri}" alt="QueryMind AI" class="{css_class}" />'


def render_page_header(title: str, subtitle: str, user: Dict[str, Any] | None = None) -> None:
    """Render the consistent top application bar with user identity pill."""
    safe_title = html.escape(title)
    safe_subtitle = html.escape(subtitle)
    user_pill = ""
    if user:
        display = html.escape(get_display_name(user))
        email = html.escape(str(user.get("email", "")))
        user_pill = (
            '<div class="qm-user-pill" title="' + email + '">'
            '<span class="qm-dot-live"></span>'
            f"<span>{display}</span>"
            "</div>"
        )

    st.markdown(
        f"""
        <div class="qm-topbar">
            <div>
                <h1 class="qm-page-title">{safe_title}</h1>
                <p class="qm-page-subtitle">{safe_subtitle}</p>
            </div>
            {user_pill}
        </div>
        """,
        unsafe_allow_html=True,
    )


def render_metric_card(label: str, value: str | int, subtitle: str = "") -> None:
    """Render a sleek glassmorphic KPI metric card."""
    safe_label = html.escape(str(label))
    safe_value = html.escape(str(value))
    safe_sub = html.escape(str(subtitle))
    sub_html = f'<div class="qm-metric-sub">{safe_sub}</div>' if safe_sub else ""
    st.markdown(
        f"""
        <div class="qm-metric-card">
            <div class="qm-metric-label">{safe_label}</div>
            <div class="qm-metric-value">{safe_value}</div>
            {sub_html}
        </div>
        """,
        unsafe_allow_html=True,
    )


def render_empty_state(icon: str, title: str, description: str) -> None:
    """Render a helpful empty state card."""
    st.markdown(
        f"""
        <div class="qm-empty-state">
            <div class="qm-empty-icon">{icon}</div>
            <h4>{html.escape(title)}</h4>
            <p>{html.escape(description)}</p>
        </div>
        """,
        unsafe_allow_html=True,
    )


def render_status_badge(status: str) -> str:
    """Return an HTML badge representing query execution status."""
    s = (status or "").lower()
    if s == "success":
        return '<span class="qm-badge qm-badge-success">SUCCESS</span>'
    if s == "no_sql":
        return '<span class="qm-badge qm-badge-info">INFO</span>'
    return '<span class="qm-badge qm-badge-error">ERROR</span>'


def render_provider_badge(provider: str) -> str:
    """Return an HTML badge for the AI provider that answered."""
    if not provider:
        return ""
    return f'<span class="qm-badge qm-badge-purple">{html.escape(provider)}</span>'


def render_config_warning(message: str | None = None) -> None:
    """Show a clean, honest configuration notice when Supabase secrets are missing."""
    body = message or (
        "Supabase credentials are not configured yet. Add `SUPABASE_URL` and "
        "`SUPABASE_ANON_KEY` to `.streamlit/secrets.toml` (local) or Streamlit "
        "Community Cloud Secrets to enable live authentication, database storage, "
        "and personal query history."
    )
    st.warning(f"**Configuration Required:** {body}", icon="⚙️")


def get_session_auth() -> Dict[str, Any] | None:
    """Return the authenticated user dict from Streamlit session state."""
    return st.session_state.get("auth_user")


def get_db_bytes_cache() -> Dict[str, bytes]:
    """Return the bounded per-session in-memory database byte cache."""
    cache = st.session_state.get("_db_bytes_cache")
    if not isinstance(cache, dict):
        cache = {}
        st.session_state["_db_bytes_cache"] = cache
    return cache


def load_user_databases_cached(auth_user: Dict[str, Any], force_refresh: bool = False) -> Tuple[bool, str, List[Dict[str, Any]]]:
    """Load the authenticated user's database list with optional session refresh."""
    if not force_refresh and isinstance(st.session_state.get("_user_databases"), list):
        return True, "", st.session_state["_user_databases"]

    ok, err, dbs = list_user_databases(auth_user["access_token"], auth_user["user_id"])
    if ok:
        st.session_state["_user_databases"] = dbs
        active_id = st.session_state.get("active_database_id")
        valid_ids = {d["id"] for d in dbs}
        if active_id not in valid_ids:
            st.session_state["active_database_id"] = dbs[0]["id"] if dbs else None
    return ok, err, dbs


def render_active_db_selector(
    databases: List[Dict[str, Any]],
    key: str = "active_db_selector",
    label: str = "Active Database",
) -> Dict[str, Any] | None:
    """Render a consistent dropdown to pick one of the authenticated user's databases."""
    if not databases:
        return None

    id_to_db = {str(d["id"]): d for d in databases}
    ids = list(id_to_db.keys())

    current_id = st.session_state.get("active_database_id")
    if current_id not in id_to_db:
        current_id = ids[0]
        st.session_state["active_database_id"] = current_id

    def _format_db(db_id: str) -> str:
        d = id_to_db[db_id]
        kind = str(d.get("file_type", "sqlite")).upper()
        tbls = int(d.get("table_count") or 0)
        return f"{d.get('database_name', 'Untitled')}  ({kind} · {tbls} tables)"

    selected_id = st.selectbox(
        label,
        options=ids,
        index=ids.index(current_id),
        format_func=_format_db,
        key=key,
    )
    st.session_state["active_database_id"] = selected_id
    return id_to_db[selected_id]


def render_footer_html() -> str:
    """Return consistent QueryMind AI SaaS footer markup."""
    logo_uri = _load_image_data_uri(str(LOGO_SYMBOL_PATH))
    icon_html = (
        f'<img src="{logo_uri}" alt="QueryMind AI" class="qm-logo-symbol-sm" />'
        if logo_uri
        else ""
    )
    return f"""
    <div class="qm-footer">
        <div>
            <div style="display:flex; align-items:center; gap:9px; margin-bottom:5px;">
                {icon_html}
                <span style="font-weight:800; color:#F8FAFC; font-size:1.05rem;">
                    QueryMind <span style="color:#22D3EE;">AI</span>
                </span>
            </div>
            <div>ASK. QUERY. DISCOVER. · AI-Powered SQL &amp; Data Analytics Platform.</div>
        </div>
        <div style="text-align:right;">
            <div>© 2026 QueryMind AI. All rights reserved.</div>
            <div style="font-size:0.78rem; color:#64748B; margin-top:2px;">
                Read-only SQL execution · Per-user encrypted workspaces
            </div>
        </div>
    </div>
    """
