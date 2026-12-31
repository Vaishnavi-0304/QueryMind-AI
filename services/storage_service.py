"""Supabase Storage wrapper for per-user database files."""

from __future__ import annotations

from typing import Tuple

from services.supabase_service import create_user_client, get_storage_bucket
from utils.security import (
    SUPABASE_FREE_PLAN_MAX_MB,
    format_user_error,
    sanitize_filename,
)


def format_storage_upload_error(exc: Exception | str, file_size_bytes: int = 0) -> str:
    """Return a clear, honest error when Supabase Storage rejects or interrupts an upload."""
    raw = str(exc or "").lower()
    size_mb = round(file_size_bytes / (1024 * 1024), 1) if file_size_bytes > 0 else 0
    if any(
        marker in raw
        for marker in (
            "413",
            "entitytoolarge",
            "payload too large",
            "maximum allowed size",
            "file size limit",
            "exceeded the maximum",
            "object exceeded",
        )
    ):
        size_hint = f" ({size_mb} MB)" if size_mb else ""
        return (
            f"Supabase Storage rejected this upload{size_hint} because it exceeds the "
            f"maximum upload size ({SUPABASE_FREE_PLAN_MAX_MB} MB per file). "
            f"The current Supabase Free plan supports up to {SUPABASE_FREE_PLAN_MAX_MB} MB per individual file "
            "(Pro/Team plans allow higher limits in Storage Settings). No file metadata was saved."
        )
    if any(marker in raw for marker in ("quota", "insufficient storage", "storage limit", "507")):
        return (
            "Supabase Storage quota has been exceeded. Delete unused databases or upgrade your "
            "storage plan before uploading again. No file metadata was saved."
        )
    if any(
        marker in raw
        for marker in ("timeout", "timed out", "broken pipe", "connection aborted", "reset by peer", "eof")
    ):
        return (
            "The file upload timed out or was interrupted before finishing. "
            "No partial database record was saved — please check your connection and try again."
        )
    return format_user_error(exc, context="storage")


def build_storage_path(user_id: str, database_id: str, filename: str) -> str:
    """Build a strictly user-scoped storage path: <user_id>/<database_id>/<safe_filename>."""
    safe_name = sanitize_filename(filename)
    return f"{user_id}/{database_id}/{safe_name}"


def verify_path_ownership(storage_path: str, user_id: str) -> bool:
    """
    Verify server-side storage path belongs strictly to the authenticated user
    and contains no traversal segments or malformed separators.
    Expected layout: <user_id>/<database_id>/<filename>
    """
    if not storage_path or not user_id:
        return False
    raw = str(storage_path)
    lower = raw.lower()
    if "\x00" in raw or "\\" in raw or "%2e" in lower or "%2f" in lower or "%5c" in lower:
        return False
    normalized = raw.lstrip("/")
    if "//" in normalized:
        return False
    parts = normalized.split("/")
    if len(parts) < 3:
        return False
    if any(seg in ("", ".", "..") for seg in parts):
        return False
    return parts[0] == str(user_id)


def list_user_storage_paths(access_token: str, user_id: str) -> Tuple[bool, str, list[str]]:
    """List every object path inside the authenticated user's private storage prefix."""
    if not access_token or not user_id:
        return False, "Authentication required.", []
    bucket = get_storage_bucket()
    paths: list[str] = []
    try:
        client = create_user_client(access_token)
        top_entries = client.storage.from_(bucket).list(path=str(user_id)) or []
        for entry in top_entries:
            name = str(entry.get("name") or "").strip()
            if not name:
                continue
            # Folder entries in Supabase Storage have id == None
            if entry.get("id") is None:
                sub_prefix = f"{user_id}/{name}"
                sub_entries = client.storage.from_(bucket).list(path=sub_prefix) or []
                for sub in sub_entries:
                    sub_name = str(sub.get("name") or "").strip()
                    if sub_name:
                        full = f"{sub_prefix}/{sub_name}"
                        if verify_path_ownership(full, user_id):
                            paths.append(full)
            else:
                if not any(ch in name for ch in ("/", "\\", "\x00")) and name not in (".", ".."):
                    paths.append(f"{user_id}/{name}")
        return True, "", paths
    except Exception as exc:
        return False, format_user_error(exc, context="storage"), []


def upload_database_file(
    access_token: str,
    storage_path: str,
    file_bytes: bytes,
    user_id: str,
    content_type: str = "application/octet-stream",
) -> Tuple[bool, str]:
    """Upload raw database bytes to the user's private Supabase Storage folder."""
    if not verify_path_ownership(storage_path, user_id):
        return False, "Unauthorized storage path."

    bucket = get_storage_bucket()
    try:
        client = create_user_client(access_token)
        client.storage.from_(bucket).upload(
            path=storage_path,
            file=file_bytes,
            file_options={
                "content-type": content_type,
                "upsert": "true",
            },
        )
        return True, ""
    except Exception as exc:
        return False, format_storage_upload_error(exc, len(file_bytes or b""))


def upload_database_file_from_path(
    access_token: str,
    storage_path: str,
    file_path: str,
    user_id: str,
    content_type: str = "application/octet-stream",
) -> Tuple[bool, str]:
    """Stream-upload a database file directly from disk to private Supabase Storage."""
    import os

    if not verify_path_ownership(storage_path, user_id):
        return False, "Unauthorized storage path."
    if not file_path or not os.path.exists(file_path):
        return False, "Upload file could not be read from temporary storage."

    file_size = os.path.getsize(file_path)
    bucket = get_storage_bucket()
    try:
        client = create_user_client(access_token)
        with open(file_path, "rb") as fh:
            client.storage.from_(bucket).upload(
                path=storage_path,
                file=fh,
                file_options={
                    "content-type": content_type,
                    "upsert": "true",
                },
            )
        return True, ""
    except Exception as exc:
        return False, format_storage_upload_error(exc, file_size)


def download_database_file(
    access_token: str,
    storage_path: str,
    user_id: str,
) -> Tuple[bool, str, bytes | None]:
    """Download a user's database bytes from Supabase Storage after ownership check."""
    if not verify_path_ownership(storage_path, user_id):
        return False, "Access denied: you do not own this database file.", None

    bucket = get_storage_bucket()
    try:
        client = create_user_client(access_token)
        data = client.storage.from_(bucket).download(storage_path)
        if not isinstance(data, (bytes, bytearray)):
            return False, "Downloaded file content was invalid.", None
        return True, "", bytes(data)
    except Exception as exc:
        return False, format_user_error(exc, context="storage"), None


def delete_database_file(
    access_token: str,
    storage_path: str,
    user_id: str,
) -> Tuple[bool, str]:
    """Delete a user's database file from Supabase Storage after ownership check."""
    if not verify_path_ownership(storage_path, user_id):
        return False, "Access denied: you do not own this database file."

    bucket = get_storage_bucket()
    try:
        client = create_user_client(access_token)
        client.storage.from_(bucket).remove([storage_path])
        return True, ""
    except Exception as exc:
        return False, format_user_error(exc, context="storage")
