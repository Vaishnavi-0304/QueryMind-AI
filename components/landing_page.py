"""Redesigned public SaaS landing page for QueryMind AI."""

from __future__ import annotations

import streamlit as st

from components.ui_components import (
    _load_image_data_uri,
    LOGO_SYMBOL_PATH,
    render_brand_html,
    render_footer_html,
    render_full_logo_html,
)

FEATURES = [
    (
        "🤖",
        "AI-Powered SQL Generation",
        "Turn everyday English questions into validated, read-only SQLite SQL with clear plain-English explanations.",
    ),
    (
        "🗄️",
        "Multiple Database Support",
        "Upload .db, .sqlite, and .sqlite3 databases or bundle multiple .csv datasets into queryable relational SQL tables.",
    ),
    (
        "📊",
        "Interactive Data Visualization",
        "Explore query results in clean tables, full-screen views, CSV exports, and smart Plotly charts tailored to your data.",
    ),
    (
        "🕘",
        "Query History",
        "Save every query in your private history with search, filters, snapshots, favourites, pinned queries, and one-click reuse.",
    ),
    (
        "🧩",
        "Schema Exploration",
        "Inspect tables, columns, data types, keys, live row counts, and interactive zoomable entity-relationship diagrams.",
    ),
    (
        "🛡️",
        "Secure User Accounts",
        "Isolated per-user workspaces powered by Supabase Auth, Row Level Security, private storage, and encrypted sessions.",
    ),
]

STEPS = [
    (
        "1",
        "Upload Database",
        "Sign in and upload your SQLite database or CSV datasets with live column, type, and sample-row preview.",
    ),
    (
        "2",
        "Ask Questions in Natural Language",
        "Choose a database and ask questions naturally—or pick smart suggestions grounded in your actual schema.",
    ),
    (
        "3",
        "Generate and Execute SQL",
        "Review syntax-highlighted SQL, format or edit if you like, and run safely inside our read-only SQL shield.",
    ),
    (
        "4",
        "Explore Results and Charts",
        "Inspect full-screen tables, view recommended Plotly charts, export CSVs, and pin favourite queries.",
    ),
]


def _go_to_auth(mode: str) -> None:
    auth_user = st.session_state.get("auth_user")

    if isinstance(auth_user, dict) and auth_user.get("access_token"):
        st.session_state["current_page"] = "dashboard"
        st.session_state.pop("_show_landing_after_restore", None)
    else:
        st.session_state["public_view"] = mode

    st.rerun()


def render_landing_page() -> None:
    """Render the redesigned public QueryMind AI SaaS landing page."""
    # Hide Streamlit sidebar strictly on public landing page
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

    # 1. Navigation Bar
    nav_brand, nav_links, nav_login, nav_signup = st.columns(
        [2.7, 3.0, 0.95, 1.35],
        vertical_alignment="center",
    )
    with nav_brand:
        st.markdown(render_brand_html(compact=False), unsafe_allow_html=True)
    with nav_links:
        st.markdown(
            """
            <nav class="qm-lp-nav-links" aria-label="Landing navigation">
                <a href="#home">Home</a>
                <a href="#features">Features</a>
                <a href="#how-it-works">How It Works</a>
                <a href="#about">About</a>
            </nav>
            """,
            unsafe_allow_html=True,
        )
    with nav_login:
        if st.button("Login", key="lp_nav_login", use_container_width=True):
            _go_to_auth("login")
    with nav_signup:
        if st.button("Get Started", key="lp_nav_signup", type="primary", use_container_width=True):
            _go_to_auth("signup")

    st.markdown("<div id='home' style='height:0.6rem;'></div>", unsafe_allow_html=True)

    # 2. Hero Section inside subtle animated cyan/purple dark-navy frame
    st.markdown('<div class="qm-lp-bg-aura">', unsafe_allow_html=True)
    hero_left, hero_right = st.columns([1.18, 0.98], gap="large", vertical_alignment="center")

    with hero_left:
        full_logo = render_full_logo_html(variant="hero")
        st.markdown(
            f"""
            {full_logo}
            <div class="qm-eyebrow" style="margin-bottom:0.75rem;">ASK. QUERY. DISCOVER.</div>
            <h1 class="qm-lp-hero-title">
                Your Data. Your Questions.<br>
                <span class="qm-lp-hero-accent">Instant SQL.</span>
            </h1>
            <p class="qm-lp-hero-desc">
                Ask questions in plain English and let QueryMind AI translate them into safe,
                read-only SQL—grounded directly in your own SQLite databases and CSV datasets.
            </p>
            """,
            unsafe_allow_html=True,
        )
        cta1, cta2, _ = st.columns([1.3, 1.35, 1.0])
        with cta1:
            if st.button("Get Started →", key="lp_hero_start", type="primary", use_container_width=True):
                _go_to_auth("signup")
        with cta2:
            st.markdown(
                """
                <a href="#features" style="
                    display:inline-flex; align-items:center; justify-content:center;
                    width:100%; padding:0.56rem 1rem; border-radius:10px;
                    background:rgba(15,23,42,0.86); border:1px solid rgba(56,189,248,0.34);
                    color:#F1F5F9; text-decoration:none; font-weight:600; font-size:0.9rem;">
                    Explore Features ↓
                </a>
                """,
                unsafe_allow_html=True,
            )

        st.markdown(
            """
            <div class="qm-lp-trust-row">
                <span>🔒 Read-only SQL shield</span>
                <span>🗄️ SQLite &amp; CSV uploads</span>
                <span>📊 Built-in Plotly charts</span>
                <span>🛡️ Per-user RLS isolation</span>
            </div>
            """,
            unsafe_allow_html=True,
        )

    with hero_right:
        st.markdown(
            """
            <div class="qm-lp-terminal">
                <div style="display:flex; justify-content:space-between; align-items:center; margin-bottom:12px;">
                    <div class="qm-preview-dots" style="margin-bottom:0;">
                        <span style="background:#EF4444;"></span>
                        <span style="background:#F59E0B;"></span>
                        <span style="background:#10B981;"></span>
                    </div>
                    <span class="qm-badge qm-badge-info">SQLite · Read-Only</span>
                </div>
                <div style="font-size:0.7rem; color:#64748B; text-transform:uppercase;
                            letter-spacing:0.12em; font-weight:700; margin-bottom:6px;">
                    Natural Language Question
                </div>
                <div class="qm-preview-prompt">
                    “Find the top 3 regions by total revenue this quarter.”
                </div>
                <div style="display:flex; justify-content:space-between; align-items:center; margin-bottom:6px;">
                    <span style="font-size:0.7rem; color:#64748B; text-transform:uppercase;
                                 letter-spacing:0.12em; font-weight:700;">Generated SQL Query</span>
                    <span class="qm-badge qm-badge-success">VALIDATED</span>
                </div>
                <div class="qm-preview-sql"><span class="qm-sql-kw">SELECT</span> region, <span class="qm-sql-fn">ROUND</span>(<span class="qm-sql-fn">SUM</span>(revenue), 2) <span class="qm-sql-kw">AS</span> total_revenue
<span class="qm-sql-kw">FROM</span> sales_records
<span class="qm-sql-kw">WHERE</span> sale_date &gt;= <span class="qm-sql-fn">date</span>(<span class="qm-sql-str">'now'</span>, <span class="qm-sql-str">'start of month'</span>,
    <span class="qm-sql-str">'-'</span> || ((<span class="qm-sql-fn">CAST</span>(<span class="qm-sql-fn">strftime</span>(<span class="qm-sql-str">'%m'</span>, <span class="qm-sql-str">'now'</span>) <span class="qm-sql-kw">AS INTEGER</span>) - 1) % 3) || <span class="qm-sql-str">' months'</span>)
  <span class="qm-sql-kw">AND</span> sale_date &lt; <span class="qm-sql-fn">date</span>(<span class="qm-sql-str">'now'</span>, <span class="qm-sql-str">'start of month'</span>,
    <span class="qm-sql-str">'+'</span> || (3 - ((<span class="qm-sql-fn">CAST</span>(<span class="qm-sql-fn">strftime</span>(<span class="qm-sql-str">'%m'</span>, <span class="qm-sql-str">'now'</span>) <span class="qm-sql-kw">AS INTEGER</span>) - 1) % 3)) || <span class="qm-sql-str">' months'</span>)
<span class="qm-sql-kw">GROUP BY</span> region
<span class="qm-sql-kw">ORDER BY</span> total_revenue <span class="qm-sql-kw">DESC</span>
<span class="qm-sql-kw">LIMIT</span> 3;</div>
                <div style="font-size:0.7rem; color:#64748B; text-transform:uppercase;
                            letter-spacing:0.12em; font-weight:700; margin:12px 0 8px 0;">
                    Sample Quarterly Revenue Output
                </div>
                <div class="qm-lp-spark-row">
                    <span class="qm-lp-spark-label">North America</span>
                    <div class="qm-lp-spark-track"><div class="qm-lp-spark-fill" style="width:94%;"></div></div>
                    <span class="qm-lp-spark-val">184,250</span>
                </div>
                <div class="qm-lp-spark-row">
                    <span class="qm-lp-spark-label">Europe</span>
                    <div class="qm-lp-spark-track"><div class="qm-lp-spark-fill" style="width:74%;"></div></div>
                    <span class="qm-lp-spark-val">142,890</span>
                </div>
                <div class="qm-lp-spark-row">
                    <span class="qm-lp-spark-label">Asia Pacific</span>
                    <div class="qm-lp-spark-track"><div class="qm-lp-spark-fill" style="width:62%;"></div></div>
                    <span class="qm-lp-spark-val">119,430</span>
                </div>
            </div>
            """,
            unsafe_allow_html=True,
        )

    st.markdown("</div>", unsafe_allow_html=True)

    # 3. Features Section (3x2 grid)
    st.markdown(
        """
        <div id="features" class="qm-section-header">
            <span class="qm-eyebrow">Core Features</span>
            <h2>Built for modern SQL &amp; data analytics</h2>
            <p>Everything you need to upload, understand, query, and visualize your databases securely in one workspace.</p>
        </div>
        """,
        unsafe_allow_html=True,
    )

    for row_start in range(0, len(FEATURES), 3):
        cols = st.columns(3, gap="medium")
        for idx, col in enumerate(cols):
            icon, title, desc = FEATURES[row_start + idx]
            with col:
                st.markdown(
                    f"""
                    <div class="qm-lp-feature-card">
                        <div class="qm-feature-icon">{icon}</div>
                        <h4>{title}</h4>
                        <p>{desc}</p>
                    </div>
                    """,
                    unsafe_allow_html=True,
                )

    # 4. How It Works
    st.markdown(
        """
        <div id="how-it-works" class="qm-section-header">
            <span class="qm-eyebrow">How It Works</span>
            <h2>From uploaded data to insights in four steps</h2>
            <p>Simple enough for beginners, disciplined enough for strict read-only data workflows.</p>
        </div>
        """,
        unsafe_allow_html=True,
    )

    step_cols = st.columns(4, gap="medium")
    for col, (num, title, desc) in zip(step_cols, STEPS):
        with col:
            st.markdown(
                f"""
                <div class="qm-lp-step-card">
                    <div class="qm-lp-step-badge">{num}</div>
                    <h4 style="color:#F8FAFC; font-size:1.02rem; font-weight:700; margin:0 0 0.4rem 0;">{title}</h4>
                    <p style="color:#94A3B8; font-size:0.87rem; line-height:1.56; margin:0;">{desc}</p>
                </div>
                """,
                unsafe_allow_html=True,
            )

    # 5. Product Preview (Mirrors the real QueryMind AI Dashboard layout)
    st.markdown(
        """
        <div id="preview" class="qm-section-header">
            <span class="qm-eyebrow">Product Preview</span>
            <h2>Inside the QueryMind AI Workspace</h2>
            <p>An illustrative preview of the authenticated dashboard with your private metrics, recent queries, and uploaded databases.</p>
        </div>
        """,
        unsafe_allow_html=True,
    )

    sym_uri = _load_image_data_uri(str(LOGO_SYMBOL_PATH))
    sym_img = (
        f'<img src="{sym_uri}" alt="QueryMind AI" style="width:28px;height:28px;border-radius:50%;object-fit:contain;" />'
        if sym_uri
        else ""
    )

    st.markdown(
        f"""
        <div class="qm-lp-mockup-frame">
            <div class="qm-lp-mockup-bar">
                <div class="qm-preview-dots" style="margin-bottom:0;">
                    <span style="background:#EF4444;"></span>
                    <span style="background:#F59E0B;"></span>
                    <span style="background:#10B981;"></span>
                </div>
                <span>QueryMind AI · Dashboard (Illustrative Preview)</span>
                <span class="qm-badge qm-badge-success">READ-ONLY SHIELD</span>
            </div>
            <div class="qm-lp-mockup-body">
                <div class="qm-lp-mockup-sidebar">
                    <div style="display:flex; align-items:center; gap:8px; margin-bottom:12px; padding:2px 4px;">
                        {sym_img}
                        <strong style="color:#F8FAFC; font-size:0.9rem;">QueryMind <span style="color:#22D3EE;">AI</span></strong>
                    </div>
                    <div class="qm-lp-mock-nav active">📊 Dashboard</div>
                    <div class="qm-lp-mock-nav">⚡ Query Workspace</div>
                    <div class="qm-lp-mock-nav">🗄️ My Databases</div>
                    <div class="qm-lp-mock-nav">🧩 Schema Explorer</div>
                    <div class="qm-lp-mock-nav">🕘 Query History</div>
                    <div class="qm-lp-mock-nav">📈 Analytics / Insights</div>
                    <div class="qm-lp-mock-nav">👤 My Profile</div>
                </div>
                <div class="qm-lp-mockup-main">
                    <div style="display:flex; justify-content:space-between; align-items:center; flex-wrap:wrap; gap:8px;">
                        <div>
                            <div style="color:#F8FAFC; font-weight:800; font-size:1.1rem;">Welcome back</div>
                            <div style="color:#64748B; font-size:0.78rem;">Your personal QueryMind AI analytics command center.</div>
                        </div>
                        <span class="qm-user-pill" style="font-size:0.74rem; padding:4px 10px;">
                            <span class="qm-dot-live"></span> Your Account
                        </span>
                    </div>
                    <div class="qm-lp-mock-kpis">
                        <div class="qm-lp-mock-kpi">
                            <div style="font-size:0.68rem; color:#94A3B8; text-transform:uppercase; font-weight:700;">Uploaded Databases</div>
                            <div style="font-size:1.35rem; font-weight:800; color:#F8FAFC; margin-top:4px;">3</div>
                            <div style="font-size:0.7rem; color:#64748B;">9 queryable tables</div>
                        </div>
                        <div class="qm-lp-mock-kpi">
                            <div style="font-size:0.68rem; color:#94A3B8; text-transform:uppercase; font-weight:700;">Queries Executed</div>
                            <div style="font-size:1.35rem; font-weight:800; color:#38BDF8; margin-top:4px;">42</div>
                            <div style="font-size:0.7rem; color:#64748B;">40 successful runs · 2 failed</div>
                        </div>
                        <div class="qm-lp-mock-kpi">
                            <div style="font-size:0.68rem; color:#94A3B8; text-transform:uppercase; font-weight:700;">Success Rate</div>
                            <div style="font-size:1.35rem; font-weight:800; color:#34D399; margin-top:4px;">95%</div>
                            <div style="font-size:0.7rem; color:#64748B;">Based on 42 executed queries</div>
                        </div>
                    </div>
                    <div class="qm-lp-mock-panels">
                        <div class="qm-lp-mock-panel">
                            <div style="font-size:0.8rem; font-weight:700; color:#F8FAFC; margin-bottom:8px;">Recent Queries</div>
                            <div class="qm-preview-row" style="font-size:0.76rem;"><span>Top 5 customers by spend</span><span class="qm-badge qm-badge-success">SUCCESS</span></div>
                            <div class="qm-preview-row" style="font-size:0.76rem;"><span>Monthly revenue breakdown</span><span class="qm-badge qm-badge-success">SUCCESS</span></div>
                            <div class="qm-preview-row" style="font-size:0.76rem; border-bottom:none;"><span>Products with low stock</span><span class="qm-badge qm-badge-success">SUCCESS</span></div>
                        </div>
                        <div class="qm-lp-mock-panel">
                            <div style="font-size:0.8rem; font-weight:700; color:#F8FAFC; margin-bottom:8px;">Your Databases</div>
                            <div class="qm-preview-row" style="font-size:0.76rem;"><span>retail_sales.sqlite</span><span class="qm-badge qm-badge-info">ACTIVE</span></div>
                            <div class="qm-preview-row" style="font-size:0.76rem;"><span>customers_csv</span><span class="qm-badge qm-badge-purple">CSV</span></div>
                            <div class="qm-preview-row" style="font-size:0.76rem; border-bottom:none;"><span>inventory.db</span><span style="color:#64748B;">SQLITE</span></div>
                        </div>
                    </div>
                </div>
            </div>
        </div>
        """,
        unsafe_allow_html=True,
    )

    # About Section
    st.markdown('<div id="about" style="height:8px;"></div>', unsafe_allow_html=True)
    st.markdown(
        """
        <div class="qm-about-box">
            <span class="qm-eyebrow" style="margin-bottom:0.7rem;">About QueryMind AI</span>
            <h2 style="color:#F8FAFC; font-weight:800; letter-spacing:-0.025em; margin:0 0 0.65rem 0;">
                Designed for clarity, safety, and isolated analytics.
            </h2>
            <p style="color:#CBD5E1; font-size:0.96rem; line-height:1.72; margin:0; max-width:900px;">
                QueryMind AI helps analysts, students, developers, and teams turn natural-language questions
                into safe SQL queries against their own SQLite databases and CSV datasets. Every workspace
                is backed by Supabase Authentication, PostgreSQL Row Level Security, private file storage,
                and AST-validated read-only SQL execution.
            </p>
        </div>
        """,
        unsafe_allow_html=True,
    )

    # 6. Call-to-Action Section
    st.markdown(
        """
        <div class="qm-lp-cta-band">
            <span class="qm-eyebrow" style="margin-bottom:0.4rem;">ASK. QUERY. DISCOVER.</span>
            <h2>Ready to turn your questions into SQL?</h2>
            <p>Create your private workspace, upload your first SQLite or CSV dataset, and start discovering insights in seconds.</p>
        </div>
        """,
        unsafe_allow_html=True,
    )
    st.markdown("<div style='height:0.9rem;'></div>", unsafe_allow_html=True)
    _, cta_mid, _ = st.columns([1.4, 1.2, 1.4])
    with cta_mid:
        if st.button("Get Started Free →", key="lp_bottom_cta", type="primary", use_container_width=True):
            _go_to_auth("signup")

    # 7. Footer (includes Privacy Policy and Terms of Service links)
    st.markdown(render_footer_html(), unsafe_allow_html=True)
