"""
Leaksee — Direct Google OAuth Login & Per-User Google Drive Backup Service.

Uses Google OAuth 2.0 (PKCE) + Google Drive API v3 over HTTPS via ``httpx``:
- Step 1 (Identity Login): ``openid email profile`` -> signs user into Google and
  shifts/creates their representative Leaksee account on device.
- Step 2 (Drive Permission): Incremental authorization for ``drive.file`` scope ->
  backs up, restores, and archives transactions privately inside a dedicated
  ``Leaksee`` folder in each user's own 15 GB Google Drive.
"""

from __future__ import annotations

import base64
import hashlib
import json
import logging
import secrets
import time
from datetime import date, datetime, timedelta, timezone
from typing import Any, Dict, List, Optional, Tuple
from urllib.parse import parse_qs, quote, urlencode, urlparse

import httpx

from config.settings import DATABASE_PATH, GOOGLE_OAUTH_CLIENT_ID, GOOGLE_OAUTH_CLIENT_SECRET
from database.database import get_session
from database.models import Transaction
from services.profile_service import ProfileService
from services.supabase_service import SupabaseService

logger = logging.getLogger(__name__)

GOOGLE_AUTH_ENDPOINT = "https://accounts.google.com/o/oauth2/v2/auth"
GOOGLE_TOKEN_ENDPOINT = "https://oauth2.googleapis.com/token"
GOOGLE_USERINFO_ENDPOINT = "https://www.googleapis.com/oauth2/v3/userinfo"
GOOGLE_REVOKE_ENDPOINT = "https://oauth2.googleapis.com/revoke"
GOOGLE_DRIVE_FILES_ENDPOINT = "https://www.googleapis.com/drive/v3/files"
GOOGLE_DRIVE_UPLOAD_ENDPOINT = "https://www.googleapis.com/upload/drive/v3/files"

LOGIN_SCOPES = ["openid", "email", "profile"]
DRIVE_FILE_SCOPE = "https://www.googleapis.com/auth/drive.file"
DRIVE_SCOPES = LOGIN_SCOPES + [DRIVE_FILE_SCOPE]

BACKUP_FILENAME = "leaksee_backup.json"
ARCHIVE_FILENAME = "leaksee_archived_transactions.json"
DRIVE_FOLDER_NAME = "Leaksee"


class GoogleConfigError(RuntimeError):
    """Raised when Google OAuth Client ID is not bundled in the app."""


class GoogleAuthError(RuntimeError):
    """Raised on Google Sign-In failure."""


class GoogleDriveError(RuntimeError):
    """Raised when Google Drive API operations fail."""


class GoogleDriveService:
    """Client for Direct Google Sign-In and Per-User Google Drive Backup & Archive."""

    def __init__(self, timeout_seconds: float = 15.0) -> None:
        self._profile_service = ProfileService()
        self._supabase_helper = SupabaseService(timeout_seconds=timeout_seconds)
        self._timeout = timeout_seconds

    # ------------------------------------------------------------------
    # Configuration & Session State
    # ------------------------------------------------------------------

    def get_oauth_config(self, local_user_id: int) -> Tuple[str, str]:
        """Return (client_id, client_secret) from UserPreference or app config/env."""
        cid = (self._profile_service.get_preference(local_user_id, "google_oauth_client_id") or "").strip()
        csec = (self._profile_service.get_preference(local_user_id, "google_oauth_client_secret") or "").strip()
        if not cid and hasattr(self._profile_service, "list_users"):
            for u in self._profile_service.list_users():
                if not cid:
                    cid = (self._profile_service.get_preference(u.id, "google_oauth_client_id") or "").strip()
                if not csec:
                    csec = (self._profile_service.get_preference(u.id, "google_oauth_client_secret") or "").strip()
                if cid:
                    break
        cid = cid or GOOGLE_OAUTH_CLIENT_ID or ""
        csec = csec or GOOGLE_OAUTH_CLIENT_SECRET or ""
        return cid.strip(), csec.strip()

    def set_oauth_config(self, local_user_id: int, client_id: str, client_secret: str = "") -> None:
        self._profile_service.set_preference(local_user_id, "google_oauth_client_id", (client_id or "").strip())
        self._profile_service.set_preference(local_user_id, "google_oauth_client_secret", (client_secret or "").strip())

    def is_configured(self, local_user_id: int) -> bool:
        cid, _ = self.get_oauth_config(local_user_id)
        return bool(cid)

    def _require_config(self, local_user_id: int) -> Tuple[str, str]:
        cid, csec = self.get_oauth_config(local_user_id)
        if not cid:
            raise GoogleConfigError(
                "Google Sign-In requires a Google OAuth Client ID in this build (GOOGLE_OAUTH_CLIENT_ID in config/settings.py or .env)."
            )
        return cid, csec

    def _load_session(self, local_user_id: int) -> Optional[Dict[str, Any]]:
        raw = self._profile_service.get_preference(local_user_id, "google_session_json")
        if not raw:
            return None
        try:
            data = json.loads(raw)
            return data if isinstance(data, dict) else None
        except Exception:
            return None

    def _save_session(self, local_user_id: int, session_data: Dict[str, Any]) -> Dict[str, Any]:
        self._profile_service.set_preference(local_user_id, "google_session_json", json.dumps(session_data))
        if session_data.get("email"):
            self._profile_service.set_preference(local_user_id, "cloud_user_email", session_data["email"])
            self._profile_service.set_preference(local_user_id, "user_email", session_data["email"])
        if session_data.get("sub"):
            self._profile_service.set_preference(local_user_id, "cloud_user_id", f"google:{session_data['sub']}")
        self._profile_service.set_preference(
            local_user_id,
            "google_drive_connected",
            "1" if session_data.get("drive_connected") else "0",
        )
        return session_data

    def get_session_info(self, local_user_id: int) -> Dict[str, Any]:
        sess = self._load_session(local_user_id)
        if not sess or not sess.get("access_token"):
            return {
                "signed_in": False,
                "email": "",
                "name": "",
                "sub": "",
                "drive_connected": False,
                "drive_skipped": (self._profile_service.get_preference(local_user_id, "google_drive_skipped") == "1"),
                "last_backup_at": "",
                "cloud_archived_count": int(self._profile_service.get_preference(local_user_id, "google_drive_archived_count", "0") or 0),
            }
        scope_str = str(sess.get("scope") or "")
        drive_ok = bool(sess.get("drive_connected")) or (DRIVE_FILE_SCOPE in scope_str)
        return {
            "signed_in": True,
            "email": sess.get("email", ""),
            "name": sess.get("name", ""),
            "sub": sess.get("sub", ""),
            "drive_connected": drive_ok,
            "drive_skipped": (self._profile_service.get_preference(local_user_id, "google_drive_skipped") == "1"),
            "last_backup_at": self._profile_service.get_preference(local_user_id, "google_drive_last_backup_at", "") or "",
            "cloud_archived_count": int(self._profile_service.get_preference(local_user_id, "google_drive_archived_count", "0") or 0),
        }

    def set_drive_skipped(self, local_user_id: int, skipped: bool = True) -> None:
        self._profile_service.set_preference(local_user_id, "google_drive_skipped", "1" if skipped else "0")

    # ------------------------------------------------------------------
    # Two-Step Google OAuth (Login First -> Drive Permission Second)
    # ------------------------------------------------------------------

    def create_oauth_url(
        self,
        local_user_id: int,
        redirect_to: str,
        include_drive: bool = False,
        login_hint: str = "",
    ) -> Tuple[str, str]:
        """Build Google OAuth 2.0 PKCE authorize URL and persist verifier locally."""
        cid, _csec = self._require_config(local_user_id)
        code_verifier = secrets.token_urlsafe(48)
        digest = hashlib.sha256(code_verifier.encode("ascii")).digest()
        code_challenge = base64.urlsafe_b64encode(digest).rstrip(b"=").decode("ascii")

        self._profile_service.set_preference(local_user_id, "google_pkce_verifier", code_verifier)
        self._profile_service.set_preference(local_user_id, "google_oauth_redirect_to", redirect_to)
        self._profile_service.set_preference(local_user_id, "google_oauth_pending_drive", "1" if include_drive else "0")

        scopes = " ".join(DRIVE_SCOPES if include_drive else LOGIN_SCOPES)
        params: Dict[str, str] = {
            "client_id": cid,
            "redirect_uri": redirect_to,
            "response_type": "code",
            "scope": scopes,
            "code_challenge": code_challenge,
            "code_challenge_method": "S256",
            "access_type": "offline",
            "include_granted_scopes": "true",
            "prompt": "consent" if include_drive else "select_account",
        }
        if login_hint:
            params["login_hint"] = login_hint.strip()

        return f"{GOOGLE_AUTH_ENDPOINT}?{urlencode(params)}", code_challenge

    def exchange_oauth_code(
        self,
        local_user_id: int,
        auth_code: str,
        redirect_uri: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Exchange Google auth code for tokens, fetch user profile, and shift active Leaksee account."""
        clean_code = (auth_code or "").strip()
        if not clean_code:
            raise GoogleAuthError("Authorization code is required.")

        cid, csec = self._require_config(local_user_id)
        verifier = self._profile_service.get_preference(local_user_id, "google_pkce_verifier") or ""
        saved_redirect = redirect_uri or self._profile_service.get_preference(local_user_id, "google_oauth_redirect_to") or ""
        pending_drive = (self._profile_service.get_preference(local_user_id, "google_oauth_pending_drive") == "1")
        if not verifier and hasattr(self._profile_service, "list_users"):
            for u in self._profile_service.list_users():
                v = self._profile_service.get_preference(u.id, "google_pkce_verifier") or ""
                if v:
                    verifier = v
                    saved_redirect = saved_redirect or self._profile_service.get_preference(u.id, "google_oauth_redirect_to") or ""
                    pending_drive = pending_drive or (self._profile_service.get_preference(u.id, "google_oauth_pending_drive") == "1")
                    self._profile_service.set_preference(u.id, "google_pkce_verifier", "")
                    break
        if not verifier:
            raise GoogleAuthError("Google sign-in session expired. Please try again.")

        token_body: Dict[str, str] = {
            "code": clean_code,
            "client_id": cid,
            "code_verifier": verifier,
            "redirect_uri": saved_redirect,
            "grant_type": "authorization_code",
        }
        if csec:
            token_body["client_secret"] = csec

        with httpx.Client(timeout=self._timeout) as client:
            token_resp = client.post(GOOGLE_TOKEN_ENDPOINT, data=token_body)
            token_data = self._parse_json_response(token_resp, error_cls=GoogleAuthError)

            access_token = token_data.get("access_token", "")
            if not access_token:
                raise GoogleAuthError("Google sign-in failed: missing access token.")

            info_resp = client.get(
                GOOGLE_USERINFO_ENDPOINT,
                headers={"Authorization": f"Bearer {access_token}"},
            )
            user_info = self._parse_json_response(info_resp, error_cls=GoogleAuthError) if info_resp.text else {}

        email = str(user_info.get("email") or "").strip().lower()
        name = str(user_info.get("name") or "").strip()
        sub = str(user_info.get("sub") or "").strip()

        target_user, created_new = self._profile_service.find_or_create_cloud_account(
            email=email,
            cloud_user_id=f"google:{sub}" if sub else "",
            full_name=name,
        )

        # Preserve configured OAuth credentials on the new representative user row if switched
        if target_user.id != local_user_id:
            orig_cid = self._profile_service.get_preference(local_user_id, "google_oauth_client_id") or ""
            orig_csec = self._profile_service.get_preference(local_user_id, "google_oauth_client_secret") or ""
            if orig_cid:
                self._profile_service.set_preference(target_user.id, "google_oauth_client_id", orig_cid)
            if orig_csec:
                self._profile_service.set_preference(target_user.id, "google_oauth_client_secret", orig_csec)

        prev_sess = self._load_session(target_user.id) or {}
        granted_scope = str(token_data.get("scope") or prev_sess.get("scope") or "")
        drive_connected = (
            pending_drive
            or (DRIVE_FILE_SCOPE in granted_scope)
            or bool(prev_sess.get("drive_connected"))
        )
        expires_in = int(token_data.get("expires_in") or 3600)

        session_payload = {
            "access_token": access_token,
            "refresh_token": token_data.get("refresh_token") or prev_sess.get("refresh_token") or "",
            "expires_at": int(time.time()) + expires_in,
            "scope": granted_scope,
            "email": email or prev_sess.get("email") or "",
            "name": name or prev_sess.get("name") or "",
            "sub": sub or prev_sess.get("sub") or "",
            "drive_connected": drive_connected,
        }
        self._profile_service.set_preference(local_user_id, "google_pkce_verifier", "")
        self._save_session(target_user.id, session_payload)
        if drive_connected:
            self.set_drive_skipped(target_user.id, False)

        return {
            "signed_in": True,
            "email": session_payload["email"],
            "name": session_payload["name"],
            "sub": session_payload["sub"],
            "drive_connected": drive_connected,
            "local_user_id": target_user.id,
            "created_account": created_new,
        }

    def handle_oauth_callback_url(self, local_user_id: int, callback_url_or_route: str) -> Dict[str, Any]:
        """Parse Google OAuth callback URL/route and complete PKCE token exchange."""
        raw = (callback_url_or_route or "").strip()
        if not raw:
            raise GoogleAuthError("Empty Google OAuth callback.")

        parsed = urlparse(raw)
        params: Dict[str, List[str]] = {}
        for part in (parsed.query, parsed.fragment):
            if part:
                for k, v in parse_qs(part).items():
                    params.setdefault(k, []).extend(v)

        if "error" in params or "error_description" in params:
            err = (params.get("error_description") or params.get("error") or ["Google login cancelled"])[0]
            raise GoogleAuthError(f"Google Sign-In error: {err}")

        if "code" in params and params["code"][0]:
            return self.exchange_oauth_code(local_user_id, params["code"][0])

        if "://" not in raw and "?" not in raw and "#" not in raw and len(raw) >= 16:
            return self.exchange_oauth_code(local_user_id, raw)

        raise GoogleAuthError("No authorization code found in Google callback.")

    def logout(self, local_user_id: int) -> None:
        sess = self._load_session(local_user_id)
        if sess and sess.get("access_token"):
            try:
                with httpx.Client(timeout=self._timeout) as client:
                    client.post(GOOGLE_REVOKE_ENDPOINT, params={"token": sess["access_token"]})
            except Exception as ex:
                logger.debug("Google token revoke skipped: %s", ex)
        self._profile_service.set_preference(local_user_id, "google_session_json", "")
        self._profile_service.set_preference(local_user_id, "google_drive_connected", "0")

    def _ensure_valid_access_token(self, local_user_id: int, require_drive: bool = False) -> str:
        sess = self._load_session(local_user_id)
        if not sess or not sess.get("access_token"):
            raise GoogleAuthError("Please sign in with Google first.")

        if require_drive and not (sess.get("drive_connected") or DRIVE_FILE_SCOPE in str(sess.get("scope") or "")):
            raise GoogleDriveError("Google Drive permission has not been granted yet. Allow Drive access in Settings.")

        if int(sess.get("expires_at", 0)) <= int(time.time()) + 60 and sess.get("refresh_token"):
            cid, csec = self._require_config(local_user_id)
            body = {
                "client_id": cid,
                "refresh_token": sess["refresh_token"],
                "grant_type": "refresh_token",
            }
            if csec:
                body["client_secret"] = csec
            with httpx.Client(timeout=self._timeout) as client:
                resp = client.post(GOOGLE_TOKEN_ENDPOINT, data=body)
            if resp.status_code >= 400:
                raise GoogleAuthError("Google session expired. Please sign in again.")
            refreshed = resp.json()
            sess["access_token"] = refreshed.get("access_token", sess["access_token"])
            sess["expires_at"] = int(time.time()) + int(refreshed.get("expires_in") or 3600)
            if refreshed.get("scope"):
                sess["scope"] = refreshed["scope"]
            self._save_session(local_user_id, sess)

        return str(sess["access_token"])

    # ------------------------------------------------------------------
    # Per-User Google Drive Folder, Backup & Storage Optimization
    # ------------------------------------------------------------------

    def _ensure_leaksee_folder(self, local_user_id: int, token: str) -> str:
        cached = (self._profile_service.get_preference(local_user_id, "google_drive_folder_id") or "").strip()
        headers = {"Authorization": f"Bearer {token}"}
        with httpx.Client(timeout=self._timeout) as client:
            if cached:
                check = client.get(
                    f"{GOOGLE_DRIVE_FILES_ENDPOINT}/{cached}",
                    params={"fields": "id,trashed"},
                    headers=headers,
                )
                if check.status_code == 200 and not check.json().get("trashed"):
                    return cached

            q = f"name='{DRIVE_FOLDER_NAME}' and mimeType='application/vnd.google-apps.folder' and trashed=false"
            search = client.get(
                GOOGLE_DRIVE_FILES_ENDPOINT,
                params={"q": q, "fields": "files(id,name)", "spaces": "drive"},
                headers=headers,
            )
            data = self._parse_json_response(search, error_cls=GoogleDriveError)
            files = data.get("files") or []
            if files:
                folder_id = str(files[0]["id"])
            else:
                create_resp = client.post(
                    GOOGLE_DRIVE_FILES_ENDPOINT,
                    headers={**headers, "Content-Type": "application/json"},
                    json={"name": DRIVE_FOLDER_NAME, "mimeType": "application/vnd.google-apps.folder"},
                )
                folder_id = str(self._parse_json_response(create_resp, error_cls=GoogleDriveError)["id"])

        self._profile_service.set_preference(local_user_id, "google_drive_folder_id", folder_id)
        return folder_id

    def _find_drive_file_id(self, token: str, folder_id: str, filename: str) -> Optional[str]:
        headers = {"Authorization": f"Bearer {token}"}
        q = f"name='{filename}' and '{folder_id}' in parents and trashed=false"
        with httpx.Client(timeout=self._timeout) as client:
            resp = client.get(
                GOOGLE_DRIVE_FILES_ENDPOINT,
                params={"q": q, "fields": "files(id,name,modifiedTime)", "spaces": "drive"},
                headers=headers,
            )
        files = self._parse_json_response(resp, error_cls=GoogleDriveError).get("files") or []
        return str(files[0]["id"]) if files else None

    def _upload_json_to_drive(
        self,
        local_user_id: int,
        token: str,
        folder_id: str,
        filename: str,
        payload: Any,
    ) -> str:
        existing_id = self._find_drive_file_id(token, folder_id, filename)
        boundary = f"leaksee_{secrets.token_hex(8)}"
        meta: Dict[str, Any] = {"name": filename, "mimeType": "application/json"}
        if not existing_id:
            meta["parents"] = [folder_id]

        body_bytes = (
            f"--{boundary}\r\n"
            f"Content-Type: application/json; charset=UTF-8\r\n\r\n"
            f"{json.dumps(meta)}\r\n"
            f"--{boundary}\r\n"
            f"Content-Type: application/json; charset=UTF-8\r\n\r\n"
            f"{json.dumps(payload)}\r\n"
            f"--{boundary}--\r\n"
        ).encode("utf-8")

        headers = {
            "Authorization": f"Bearer {token}",
            "Content-Type": f"multipart/related; boundary={boundary}",
        }
        with httpx.Client(timeout=30.0) as client:
            if existing_id:
                resp = client.patch(
                    f"{GOOGLE_DRIVE_UPLOAD_ENDPOINT}/{existing_id}",
                    params={"uploadType": "multipart"},
                    headers=headers,
                    content=body_bytes,
                )
            else:
                resp = client.post(
                    GOOGLE_DRIVE_UPLOAD_ENDPOINT,
                    params={"uploadType": "multipart"},
                    headers=headers,
                    content=body_bytes,
                )
        data = self._parse_json_response(resp, error_cls=GoogleDriveError)
        return str(data.get("id") or existing_id or "")

    def _download_json_from_drive(self, token: str, folder_id: str, filename: str) -> Optional[Any]:
        file_id = self._find_drive_file_id(token, folder_id, filename)
        if not file_id:
            return None
        with httpx.Client(timeout=30.0) as client:
            resp = client.get(
                f"{GOOGLE_DRIVE_FILES_ENDPOINT}/{file_id}",
                params={"alt": "media"},
                headers={"Authorization": f"Bearer {token}"},
            )
        return self._parse_json_response(resp, error_cls=GoogleDriveError)

    def backup_to_drive(self, local_user_id: int) -> Dict[str, Any]:
        """Back up the active Leaksee account into the user's private Google Drive Leaksee folder."""
        token = self._ensure_valid_access_token(local_user_id, require_drive=True)
        folder_id = self._ensure_leaksee_folder(local_user_id, token)
        payload = self._supabase_helper.build_backup_payload(local_user_id)
        file_id = self._upload_json_to_drive(local_user_id, token, folder_id, BACKUP_FILENAME, payload)

        now_label = datetime.now().strftime("%d %b %Y, %I:%M %p")
        self._profile_service.set_preference(local_user_id, "google_drive_last_backup_at", now_label)
        self._profile_service.set_preference(local_user_id, "last_cloud_sync_timestamp", now_label)
        if file_id:
            self._profile_service.set_preference(local_user_id, "google_drive_backup_file_id", file_id)

        return {
            "backed_up": True,
            "file_id": file_id,
            "transactions_backed_up": len(payload["transactions"]),
            "categories_backed_up": len(payload["categories"]),
            "subscriptions_backed_up": len(payload["subscriptions"]),
            "synced_at": now_label,
        }

    def restore_from_drive(self, local_user_id: int) -> Dict[str, Any]:
        """Download leaksee_backup.json from this user's own Google Drive and apply locally."""
        token = self._ensure_valid_access_token(local_user_id, require_drive=True)
        folder_id = self._ensure_leaksee_folder(local_user_id, token)
        payload = self._download_json_from_drive(token, folder_id, BACKUP_FILENAME)
        if not payload or not isinstance(payload, dict):
            return {
                "found": False,
                "restored_categories": 0,
                "restored_transactions": 0,
                "restored_subscriptions": 0,
            }
        res = self._supabase_helper.apply_backup_payload(local_user_id, payload)
        return {"found": True, **res}

    def optimize_local_storage(self, local_user_id: int, keep_days: int = 90) -> Dict[str, Any]:
        """Move older transactions into leaksee_archived_transactions.json on user's Google Drive and vacuum SQLite."""
        token = self._ensure_valid_access_token(local_user_id, require_drive=True)
        cutoff = date.today() - timedelta(days=max(1, keep_days))

        db_before = DATABASE_PATH.stat().st_size if DATABASE_PATH.exists() else 0
        rows_to_archive: List[Dict[str, Any]] = []
        ids_to_delete: List[int] = []

        with get_session() as session:
            old_txns = (
                session.query(Transaction)
                .filter(Transaction.user_id == local_user_id, Transaction.transaction_date < cutoff)
                .all()
            )
            for t in old_txns:
                ids_to_delete.append(t.id)
                rows_to_archive.append({
                    "source_txn_id": t.id,
                    "transaction_type": t.transaction_type.value if hasattr(t.transaction_type, "value") else str(t.transaction_type),
                    "amount_paise": t.amount_paise,
                    "description": t.description,
                    "transaction_date": t.transaction_date.isoformat(),
                    "category_name": t.category.name if t.category else "General",
                    "subcategory_name": t.subcategory.name if t.subcategory else None,
                    "created_at": t.created_at.isoformat() if t.created_at else None,
                })

        if not rows_to_archive:
            return {"archived_count": 0, "reclaimed_bytes": 0, "db_size_after_bytes": db_before}

        folder_id = self._ensure_leaksee_folder(local_user_id, token)
        existing = self._download_json_from_drive(token, folder_id, ARCHIVE_FILENAME)
        existing_list = existing if isinstance(existing, list) else []
        seen_ids = {r.get("source_txn_id") for r in existing_list if r.get("source_txn_id") is not None}
        merged = existing_list + [r for r in rows_to_archive if r.get("source_txn_id") not in seen_ids]
        self._upload_json_to_drive(local_user_id, token, folder_id, ARCHIVE_FILENAME, merged)

        with get_session() as session:
            session.query(Transaction).filter(
                Transaction.user_id == local_user_id,
                Transaction.id.in_(ids_to_delete),
            ).delete(synchronize_session=False)
            session.commit()

        self._supabase_helper._vacuum_local_db()
        db_after = DATABASE_PATH.stat().st_size if DATABASE_PATH.exists() else 0
        self._profile_service.set_preference(local_user_id, "google_drive_archived_count", str(len(merged)))

        return {
            "archived_count": len(rows_to_archive),
            "reclaimed_bytes": max(0, db_before - db_after),
            "db_size_after_bytes": db_after,
        }

    def restore_archived_from_drive(self, local_user_id: int) -> Dict[str, Any]:
        """Download archived historical transactions from this user's Google Drive back to local SQLite."""
        token = self._ensure_valid_access_token(local_user_id, require_drive=True)
        folder_id = self._ensure_leaksee_folder(local_user_id, token)
        archived = self._download_json_from_drive(token, folder_id, ARCHIVE_FILENAME)
        if not archived or not isinstance(archived, list):
            return {"restored_count": 0}
        res = self._supabase_helper.apply_backup_payload(local_user_id, {"transactions": archived})
        self._profile_service.set_preference(local_user_id, "google_drive_archived_count", "0")
        return {"restored_count": res["restored_transactions"]}

    def get_storage_stats(self, local_user_id: int) -> Dict[str, Any]:
        stats = self._supabase_helper.get_storage_stats(local_user_id)
        drive_archived = int(self._profile_service.get_preference(local_user_id, "google_drive_archived_count", "0") or 0)
        stats["drive_archived_count"] = drive_archived
        return stats

    # ------------------------------------------------------------------
    # Portable Uninstall-Safe Backup Bytes (Android System File Picker / Drive)
    # ------------------------------------------------------------------

    def export_backup_bytes(self, local_user_id: int) -> Tuple[str, bytes]:
        """Serialize full Leaksee user account into portable JSON bytes for Drive/Files save."""
        payload = self._supabase_helper.build_backup_payload(local_user_id)
        filename = f"leaksee_backup_{date.today().isoformat()}.json"
        raw = json.dumps(payload, indent=2, ensure_ascii=False).encode("utf-8")
        return filename, raw

    def import_backup_bytes(self, local_user_id: int, raw_bytes: bytes) -> Dict[str, Any]:
        """Validate and restore portable Leaksee JSON backup bytes from Drive/Files."""
        if not raw_bytes:
            raise ValueError("Selected backup file is empty.")
        try:
            payload = json.loads(raw_bytes.decode("utf-8"))
        except Exception as ex:
            raise ValueError(f"Selected file is not a valid Leaksee backup JSON: {ex}") from ex

        if not isinstance(payload, dict) or not any(
            k in payload for k in ("profile", "categories", "transactions", "subscriptions")
        ):
            raise ValueError("Selected file is not a valid Leaksee backup.")

        res = self._supabase_helper.apply_backup_payload(local_user_id, payload)
        try:
            self._profile_service.set_active_user(local_user_id)
        except Exception:
            pass
        now_str = datetime.now().strftime("today, %I:%M %p")
        self._profile_service.set_preference(local_user_id, "last_cloud_sync_timestamp", now_str)
        return res

    @staticmethod
    def _parse_json_response(resp: httpx.Response, error_cls=RuntimeError) -> Any:
        if resp.status_code >= 400:
            try:
                data = resp.json()
                if isinstance(data, dict):
                    err = data.get("error")
                    if isinstance(err, dict):
                        msg = err.get("message") or str(err)
                    else:
                        msg = data.get("error_description") or err or data.get("message") or resp.text
                    raise error_cls(str(msg))
            except error_cls:
                raise
            except Exception:
                pass
            raise error_cls(f"HTTP {resp.status_code}: {resp.text[:200]}")
        if not resp.text:
            return {}
        return resp.json()
