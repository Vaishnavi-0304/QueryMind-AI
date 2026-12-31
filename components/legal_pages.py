"""Public Privacy Policy and Terms of Service pages for QueryMind AI."""

from __future__ import annotations

import streamlit as st

from components.ui_components import render_brand_html, render_footer_html


def _go_home() -> None:
    st.session_state["public_view"] = "landing"
    try:
        st.query_params.pop("page", None)
    except Exception:
        pass
    st.rerun()


def render_legal_page(page_key: str) -> None:
    """Render Privacy Policy or Terms of Service cleanly with native Streamlit components."""
    # Safely normalize any unknown key to Privacy Policy
    active_key = "terms" if page_key == "terms" else "privacy"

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

    nav_l, _, nav_r = st.columns([3.0, 2.0, 1.5], vertical_alignment="center")
    with nav_l:
        st.markdown(render_brand_html(compact=False), unsafe_allow_html=True)
    with nav_r:
        if st.button("← Back to Home", key=f"legal_back_{active_key}", use_container_width=True):
            _go_home()

    st.markdown('<div class="qm-divider"></div>', unsafe_allow_html=True)

    # Legal page switcher (Privacy Policy & Terms of Service only)
    t1, t2, _ = st.columns([1.3, 1.35, 3.35])
    with t1:
        if st.button(
            "Privacy Policy",
            type="primary" if active_key == "privacy" else "secondary",
            key="legal_nav_privacy",
            use_container_width=True,
        ):
            st.session_state["public_view"] = "privacy"
            st.query_params["page"] = "privacy"
            st.rerun()
    with t2:
        if st.button(
            "Terms of Service",
            type="primary" if active_key == "terms" else "secondary",
            key="legal_nav_terms",
            use_container_width=True,
        ):
            st.session_state["public_view"] = "terms"
            st.query_params["page"] = "terms"
            st.rerun()

    st.markdown("<div style='height:0.65rem;'></div>", unsafe_allow_html=True)

    if active_key == "terms":
        _render_terms()
    else:
        _render_privacy()

    st.markdown(render_footer_html(), unsafe_allow_html=True)


def _render_privacy() -> None:
    with st.container(border=True):
        st.markdown('<span class="qm-eyebrow">QueryMind AI · Legal</span>', unsafe_allow_html=True)
        st.title("Privacy Policy")
        st.caption(
            "How QueryMind AI collects, stores, isolates, and processes data across authentication, "
            "uploaded databases, query history, sessions, and AI-assisted features."
        )
        st.divider()

        st.subheader("1. Information Stored in QueryMind AI")
        st.markdown(
            """
- **Account details:** Your full name, email address, and authentication identifiers managed through Supabase Auth, with profile metadata mirrored in PostgreSQL (`users_profiles`). Passwords are handled directly by Supabase Auth and are not stored in plaintext by QueryMind AI.
- **Uploaded databases and datasets:** SQLite files and converted CSV bundles uploaded by you are stored in a private Supabase Storage bucket (`user-databases`, configured with `public = false`), keyed strictly under your user ID path prefix (`<user_id>/<database_id>/<filename>`). Database metadata is recorded in PostgreSQL (`uploaded_databases`).
- **Query history and result snapshots:** Executed natural-language questions, generated and executed SQL, plain-English explanations, execution status, row counts, execution timing, favourite/pin flags, and compact result snapshots are saved in PostgreSQL (`query_history`) tied to your user ID.
- **Session persistence cookie:** To keep you signed in across browser refreshes, QueryMind AI sets a browser cookie (`qm_session`) containing a Fernet-encrypted Supabase refresh token with `SameSite=Lax`, a 7-day maximum lifetime, and `Secure` enabled over HTTPS connections. Because Streamlit runs over Python scripts rather than custom HTTP response headers, this cookie is not flagged `HttpOnly`. Logging out or deleting your account clears this cookie and local session state.
            """.strip()
        )

        st.subheader("2. Data Isolation & Access Controls")
        st.markdown(
            """
- **Row Level Security (RLS):** Every user-owned table (`users_profiles`, `uploaded_databases`, and `query_history`) enforces PostgreSQL Row Level Security policies restricting read, insert, update, and delete operations to rows matching `auth.uid()`.
- **Private storage policies:** Storage access rules restrict uploads, reads, updates, and deletes in `user-databases` to the authenticated user's own folder prefix, paired with server-side path validation in the application.
- **No service-role key in client code:** The application operates exclusively with user-scoped Supabase sessions and the public anon key, never exposing service-role credentials to browsers or client-side code.
            """.strip()
        )

        st.subheader("3. Security Safeguards")
        st.markdown(
            """
- **Read-only SQL execution:** Queries run against uploaded databases are parsed and restricted to single, read-only SELECT statements, bounded by execution timeouts and maximum result-row limits.
- **File upload validation:** Uploaded files are checked for allowed extensions, filename safety (blocking path traversal and suspicious double extensions), file-size limits, magic-byte signatures, CSV structure, and SQLite header/integrity checks before preview and upload.
- **Rate limiting:** Authentication attempts, file uploads, AI SQL generation, and AI data insights are subject to rate limits to reduce abuse and protect service stability.
- **Error and credential sanitization:** API keys, access tokens, and obvious credential-like strings are redacted from application logs and user-facing error messages where detected.
            """.strip()
        )

        st.subheader("4. External AI Provider Data Sharing")
        st.write(
            "When you trigger AI SQL generation or AI data insights, QueryMind AI sends the information "
            "needed to fulfil your request to configured external AI service providers over HTTPS:"
        )
        st.markdown(
            """
- **AI SQL generation:** Sends your natural-language question together with the table and column schema of the currently selected database.
- **AI data insights:** Sends summary statistics (such as row/column counts and aggregated numeric or categorical summaries) derived from your query results.
- **Best-effort sensitive-data protection:** QueryMind AI checks column names against common sensitive patterns (such as passwords, tokens, API keys, government IDs, and payment card numbers), excludes flagged columns from AI insight summaries, and applies regex-based redaction to obvious secret or card-like strings before outbound AI requests and logging.
- **Important limitation:** Automated sensitive-data detection is best-effort and cannot guarantee complete detection or anonymization. Do not submit regulated, confidential, or sensitive personal records to external AI features unless you have reviewed the relevant provider terms.
- **Provider retention policies:** External AI providers handle transmitted prompts under their own terms and data-retention policies. QueryMind AI does not guarantee zero data retention on third-party AI services.
            """.strip()
        )

        st.subheader("5. Data Retention & Self-Service Deletion")
        st.markdown(
            """
- **User-managed retention:** Uploaded databases and query history remain stored in the configured Supabase project until you delete them or delete your account. Infrastructure-level backups and audit logs are governed by the hosting and Supabase project configuration.
- **Database deletion:** Deleting a database from **My Databases** removes its file from private Supabase Storage and deletes its metadata record. Existing history entries may retain the historical SQL/text record with `database_id` cleared unless you delete your history.
- **History deletion:** You can delete individual entries or clear all personal query history from **Query History** at any time.
- **Account deletion:** Under **My Profile**, you can permanently delete your account after completing an explicit two-step irreversible confirmation. This workflow deletes your uploaded storage files, query history, uploaded database metadata, and profile record, and attempts to remove the Supabase Auth login record via the self-only `delete_my_account()` database RPC when deployed, then signs you out and clears the session cookie.
            """.strip()
        )

        st.subheader("6. Scope & Independent Verification")
        st.write(
            "QueryMind AI does not claim specific statutory or third-party compliance certifications "
            "(such as SOC 2, ISO 27001, or HIPAA). Organizations or individuals with specific regulatory "
            "or data-residency requirements should independently evaluate their hosting environment, "
            "Supabase project configuration, and selected AI provider terms before uploading sensitive data."
        )


def _render_terms() -> None:
    with st.container(border=True):
        st.markdown('<span class="qm-eyebrow">QueryMind AI · Legal</span>', unsafe_allow_html=True)
        st.title("Terms of Service")
        st.caption(
            "Usage expectations, responsibilities, safety boundaries, and limitations governing "
            "access to the QueryMind AI platform."
        )
        st.divider()

        st.subheader("1. Service Description")
        st.write(
            "QueryMind AI provides tools to upload SQLite databases and CSV datasets into isolated "
            "per-user workspaces, inspect schemas and entity-relationship diagrams, generate and run "
            "read-only SQL queries from natural language, visualize results, export query outputs, "
            "and maintain personal query history."
        )

        st.subheader("2. Account Responsibility")
        st.markdown(
            """
- You are responsible for safeguarding your login credentials and for activity conducted under your account.
- Each account is provisioned with an isolated workspace; you must not attempt to access another user's data, files, or history.
- You may permanently remove your uploaded databases, query history, or entire account at any time using the in-app controls.
            """.strip()
        )

        st.subheader("3. Acceptable Use")
        st.markdown(
            """
- Upload and analyze only data that you own or have authorization to store and process.
- Do not upload malicious, corrupted, disguised, or unlawful files.
- Do not attempt to bypass authentication, Row Level Security, storage path isolation, rate limits, file validation, execution timeouts, result-row caps, or read-only SQL enforcement.
- Avoid uploading confidential secrets, credentials, or regulated personal data when using external AI generation or insight features.
            """.strip()
        )

        st.subheader("4. AI-Generated Output & Analytical Accuracy")
        st.write(
            "Natural-language-to-SQL outputs and AI-generated insights are provided to assist exploration "
            "and may occasionally contain inaccuracies, omissions, or flawed logic. Always inspect the "
            "generated SQL and verify analytical results independently before relying on them for "
            "business, financial, medical, legal, or other critical decisions."
        )

        st.subheader("5. Technical Limits & Service Availability")
        st.markdown(
            """
- QueryMind AI enforces configurable operational limits—including maximum upload size, SQL execution timeout, maximum returned rows per query, and request rate limits—to keep the platform responsive and safe.
- The service is provided on an "as is" and "as available" basis without guarantees of uninterrupted availability, error-free operation, or fitness for a particular purpose.
- Third-party dependencies (such as Supabase hosting and external AI providers) operate under their own availability and service terms.
            """.strip()
        )

        st.subheader("6. Data Handling & Policy Updates")
        st.write(
            "Your use of QueryMind AI is also governed by the Privacy Policy, which describes how "
            "account records, uploaded files, query history, session cookies, and AI requests are "
            "handled. Security controls and service documentation may evolve as the platform improves."
        )
