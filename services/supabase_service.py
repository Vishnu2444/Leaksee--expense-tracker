"""
Leaksee — Supabase Cloud Auth, Backup & Storage Optimization Service.

Uses Supabase Auth + PostgREST over HTTPS via ``httpx``:
- Register / Sign In / Sign Out / Token Refresh
- End-to-end JSON backup & restore of profile, categories, subcategories,
  transactions, recurring subscriptions, and preferences
- Cloud storage optimization: offloads older historical transactions to
  Supabase (`leaksee_archived_transactions`) and vacuums local SQLite to
  reclaim device storage, with on-demand restore.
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
from urllib.parse import parse_qs, quote, urlparse

import httpx
from sqlalchemy import text

from config.settings import APP_VERSION, DATABASE_PATH, SUPABASE_ANON_KEY, SUPABASE_URL
from database.database import get_engine, get_session
from database.models import (
    Category,
    CategorySource,
    RecurringSubscription,
    Subcategory,
    SubscriptionFrequency,
    Transaction,
    TransactionType,
    User,
    UserPreference,
)
from services.profile_service import ProfileService

logger = logging.getLogger(__name__)

_SECRET_PREF_KEYS = {
    "cloud_session_json",
    "supabase_anon_key",
    "oauth_pkce_verifier",
    "oauth_redirect_to",
}


class SupabaseConfigError(RuntimeError):
    """Raised when Supabase URL / Anon Key is missing or invalid."""


class SupabaseAuthError(RuntimeError):
    """Raised on authentication failure."""


class SupabaseService:
    """Client for Supabase Auth, Cloud Backup, and Local Storage Optimization."""

    def __init__(self, timeout_seconds: float = 15.0) -> None:
        self._profile_service = ProfileService()
        self._timeout = timeout_seconds

    # ------------------------------------------------------------------
    # Configuration & Session State
    # ------------------------------------------------------------------

    def get_config(self, local_user_id: int) -> Tuple[str, str]:
        """Return (supabase_url, anon_key) from UserPreference or app config/environment."""
        url = (self._profile_service.get_preference(local_user_id, "supabase_url") or "").strip().rstrip("/")
        key = (self._profile_service.get_preference(local_user_id, "supabase_anon_key") or "").strip()
        if (not url or not key) and hasattr(self._profile_service, "list_users"):
            for u in self._profile_service.list_users():
                if not url:
                    url = (self._profile_service.get_preference(u.id, "supabase_url") or "").strip().rstrip("/")
                if not key:
                    key = (self._profile_service.get_preference(u.id, "supabase_anon_key") or "").strip()
                if url and key:
                    break
        url = (url or SUPABASE_URL or "").strip().rstrip("/")
        key = (key or SUPABASE_ANON_KEY or "").strip()
        return url, key

    def set_config(self, local_user_id: int, supabase_url: str, anon_key: str) -> None:
        clean_url = (supabase_url or "").strip().rstrip("/")
        clean_key = (anon_key or "").strip()
        if clean_url and not (clean_url.startswith("https://") or clean_url.startswith("http://")):
            raise ValueError("Supabase URL must start with https://")
        self._profile_service.set_preference(local_user_id, "supabase_url", clean_url)
        self._profile_service.set_preference(local_user_id, "supabase_anon_key", clean_key)

    def is_configured(self, local_user_id: int) -> bool:
        url, key = self.get_config(local_user_id)
        return bool(url and key)

    def _require_config(self, local_user_id: int) -> Tuple[str, str]:
        url, key = self.get_config(local_user_id)
        if not url or not key:
            raise SupabaseConfigError(
                "Cloud server credentials are not bundled in this build yet. Add your Supabase URL & Anon Key to config/settings.py and rebuild."
            )
        return url, key

    def _load_session(self, local_user_id: int) -> Optional[Dict[str, Any]]:
        raw = self._profile_service.get_preference(local_user_id, "cloud_session_json")
        if not raw:
            return None
        try:
            data = json.loads(raw)
            return data if isinstance(data, dict) else None
        except Exception:
            return None

    def _save_session(self, local_user_id: int, payload: Dict[str, Any]) -> Dict[str, Any]:
        user_obj = payload.get("user") or {}
        expires_in = int(payload.get("expires_in") or 3600)
        session_data = {
            "access_token": payload.get("access_token", ""),
            "refresh_token": payload.get("refresh_token", ""),
            "user_id": user_obj.get("id") or payload.get("user_id", ""),
            "email": user_obj.get("email") or payload.get("email", ""),
            "expires_at": int(time.time()) + expires_in,
        }
        self._profile_service.set_preference(local_user_id, "cloud_session_json", json.dumps(session_data))
        if session_data["email"]:
            self._profile_service.set_preference(local_user_id, "cloud_user_email", session_data["email"])
        if session_data["user_id"]:
            self._profile_service.set_preference(local_user_id, "cloud_user_id", session_data["user_id"])
        return session_data

    def _activate_representative_account(
        self,
        origin_user_id: int,
        payload: Dict[str, Any],
        full_name: str = "",
    ) -> Tuple[int, Dict[str, Any], bool]:
        """Shift active Leaksee profile to the account matching this login and persist session on it."""
        user_obj = payload.get("user") or {}
        meta = user_obj.get("user_metadata") or {}
        email = (user_obj.get("email") or payload.get("email") or "").strip().lower()
        cloud_uid = (user_obj.get("id") or payload.get("user_id") or "").strip()
        resolved_name = (
            full_name
            or meta.get("full_name")
            or meta.get("name")
            or ""
        ).strip()

        target_user, created_new = self._profile_service.find_or_create_cloud_account(
            email=email,
            cloud_user_id=cloud_uid,
            full_name=resolved_name,
        )
        # Preserve configured backend keys if origin user had them in preferences
        if target_user.id != origin_user_id:
            orig_url = self._profile_service.get_preference(origin_user_id, "supabase_url") or ""
            orig_key = self._profile_service.get_preference(origin_user_id, "supabase_anon_key") or ""
            if orig_url:
                self._profile_service.set_preference(target_user.id, "supabase_url", orig_url)
            if orig_key:
                self._profile_service.set_preference(target_user.id, "supabase_anon_key", orig_key)

        sess = self._save_session(target_user.id, payload)
        if created_new:
            try:
                self.restore_from_cloud(target_user.id)
            except Exception as ex:
                logger.debug("Auto-restore skipped for newly created account %d: %s", target_user.id, ex)
        return target_user.id, sess, created_new

    def get_session_info(self, local_user_id: int) -> Dict[str, Any]:
        sess = self._load_session(local_user_id)
        if not sess or not sess.get("access_token"):
            return {"signed_in": False, "email": "", "cloud_user_id": ""}
        return {
            "signed_in": True,
            "email": sess.get("email", ""),
            "cloud_user_id": sess.get("user_id", ""),
        }

    # ------------------------------------------------------------------
    # Authentication (Register / Login / Refresh / Logout)
    # ------------------------------------------------------------------

    def register(
        self,
        local_user_id: int,
        email: str,
        password: str,
        full_name: str = "",
    ) -> Dict[str, Any]:
        clean_email = (email or "").strip().lower()
        if "@" not in clean_email or "." not in clean_email.split("@")[-1]:
            raise ValueError("Please enter a valid email address.")
        if not password or len(password) < 6:
            raise ValueError("Password must be at least 6 characters.")

        url, key = self._require_config(local_user_id)
        headers = {"apikey": key, "Content-Type": "application/json"}
        body: Dict[str, Any] = {"email": clean_email, "password": password}
        if full_name.strip():
            body["data"] = {"full_name": full_name.strip()}

        with httpx.Client(timeout=self._timeout) as client:
            resp = client.post(f"{url}/auth/v1/signup", headers=headers, json=body)

        data = self._parse_json_response(resp, error_cls=SupabaseAuthError)
        if data.get("access_token"):
            target_uid, sess, created_new = self._activate_representative_account(
                local_user_id, data, full_name=full_name
            )
            return {
                "signed_in": True,
                "confirmation_required": False,
                "email": sess["email"],
                "cloud_user_id": sess["user_id"],
                "local_user_id": target_uid,
                "created_account": created_new,
            }

        # Email confirmation may be enabled in Supabase project
        user_obj = data.get("user") or data
        self._profile_service.set_preference(local_user_id, "cloud_user_email", clean_email)
        return {
            "signed_in": False,
            "confirmation_required": True,
            "email": user_obj.get("email", clean_email),
            "cloud_user_id": user_obj.get("id", ""),
        }

    def login(self, local_user_id: int, email: str, password: str) -> Dict[str, Any]:
        clean_email = (email or "").strip().lower()
        if not clean_email or not password:
            raise ValueError("Email and password are required.")

        url, key = self._require_config(local_user_id)
        headers = {"apikey": key, "Content-Type": "application/json"}
        body = {"email": clean_email, "password": password}

        with httpx.Client(timeout=self._timeout) as client:
            resp = client.post(
                f"{url}/auth/v1/token",
                params={"grant_type": "password"},
                headers=headers,
                json=body,
            )

        data = self._parse_json_response(resp, error_cls=SupabaseAuthError)
        if not data.get("access_token"):
            raise SupabaseAuthError("Sign in failed: missing access token.")
        target_uid, sess, created_new = self._activate_representative_account(local_user_id, data)
        return {
            "signed_in": True,
            "email": sess["email"],
            "cloud_user_id": sess["user_id"],
            "local_user_id": target_uid,
            "created_account": created_new,
        }

    def logout(self, local_user_id: int) -> None:
        sess = self._load_session(local_user_id)
        if sess and sess.get("access_token") and self.is_configured(local_user_id):
            url, key = self.get_config(local_user_id)
            try:
                with httpx.Client(timeout=self._timeout) as client:
                    client.post(
                        f"{url}/auth/v1/logout",
                        headers={
                            "apikey": key,
                            "Authorization": f"Bearer {sess['access_token']}",
                        },
                    )
            except Exception as ex:
                logger.debug("Supabase logout request failed (clearing local session anyway): %s", ex)

        self._profile_service.set_preference(local_user_id, "cloud_session_json", "")

    # ------------------------------------------------------------------
    # Google OAuth (PKCE + Deep Link / Localhost Callback)
    # ------------------------------------------------------------------

    def create_google_oauth_url(
        self,
        local_user_id: int,
        redirect_to: str = "leaksee://auth-callback",
    ) -> Tuple[str, str]:
        """Build Supabase Google OAuth PKCE authorize URL and store verifier locally."""
        url, _key = self._require_config(local_user_id)
        code_verifier = secrets.token_urlsafe(48)
        digest = hashlib.sha256(code_verifier.encode("ascii")).digest()
        code_challenge = base64.urlsafe_b64encode(digest).rstrip(b"=").decode("ascii")
        self._profile_service.set_preference(local_user_id, "oauth_pkce_verifier", code_verifier)
        self._profile_service.set_preference(local_user_id, "oauth_redirect_to", redirect_to)

        auth_url = (
            f"{url}/auth/v1/authorize"
            f"?provider=google"
            f"&redirect_to={quote(redirect_to, safe='')}"
            f"&code_challenge={quote(code_challenge, safe='')}"
            f"&code_challenge_method=s256"
        )
        return auth_url, code_challenge

    def exchange_oauth_code(self, local_user_id: int, auth_code: str) -> Dict[str, Any]:
        """Exchange a Supabase OAuth PKCE authorization code for a Cloud session."""
        clean_code = (auth_code or "").strip()
        if not clean_code:
            raise ValueError("Authorization code is required.")

        url, key = self._require_config(local_user_id)
        verifier = self._profile_service.get_preference(local_user_id, "oauth_pkce_verifier") or ""
        if not verifier:
            raise SupabaseAuthError("OAuth PKCE session expired. Please tap Continue with Google again.")

        with httpx.Client(timeout=self._timeout) as client:
            resp = client.post(
                f"{url}/auth/v1/token",
                params={"grant_type": "pkce"},
                headers={"apikey": key, "Content-Type": "application/json"},
                json={"auth_code": clean_code, "code_verifier": verifier},
            )

        data = self._parse_json_response(resp, error_cls=SupabaseAuthError)
        if not data.get("access_token"):
            raise SupabaseAuthError("Google sign-in failed: missing access token.")
        self._profile_service.set_preference(local_user_id, "oauth_pkce_verifier", "")
        target_uid, sess, created_new = self._activate_representative_account(local_user_id, data)
        return {
            "signed_in": True,
            "email": sess["email"],
            "cloud_user_id": sess["user_id"],
            "local_user_id": target_uid,
            "created_account": created_new,
        }

    def handle_oauth_callback_url(self, local_user_id: int, callback_url_or_route: str) -> Dict[str, Any]:
        """Handle redirect URL/route containing ?code=... or #access_token=... from Google OAuth."""
        raw = (callback_url_or_route or "").strip()
        if not raw:
            raise SupabaseAuthError("Empty OAuth callback received.")

        parsed = urlparse(raw)
        params: Dict[str, List[str]] = {}
        for qs_part in (parsed.query, parsed.fragment):
            if qs_part:
                for k, v in parse_qs(qs_part).items():
                    params.setdefault(k, []).extend(v)

        if "error_description" in params or "error" in params:
            msg = (params.get("error_description") or params.get("error") or ["OAuth failed"])[0]
            raise SupabaseAuthError(f"Google sign-in failed: {msg}")

        if "code" in params and params["code"][0]:
            return self.exchange_oauth_code(local_user_id, params["code"][0])

        if "access_token" in params and params["access_token"][0]:
            access_token = params["access_token"][0]
            refresh_token = (params.get("refresh_token") or [""])[0]
            expires_in_raw = (params.get("expires_in") or ["3600"])[0]
            url, key = self._require_config(local_user_id)
            user_obj: Dict[str, Any] = {}
            with httpx.Client(timeout=self._timeout) as client:
                resp = client.get(
                    f"{url}/auth/v1/user",
                    headers={
                        "apikey": key,
                        "Authorization": f"Bearer {access_token}",
                    },
                )
            if resp.status_code < 400 and resp.text:
                user_obj = resp.json()

            self._profile_service.set_preference(local_user_id, "oauth_pkce_verifier", "")
            payload = {
                "access_token": access_token,
                "refresh_token": refresh_token,
                "expires_in": int(expires_in_raw) if str(expires_in_raw).isdigit() else 3600,
                "user": user_obj,
            }
            target_uid, sess, created_new = self._activate_representative_account(local_user_id, payload)
            return {
                "signed_in": True,
                "email": sess["email"],
                "cloud_user_id": sess["user_id"],
                "local_user_id": target_uid,
                "created_account": created_new,
            }

        # Fallback: user pasted raw code directly without URL wrapper
        if "://" not in raw and "?" not in raw and "#" not in raw and len(raw) >= 16:
            return self.exchange_oauth_code(local_user_id, raw)

        raise SupabaseAuthError("No authorization code or access token found in Google callback URL.")

    def _ensure_valid_session(self, local_user_id: int) -> Dict[str, Any]:
        url, key = self._require_config(local_user_id)
        sess = self._load_session(local_user_id)
        if not sess or not sess.get("access_token"):
            raise SupabaseAuthError("Please sign in to your Cloud Account first.")

        # Refresh token if within 60s of expiry
        if int(sess.get("expires_at", 0)) <= int(time.time()) + 60 and sess.get("refresh_token"):
            with httpx.Client(timeout=self._timeout) as client:
                resp = client.post(
                    f"{url}/auth/v1/token",
                    params={"grant_type": "refresh_token"},
                    headers={"apikey": key, "Content-Type": "application/json"},
                    json={"refresh_token": sess["refresh_token"]},
                )
            if resp.status_code < 400:
                sess = self._save_session(local_user_id, resp.json())
            else:
                raise SupabaseAuthError("Cloud session expired. Please sign in again.")
        return sess

    # ------------------------------------------------------------------
    # Cloud Backup & Restore
    # ------------------------------------------------------------------

    def build_backup_payload(self, local_user_id: int) -> Dict[str, Any]:
        """Serialize local user data into a portable JSON-ready dictionary."""
        with get_session() as session:
            user = session.get(User, local_user_id)
            if not user:
                raise ValueError("Local user profile not found.")

            cats = session.query(Category).filter(Category.user_id == local_user_id).all()
            subs = (
                session.query(Subcategory)
                .join(Category, Subcategory.category_id == Category.id)
                .filter(Category.user_id == local_user_id)
                .all()
            )
            txns = (
                session.query(Transaction)
                .filter(Transaction.user_id == local_user_id)
                .order_by(Transaction.transaction_date.asc(), Transaction.id.asc())
                .all()
            )
            rec_subs = (
                session.query(RecurringSubscription)
                .filter(RecurringSubscription.user_id == local_user_id)
                .all()
            )
            prefs = (
                session.query(UserPreference)
                .filter(UserPreference.user_id == local_user_id)
                .all()
            )

            cat_names = {c.id: c.name for c in cats}
            sub_names = {s.id: s.name for s in subs}

            return {
                "schema_version": 1,
                "app_version": APP_VERSION,
                "exported_at": datetime.now(timezone.utc).isoformat(),
                "profile": {
                    "name": user.name,
                    "profession": user.profession,
                    "profession_custom": user.profession_custom,
                    "monthly_income_paise": user.monthly_income_paise,
                    "fixed_expenses_paise": user.fixed_expenses_paise,
                    "currency": user.currency,
                },
                "categories": [
                    {
                        "name": c.name,
                        "color": c.color,
                        "icon": c.icon,
                        "source": c.source.value,
                        "is_active": c.is_active,
                    }
                    for c in cats
                ],
                "subcategories": [
                    {
                        "category_name": cat_names.get(s.category_id, "General"),
                        "name": s.name,
                        "source": s.source.value,
                        "is_active": s.is_active,
                    }
                    for s in subs
                ],
                "transactions": [
                    {
                        "transaction_type": t.transaction_type.value,
                        "amount_paise": t.amount_paise,
                        "transaction_date": t.transaction_date.isoformat(),
                        "category_name": cat_names.get(t.category_id) if t.category_id else None,
                        "subcategory_name": sub_names.get(t.subcategory_id) if t.subcategory_id else None,
                        "description": t.description,
                        "notes": t.notes,
                        "created_at": t.created_at.isoformat() if t.created_at else None,
                    }
                    for t in txns
                ],
                "subscriptions": [
                    {
                        "name": r.name,
                        "amount_paise": r.amount_paise,
                        "transaction_type": r.transaction_type.value,
                        "frequency": r.frequency.value,
                        "next_due_date": r.next_due_date.isoformat(),
                        "category_name": cat_names.get(r.category_id) if r.category_id else None,
                        "subcategory_name": sub_names.get(r.subcategory_id) if r.subcategory_id else None,
                        "auto_log": r.auto_log,
                        "is_active": r.is_active,
                        "notes": r.notes,
                    }
                    for r in rec_subs
                ],
                "preferences": {
                    p.key: p.value
                    for p in prefs
                    if p.key not in _SECRET_PREF_KEYS
                },
            }

    def backup_to_cloud(self, local_user_id: int) -> Dict[str, Any]:
        url, key = self._require_config(local_user_id)
        sess = self._ensure_valid_session(local_user_id)
        payload = self.build_backup_payload(local_user_id)

        headers = {
            "apikey": key,
            "Authorization": f"Bearer {sess['access_token']}",
            "Content-Type": "application/json",
            "Prefer": "resolution=merge-duplicates,return=minimal",
        }
        record = {
            "user_id": sess["user_id"],
            "email": sess.get("email", ""),
            "app_version": APP_VERSION,
            "payload": payload,
            "updated_at": datetime.now(timezone.utc).isoformat(),
        }

        with httpx.Client(timeout=self._timeout) as client:
            resp = client.post(
                f"{url}/rest/v1/leaksee_backups",
                params={"on_conflict": "user_id"},
                headers=headers,
                json=record,
            )

        if resp.status_code >= 400:
            raise RuntimeError(self._extract_error_message(resp))

        now_str = datetime.now().strftime("today, %I:%M %p")
        self._profile_service.set_preference(local_user_id, "last_cloud_sync_timestamp", now_str)
        return {
            "transactions_backed_up": len(payload["transactions"]),
            "subscriptions_backed_up": len(payload["subscriptions"]),
            "categories_backed_up": len(payload["categories"]),
            "synced_at": now_str,
        }

    def restore_from_cloud(self, local_user_id: int) -> Dict[str, Any]:
        url, key = self._require_config(local_user_id)
        sess = self._ensure_valid_session(local_user_id)

        headers = {
            "apikey": key,
            "Authorization": f"Bearer {sess['access_token']}",
        }
        with httpx.Client(timeout=self._timeout) as client:
            resp = client.get(
                f"{url}/rest/v1/leaksee_backups",
                params={"user_id": f"eq.{sess['user_id']}", "select": "payload,updated_at"},
                headers=headers,
            )

        rows = self._parse_json_response(resp)
        if not rows:
            raise ValueError("No cloud backup found for this account yet.")

        payload = rows[0].get("payload") or {}
        return self.apply_backup_payload(local_user_id, payload)

    def apply_backup_payload(self, local_user_id: int, payload: Dict[str, Any]) -> Dict[str, Any]:
        """Idempotently merge a backup payload into the local SQLite database."""
        restored_txns = 0
        restored_subs = 0

        with get_session() as session:
            user = session.get(User, local_user_id)
            if not user:
                prof = payload.get("profile") or {}
                user = User(
                    id=local_user_id,
                    name=prof.get("name") or "User",
                    profession=prof.get("profession") or "Other",
                    profession_custom=prof.get("profession_custom"),
                    monthly_income_paise=prof.get("monthly_income_paise"),
                    fixed_expenses_paise=prof.get("fixed_expenses_paise"),
                    currency=prof.get("currency") or "INR",
                    is_onboarding_complete=True,
                )
                session.add(user)
                session.flush()
            else:
                prof = payload.get("profile") or {}
                if prof.get("name"):
                    user.name = prof["name"]
                if prof.get("profession"):
                    user.profession = prof["profession"]
                if prof.get("currency"):
                    user.currency = prof["currency"]
                if prof.get("monthly_income_paise") is not None:
                    user.monthly_income_paise = prof["monthly_income_paise"]

            # 1. Categories
            existing_cats = {
                c.name.lower(): c
                for c in session.query(Category).filter(Category.user_id == local_user_id).all()
            }
            for c_item in payload.get("categories", []):
                cname = (c_item.get("name") or "").strip()
                if not cname or cname.lower() in existing_cats:
                    continue
                cat = Category(
                    user_id=local_user_id,
                    name=cname,
                    color=c_item.get("color"),
                    icon=c_item.get("icon"),
                    source=CategorySource(c_item.get("source", "USER")),
                    is_active=bool(c_item.get("is_active", True)),
                )
                session.add(cat)
                session.flush()
                existing_cats[cname.lower()] = cat

            # 2. Subcategories
            existing_subs: Dict[Tuple[int, str], Subcategory] = {}
            for s in (
                session.query(Subcategory)
                .join(Category, Subcategory.category_id == Category.id)
                .filter(Category.user_id == local_user_id)
                .all()
            ):
                existing_subs[(s.category_id, s.name.lower())] = s

            for s_item in payload.get("subcategories", []):
                cname = (s_item.get("category_name") or "").strip().lower()
                sname = (s_item.get("name") or "").strip()
                parent = existing_cats.get(cname)
                if not parent or not sname:
                    continue
                if (parent.id, sname.lower()) in existing_subs:
                    continue
                sub = Subcategory(
                    category_id=parent.id,
                    name=sname,
                    source=CategorySource(s_item.get("source", "USER")),
                    is_active=bool(s_item.get("is_active", True)),
                )
                session.add(sub)
                session.flush()
                existing_subs[(parent.id, sname.lower())] = sub

            # 3. Transactions (deduplicate by signature to avoid duplicates on repeated restores)
            existing_txn_sigs = {
                (
                    t.transaction_date.isoformat(),
                    t.transaction_type.value,
                    t.amount_paise,
                    (t.description or "").strip(),
                )
                for t in session.query(Transaction).filter(Transaction.user_id == local_user_id).all()
            }

            for t_item in payload.get("transactions", []):
                t_date = date.fromisoformat(t_item["transaction_date"])
                t_type = TransactionType(t_item["transaction_type"])
                amt = int(t_item["amount_paise"])
                desc = (t_item.get("description") or "").strip() or None
                sig = (t_date.isoformat(), t_type.value, amt, desc or "")
                if sig in existing_txn_sigs:
                    continue

                cat_obj = existing_cats.get((t_item.get("category_name") or "").strip().lower())
                sub_obj = (
                    existing_subs.get((cat_obj.id, (t_item.get("subcategory_name") or "").strip().lower()))
                    if cat_obj and t_item.get("subcategory_name")
                    else None
                )
                txn = Transaction(
                    user_id=local_user_id,
                    category_id=cat_obj.id if cat_obj else None,
                    subcategory_id=sub_obj.id if sub_obj else None,
                    amount_paise=amt,
                    transaction_type=t_type,
                    description=desc,
                    transaction_date=t_date,
                    notes=t_item.get("notes"),
                )
                session.add(txn)
                existing_txn_sigs.add(sig)
                restored_txns += 1

            # 4. Subscriptions
            existing_rec_names = {
                r.name.lower()
                for r in session.query(RecurringSubscription).filter(RecurringSubscription.user_id == local_user_id).all()
            }
            for r_item in payload.get("subscriptions", []):
                rname = (r_item.get("name") or "").strip()
                if not rname or rname.lower() in existing_rec_names:
                    continue
                cat_obj = existing_cats.get((r_item.get("category_name") or "").strip().lower())
                sub_obj = (
                    existing_subs.get((cat_obj.id, (r_item.get("subcategory_name") or "").strip().lower()))
                    if cat_obj and r_item.get("subcategory_name")
                    else None
                )
                rec = RecurringSubscription(
                    user_id=local_user_id,
                    name=rname,
                    amount_paise=int(r_item["amount_paise"]),
                    transaction_type=TransactionType(r_item.get("transaction_type", "EXPENSE")),
                    frequency=SubscriptionFrequency(r_item.get("frequency", "MONTHLY")),
                    next_due_date=date.fromisoformat(r_item["next_due_date"]),
                    category_id=cat_obj.id if cat_obj else None,
                    subcategory_id=sub_obj.id if sub_obj else None,
                    auto_log=bool(r_item.get("auto_log", True)),
                    is_active=bool(r_item.get("is_active", True)),
                    notes=r_item.get("notes"),
                )
                session.add(rec)
                existing_rec_names.add(rname.lower())
                restored_subs += 1

            session.commit()

        return {
            "restored_transactions": restored_txns,
            "restored_subscriptions": restored_subs,
        }

    # ------------------------------------------------------------------
    # Cloud Hosting & Local Storage Optimization
    # ------------------------------------------------------------------

    def get_storage_stats(self, local_user_id: int, keep_days: int = 90) -> Dict[str, Any]:
        """Return local DB byte size, archivable transaction count, and cloud archive count."""
        db_bytes = 0
        for p_str in (str(DATABASE_PATH), f"{DATABASE_PATH}-wal", f"{DATABASE_PATH}-shm"):
            from pathlib import Path
            p = Path(p_str)
            if p.exists():
                db_bytes += p.stat().st_size

        cutoff = date.today() - timedelta(days=keep_days)
        with get_session() as session:
            total_local = (
                session.query(Transaction).filter(Transaction.user_id == local_user_id).count()
            )
            archivable = (
                session.query(Transaction)
                .filter(Transaction.user_id == local_user_id)
                .filter(Transaction.transaction_date < cutoff)
                .count()
            )

        archived_count = int(
            self._profile_service.get_preference(local_user_id, "cloud_archived_count", "0") or 0
        )
        return {
            "db_size_bytes": db_bytes,
            "db_size_kb": round(db_bytes / 1024.0, 1),
            "local_transaction_count": total_local,
            "archivable_count": archivable,
            "cloud_archived_count": archived_count,
            "keep_days": keep_days,
        }

    def optimize_local_storage(self, local_user_id: int, keep_days: int = 90) -> Dict[str, Any]:
        """
        Archive transactions older than ``keep_days`` to Supabase Cloud,
        prune those old rows from local SQLite, and VACUUM to shrink DB size.
        """
        url, key = self._require_config(local_user_id)
        sess = self._ensure_valid_session(local_user_id)
        cutoff = date.today() - timedelta(days=keep_days)

        # Always upload full backup first before pruning local rows
        self.backup_to_cloud(local_user_id)

        with get_session() as session:
            old_txns = (
                session.query(Transaction)
                .filter(Transaction.user_id == local_user_id)
                .filter(Transaction.transaction_date < cutoff)
                .all()
            )
            if not old_txns:
                self._vacuum_local_db()
                return {"archived_count": 0, "reclaimed_bytes": 0}

            cat_ids = {t.category_id for t in old_txns if t.category_id}
            sub_ids = {t.subcategory_id for t in old_txns if t.subcategory_id}
            cats = (
                {c.id: c.name for c in session.query(Category).filter(Category.id.in_(cat_ids)).all()}
                if cat_ids
                else {}
            )
            subs = (
                {s.id: s.name for s in session.query(Subcategory).filter(Subcategory.id.in_(sub_ids)).all()}
                if sub_ids
                else {}
            )

            records = [
                {
                    "user_id": sess["user_id"],
                    "local_txn_id": t.id,
                    "transaction_date": t.transaction_date.isoformat(),
                    "transaction_type": t.transaction_type.value,
                    "amount_paise": t.amount_paise,
                    "category_name": cats.get(t.category_id) if t.category_id else None,
                    "subcategory_name": subs.get(t.subcategory_id) if t.subcategory_id else None,
                    "description": t.description,
                    "notes": t.notes,
                }
                for t in old_txns
            ]
            old_ids = [t.id for t in old_txns]

        headers = {
            "apikey": key,
            "Authorization": f"Bearer {sess['access_token']}",
            "Content-Type": "application/json",
            "Prefer": "resolution=merge-duplicates,return=minimal",
        }
        with httpx.Client(timeout=self._timeout) as client:
            resp = client.post(
                f"{url}/rest/v1/leaksee_archived_transactions",
                params={"on_conflict": "user_id,local_txn_id"},
                headers=headers,
                json=records,
            )
        if resp.status_code >= 400:
            raise RuntimeError(self._extract_error_message(resp))

        before_bytes = DATABASE_PATH.stat().st_size if DATABASE_PATH.exists() else 0
        with get_session() as session:
            session.query(Transaction).filter(Transaction.id.in_(old_ids)).delete(synchronize_session=False)
            session.commit()

        self._vacuum_local_db()
        after_bytes = DATABASE_PATH.stat().st_size if DATABASE_PATH.exists() else 0

        prev_archived = int(
            self._profile_service.get_preference(local_user_id, "cloud_archived_count", "0") or 0
        )
        self._profile_service.set_preference(
            local_user_id, "cloud_archived_count", str(prev_archived + len(records))
        )
        return {
            "archived_count": len(records),
            "reclaimed_bytes": max(0, before_bytes - after_bytes),
        }

    def restore_archived_transactions(self, local_user_id: int) -> Dict[str, Any]:
        """Download archived historical transactions back from Supabase Cloud into local SQLite."""
        url, key = self._require_config(local_user_id)
        sess = self._ensure_valid_session(local_user_id)
        headers = {
            "apikey": key,
            "Authorization": f"Bearer {sess['access_token']}",
        }
        with httpx.Client(timeout=self._timeout) as client:
            resp = client.get(
                f"{url}/rest/v1/leaksee_archived_transactions",
                params={"user_id": f"eq.{sess['user_id']}", "select": "*"},
                headers=headers,
            )
        rows = self._parse_json_response(resp)
        result = self.apply_backup_payload(local_user_id, {"transactions": rows})
        self._profile_service.set_preference(local_user_id, "cloud_archived_count", "0")
        return {"restored_count": result["restored_transactions"]}

    @staticmethod
    def _vacuum_local_db() -> None:
        try:
            engine = get_engine()
            with engine.connect().execution_options(isolation_level="AUTOCOMMIT") as conn:
                conn.execute(text("PRAGMA wal_checkpoint(TRUNCATE)"))
                conn.execute(text("VACUUM"))
        except Exception as ex:
            logger.debug("SQLite VACUUM skipped: %s", ex)

    @staticmethod
    def _extract_error_message(resp: httpx.Response) -> str:
        try:
            data = resp.json()
            if isinstance(data, dict):
                return str(
                    data.get("error_description")
                    or data.get("msg")
                    or data.get("message")
                    or data.get("error")
                    or resp.text
                )
        except Exception:
            pass
        return f"HTTP {resp.status_code}: {resp.text[:200]}"

    def _parse_json_response(self, resp: httpx.Response, error_cls=RuntimeError) -> Any:
        if resp.status_code >= 400:
            raise error_cls(self._extract_error_message(resp))
        if not resp.text:
            return {}
        return resp.json()
