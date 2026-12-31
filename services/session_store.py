"""Secure browser-cookie session persistence for QueryMind AI.

Stores ONLY the Supabase refresh token inside a Fernet-encrypted browser cookie
(AES-128-CBC + HMAC-SHA256) so authenticated sessions survive browser refreshes
without ever placing access or refresh tokens in URLs, logs, or visible UI.
"""

from __future__ import annotations

import base64
import hashlib
import json
import logging
import time
from typing import Any

from cryptography.fernet import Fernet, InvalidToken

from utils.security import get_secret

logger = logging.getLogger("querymind")

SESSION_COOKIE_NAME = "qm_session"
SESSION_MAX_AGE_SECONDS = 7 * 24 * 60 * 60  # 7 days
_PENDING_ACTION_KEY = "_qm_pending_cookie_action"
_RESTORE_ATTEMPTED_KEY = "_qm_cookie_restore_attempted"

# Zero-UI Streamlit components v2 JS (executes directly in the app DOM)
_COOKIE_SYNC_JS = """
export default function(component) {
    const data = component && component.data;
    if (!data || !data.name) return;

    const name = String(data.name);
    const action = String(data.action || "");
    const value = String(data.value || "");
    const maxAge = Number(data.max_age || 0);
    const isSecure = Boolean(data.secure) || window.location.protocol === "https:";
    const secureFlag = isSecure ? "; Secure" : "";

    try {
        if (action === "set" && value) {
            document.cookie = `${name}=${encodeURIComponent(value)}; Path=/; SameSite=Lax; Max-Age=${maxAge}${secureFlag}`;
        } else if (action === "clear") {
            document.cookie = `${name}=; Path=/; SameSite=Lax; Max-Age=0${secureFlag}`;
        }
    } catch (err) {
        // Silently ignore if browser blocks cookie writes (session still works in-memory)
    }
}
"""

_COOKIE_COMPONENT = None


def _get_cookie_component():
    """Lazily register the Streamlit components v2 cookie sync component."""
    global _COOKIE_COMPONENT
    if _COOKIE_COMPONENT is not None:
        return _COOKIE_COMPONENT
    try:
        import streamlit.components.v2 as cv2

        _COOKIE_COMPONENT = cv2.component(
            "qm_session_cookie_sync",
            html='<div style="display:none;width:0;height:0;overflow:hidden;"></div>',
            css=":host { display: none !important; height: 0 !important; margin: 0 !important; padding: 0 !important; }",
            js=_COOKIE_SYNC_JS,
        )
        return _COOKIE_COMPONENT
    except Exception:
        return None


def _get_fernet() -> Fernet:
    """
    Build a deterministic Fernet cipher from SESSION_SECRET (if configured)
    or a domain-separated SHA-256 digest of the app's Supabase configuration.
    The key never leaves the server.
    """
    explicit = str(get_secret("SESSION_SECRET", "") or "").strip()
    if explicit:
        seed = f"querymind-explicit-v1:{explicit}"
    else:
        url = str(get_secret("SUPABASE_URL", "") or "").strip()
        anon_key = str(get_secret("SUPABASE_ANON_KEY", "") or "").strip()
        seed = f"querymind-derived-v1:{url}:{anon_key}"
    key_bytes = hashlib.sha256(seed.encode("utf-8")).digest()
    return Fernet(base64.urlsafe_b64encode(key_bytes))


def encrypt_refresh_token(refresh_token: str) -> str:
    """Encrypt a Supabase refresh token into an opaque, tamper-evident ciphertext."""
    token = (refresh_token or "").strip()
    if not token:
        return ""
    payload = json.dumps({"rt": token, "iat": int(time.time())}, separators=(",", ":")).encode("utf-8")
    return _get_fernet().encrypt(payload).decode("ascii")


def decrypt_refresh_token(cookie_value: str, max_age_seconds: int = SESSION_MAX_AGE_SECONDS) -> str | None:
    """Decrypt and validate a stored session cookie value."""
    raw = (cookie_value or "").strip()

    if not raw:
        logger.warning("Session cookie is empty.")
        return None

    try:
        from urllib.parse import unquote

        decoded = unquote(raw)
        plaintext = _get_fernet().decrypt(
            decoded.encode("ascii"),
            ttl=max_age_seconds,
        )
        data = json.loads(plaintext.decode("utf-8"))

        if not isinstance(data, dict):
            logger.warning("Session cookie payload has an invalid format.")
            return None

        token = str(data.get("rt") or "").strip()

        if not token:
            logger.warning("Session cookie contains no refresh token.")
            return None

        logger.info("Session cookie decrypted successfully.")
        return token

    except InvalidToken:
        logger.warning("Session cookie decryption failed or cookie expired.")
    except Exception as exc:
        logger.warning(
            "Session cookie processing failed: %s",
            type(exc).__name__,
        )

    return None
    """
    Decrypt and validate a stored session cookie value.
    Returns the refresh token string if authentic and unexpired, otherwise None.
    """
    raw = (cookie_value or "").strip()
    if not raw:
        return None
    try:
        from urllib.parse import unquote

        decoded = unquote(raw)
        plaintext = _get_fernet().decrypt(decoded.encode("ascii"), ttl=max_age_seconds)
        data = json.loads(plaintext.decode("utf-8"))
        if not isinstance(data, dict):
            return None
        rt = str(data.get("rt") or "").strip()
        return rt or None
    except (InvalidToken, ValueError, TypeError, json.JSONDecodeError):
        return None


def _is_https_request() -> bool:
    """Return True when the current Streamlit request is served over HTTPS."""
    try:
        import streamlit as st

        url = str(getattr(st.context, "url", "") or "").lower()
        return url.startswith("https://")
    except Exception:
        return False


def read_persisted_refresh_token() -> tuple[bool, str | None]:
    """
    Read and decrypt the persisted session cookie via st.context.cookies.
    Returns (cookie_was_present, decrypted_refresh_token_or_none).
    """
    try:
        import streamlit as st

        cookies = getattr(st.context, "cookies", None)
        if cookies is None:
            return False, None
        raw = cookies.get(SESSION_COOKIE_NAME)
        if not raw:
            return False, None
        token = decrypt_refresh_token(str(raw))
        return True, token
    except Exception as exc:
        logger.warning("Could not read session cookie: %s", type(exc).__name__)
        return False, None


def queue_session_cookie_save(refresh_token: str) -> None:
    """Queue an encrypted refresh-token cookie write for the next rendered pass."""
    import streamlit as st

    encrypted = encrypt_refresh_token(refresh_token)
    if encrypted:
        st.session_state[_PENDING_ACTION_KEY] = ("set", encrypted)


def queue_session_cookie_clear() -> None:
    """Queue deletion of the persisted session cookie for the next rendered pass."""
    import streamlit as st

    st.session_state[_PENDING_ACTION_KEY] = ("clear", "")


def flush_pending_cookie_action() -> None:
    """
    Mount the hidden cookie sync component if a save/clear action is queued.
    Must run on a pass that is NOT immediately aborted by st.rerun().
    """
    import streamlit as st

    action_pair = st.session_state.pop(_PENDING_ACTION_KEY, None)
    if not action_pair:
        return
    action, value = action_pair
    if action not in ("set", "clear"):
        return

    comp = _get_cookie_component()
    if comp is not None:
        try:
            comp(
                key="qm_cookie_sync_widget",
                data={
                    "name": SESSION_COOKIE_NAME,
                    "action": action,
                    "value": value if action == "set" else "",
                    "max_age": SESSION_MAX_AGE_SECONDS if action == "set" else 0,
                    "secure": _is_https_request(),
                },
                height=0,
            )
            return
        except Exception as exc:
            logger.warning("components.v2 cookie sync unavailable: %s", type(exc).__name__)

    # Safe fallback for older Streamlit versions (<1.50) without components.v2
    try:
        import streamlit.components.v1 as components

        secure_flag = "; Secure" if _is_https_request() else ""
        if action == "set" and value:
            safe_val = json.dumps(value)
            script = (
                f"<script>try{{window.parent.document.cookie="
                f"'{SESSION_COOKIE_NAME}=' + encodeURIComponent({safe_val}) + "
                f"'; Path=/; SameSite=Lax; Max-Age={SESSION_MAX_AGE_SECONDS}{secure_flag}';}}"
                f"catch(e){{}}</script>"
            )
        else:
            script = (
                f"<script>try{{window.parent.document.cookie="
                f"'{SESSION_COOKIE_NAME}=; Path=/; SameSite=Lax; Max-Age=0{secure_flag}';}}"
                f"catch(e){{}}</script>"
            )
        components.html(script, height=0, width=0)
    except Exception:
        pass


def mark_restore_attempted() -> None:
    import streamlit as st

    st.session_state[_RESTORE_ATTEMPTED_KEY] = True


def was_restore_attempted() -> bool:
    import streamlit as st

    return bool(st.session_state.get(_RESTORE_ATTEMPTED_KEY))
