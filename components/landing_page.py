"""Professional public SaaS landing page for QueryMind AI."""

from __future__ import annotations

import streamlit as st

from components.ui_components import (
    render_brand_html,
    render_footer_html,
    render_full_logo_html,
)

FEATURES = [
    (
        "🤖",
        "AI SQL Generation",
        "Intelligent multi-model AI engine with automatic reliability fallback converts plain English into accurate SQLite SQL.",
    ),
    (
        "💬",
        "Natural Language Querying",
        "Skip manual joins and complex syntax. Ask business questions naturally and receive both SQL and plain-English explanations.",
    ),
    (
        "🗄️",
        "SQLite & CSV Upload",
        "Upload .db, .sqlite, .sqlite3 databases or bundle multiple .csv datasets into queryable relational SQL tables in seconds.",
    ),
    (
        "🧩",
        "Dynamic Schema Detection",
        "Automatically inspects tables, columns, data types, primary keys, foreign keys, relationships, and live row counts.",
    ),
    (
        "📊",
        "Interactive Query Results",
        "Explore results in sortable tables, visualize trends instantly with Plotly charts, copy SQL, and export clean CSV files.",
    ),
    (
        "🕘",
        "Personal Query History",
        "Every query is persisted to your private PostgreSQL history with search, filtering, snapshots, and one-click reuse.",
    ),
    (
        "✨",
        "AI-Powered Data Insights",
        "Generate executive summaries, statistical patterns, and suggested follow-up questions directly from your dataset metrics.",
    ),
    (
        "🛡️",
        "Secure Individual Workspaces",
        "Protected by Supabase Authentication, Row Level Security, private storage paths, and read-only AST-validated SQL execution.",
    ),
]

STEPS = [
    (
        "STEP 01",
        "Create your account",
        "Sign up securely with Supabase Auth to unlock your own private, persistent analytics workspace.",
    ),
    (
        "STEP 02",
        "Upload your database",
        "Drop in any SQLite file or one or more CSV files. We validate integrity and store them privately in Supabase Storage.",
    ),
    (
        "STEP 03",
        "Ask in natural language",
        "Type questions in plain English using your database's real tables and columns—no guesswork or hardcoded schemas.",
    ),
    (
        "STEP 04",
        "Get SQL, results & insights",
        "Inspect the generated SQL, verify safe read-only execution, explore charts, export CSVs, and revisit history anytime.",
    ),
]


def _go_to_auth(mode: str) -> None:
    st.session_state["public_view"] = mode
    st.rerun()


def render_landing_page() -> None:
    """Render the public QueryMind AI marketing & onboarding landing page."""
    # Hide sidebar completely on public landing page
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

    # A. Navigation Bar
    nav_brand, nav_home, nav_feat, nav_about, nav_login, nav_signup = st.columns(
        [3.2, 0.9, 1.0, 0.9, 1.0, 1.5],
        vertical_alignment="center",
    )
    with nav_brand:
        st.markdown(render_brand_html(compact=False), unsafe_allow_html=True)
    with nav_home:
        st.markdown(
            '<a href="#home" style="color:#CBD5E1;text-decoration:none;font-weight:600;font-size:0.9rem;">Home</a>',
            unsafe_allow_html=True,
        )
    with nav_feat:
        st.markdown(
            '<a href="#features" style="color:#CBD5E1;text-decoration:none;font-weight:600;font-size:0.9rem;">Features</a>',
            unsafe_allow_html=True,
        )
    with nav_about:
        st.markdown(
            '<a href="#about" style="color:#CBD5E1;text-decoration:none;font-weight:600;font-size:0.9rem;">About</a>',
            unsafe_allow_html=True,
        )
    with nav_login:
        if st.button("Login", key="lp_nav_login", use_container_width=True):
            _go_to_auth("login")
    with nav_signup:
        if st.button("Get Started", key="lp_nav_signup", type="primary", use_container_width=True):
            _go_to_auth("signup")

    st.markdown('<div class="qm-divider"></div>', unsafe_allow_html=True)

    # B. Hero Section
    st.markdown('<div id="home"></div>', unsafe_allow_html=True)
    hero_left, hero_right = st.columns([1.22, 0.95], gap="large", vertical_alignment="center")

    with hero_left:
        full_logo = render_full_logo_html(variant="hero")
        st.markdown(
            f"""
            {full_logo}
            <h1 class="qm-hero-title">
                Your Data. Your Questions.<br>
                <span class="qm-hero-gradient">Intelligent Answers.</span>
            </h1>
            <p class="qm-hero-desc">
                Turn natural language into powerful SQL queries. Upload your database,
                ask questions and discover meaningful insights with AI.
            </p>
            """,
            unsafe_allow_html=True,
        )
        cta1, cta2, _ = st.columns([1.3, 1.35, 1.4])
        with cta1:
            if st.button("Get Started Free →", key="lp_hero_start", type="primary", use_container_width=True):
                _go_to_auth("signup")
        with cta2:
            st.markdown(
                """
                <a href="#features" style="
                    display:inline-flex; align-items:center; justify-content:center;
                    width:100%; padding:0.58rem 1rem; border-radius:10px;
                    background:rgba(15,23,42,0.8); border:1px solid rgba(148,163,184,0.28);
                    color:#F1F5F9; text-decoration:none; font-weight:600; font-size:0.9rem;">
                    Explore Features ↓
                </a>
                """,
                unsafe_allow_html=True,
            )

        st.markdown(
            """
            <div style="display:flex; flex-wrap:wrap; gap:18px; margin-top:1.5rem; font-size:0.82rem; color:#94A3B8;">
                <span>🔒 Read-only SQLGlot validation</span>
                <span>🗄️ SQLite &amp; multi-CSV support</span>
                <span>☁️ Persistent cloud workspaces</span>
            </div>
            """,
            unsafe_allow_html=True,
        )

    with hero_right:
        st.markdown(
            """
            <div class="qm-preview-card">
                <div class="qm-preview-dots">
                    <span style="background:#EF4444;"></span>
                    <span style="background:#F59E0B;"></span>
                    <span style="background:#10B981;"></span>
                </div>
                <div style="font-size:0.72rem; color:#64748B; text-transform:uppercase;
                            letter-spacing:0.12em; font-weight:700; margin-bottom:6px;">
                    Natural Language Input
                </div>
                <div class="qm-preview-prompt">
                    “Find the top 3 regions by total revenue this quarter.”
                </div>
                <div style="display:flex; justify-content:space-between; align-items:center; margin-bottom:6px;">
                    <span style="font-size:0.72rem; color:#64748B; text-transform:uppercase;
                                 letter-spacing:0.12em; font-weight:700;">Generated Read-Only SQL</span>
                    <span class="qm-badge qm-badge-success">VALIDATED</span>
                </div>
                <div class="qm-preview-sql">SELECT region, ROUND(SUM(revenue), 2) AS total_revenue
FROM sales_records
GROUP BY region
ORDER BY total_revenue DESC
LIMIT 3;</div>
                <div style="font-size:0.72rem; color:#64748B; text-transform:uppercase;
                            letter-spacing:0.12em; font-weight:700; margin:10px 0 6px 0;">
                    Instant Result Preview
                </div>
                <div class="qm-preview-row"><span>North America</span><strong style="color:#38BDF8;">184,250.00</strong></div>
                <div class="qm-preview-row"><span>Europe</span><strong style="color:#38BDF8;">142,890.50</strong></div>
                <div class="qm-preview-row" style="border-bottom:none;"><span>Asia Pacific</span><strong style="color:#38BDF8;">119,430.00</strong></div>
            </div>
            """,
            unsafe_allow_html=True,
        )

    # C. Features Section
    st.markdown(
        """
        <div id="features" class="qm-section-header">
            <span class="qm-eyebrow">Platform Capabilities</span>
            <h2>Everything you need to talk to your data</h2>
            <p>Built as a secure, multi-user SaaS analytics platform—from instant schema discovery to persistent personal query history.</p>
        </div>
        """,
        unsafe_allow_html=True,
    )

    for row_start in range(0, len(FEATURES), 4):
        cols = st.columns(4, gap="medium")
        for idx, col in enumerate(cols):
            icon, title, desc = FEATURES[row_start + idx]
            with col:
                st.markdown(
                    f"""
                    <div class="qm-feature-card">
                        <div class="qm-feature-icon">{icon}</div>
                        <h4>{title}</h4>
                        <p>{desc}</p>
                    </div>
                    """,
                    unsafe_allow_html=True,
                )

    # D. How It Works
    st.markdown(
        """
        <div id="how-it-works" class="qm-section-header">
            <span class="qm-eyebrow">Simple Workflow</span>
            <h2>From raw database to answers in four steps</h2>
            <p>No local database setup, no boilerplate SQL, and no shared global workspaces.</p>
        </div>
        """,
        unsafe_allow_html=True,
    )

    step_cols = st.columns(4, gap="medium")
    for col, (num, title, desc) in zip(step_cols, STEPS):
        with col:
            st.markdown(
                f"""
                <div class="qm-step-card">
                    <div class="qm-step-num">{num}</div>
                    <h4>{title}</h4>
                    <p>{desc}</p>
                </div>
                """,
                unsafe_allow_html=True,
            )

    # E. About Section
    st.markdown('<div id="about" style="height:24px;"></div>', unsafe_allow_html=True)
    st.markdown(
        """
        <div class="qm-about-box">
            <div style="display:flex; flex-wrap:wrap; gap:2rem; align-items:center;">
                <div style="flex:1.4; min-width:260px;">
                    <span class="qm-eyebrow" style="margin-bottom:0.8rem;">About QueryMind AI</span>
                    <h2 style="color:#F8FAFC; font-weight:800; letter-spacing:-0.025em; margin:0 0 0.7rem 0;">
                        Built for clarity, speed, and strict data isolation.
                    </h2>
                    <p style="color:#CBD5E1; font-size:0.96rem; line-height:1.7; margin:0;">
                        QueryMind AI empowers analysts, students, founders, and developers to explore
                        relational databases and CSV datasets without memorizing complex SQL syntax.
                        Every user receives an isolated cloud workspace backed by Supabase Authentication,
                        Row Level Security, private storage, and multi-layer SQL safety verification.
                    </p>
                </div>
                <div style="flex:0.85; min-width:220px; display:grid; grid-template-columns:1fr 1fr; gap:12px;">
                    <div class="qm-glass-card" style="padding:1rem;">
                        <div style="font-size:1.5rem; font-weight:800; color:#38BDF8;">3</div>
                        <div style="font-size:0.8rem; color:#94A3B8;">AI Providers with Fallback</div>
                    </div>
                    <div class="qm-glass-card" style="padding:1rem;">
                        <div style="font-size:1.5rem; font-weight:800; color:#34D399;">100%</div>
                        <div style="font-size:0.8rem; color:#94A3B8;">Read-Only SQL Guard</div>
                    </div>
                    <div class="qm-glass-card" style="padding:1rem;">
                        <div style="font-size:1.5rem; font-weight:800; color:#A78BFA;">RLS</div>
                        <div style="font-size:0.8rem; color:#94A3B8;">Per-User Data Isolation</div>
                    </div>
                    <div class="qm-glass-card" style="padding:1rem;">
                        <div style="font-size:1.5rem; font-weight:800; color:#22D3EE;">CSV+DB</div>
                        <div style="font-size:0.8rem; color:#94A3B8;">Instant SQLite Support</div>
                    </div>
                </div>
            </div>
        </div>
        """,
        unsafe_allow_html=True,
    )

    st.markdown("<div style='height:1.6rem;'></div>", unsafe_allow_html=True)
    _, cta_mid, _ = st.columns([1.4, 1.2, 1.4])
    with cta_mid:
        if st.button("Launch Your Workspace →", key="lp_bottom_cta", type="primary", use_container_width=True):
            _go_to_auth("signup")

    # F. Footer
    st.markdown(render_footer_html(), unsafe_allow_html=True)
