"""Supabase Authentication and user profile management for QueryMind AI."""

from __future__ import annotations

from typing import Any, Dict, Tuple

from services.supabase_service import (
    create_anon_client,
    create_user_client,
    is_supabase_configured,
)
from utils.security import redact_secrets


def _extract_error_message(exc: Exception, fallback: str = "Authentication failed.") -> str:
    """Convert Supabase / HTTP errors into clear user-facing messages."""
    raw = redact_secrets(str(exc) or "")
    lower = raw.lower()

    if "invalid login credentials" in lower:
        return "Incorrect email or password. Please try again."
    if "email not confirmed" in lower:
        return "Please verify your email address before logging in. Check your inbox for the confirmation link."
    if "user already registered" in lower or "already been registered" in lower:
        return "An account with this email already exists. Try logging in instead."
    if "password should be at least" in lower:
        return "Password does not meet the minimum length requirement."
    if "rate limit" in lower or "too many requests" in lower:
        return "Too many attempts. Please wait a minute and try again."
    if "network" in lower or "connection" in lower or "timed out" in lower:
        return "Unable to reach the authentication service. Please check your connection."
    if raw:
        return raw[:220]
    return fallback


def _session_to_dict(session: Any, user: Any, profile_name: str = "") -> Dict[str, Any]:
    """Normalize a Supabase Auth session and user object into a serializable dict."""
    metadata = getattr(user, "user_metadata", None) or {}
    if not isinstance(metadata, dict):
        metadata = {}

    full_name = (profile_name or metadata.get("full_name") or "").strip()
    created_at = getattr(user, "created_at", None)
    if created_at is not None and not isinstance(created_at, str):
        created_at = str(created_at)

    return {
        "user_id": str(getattr(user, "id", "")),
        "email": str(getattr(user, "email", "") or ""),
        "full_name": full_name,
        "created_at": created_at or "",
        "access_token": str(getattr(session, "access_token", "") or ""),
        "refresh_token": str(getattr(session, "refresh_token", "") or ""),
        "expires_at": getattr(session, "expires_at", None),
    }


def fetch_or_create_profile(access_token: str, user_id: str, email: str, full_name: str = "") -> Dict[str, Any]:
    """Fetch the authenticated user's profile row, creating it if missing."""
    client = create_user_client(access_token)
    try:
        resp = (
            client.table("users_profiles")
            .select("id, full_name, email, created_at")
            .eq("id", user_id)
            .limit(1)
            .execute()
        )
        rows = resp.data or []
        if rows:
            return rows[0]
    except Exception:
        pass

    # Fallback upsert in case the auth trigger wasn't executed yet
    payload = {
        "id": user_id,
        "full_name": (full_name or "").strip(),
        "email": (email or "").strip(),
    }
    try:
        upsert_resp = client.table("users_profiles").upsert(payload).execute()
        rows = upsert_resp.data or []
        if rows:
            return rows[0]
    except Exception:
        pass

    return payload


def register_user(full_name: str, email: str, password: str) -> Tuple[bool, str, Dict[str, Any] | None]:
    """
    Register a new user in Supabase Auth.
    Returns (success, message, auth_session_dict_or_none).
    If Supabase requires email confirmation, session will be None and success is True.
    """
    if not is_supabase_configured():
        return (
            False,
            "Supabase is not configured yet. Add SUPABASE_URL and SUPABASE_ANON_KEY to Streamlit Secrets.",
            None,
        )

    clean_name = full_name.strip()
    clean_email = email.strip().lower()

    try:
        client = create_anon_client()
        response = client.auth.sign_up(
            {
                "email": clean_email,
                "password": password,
                "options": {
                    "data": {
                        "full_name": clean_name,
                    }
                },
            }
        )

        user = getattr(response, "user", None)
        session = getattr(response, "session", None)

        if user is None:
            return False, "Account could not be created. Please try again.", None

        # Supabase returns an obfuscated empty identities list when email already exists
        identities = getattr(user, "identities", None)
        if identities is not None and len(identities) == 0:
            return False, "An account with this email already exists. Please log in.", None

        if session is not None and getattr(session, "access_token", None):
            profile = fetch_or_create_profile(
                access_token=session.access_token,
                user_id=str(user.id),
                email=clean_email,
                full_name=clean_name,
            )
            auth_data = _session_to_dict(session, user, profile_name=profile.get("full_name", clean_name))
            return True, "Account created successfully! Welcome to QueryMind AI.", auth_data

        return (
            True,
            "Account created! Please check your email inbox to confirm your account, then log in.",
            None,
        )
    except Exception as exc:
        return False, _extract_error_message(exc, "Could not create your account."), None


def login_user(email: str, password: str) -> Tuple[bool, str, Dict[str, Any] | None]:
    """Authenticate an existing user with Supabase Auth."""
    if not is_supabase_configured():
        return (
            False,
            "Supabase is not configured yet. Add SUPABASE_URL and SUPABASE_ANON_KEY to Streamlit Secrets.",
            None,
        )

    clean_email = email.strip().lower()
    try:
        client = create_anon_client()
        response = client.auth.sign_in_with_password(
            {
                "email": clean_email,
                "password": password,
            }
        )

        user = getattr(response, "user", None)
        session = getattr(response, "session", None)

        if not user or not session or not getattr(session, "access_token", None):
            return False, "Unable to sign in. Please verify your credentials.", None

        metadata = getattr(user, "user_metadata", None) or {}
        profile = fetch_or_create_profile(
            access_token=session.access_token,
            user_id=str(user.id),
            email=clean_email,
            full_name=str(metadata.get("full_name", "") or ""),
        )
        auth_data = _session_to_dict(session, user, profile_name=profile.get("full_name", ""))
        if not auth_data.get("created_at") and profile.get("created_at"):
            auth_data["created_at"] = str(profile["created_at"])

        return True, "Logged in successfully.", auth_data
    except Exception as exc:
        return False, _extract_error_message(exc, "Could not log in."), None


def refresh_user_session(refresh_token: str) -> Dict[str, Any] | None:
    """Refresh an expired Supabase access token using the refresh token."""
    if not refresh_token or not is_supabase_configured():
        return None
    try:
        client = create_anon_client()
        response = client.auth.refresh_session(refresh_token)
        user = getattr(response, "user", None)
        session = getattr(response, "session", None)
        if user and session and getattr(session, "access_token", None):
            return _session_to_dict(session, user)
    except Exception:
        return None
    return None


def send_password_reset(email: str) -> Tuple[bool, str]:
    """Send a password reset email via Supabase Auth."""
    if not is_supabase_configured():
        return (
            False,
            "Supabase is not configured yet. Add SUPABASE_URL and SUPABASE_ANON_KEY to Streamlit Secrets.",
        )

    clean_email = email.strip().lower()
    try:
        client = create_anon_client()
        client.auth.reset_password_for_email(clean_email)
        return (
            True,
            "If an account exists for that email, a password reset link has been sent. Please check your inbox.",
        )
    except Exception as exc:
        return False, _extract_error_message(exc, "Could not send password reset email.")


def logout_user(access_token: str | None = None, refresh_token: str | None = None) -> None:
    """Invalidate the current session in Supabase Auth (best effort)."""
    if not access_token or not is_supabase_configured():
        return
    try:
        client = create_user_client(access_token, refresh_token)
        client.auth.sign_out()
    except Exception:
        pass


def update_profile_name(
    access_token: str,
    refresh_token: str,
    user_id: str,
    new_full_name: str,
) -> Tuple[bool, str]:
    """Update the authenticated user's full name in both users_profiles and auth metadata."""
    clean_name = (new_full_name or "").strip()
    if len(clean_name) < 2:
        return False, "Full name must be at least 2 characters."
    if len(clean_name) > 100:
        return False, "Full name must be 100 characters or fewer."

    try:
        client = create_user_client(access_token, refresh_token)
        # Update users_profiles table scoped to authenticated user
        client.table("users_profiles").update({"full_name": clean_name}).eq("id", user_id).execute()

        # Sync user_metadata in Supabase Auth (best effort)
        try:
            client.auth.update_user({"data": {"full_name": clean_name}})
        except Exception:
            pass

        return True, "Profile name updated successfully."
    except Exception as exc:
        return False, _extract_error_message(exc, "Could not update profile name.")
