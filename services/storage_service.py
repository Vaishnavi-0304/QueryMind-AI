"""Supabase Storage wrapper for per-user database files."""

from __future__ import annotations

from typing import Tuple

from services.supabase_service import create_user_client, get_storage_bucket
from utils.security import redact_secrets, sanitize_filename


def build_storage_path(user_id: str, database_id: str, filename: str) -> str:
    """Build a strictly user-scoped storage path: <user_id>/<database_id>/<safe_filename>."""
    safe_name = sanitize_filename(filename)
    return f"{user_id}/{database_id}/{safe_name}"


def verify_path_ownership(storage_path: str, user_id: str) -> bool:
    """Verify server-side path prefix belongs strictly to the authenticated user."""
    if not storage_path or not user_id:
        return False
    normalized = storage_path.lstrip("/")
    return normalized.startswith(f"{user_id}/")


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
        return False, f"Storage upload failed: {redact_secrets(str(exc))[:220]}"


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
        return False, f"Storage download failed: {redact_secrets(str(exc))[:220]}", None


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
        return False, f"Storage deletion failed: {redact_secrets(str(exc))[:220]}"
