"""Supabase client configuration and per-user session client factory."""

from __future__ import annotations

from typing import Any, Tuple

from utils.security import get_secret

DEFAULT_STORAGE_BUCKET = "user-databases"


def get_supabase_config() -> dict[str, str]:
    """Load public Supabase configuration from Streamlit Secrets or environment."""
    url = str(get_secret("SUPABASE_URL", "") or "").strip().rstrip("/")
    anon_key = str(get_secret("SUPABASE_ANON_KEY", "") or "").strip()
    bucket = str(get_secret("SUPABASE_STORAGE_BUCKET", DEFAULT_STORAGE_BUCKET) or DEFAULT_STORAGE_BUCKET).strip()
    return {
        "url": url,
        "anon_key": anon_key,
        "bucket": bucket or DEFAULT_STORAGE_BUCKET,
    }


def is_supabase_configured() -> bool:
    """Return True when valid-looking Supabase URL and anon key are configured."""
    cfg = get_supabase_config()
    url = cfg["url"]
    key = cfg["anon_key"]
    if not url or not key:
        return False
    if "your-project-ref" in url or "your-supabase-anon" in key:
        return False
    return url.startswith("https://") or url.startswith("http://")


def get_storage_bucket() -> str:
    return get_supabase_config()["bucket"]


def create_anon_client() -> Any:
    """Create a fresh unauthenticated Supabase client using the anon public key."""
    if not is_supabase_configured():
        raise RuntimeError(
            "Supabase is not configured. Add SUPABASE_URL and SUPABASE_ANON_KEY "
            "to .streamlit/secrets.toml or Streamlit Community Cloud Secrets."
        )

    from supabase import create_client

    cfg = get_supabase_config()
    return create_client(cfg["url"], cfg["anon_key"])


def create_user_client(access_token: str, refresh_token: str | None = None) -> Any:
    """
    Create an isolated per-request Supabase client scoped strictly to the
    authenticated user's JWT so PostgreSQL and Storage RLS policies enforce
    strict per-user isolation. Never shares state across users.
    """
    if not access_token:
        raise PermissionError("Authentication required. Please log in again.")

    if not is_supabase_configured():
        raise RuntimeError("Supabase is not configured.")

    from supabase import create_client

    cfg = get_supabase_config()
    client = None

    # Prefer passing the user's JWT via ClientOptions headers so PostgREST & Storage
    # immediately authenticate every request as that user.
    try:
        from supabase.lib.client_options import SyncClientOptions

        options = SyncClientOptions(
            headers={"Authorization": f"Bearer {access_token}"},
            persist_session=False,
            auto_refresh_token=False,
        )
        client = create_client(cfg["url"], cfg["anon_key"], options=options)
    except Exception:
        try:
            from supabase import ClientOptions

            options = ClientOptions(
                headers={"Authorization": f"Bearer {access_token}"},
                persist_session=False,
                auto_refresh_token=False,
            )
            client = create_client(cfg["url"], cfg["anon_key"], options=options)
        except Exception:
            client = create_client(cfg["url"], cfg["anon_key"])

    # Ensure PostgREST explicitly carries the user's bearer token
    try:
        client.postgrest.auth(access_token)
    except Exception:
        pass

    # Attach auth session if refresh_token is supplied (needed for auth.update_user / sign_out)
    if refresh_token:
        try:
            client.auth.set_session(access_token, refresh_token)
        except Exception:
            pass

    return client


def check_supabase_connection() -> Tuple[bool, str]:
    """Quickly verify that Supabase URL and anon key are configured and reachable."""
    if not is_supabase_configured():
        return False, "Missing SUPABASE_URL or SUPABASE_ANON_KEY in Secrets."
    try:
        client = create_anon_client()
        # Probe auth settings endpoint indirectly via a harmless empty query or health check
        import requests

        cfg = get_supabase_config()
        resp = requests.get(
            f"{cfg['url']}/auth/v1/health",
            headers={"apikey": cfg["anon_key"]},
            timeout=6,
        )
        if resp.status_code == 200:
            _ = client  # ensure SDK instantiated cleanly
            return True, "Connected to Supabase."
        return False, f"Supabase returned HTTP {resp.status_code}."
    except Exception as exc:
        return False, f"Could not reach Supabase: {exc}"
