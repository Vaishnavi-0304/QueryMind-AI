"""Shared UI components, styling loader, and active-database selector for QueryMind AI."""

from __future__ import annotations

import base64
import html
import re
from functools import lru_cache
from pathlib import Path
from typing import Any, Dict, List, Tuple

import streamlit as st

from services.database_service import list_user_databases
from utils.helpers import get_display_name, pluralize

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
    """Return consistent HTML markup using the compact local circular QueryMind AI logo."""
    logo_uri = _load_image_data_uri(str(LOGO_SYMBOL_PATH))
    if logo_uri:
        icon_html = f'<img src="{logo_uri}" alt="QueryMind AI" class="qm-logo-symbol" />'
    else:
        icon_html = '<div class="qm-brand-title" style="width:46px;text-align:center;">Q</div>'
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
    """Return HTML markup for the complete circular QueryMind AI logo (with name & tagline)."""
    full_uri = _load_image_data_uri(str(LOGO_FULL_PATH))
    if not full_uri:
        return render_brand_html(compact=False)
    css_class = "qm-logo-full qm-logo-full-auth" if variant == "auth" else "qm-logo-full qm-logo-full-hero"
    return f'<img src="{full_uri}" alt="QueryMind AI — ASK. QUERY. DISCOVER." class="{css_class}" />'


def render_page_header(title: str, subtitle: str, user: Dict[str, Any] | None = None) -> None:
    """Render the consistent top application bar with title, subtitle, and user pill."""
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


# Session-state keys that belong strictly to the currently active database.
# Never include user-wide state (auth_user, _user_databases, query history, etc.).
DATABASE_SCOPED_STATE_KEYS = (
    "ws_last_result",
    "ws_sql_editor",
    "ws_question_input",
    "_pending_ws_question",
    "ws_quick_reuse",
    "ws_chart_type",
    "ws_chart_x",
    "ws_chart_y",
    "schema_search",
    "ins_table_selector",
    "ins_chart_type",
    "ins_x",
    "ins_y",
    "ins_y_empty",
    "ins_agg",
)

DATABASE_SCOPED_STATE_PREFIXES = (
    "ws_chart_",
    "ws_download_csv_",
    "ws_fullscreen_",
    "ws_ex_",
    "er_show_inferred_",
    "ins_table_selector_",
    "ins_chart_type_",
    "ins_x_",
    "ins_y_",
    "ins_y_empty_",
    "ins_agg_",
    "ins_ask_",
    "_ai_insights_",
)

DB_SELECTOR_WIDGET_KEYS = (
    "ws_db_selector",
    "schema_db_selector",
    "ins_db_selector",
)


def result_matches_database(result: Dict[str, Any] | None, database_id: str | None) -> bool:
    """Strictly verify a result/export payload carries a non-empty database_id matching the active DB."""
    if not isinstance(result, dict) or not database_id:
        return False
    res_db_id = result.get("database_id")
    if res_db_id is None or str(res_db_id).strip() == "":
        return False
    return str(res_db_id) == str(database_id)


def build_export_filename(database_name: str, suffix: str = "results", ext: str = "csv") -> str:
    """Build a safe, database-specific export filename."""
    slug = re.sub(r"[^a-zA-Z0-9_-]+", "_", str(database_name or "querymind")).strip("_").lower()
    if not slug:
        slug = "querymind"
    clean_ext = ext.lstrip(".") or "csv"
    clean_suffix = re.sub(r"[^a-zA-Z0-9_-]+", "_", str(suffix or "")).strip("_").lower()
    base = f"{slug[:48]}_{clean_suffix}" if clean_suffix else slug[:48]
    return f"{base}.{clean_ext}"


def clear_database_scoped_state(clear_selectors: bool = False) -> None:
    """Clear all database-specific UI/query/chart/export state without touching user-wide state."""
    for key in DATABASE_SCOPED_STATE_KEYS:
        st.session_state.pop(key, None)
    for key in list(st.session_state.keys()):
        if isinstance(key, str) and key.startswith(DATABASE_SCOPED_STATE_PREFIXES):
            st.session_state.pop(key, None)
    if clear_selectors:
        for key in DB_SELECTOR_WIDGET_KEYS:
            st.session_state.pop(key, None)


def set_active_database(database_id: str | None, *, clear_selectors: bool = True) -> bool:
    """
    Set the active database and clear stale state from the previous database
    whenever the selected database actually changes. Returns True if changed.
    """
    prev_id = st.session_state.get("_last_active_database_id")
    if prev_id is None:
        prev_id = st.session_state.get("active_database_id")

    new_norm = str(database_id) if database_id is not None else None
    prev_norm = str(prev_id) if prev_id is not None else None
    changed = prev_norm != new_norm

    st.session_state["active_database_id"] = database_id
    st.session_state["_last_active_database_id"] = database_id

    if changed and prev_norm is not None:
        clear_database_scoped_state(clear_selectors=clear_selectors)
    elif changed and clear_selectors:
        for key in DB_SELECTOR_WIDGET_KEYS:
            st.session_state.pop(key, None)
    return changed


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
            set_active_database(dbs[0]["id"] if dbs else None, clear_selectors=True)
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
    if current_id is None or str(current_id) not in id_to_db:
        current_id = ids[0]
        set_active_database(current_id, clear_selectors=True)
    else:
        current_id = str(current_id)

    def _format_db(db_id: str) -> str:
        d = id_to_db[db_id]
        kind = str(d.get("file_type", "sqlite")).upper()
        tbls = int(d.get("table_count") or 0)
        return f"{d.get('database_name', 'Untitled')}  ({kind} · {pluralize(tbls, 'table')})"

    # Keep widget value aligned with active_database_id when switched from another page
    if key in st.session_state and str(st.session_state[key]) != current_id:
        st.session_state.pop(key, None)

    selected_id = st.selectbox(
        label,
        options=ids,
        index=ids.index(current_id),
        format_func=_format_db,
        key=key,
    )
    prev_id = st.session_state.get("_last_active_database_id")
    if prev_id is not None and str(prev_id) != str(selected_id):
        # Clear all stale state from the previous database without deleting the active widget key
        clear_database_scoped_state(clear_selectors=False)
        for other_key in DB_SELECTOR_WIDGET_KEYS:
            if other_key != key:
                st.session_state.pop(other_key, None)

    st.session_state["active_database_id"] = selected_id
    st.session_state["_last_active_database_id"] = selected_id
    return id_to_db[str(selected_id)]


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
            <div class="qm-footer-links">
                <a href="?page=privacy" target="_self">Privacy Policy</a>
                <a href="?page=terms" target="_self">Terms of Service</a>
            </div>
        </div>
        <div style="text-align:right;">
            <div>© 2026 QueryMind AI. All rights reserved.</div>
            <div style="font-size:0.78rem; color:#64748B; margin-top:2px;">
                Read-only SQL execution · Per-user encrypted workspaces
            </div>
        </div>
    </div>
    """
