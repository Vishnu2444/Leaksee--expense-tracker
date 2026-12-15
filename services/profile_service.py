"""
Spendora — Profile service.

Manages user profile creation, retrieval, and updates.
The service coordinates between repositories and performs validation.
All database access goes through the repository layer.
"""

from __future__ import annotations

import hashlib
import logging
import re
import secrets
from decimal import Decimal
from typing import List, Optional, Tuple

from database.database import get_session
from database.models import User
from database.repositories.user_repository import UserRepository
from utils.validators import (
    validate_name,
    validate_profession_text,
    validate_amount_string,
    amount_to_paise,
)
from config.settings import PROFESSIONS, DEFAULT_CURRENCY

logger = logging.getLogger(__name__)


class ProfileService:
    """
    Service for user profile operations.

    Example usage:
        service = ProfileService()
        user = service.create_user(
            name="Vichu",
            profession="Software Engineer",
        )
    """

    def get_current_user(self) -> Optional[User]:
        """Return the currently active Leaksee user profile, or the first user if unset."""
        from database.models import UserPreference

        with get_session() as session:
            pref = (
                session.query(UserPreference)
                .filter(UserPreference.key == "_is_active_account", UserPreference.value == "1")
                .order_by(UserPreference.user_id.asc())
                .first()
            )
            if pref:
                active = session.get(User, pref.user_id)
                if active is not None:
                    session.expunge(active)
                    return active
            repo = UserRepository(session)
            user = repo.get_first_user()
            if user is not None:
                session.expunge(user)
            return user

    def list_users(self) -> List[User]:
        """Return all Leaksee accounts on this device ordered by ID."""
        with get_session() as session:
            users = session.query(User).order_by(User.id.asc()).all()
            for u in users:
                session.expunge(u)
            return users

    def set_active_user(self, user_id: int) -> User:
        """Switch the active Leaksee account across the app."""
        from database.models import UserPreference

        with get_session() as session:
            target = session.get(User, user_id)
            if target is None:
                raise ValueError(f"Account {user_id} not found.")
            (
                session.query(UserPreference)
                .filter(UserPreference.key == "_is_active_account")
                .update({"value": "0"})
            )
            UserRepository(session).set_preference(user_id, "_is_active_account", "1")
            session.commit()
            session.refresh(target)
            session.expunge(target)
            return target

    def add_account(
        self,
        name: str,
        profession: str = "Other",
        profession_custom: str = "Personal",
        monthly_income_str: Optional[str] = None,
        currency: str = DEFAULT_CURRENCY,
        email: str = "",
    ) -> User:
        """Create an additional Leaksee account, seed categories, and make it active."""
        user = self.create_user(
            name=name,
            profession=profession,
            profession_custom=profession_custom if profession == "Other" else None,
            monthly_income_str=monthly_income_str,
            currency=currency,
        )
        self.mark_onboarding_complete(user.id)
        if email and email.strip():
            self.set_preference(user.id, "user_email", email.strip().lower())
        try:
            from services.category_service import CategoryService

            cat_svc = CategoryService()
            if not cat_svc.list_categories(user.id):
                sugs = cat_svc.get_suggestions_for_profession(user.profession or "Other")
                if sugs:
                    cat_svc.accept_suggestions(user.id, sugs)
                else:
                    cat_svc.create_category(user.id, "General")
        except Exception as ex:
            logger.debug("Category seed skipped for new account %d: %s", user.id, ex)
        return self.set_active_user(user.id)

    def find_or_create_cloud_account(
        self,
        email: str,
        cloud_user_id: str = "",
        full_name: str = "",
    ) -> Tuple[User, bool]:
        """Find the representative local Leaksee account for a cloud login, or create & activate one."""
        clean_email = (email or "").strip().lower()
        clean_cloud_id = (cloud_user_id or "").strip()
        users = self.list_users()

        # 1. Exact cloud_user_id match
        if clean_cloud_id:
            for u in users:
                if (self.get_preference(u.id, "cloud_user_id") or "").strip() == clean_cloud_id:
                    return self.set_active_user(u.id), False

        # 2. Matching cloud_user_email or user_email
        if clean_email:
            for u in users:
                c_mail = (self.get_preference(u.id, "cloud_user_email") or "").strip().lower()
                u_mail = (self.get_preference(u.id, "user_email") or "").strip().lower()
                if clean_email in (c_mail, u_mail):
                    if clean_cloud_id:
                        self.set_preference(u.id, "cloud_user_id", clean_cloud_id)
                    if clean_email:
                        self.set_preference(u.id, "cloud_user_email", clean_email)
                        self.set_preference(u.id, "user_email", clean_email)
                    return self.set_active_user(u.id), False

        # 3. Single unlinked device profile: bind first login without displacing existing local rows
        if len(users) == 1:
            u = users[0]
            existing_cloud_id = (self.get_preference(u.id, "cloud_user_id") or "").strip()
            existing_cloud_email = (self.get_preference(u.id, "cloud_user_email") or "").strip().lower()
            if not existing_cloud_id and not existing_cloud_email:
                if clean_cloud_id:
                    self.set_preference(u.id, "cloud_user_id", clean_cloud_id)
                if clean_email:
                    self.set_preference(u.id, "cloud_user_email", clean_email)
                    self.set_preference(u.id, "user_email", clean_email)
                if full_name and full_name.strip() and not (u.name or "").strip():
                    try:
                        self.update_profile(u.id, name=full_name.strip())
                    except Exception:
                        pass
                return self.set_active_user(u.id), False

        # 4. Create a fresh dedicated Leaksee account for this cloud identity
        active = self.get_current_user()
        currency = active.currency if active else DEFAULT_CURRENCY
        raw_name = (full_name or "").strip() or (clean_email.split("@")[0] if clean_email else "Leaksee User")
        safe_name = re.sub(r"[^A-Za-z\s\-']", " ", raw_name).strip()
        if len(safe_name) < 2:
            safe_name = "Leaksee User"
        new_user = self.add_account(
            name=safe_name[:50],
            profession="Other",
            profession_custom="Cloud Account",
            currency=currency,
            email=clean_email,
        )
        if clean_cloud_id:
            self.set_preference(new_user.id, "cloud_user_id", clean_cloud_id)
        if clean_email:
            self.set_preference(new_user.id, "cloud_user_email", clean_email)
        return new_user, True

    def register_local_email_account(
        self,
        email: str,
        password: str,
        full_name: str = "",
    ) -> User:
        """Create/bind a local password-protected Leaksee account without requiring a cloud server."""
        clean_email = (email or "").strip().lower()
        if "@" not in clean_email or "." not in clean_email.split("@")[-1]:
            raise ValueError("Please enter a valid email address.")
        if not password or len(password) < 6:
            raise ValueError("Password must be at least 6 characters.")

        for u in self.list_users():
            existing = (self.get_preference(u.id, "local_auth_email") or "").strip().lower()
            if existing == clean_email:
                raise ValueError("An account with this email already exists. Please Sign In.")

        user, _ = self.find_or_create_cloud_account(email=clean_email, full_name=full_name)
        if full_name and full_name.strip():
            try:
                user = self.update_profile(user.id, name=full_name.strip())
            except Exception:
                pass
        salt = secrets.token_hex(16)
        pw_hash = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt.encode("ascii"), 120_000).hex()
        self.set_preference(user.id, "local_auth_email", clean_email)
        self.set_preference(user.id, "local_auth_salt", salt)
        self.set_preference(user.id, "local_auth_hash", pw_hash)
        self.set_preference(user.id, "local_auth_signed_in", "1")
        self.set_preference(user.id, "user_email", clean_email)
        return self.set_active_user(user.id)

    def login_local_email_account(self, email: str, password: str) -> User:
        """Sign into a local email/password Leaksee account and switch the active profile."""
        clean_email = (email or "").strip().lower()
        if not clean_email or not password:
            raise ValueError("Email and password are required.")

        for u in self.list_users():
            stored_email = (self.get_preference(u.id, "local_auth_email") or "").strip().lower()
            if stored_email == clean_email:
                salt = self.get_preference(u.id, "local_auth_salt") or ""
                expected = self.get_preference(u.id, "local_auth_hash") or ""
                actual = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt.encode("ascii"), 120_000).hex()
                if not expected or not secrets.compare_digest(actual, expected):
                    raise ValueError("Incorrect email or password.")
                self.set_preference(u.id, "local_auth_signed_in", "1")
                return self.set_active_user(u.id)

        raise ValueError("No account found for this email. Please tap Register first.")

    def logout_local_email_account(self, user_id: int) -> None:
        self.set_preference(user_id, "local_auth_signed_in", "0")

    def get_local_email_session(self, user_id: int) -> dict:
        signed = (self.get_preference(user_id, "local_auth_signed_in") or "0") == "1"
        email = (self.get_preference(user_id, "local_auth_email") or "").strip().lower()
        return {"signed_in": bool(signed and email), "email": email}

    def has_user(self) -> bool:
        """Return True if at least one user profile exists."""
        with get_session() as session:
            repo = UserRepository(session)
            return repo.count() > 0

    # Aliases for API convenience
    get_user = get_current_user
    has_profile = has_user

    def create_user(
        self,
        name: str,
        profession: str,
        profession_custom: Optional[str] = None,
        monthly_income_str: Optional[str] = None,
        fixed_expenses_str: Optional[str] = None,
        currency: str = DEFAULT_CURRENCY,
    ) -> User:
        """
        Create and persist a new user profile.

        Validates all inputs before writing to the database.
        Raises ValueError with user-facing messages on invalid input.
        """
        # Validate name.
        clean_name = validate_name(name, field="Name")

        # Map "Others" to "Other"
        if profession == "Others":
            profession = "Other"

        # Validate profession.
        if profession not in PROFESSIONS:
            raise ValueError(
                f"'{profession}' is not a recognised profession. "
                f"Choose from: {', '.join(PROFESSIONS)}"
            )

        # Validate custom profession if "Other" was selected.
        clean_profession_custom: Optional[str] = None
        if profession == "Other":
            if not profession_custom or not profession_custom.strip():
                raise ValueError("Please specify your profession.")
            clean_profession_custom = validate_profession_text(profession_custom, field="Custom profession")

        # Validate optional monetary fields.
        monthly_income_paise: Optional[int] = None
        if monthly_income_str and monthly_income_str.strip():
            amount = validate_amount_string(monthly_income_str, currency)
            monthly_income_paise = amount_to_paise(amount, currency)

        fixed_expenses_paise: Optional[int] = None
        if fixed_expenses_str and fixed_expenses_str.strip():
            amount = validate_amount_string(fixed_expenses_str, currency)
            fixed_expenses_paise = amount_to_paise(amount, currency)

        # Validate currency.
        from config.settings import CURRENCY_MINOR_UNITS
        if currency not in CURRENCY_MINOR_UNITS:
            raise ValueError(f"Unsupported currency: {currency}")

        user = User(
            name=clean_name,
            profession=profession,
            profession_custom=clean_profession_custom,
            monthly_income_paise=monthly_income_paise,
            fixed_expenses_paise=fixed_expenses_paise,
            currency=currency,
            is_onboarding_complete=False,
        )

        with get_session() as session:
            repo = UserRepository(session)
            repo.create(user)
            session.commit()
            # Refresh to get populated id and timestamps.
            session.refresh(user)
            # Expunge so the object is usable outside the session.
            session.expunge(user)

        logger.info("Profile created for user id=%d", user.id)
        return user

    create_profile = create_user

    def mark_onboarding_complete(self, user_id: int) -> None:
        """Mark the user's onboarding as finished."""
        with get_session() as session:
            repo = UserRepository(session)
            user = repo.get_by_id(user_id)
            if user is None:
                raise ValueError(f"User {user_id} not found.")
            user.is_onboarding_complete = True
            session.commit()

    def update_profile(
        self,
        user_id: int,
        name: Optional[str] = None,
        profession: Optional[str] = None,
        currency: Optional[str] = None,
        monthly_income_str: Optional[str] = None,
        fixed_expenses_str: Optional[str] = None,
    ) -> User:
        """
        Update editable profile fields.
        Only fields passed as non-None are updated.
        """
        with get_session() as session:
            repo = UserRepository(session)
            user = repo.get_by_id(user_id)
            if user is None:
                raise ValueError(f"User {user_id} not found.")

            if name is not None:
                user.name = validate_name(name, field="Name")

            if profession is not None:
                p_val = profession.strip()
                if p_val == "Others":
                    p_val = "Other"
                user.profession = p_val

            if currency is not None:
                from config.settings import CURRENCY_MINOR_UNITS
                if currency not in CURRENCY_MINOR_UNITS:
                    raise ValueError(f"Unsupported currency: {currency}")
                user.currency = currency

            cur = user.currency
            if monthly_income_str is not None:
                if monthly_income_str.strip():
                    user.monthly_income_paise = amount_to_paise(
                        validate_amount_string(monthly_income_str, cur), cur
                    )
                else:
                    user.monthly_income_paise = None

            if fixed_expenses_str is not None:
                if fixed_expenses_str.strip():
                    user.fixed_expenses_paise = amount_to_paise(
                        validate_amount_string(fixed_expenses_str, cur), cur
                    )
                else:
                    user.fixed_expenses_paise = None

            repo.update(user)
            session.commit()
            session.refresh(user)
            session.expunge(user)

        return user

    def get_preference(self, user_id: int, key: str, default: Optional[str] = None) -> Optional[str]:
        """Fetch user-specific preference value by key."""
        with get_session() as session:
            repo = UserRepository(session)
            return repo.get_preference(user_id, key, default)

    def set_preference(self, user_id: int, key: str, value: Optional[str]) -> None:
        """Set user-specific preference value."""
        with get_session() as session:
            repo = UserRepository(session)
            repo.set_preference(user_id, key, value)
            session.commit()


