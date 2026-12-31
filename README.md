# QueryMind AI

**ASK. QUERY. DISCOVER.**

An AI-powered, multi-user SQL and Data Analytics SaaS platform built with **Streamlit**, **Supabase**, **SQLite**, **SQLGlot**, **Pandas**, and **Plotly**.

QueryMind AI lets users create their own isolated workspace, upload SQLite databases or CSV datasets, ask questions in natural language, generate validated read-only SQL with AI, inspect interactive results and charts, and revisit their private query history across sessions and deployments.

---

## Key Features

- **Public SaaS Landing Page** — Dedicated dark-navy marketing experience shown before login, keeping the internal dashboard strictly private.
- **Secure Multi-User Authentication** — Registration, login, password reset, session refresh, and logout powered by **Supabase Auth**.
- **Individual User Workspaces** — Every database, query, and history record is scoped strictly to the authenticated user via PostgreSQL **Row Level Security (RLS)** and private **Supabase Storage** folder policies.
- **SQLite & Multi-CSV Uploads** — Upload `.db`, `.sqlite`, `.sqlite3` files or bundle one or more `.csv` datasets into queryable SQL tables with automatic column/type detection and duplicate name protection.
- **Dynamic Schema Explorer** — Live inspection of tables, views, columns, data types, primary keys, foreign keys, inferred relationships, and row counts.
- **AI SQL Query Workspace** — Multi-provider AI SQL generation with automatic fallback (**Gemini → Groq → OpenRouter**), schema-grounded prompting, editable SQL editor, plain-English explanations, CSV export, and quick Plotly charts.
- **Hardened Read-Only SQL Security** — SQLGlot AST validation, dynamic per-database table allowlists, SQLite `mode=ro` URI, `set_authorizer` callback, internal table blocking, function allowlists, execution timeouts, and row/length limits.
- **Persistent Personal Query History** — Stored in Supabase PostgreSQL with search, database/status/date filters, saved result snapshots, one-click reuse, live re-run, single delete, and confirmed clear-all.
- **Analytics & AI Insights** — Interactive Plotly chart builder (Bar, Histogram, Line, Scatter, Pie/Donut, Box Plot), dataset profiling, query activity analytics, and AI-generated statistical summaries.
- **Streamlit Community Cloud Ready** — Zero reliance on persistent local disk or Render configuration; all credentials managed through Streamlit Secrets.

---

## Technology Stack

| Layer | Technology |
|-------|------------|
| Frontend / App Framework | Streamlit |
| Authentication | Supabase Auth |
| Persistent Database | Supabase PostgreSQL (with RLS) |
| File Storage | Supabase Storage (private bucket) |
| Query Execution Engine | SQLite (read-only ephemeral execution) |
| SQL Safety & Parsing | SQLGlot + SQLite Authorizer |
| AI Providers | Google Gemini, Groq, OpenRouter (auto fallback) |
| Data Handling | Pandas |
| Visualizations | Plotly |
| Deployment Target | Streamlit Community Cloud |

---

## Architecture Overview

```mermaid
flowchart TD
    V[Visitor] --> LP[Public Landing Page]
    LP --> AUTH[Supabase Auth: Sign Up / Login]
    AUTH --> WS[Authenticated Workspace]
    WS --> UP[Upload SQLite / CSV]
    UP --> ST[Supabase Storage: private user-databases bucket]
    UP --> PG1[Supabase PostgreSQL: uploaded_databases]
    WS --> NL[Natural Language Question]
    NL --> AI[AI Service: Gemini -> Groq -> OpenRouter]
    AI --> SEC[SQLGlot AST + Dynamic Allowlist + SQLite Read-Only]
    SEC --> RES[Results Table + Plotly Charts + CSV Export]
    SEC --> PG2[Supabase PostgreSQL: query_history]
```

---

## Project Structure

```text
QueryMind-AI/
├── app.py                        # Main Streamlit entry point & auth router
├── requirements.txt              # Python dependencies for Streamlit Cloud
├── README.md                     # Setup, Supabase & deployment documentation
├── .gitignore                    # Excludes secrets, virtualenvs & temp DB files
├── .streamlit/
│   ├── config.toml               # Dark SaaS theme & Streamlit server config
│   └── secrets.toml.example      # Template for Streamlit Secrets
├── supabase/
│   └── schema.sql                # Tables, indexes, triggers, RLS & Storage policies
├── pages/
│   ├── dashboard.py              # Personal KPI dashboard & recent activity
│   ├── query_workspace.py        # AI SQL generation & read-only execution
│   ├── databases.py              # SQLite & multi-CSV upload manager
│   ├── schema_explorer.py        # Dynamic schema & relationship inspector
│   ├── history.py                # Private searchable query history
│   ├── insights.py               # Plotly chart builder & AI insights
│   └── profile.py                # User profile & account stats
├── components/
│   ├── landing_page.py           # Public SaaS landing page
│   ├── auth_ui.py                # Login, registration & password reset UI
│   ├── sidebar.py                # 8-item authenticated sidebar navigation
│   └── ui_components.py          # Shared styling, cards, badges & DB selector
├── services/
│   ├── supabase_service.py       # Per-user JWT-scoped Supabase client factory
│   ├── auth_service.py           # Auth, session refresh & profile CRUD
│   ├── storage_service.py        # Private Supabase Storage operations
│   ├── history_service.py        # Persistent per-user query history CRUD
│   ├── database_service.py       # SQLite upload & CSV->SQLite conversion
│   ├── schema_service.py         # Dynamic schema & FK discovery
│   ├── sql_service.py            # SQLGlot validation & read-only execution
│   └── ai_service.py             # Gemini -> Groq -> OpenRouter fallback & insights
├── utils/
│   ├── security.py               # Secrets loader, sanitizers & rate limiting
│   ├── validators.py             # Email, password, SQLite & CSV validators
│   └── helpers.py                # Formatting, CSV export & JSON snapshots
└── assets/
    ├── style.css                 # Custom dark navy SaaS stylesheet
    ├── logo_full.png             # Complete circular logo with name & tagline
    ├── logo.png                  # Circular logo for compact UI placements
    └── favicon.png               # Simplified circular browser tab icon
```

---

## Setup Guide

### 1. Supabase Setup (Required for Auth, Storage & History)

1. Create a free project at [supabase.com](https://supabase.com/).
2. Open **SQL Editor** in your Supabase Dashboard.
3. Paste the entire contents of [`supabase/schema.sql`](supabase/schema.sql) and click **Run**.
   - This creates:
     - `public.users_profiles`
     - `public.uploaded_databases`
     - `public.query_history`
     - Performance indexes and automatic `users_profiles` signup trigger
     - Strict **Row Level Security (RLS)** policies on all 3 tables
     - Private `user-databases` Storage bucket and user-scoped storage policies
4. Go to **Project Settings → API** and copy:
   - **Project URL** (`SUPABASE_URL`)
   - **anon / public key** (`SUPABASE_ANON_KEY`)
   - *(Do NOT expose or paste your `service_role` key into the app or GitHub.)*
5. Under **Authentication → Providers → Email**:
   - Confirm Email auth is enabled.
   - *(Optional for demos)* You can disable "Confirm email" if you want newly registered users to enter their dashboard immediately without clicking an email link.
6. Under **Authentication → URL Configuration**:
   - Set **Site URL** to your deployed Streamlit Community Cloud URL (or `http://localhost:8501` for local testing) so password reset links work smoothly.

### 2. Local Development Setup

```bash
# Create and activate a virtual environment
python -m venv venv
# Windows PowerShell:
.\venv\Scripts\Activate.ps1
# macOS / Linux:
source venv/bin/activate

# Install dependencies
pip install -r requirements.txt

# Create your local secrets file (never commit this file!)
cp .streamlit/secrets.toml.example .streamlit/secrets.toml
```

Open `.streamlit/secrets.toml` and fill in your credentials:

```toml
SUPABASE_URL = "https://your-project-ref.supabase.co"
SUPABASE_ANON_KEY = "your-supabase-anon-public-key"
SUPABASE_STORAGE_BUCKET = "user-databases"

GEMINI_API_KEY = "your-gemini-api-key"
GROQ_API_KEY = "your-groq-api-key"
OPENROUTER_API_KEY = "your-openrouter-api-key"
```

Run the app:

```bash
streamlit run app.py
```

Open `http://localhost:8501` in your browser.

---
🚀 Live Demo
Try QueryMind AI here: https://querymindai123.streamlit.app/

## Deploying to Streamlit Community Cloud

1. Push this repository to GitHub (double-check that `.streamlit/secrets.toml` and `.env` are **not** committed — they are ignored by `.gitignore`).
2. Visit [share.streamlit.io](https://share.streamlit.io/) and click **New app**.
3. Select your GitHub repository, branch (`main`), and set **Main file path** to `app.py`.
4. Click **Advanced settings… → Secrets** and paste the same TOML keys from `.streamlit/secrets.toml.example` with your real values.
5. Click **Deploy**.
6. Update your Supabase **Authentication → URL Configuration → Site URL** to your new `https://<your-app>.streamlit.app` URL.

---

## Upload Limits & Platform Constraints

- **Maximum upload size (supported)**: **50 MB per file** for both SQLite (`.db`, `.sqlite`, `.sqlite3`) and CSV (`.csv`) uploads, matching the current Supabase Storage Free plan limit of 50 MB per individual file (1 GB total storage).
- **Internal application configuration**: The internal limit (`DEFAULT_MAX_UPLOAD_MB = 200` in `utils/security.py`, `maxUploadSize = 200` in `.streamlit/config.toml`, and `MAX_UPLOAD_SIZE_MB` in Streamlit Secrets) remains configurable for environments with higher storage ceilings (such as Supabase Pro/Team or self-hosted deployments).
- **Memory optimization**: QueryMind AI streams uploads to temp files and converts CSVs in 50,000-row chunks to keep memory usage bounded on Streamlit Community Cloud (~1 GB RAM), while skipping session RAM caching for databases larger than 25 MB.

---

## Security Architecture

- **Read-Only SQL Only**: Only single-statement `SELECT` / `WITH ... SELECT` / set-operation queries pass SQLGlot AST parsing. `INSERT`, `UPDATE`, `DELETE`, `DROP`, `ALTER`, `CREATE`, `ATTACH`, `DETACH`, and `PRAGMA` are blocked both in the AST and by the SQLite authorizer.
- **Dynamic Table Isolation**: Every query is validated against the actual user tables inside the *selected* database. SQLite internal tables (`sqlite_*`) and cross-database references are blocked.
- **Strict Per-User Isolation**: Authenticated calls instantiate a fresh Supabase client carrying only that user's JWT so RLS policies (`auth.uid() = user_id`) enforce isolation server-side across PostgreSQL and Storage.
- **Execution Guards**: Read-only URI (`?mode=ro`), SQL length limits, blob size limits, progress-handler execution timeouts, per-session rate limiting, and row fetch caps protect runtime stability.
- **No Persistent Local Disk Assumptions**: Uploaded databases are persisted in Supabase Storage and downloaded transiently for inspection/execution.
- **No Hardcoded Secrets**: All API keys and Supabase keys are loaded from Streamlit Secrets (or local environment variables) and redacted from error messages.

---

## License

© 2026 QueryMind AI. All rights reserved.
