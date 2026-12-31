"""Consolidated Final Verification Script for QueryMind AI.

Safe & non-destructive:
- Performs syntax, import, config, UI-label, validation, streaming, security,
  auth-persistence, landing, legal, and secret-exposure checks locally.
- Uses temporary local files (cleaned up automatically) and mocked Supabase calls.
- Does NOT delete real data, modify Supabase, read `.streamlit/secrets.toml` values,
  or perform any network uploads.

Usage (PowerShell):
    .\\venv\\Scripts\\python.exe .\\verify_final.py
"""

from __future__ import annotations

import importlib
import logging
import os
import pathlib
import py_compile
import re
import sqlite3
import sys
import tempfile
import time
import warnings
from typing import Callable
from unittest.mock import MagicMock, patch

ROOT = pathlib.Path(__file__).resolve().parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

# Silence noisy bare-mode Streamlit logs during automated verification
warnings.filterwarnings("ignore")
for _log_name in ("streamlit", "querymind"):
    logging.getLogger(_log_name).setLevel(logging.CRITICAL)

PASS_COUNT = 0
FAIL_COUNT = 0
WARN_COUNT = 0


def _pass(section: str, message: str) -> None:
    global PASS_COUNT
    PASS_COUNT += 1
    print(f"[PASS] {section}: {message}")


def _fail(section: str, message: str) -> None:
    global FAIL_COUNT
    FAIL_COUNT += 1
    print(f"[FAIL] {section}: {message}")


def _warn(section: str, message: str) -> None:
    global WARN_COUNT
    WARN_COUNT += 1
    print(f"[WARN] {section}: {message}")


def run_check(section: str, fn: Callable[[], str]) -> None:
    """Execute one verification check safely and record PASS/FAIL."""
    try:
        detail = fn()
        _pass(section, detail)
    except Exception as exc:
        _fail(section, f"{exc}")


def _iter_project_files(suffixes: set[str] | None = None):
    for p in sorted(ROOT.rglob("*")):
        if any(part in p.parts for part in ("venv", ".venv", "__pycache__", ".git")):
            continue
        if not p.is_file():
            continue
        if p.name == "secrets.toml":
            # Never inspect or print real secret files
            continue
        if suffixes is not None and p.suffix.lower() not in suffixes:
            continue
        yield p


def _iter_import_modules() -> list[str]:
    modules: list[str] = []
    for p in _iter_project_files({".py"}):
        if p.resolve() == pathlib.Path(__file__).resolve():
            continue
        rel = p.relative_to(ROOT)
        if rel.name == "__init__.py":
            continue
        mod = ".".join(rel.with_suffix("").parts)
        modules.append(mod)
    return sorted(modules)


# ---------------------------------------------------------------------------
# 1. Syntax & Imports
# ---------------------------------------------------------------------------
def check_syntax() -> str:
    py_files = list(_iter_project_files({".py"}))
    for p in py_files:
        py_compile.compile(str(p), doraise=True)
    return f"Compiled {len(py_files)} Python files with zero syntax errors"


def check_imports() -> str:
    mods = _iter_import_modules()
    for mod in mods:
        importlib.import_module(mod)
    return f"Imported {len(mods)} project modules cleanly"


# ---------------------------------------------------------------------------
# 2. Branding, Assets & CSS
# ---------------------------------------------------------------------------
def check_branding_and_assets() -> str:
    banned = ("shainexa", "shailesh", "gunicorn", "flask", "company.db")
    hits = []
    for p in _iter_project_files({".py", ".css", ".toml", ".sql", ".txt"}):
        if p.resolve() == pathlib.Path(__file__).resolve():
            continue
        txt = p.read_text(encoding="utf-8", errors="ignore").lower()
        for b in banned:
            if b in txt:
                hits.append(f"{p.relative_to(ROOT)} ({b})")
    assert not hits, f"Found outdated branding/stack references: {hits}"

    for asset in ("logo_full.png", "logo.png", "favicon.png", "style.css"):
        assert (ROOT / "assets" / asset).exists(), f"Missing asset: assets/{asset}"

    ui_src = (ROOT / "components" / "ui_components.py").read_text(encoding="utf-8")
    # Ensure duplicate circular logo was removed from render_page_header()
    header_match = re.search(r"def render_page_header\(.*?(?=\ndef |\Z)", ui_src, re.S)
    assert header_match, "render_page_header() not found"
    header_body = header_match.group(0)
    assert "logo_full" not in header_body and "LOGO_SYMBOL_PATH" not in header_body, (
        "Duplicate logo reference found inside render_page_header()"
    )

    css = (ROOT / "assets" / "style.css").read_text(encoding="utf-8")
    assert css.count("{") == css.count("}"), "Unbalanced braces in assets/style.css"
    for required in ("prefers-reduced-motion: reduce", "stExpandSidebarButton", "stSidebarCollapseButton"):
        assert required in css, f"Missing CSS rule: {required}"
    return "Clean QueryMind AI branding, assets present, no duplicate header logo, balanced CSS"


# ---------------------------------------------------------------------------
# 3. Upload Configuration & 50 MB / 200 MB / 25 MB Boundaries
# ---------------------------------------------------------------------------
def check_upload_configuration() -> str:
    from utils import security as sec

    assert sec.DEFAULT_MAX_UPLOAD_MB == 200, f"Expected internal default 200 MB, got {sec.DEFAULT_MAX_UPLOAD_MB}"
    assert sec.SUPABASE_FREE_PLAN_MAX_MB == 50, f"Expected Supabase Free limit 50 MB, got {sec.SUPABASE_FREE_PLAN_MAX_MB}"
    assert sec.MAX_CACHED_DB_BYTES == 25 * 1024 * 1024, (
        f"Expected 25 MB RAM cache ceiling, got {sec.MAX_CACHED_DB_BYTES}"
    )

    with patch.object(sec, "get_secret", side_effect=lambda k, d="": d):
        assert sec.get_max_upload_mb() == 200
        assert sec.get_max_upload_bytes() == 200 * 1024 * 1024
        assert sec.get_display_upload_limit_mb() == 50

    with patch.object(sec, "get_secret", side_effect=lambda k, d="": 20 if k == "MAX_UPLOAD_SIZE_MB" else d):
        assert sec.get_display_upload_limit_mb() == 20

    cfg_toml = (ROOT / ".streamlit" / "config.toml").read_text(encoding="utf-8")
    assert "maxUploadSize = 200" in cfg_toml, "Expected maxUploadSize = 200 in .streamlit/config.toml"

    db_src = (ROOT / "pages" / "databases.py").read_text(encoding="utf-8")
    assert "Maximum upload size: **{display_max_mb} MB per file**" in db_src
    assert db_src.count("up to **{display_max_mb} MB per file**") == 2
    assert "200MB" not in db_src and "200 MB" not in db_src and "500 GB" not in db_src

    schema_sql = (ROOT / "supabase" / "schema.sql").read_text(encoding="utf-8")
    if "209715200" in schema_sql:
        _warn(
            "Upload Config",
            "supabase/schema.sql sets bucket file_size_limit = 209715200 (200 MiB); "
            "Supabase Storage Free plan still enforces 50 MB per individual file.",
        )

    return "User-facing limit=50 MB, internal config=200 MB, session RAM cache ceiling=25 MB"


# ---------------------------------------------------------------------------
# 4. Uploader Dropzone Labels (SQLite & CSV)
# ---------------------------------------------------------------------------
def check_uploader_labels() -> str:
    import pages.databases as dbp
    from utils import security as sec

    captured: list[str] = []
    mock_st = MagicMock()
    mock_st.markdown.side_effect = lambda txt, **kw: captured.append(str(txt))
    ctx = MagicMock()
    ctx.__enter__.return_value = None
    ctx.__exit__.return_value = False
    mock_st.tabs.return_value = (ctx, ctx)
    mock_st.container.return_value = ctx
    mock_st.columns.return_value = (ctx, ctx)
    mock_st.file_uploader.return_value = None
    mock_st.text_input.return_value = ""
    mock_st.button.return_value = False

    with patch.object(dbp, "st", mock_st), \
         patch.object(dbp, "render_page_header"), \
         patch.object(dbp, "load_user_databases_cached", return_value=(True, "", [])), \
         patch.object(dbp, "render_empty_state"), \
         patch.object(sec, "get_secret", side_effect=lambda k, d="": d):
        dbp.render({"access_token": "tok", "user_id": "u1"})

    joined = "\n".join(captured)
    assert 'content: "50 MB per file • DB, SQLITE, SQLITE3";' in joined, "SQLite dropzone label mismatch"
    assert 'content: "50 MB per file • CSV";' in joined, "CSV dropzone label mismatch"
    assert "Upload **one or multiple CSV files** (up to **50 MB per file**)." in joined, "CSV description mismatch"
    assert "Upload a SQLite file (`.db`, `.sqlite`, `.sqlite3`, up to **50 MB per file**)." in joined
    assert "200MB" not in joined and "200 MB" not in joined, "Outdated 200 MB label rendered in uploader UI"
    style_block = captured[0]
    assert style_block.count("{") == style_block.count("}"), "Unbalanced CSS braces in uploader override"
    return "SQLite & CSV dropzone labels render exact 50 MB strings with zero 200 MB labels"


# ---------------------------------------------------------------------------
# 5. File Validation, Streaming Upload, Chunked CSV Conversion & Error Handling
# ---------------------------------------------------------------------------
def check_validation_streaming_and_csv() -> str:
    from services import database_service as ds
    from services import schema_service as sch
    from services import storage_service as st_svc
    from utils import security as sec
    from utils import validators as val

    # Filename & signature validation
    assert not val.is_safe_upload_filename("../evil.db")[0]
    assert not val.is_safe_upload_filename("report.php.csv")[0]
    assert not val.is_safe_upload_filename("null\x00.csv")[0]
    assert not val.parse_csv_bytes("pdf.csv", b"%PDF-1.7\nfake")[0]
    assert not val.parse_csv_bytes("zip.csv", b"PK\x03\x04fake")[0]
    assert not val.parse_csv_bytes("empty.csv", b"")[0]
    assert not val.validate_sqlite_bytes("fake.sqlite", b"not sqlite" * 20)[0]

    # Streaming upload exact boundary + interrupted stream cleanup
    class _ChunkStream:
        def __init__(self, payload: bytes, fail_after: int | None = None):
            self.payload = payload
            self.pos = 0
            self.calls = 0
            self.fail_after = fail_after

        def seek(self, offset: int) -> None:
            self.pos = offset

        def read(self, n: int = -1) -> bytes:
            self.calls += 1
            if self.fail_after is not None and self.calls > self.fail_after:
                raise IOError("connection reset by peer")
            if self.pos >= len(self.payload):
                return b""
            take = len(self.payload) - self.pos if n is None or n < 0 else min(n, len(self.payload) - self.pos)
            chunk = self.payload[self.pos : self.pos + take]
            self.pos += take
            return chunk

    ok_lim, _, p_lim, sz_lim = val.write_uploaded_to_tempfile(_ChunkStream(b"A" * 2048), suffix=".bin", max_bytes=2048)
    try:
        assert ok_lim and sz_lim == 2048 and p_lim and os.path.exists(p_lim)
    finally:
        if p_lim and os.path.exists(p_lim):
            os.remove(p_lim)

    ok_over, err_over, p_over, _ = val.write_uploaded_to_tempfile(_ChunkStream(b"A" * 2049), suffix=".bin", max_bytes=2048)
    assert not ok_over and p_over is None and "exceeds" in err_over.lower()

    ok_brk, err_brk, p_brk, _ = val.write_uploaded_to_tempfile(
        _ChunkStream(b"A" * 1024, fail_after=0), suffix=".csv", max_bytes=4096
    )
    assert not ok_brk and p_brk is None and "interrupted" in err_brk.lower()

    # Chunked CSV -> SQLite conversion (multi-chunk) + disk validation/inspection
    csv_tmp = None
    sqlite_out = None
    try:
        with tempfile.NamedTemporaryFile(mode="w", suffix=".csv", delete=False, encoding="utf-8", newline="") as tf:
            csv_tmp = tf.name
            tf.write("dept,amount\n")
            batch = "".join(f"Sales,{i}\n" for i in range(500))
            expected_rows = 0
            for _ in range(105):  # 52,500 rows > 50,000 chunk size
                tf.write(batch)
                expected_rows += 500

        ok_prev, err_prev, prev_df, counted_rows, _ = val.preview_csv_file("sales.csv", csv_tmp, sample_rows=5, infer_rows=500)
        assert ok_prev and counted_rows == expected_rows and prev_df is not None, err_prev

        prog_events: list[int] = []
        with patch.object(sec, "get_secret", side_effect=lambda k, d="": d):
            ok_conv, err_conv, sqlite_out, _, summaries = ds.build_sqlite_to_file_from_csv_paths(
                [("sales.csv", csv_tmp)],
                progress_callback=lambda fi, fc, fn, rows: prog_events.append(rows),
            )
        assert ok_conv and sqlite_out and summaries[0]["rows"] == expected_rows, err_conv
        assert len(prog_events) >= 2, f"Expected multi-chunk conversion, got {prog_events}"

        ok_sq, err_sq, tc_sq = val.validate_sqlite_file("sales.sqlite", sqlite_out)
        assert ok_sq and tc_sq == 1, err_sq
        schema = sch.inspect_sqlite_file(sqlite_out, "Sales Test")
        assert schema["table_count"] == 1 and schema["total_rows"] == expected_rows
    finally:
        for p in (csv_tmp, sqlite_out):
            if p and os.path.exists(p):
                os.remove(p)

    # RAM cache skips databases larger than 25 MB
    cache: dict = {}
    big_bytes = b"0" * (sec.MAX_CACHED_DB_BYTES + 1024)
    big_rec = {"id": "big-1", "user_id": "u1", "storage_path": "u1/big-1/a.sqlite", "file_size": len(big_bytes)}
    with patch.object(ds, "download_database_file", return_value=(True, "", big_bytes)):
        ok_fc, _, got = ds.fetch_database_bytes("tok", "u1", big_rec, cache=cache)
    assert ok_fc and len(got) == len(big_bytes) and "big-1" not in cache

    # Storage upload error handling
    msg_413 = st_svc.format_storage_upload_error(RuntimeError("413 Payload Too Large"), 70 * 1024 * 1024)
    assert "50 mb per file" in msg_413.lower() and "no file metadata" in msg_413.lower()
    msg_507 = st_svc.format_storage_upload_error(RuntimeError("507 quota exceeded"), 10 * 1024 * 1024)
    assert "quota" in msg_507.lower()
    msg_to = st_svc.format_storage_upload_error(RuntimeError("write timeout"), 10 * 1024 * 1024)
    assert "interrupted" in msg_to.lower() or "timed out" in msg_to.lower()

    return "Validation, streaming boundary, cleanup, chunked CSV->SQLite (52,500 rows), RAM cache cap & storage errors OK"


# ---------------------------------------------------------------------------
# 6. Security, Isolation, RLS, Private Storage, SQL Guards & Rate Limiting
# ---------------------------------------------------------------------------
def check_security_and_isolation() -> str:
    from services import database_service as ds
    from services import sql_service as sqls
    from services import storage_service as st_svc
    from utils import security as sec

    # Storage path isolation & private bucket (no public URL helpers)
    assert st_svc.verify_path_ownership("user-a/db-1/a.sqlite", "user-a")
    for bad in (
        "user-b/db-1/a.sqlite",
        "../user-b/db-1/a.sqlite",
        "user-a/%2e%2e/user-b/db-1/a.sqlite",
        "user-a\\db-1\\a.sqlite",
        "user-a//db-1/a.sqlite",
        "user-a/onlytwo",
    ):
        assert not st_svc.verify_path_ownership(bad, "user-a"), f"Should reject path: {bad}"

    storage_src = (ROOT / "services" / "storage_service.py").read_text(encoding="utf-8").lower()
    assert "public_url" not in storage_src and "get_public_url" not in storage_src

    other_rec = {"id": "db-9", "user_id": "user-b", "storage_path": "user-b/db-9/x.sqlite", "file_size": 10}
    ok_cross, _, data_cross = ds.fetch_database_bytes("tok", "user-a", other_rec, cache={})
    assert not ok_cross and data_cross is None

    # Tampered cache eviction
    tampered_cache = {
        "db-1": {"user_id": "user-b", "database_id": "db-1", "storage_path": "user-b/db-1/a.sqlite", "file_size": 4, "bytes": b"EVIL"}
    }
    own_rec = {"id": "db-1", "user_id": "user-a", "storage_path": "user-a/db-1/a.sqlite", "file_size": 4}
    with patch.object(ds, "download_database_file", return_value=(True, "", b"SAFE")):
        ok_own, _, data_own = ds.fetch_database_bytes("tok", "user-a", own_rec, cache=tampered_cache)
    assert ok_own and data_own == b"SAFE"

    # RLS & storage policy audit in supabase/schema.sql
    schema_sql = (ROOT / "supabase" / "schema.sql").read_text(encoding="utf-8").lower()
    for tbl in ("users_profiles", "uploaded_databases", "query_history"):
        assert f"alter table public.{tbl} enable row level security;" in schema_sql
    assert "set public = false" in schema_sql
    assert "create or replace function public.delete_my_account()" in schema_sql
    assert "revoke all on function public.delete_my_account() from public;" in schema_sql
    assert "grant execute on function public.delete_my_account() to authenticated;" in schema_sql

    # SQL validation guards + execution timeout + row limits
    for unsafe_sql in (
        "DELETE FROM nums",
        "DROP TABLE nums",
        "SELECT 1; SELECT 2",
        "SELECT * FROM sqlite_master",
        "SELECT * FROM otherdb.nums",
    ):
        ok_u, _ = sqls.validate_sql(unsafe_sql, allowed_tables=["nums"])
        assert not ok_u, f"Unsafe SQL was not blocked: {unsafe_sql}"

    tmp_db = None
    try:
        with tempfile.NamedTemporaryFile(suffix=".sqlite", delete=False) as tf:
            tmp_db = tf.name
        conn = sqlite3.connect(tmp_db)
        conn.execute("CREATE TABLE nums (n INTEGER)")
        conn.executemany("INSERT INTO nums VALUES (?)", [(i,) for i in range(600)])
        conn.commit()
        conn.close()
        db_bytes = pathlib.Path(tmp_db).read_bytes()
    finally:
        if tmp_db and os.path.exists(tmp_db):
            os.remove(tmp_db)

    timed_out = False
    try:
        sqls.execute_readonly_query(
            db_bytes,
            "SELECT COUNT(*) FROM nums a CROSS JOIN nums b CROSS JOIN nums c CROSS JOIN nums d",
            allowed_tables=["nums"],
            timeout_seconds=1,
        )
    except sqlite3.OperationalError as exc:
        timed_out = "interrupt" in str(exc).lower()
    assert timed_out, "Heavy SQL query was not interrupted by timeout"

    max_rows = sec.get_max_result_rows()
    df_cap, was_trunc, _ = sqls.execute_readonly_query(
        db_bytes, "SELECT n FROM nums", allowed_tables=["nums"], max_rows=999999
    )
    assert len(df_cap) == max_rows and was_trunc is True

    insights_src = (ROOT / "pages" / "insights.py").read_text(encoding="utf-8")
    assert "LIMIT 1000" not in insights_src and "max_rows=1000" not in insights_src

    # Rate limiting (shared per user_id across separate session dicts)
    bkt = "_verify_final_rl"
    sec.reset_rate_limit_bucket(bkt, "u1")
    sec.reset_rate_limit_bucket(bkt, "u2")
    assert sec.check_rate_limit({}, bucket_key=bkt, user_id="u1", max_per_minute=2, max_per_hour=10) is None
    assert sec.check_rate_limit({}, bucket_key=bkt, user_id="u1", max_per_minute=2, max_per_hour=10) is None
    assert sec.check_rate_limit({}, bucket_key=bkt, user_id="u1", max_per_minute=2, max_per_hour=10) is not None
    assert sec.check_rate_limit({}, bucket_key=bkt, user_id="u2", max_per_minute=2, max_per_hour=10) is None
    sec.reset_rate_limit_bucket(bkt, "u1")
    sec.reset_rate_limit_bucket(bkt, "u2")

    # Sensitive-data heuristics & redaction
    flagged = sec.detect_sensitive_columns(["department", "password", "api_key", "ssn", "credit_card"])
    assert "password" in flagged and "api_key" in flagged and "department" not in flagged
    scrubbed = sec.redact_sensitive_values("card=4111 1111 1111 1111")
    assert "4111 1111 1111 1111" not in scrubbed

    return f"Isolation, RLS/private bucket schema, SQL timeout, row cap ({max_rows}), rate limit & redaction OK"


# ---------------------------------------------------------------------------
# 7. Auth Persistence, Landing Page, Navigation, Legal Pages & Contact Removal
# ---------------------------------------------------------------------------
def check_auth_landing_legal_and_nav() -> str:
    import app
    from components import ui_components as ui
    from services import session_store as ss

    # Encrypted refresh-token cookie round-trip, tamper & TTL rejection
    sealed = ss.encrypt_refresh_token("rt_verify_final_sample")
    assert sealed and "rt_verify_final_sample" not in sealed
    assert ss.decrypt_refresh_token(sealed) == "rt_verify_final_sample"
    tampered = sealed[:-2] + ("AA" if sealed[-2:] != "AA" else "BB")
    assert ss.decrypt_refresh_token(tampered) is None
    assert ss.decrypt_refresh_token(sealed, max_age_seconds=-1) is None

    # Routes & Contact removal
    assert app.PUBLIC_LEGAL_PAGES == ("privacy", "terms")
    for route in ("dashboard", "query_workspace", "databases", "schema_explorer", "history", "insights", "profile"):
        assert route in app.PAGE_ROUTES, f"Missing route: {route}"
    assert "contact" not in app.PUBLIC_LEGAL_PAGES and "contact" not in app.PAGE_ROUTES

    # Verify logged-out visitor cannot open private route via URL params
    fake_st = MagicMock()
    fake_st.session_state = {"public_view": "landing"}
    fake_st.query_params = {"page": "history"}
    with patch.object(app, "st", fake_st), \
         patch.object(app, "inject_css"), \
         patch.object(app, "_ensure_fresh_session", return_value=None), \
         patch.object(app, "render_landing_page") as mock_lp, \
         patch.object(app, "render_sidebar") as mock_sb, \
         patch.object(app, "flush_pending_cookie_action"):
        app.main()
    assert mock_lp.called and not mock_sb.called and "page" not in fake_st.query_params

    # Verify landing page content & quarterly SQL
    import html as _html

    lp_src = (ROOT / "components" / "landing_page.py").read_text(encoding="utf-8")
    plain_lp = _html.unescape(re.sub(r"<[^>]+>", " ", lp_src))
    plain_lp_norm = re.sub(r"\s+", " ", plain_lp)
    assert "QueryMind AI" in lp_src, "QueryMind AI branding missing from landing page"
    assert "Your Data. Your Questions. Instant SQL." in plain_lp_norm, "Hero headline missing from landing page"
    assert "WHERE sale_date >=" in plain_lp_norm, "Quarterly SQL date filter missing from landing page"

    # Legal pages clean & Contact completely removed
    legal_src = (ROOT / "components" / "legal_pages.py").read_text(encoding="utf-8")
    for forbidden in (
        "[Placeholder:", "placeholder", "your-domain.example", "Draft Placeholder",
        "Effective Date:", "Last Updated:", "?page=contact", "_render_contact",
        "<h4>", "<p>", "<ul>", "<li>", "<strong>", "<code>",
    ):
        assert forbidden.lower() not in legal_src.lower(), f"Forbidden token in legal_pages.py: {forbidden}"
    assert not re.search(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}", legal_src)
    assert "not flagged `httponly`" in legal_src.lower()
    assert "does not guarantee zero data retention" in legal_src.lower()

    footer = ui.render_footer_html()
    assert "?page=privacy" in footer and "?page=terms" in footer and "?page=contact" not in footer

    for p in _iter_project_files({".py"}):
        if p.resolve() == pathlib.Path(__file__).resolve():
            continue
        assert "?page=contact" not in p.read_text(encoding="utf-8", errors="ignore").lower(), (
            f"Leftover ?page=contact in {p.relative_to(ROOT)}"
        )

    profile_src = (ROOT / "pages" / "profile.py").read_text(encoding="utf-8")
    assert 'typed.strip() == "DELETE"' in profile_src and "profile_delete_ack" in profile_src

    return "Auth cookie, private-route protection, landing SQL, clean legal pages & Contact removal OK"


# ---------------------------------------------------------------------------
# 8. Secret & API Key Exposure Scan
# ---------------------------------------------------------------------------
def check_secret_exposure() -> str:
    gitignore = (ROOT / ".gitignore").read_text(encoding="utf-8")
    assert ".streamlit/secrets.toml" in gitignore and ".env" in gitignore

    ex_secrets = (ROOT / ".streamlit" / "secrets.toml.example").read_text(encoding="utf-8")
    for key_line in ('GEMINI_API_KEY = ""', 'GROQ_API_KEY = ""', 'OPENROUTER_API_KEY = ""', 'SESSION_SECRET = ""'):
        assert key_line in ex_secrets, f"Example secrets key is not blank: {key_line}"
    assert "service_role" not in ex_secrets.lower()

    patterns = [
        ("Google API key", re.compile(r"\bAIza[0-9A-Za-z\-_]{25,}\b")),
        ("OpenAI/OpenRouter key", re.compile(r"\bsk-[A-Za-z0-9\-_]{24,}\b")),
        ("Groq key", re.compile(r"\bgsk_[A-Za-z0-9]{24,}\b")),
        ("Supabase secret key", re.compile(r"\bsb_secret_[A-Za-z0-9\-_]{16,}\b")),
        ("JWT token", re.compile(r"\beyJ[A-Za-z0-9\-_]{20,}\.[A-Za-z0-9\-_]{20,}\.[A-Za-z0-9\-_]{12,}\b")),
    ]
    findings: list[str] = []
    for p in _iter_project_files({".py", ".css", ".sql", ".md", ".txt", ".example", ".toml"}):
        if p.resolve() == pathlib.Path(__file__).resolve():
            continue
        content = p.read_text(encoding="utf-8", errors="ignore")
        for label, rgx in patterns:
            if rgx.search(content):
                findings.append(f"{p.relative_to(ROOT)} [{label}]")
        if p.suffix == ".py" and "create_client" in content and "service_role" in content.lower():
            findings.append(f"{p.relative_to(ROOT)} [service_role client]")

    assert not findings, f"Potential exposed secrets detected: {findings}"
    return "No hardcoded API keys, JWTs, or service_role clients found (.streamlit/secrets.toml excluded from scan)"


def main() -> int:
    print("=" * 68)
    print("QueryMind AI — Consolidated Final Verification (Non-Destructive)")
    print(f"Project root: {ROOT}")
    print("=" * 68)

    checks = [
        ("Syntax", check_syntax),
        ("Imports", check_imports),
        ("Branding & CSS", check_branding_and_assets),
        ("Upload Config", check_upload_configuration),
        ("Uploader Labels", check_uploader_labels),
        ("Validation & Streaming", check_validation_streaming_and_csv),
        ("Security & Isolation", check_security_and_isolation),
        ("Auth/Landing/Legal/Nav", check_auth_landing_legal_and_nav),
        ("Secret Exposure Scan", check_secret_exposure),
    ]

    for section, fn in checks:
        run_check(section, fn)

    # Honest manual-check reminders (non-blocking WARNINGs)
    _warn(
        "Manual Check",
        "Verify live Supabase RLS/Storage isolation with two real test accounts and confirm "
        "`user-databases` is Private in Supabase Dashboard.",
    )
    _warn(
        "Manual Check",
        "Test real file upload & account deletion RPC (`delete_my_account()`) on live Supabase "
        "after applying `supabase/schema.sql`.",
    )
    _warn(
        "Manual Check",
        "Verify `.streamlit/secrets.toml` (not read by this script) and deployed Streamlit Cloud "
        "Secrets contain valid credentials without exposing them in Git.",
    )

    print("-" * 68)
    print(f"SUMMARY: {PASS_COUNT} PASS | {FAIL_COUNT} FAIL | {WARN_COUNT} WARNING")
    print("=" * 68)
    return 1 if FAIL_COUNT > 0 else 0


if __name__ == "__main__":
    raise SystemExit(main())
