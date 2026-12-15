"""
Tests for new Leaksee features:
1. Subscriptions tab & recurring expense service (CRUD, due-date math, auto-log)
2. Supabase Cloud Auth (register/login/logout), Cloud Backup/Restore & Storage Optimization
3. In-App OTA Update Checker (GitHub Releases semver check, APK download progress, UI dialog)
4. Smooth radial dark-mode transition runner & Settings/Onboarding integrations
"""

from __future__ import annotations

from datetime import date, timedelta
from unittest.mock import MagicMock, patch

import flet as ft
import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from config.theme_manager import ThemeManager
from database.models import Base, SubscriptionFrequency, Transaction
from screens.auth.auth_dialog import show_cloud_account_dialog
from screens.personalization.personalization_screen import PersonalizationView
from screens.subscriptions.subscriptions_screen import SubscriptionsView
from services.category_service import CategoryService
from services.profile_service import ProfileService
from services.subscription_service import SubscriptionService, advance_due_date, monthly_equivalent_paise
from services.supabase_service import SupabaseService
from services.transaction_service import TransactionService
from services.update_service import UpdateCheckResult, UpdateService, is_newer_version, show_ota_update_dialog


@pytest.fixture(scope="function")
def feature_db(monkeypatch):
    engine = create_engine("sqlite:///:memory:", connect_args={"check_same_thread": False})
    Base.metadata.create_all(engine)
    Session = sessionmaker(bind=engine, expire_on_commit=False)

    from contextlib import contextmanager

    @contextmanager
    def mock_get_session():
        session = Session()
        try:
            yield session
        except Exception:
            session.rollback()
            raise
        finally:
            session.close()

    monkeypatch.setattr("services.profile_service.get_session", mock_get_session)
    monkeypatch.setattr("services.category_service.get_session", mock_get_session)
    monkeypatch.setattr("services.transaction_service.get_session", mock_get_session)
    monkeypatch.setattr("services.subscription_service.get_session", mock_get_session)
    monkeypatch.setattr("services.supabase_service.get_session", mock_get_session)
    monkeypatch.setattr("database.database.get_session", mock_get_session)
    monkeypatch.setattr("services.supabase_service.get_engine", lambda: engine)

    yield Session

    Base.metadata.drop_all(engine)
    engine.dispose()


# ------------------------------------------------------------------
# 1. Subscriptions & Recurring Expenses
# ------------------------------------------------------------------

def test_advance_due_date_and_monthly_equivalent():
    assert advance_due_date(date(2026, 1, 31), SubscriptionFrequency.MONTHLY) == date(2026, 2, 28)
    assert advance_due_date(date(2026, 12, 15), SubscriptionFrequency.WEEKLY) == date(2026, 12, 22)
    assert advance_due_date(date(2026, 1, 15), SubscriptionFrequency.QUARTERLY) == date(2026, 4, 15)
    assert advance_due_date(date(2024, 2, 29), SubscriptionFrequency.YEARLY) == date(2025, 2, 28)

    assert monthly_equivalent_paise(1200_00, SubscriptionFrequency.YEARLY) == 100_00
    assert monthly_equivalent_paise(900_00, SubscriptionFrequency.QUARTERLY) == 300_00
    assert monthly_equivalent_paise(500_00, SubscriptionFrequency.MONTHLY) == 500_00


def test_subscription_crud_log_and_auto_process(feature_db):
    prof = ProfileService()
    cats = CategoryService()
    subs = SubscriptionService()
    txns = TransactionService()

    user = prof.create_user(name="Vishnu", profession="Developer")
    cat = cats.create_category(user.id, "Utilities")

    sub = subs.create_subscription(
        user_id=user.id,
        name="Fiber Internet",
        amount_str="999.00",
        frequency="MONTHLY",
        next_due_date=date.today(),
        category_id=cat.id,
        auto_log=True,
    )
    assert sub.amount_paise == 999_00
    assert subs.calculate_monthly_burn_paise(user.id) == 999_00

    # Auto-process due subscription
    logged = subs.process_due_subscriptions(user.id, as_of_date=date.today())
    assert len(logged) == 1
    assert logged[0].amount_paise == 999_00
    assert "Fiber Internet" in (logged[0].description or "")

    # Due date should have advanced to next month
    updated = subs.list_subscriptions(user.id)[0]
    assert updated.next_due_date > date.today()

    # Manual log advances again
    manual_txn = subs.log_subscription_payment(updated.id, user.id)
    assert manual_txn.amount_paise == 999_00
    assert len(txns.list_transactions(user.id)) == 2

    # Pause & resume
    paused = subs.toggle_active(updated.id, user.id)
    assert paused.is_active is False
    assert subs.calculate_monthly_burn_paise(user.id) == 0

    # SubscriptionsView renders cleanly
    view = SubscriptionsView(switch_to_tab=lambda idx: None)
    ctrl = view.build()
    assert ctrl is not None
    view.refresh()


# ------------------------------------------------------------------
# 2. Supabase Auth, Cloud Backup & Storage Optimization
# ------------------------------------------------------------------

def test_supabase_auth_backup_restore_and_storage_optimization(feature_db, tmp_path, monkeypatch):
    prof = ProfileService()
    cats = CategoryService()
    txns = TransactionService()
    subs = SubscriptionService()
    supa = SupabaseService()

    user = prof.create_user(name="Vishnu", profession="Developer")
    supa.set_config(user.id, "https://demo.supabase.co", "anon-key-123")

    food = cats.create_category(user.id, "Food")
    sub_cat = cats.create_subcategory(food.id, "Dinner")
    subs.create_subscription(
        user_id=user.id,
        name="Spotify",
        amount_str="119.00",
        frequency="MONTHLY",
        next_due_date=date.today() + timedelta(days=10),
        category_id=food.id,
    )
    # 1 recent + 1 old (>90d) transaction
    txns.create_transaction(
        user_id=user.id,
        transaction_type="EXPENSE",
        amount_str="250.00",
        transaction_date=date.today(),
        category_id=food.id,
        subcategory_id=sub_cat.id,
        description="Recent dinner",
    )
    txns.create_transaction(
        user_id=user.id,
        transaction_type="EXPENSE",
        amount_str="600.00",
        transaction_date=date.today() - timedelta(days=120),
        category_id=food.id,
        description="Old trip meal",
    )

    mock_client = MagicMock()
    mock_client.__enter__.return_value = mock_client
    mock_client.__exit__.return_value = False

    def _ok_resp(data, code=200):
        r = MagicMock()
        r.status_code = code
        r.text = "ok"
        r.json.return_value = data
        return r

    # Register & Login
    mock_client.post.return_value = _ok_resp({
        "access_token": "tok-abc",
        "refresh_token": "ref-xyz",
        "expires_in": 3600,
        "user": {"id": "uuid-user-1", "email": "vishnu@example.com"},
    })
    with patch("services.supabase_service.httpx.Client", return_value=mock_client):
        reg = supa.register(user.id, "vishnu@example.com", "secret123", "Vishnu")
        assert reg["signed_in"] is True
        assert supa.get_session_info(user.id)["email"] == "vishnu@example.com"

        backup_res = supa.backup_to_cloud(user.id)
        assert backup_res["transactions_backed_up"] == 2
        assert backup_res["subscriptions_backed_up"] == 1

        # Optimize storage: archive >90d transaction to cloud and delete locally
        opt_res = supa.optimize_local_storage(user.id, keep_days=90)
        assert opt_res["archived_count"] == 1

    remaining = txns.list_transactions(user.id)
    assert len(remaining) == 1
    assert remaining[0].description == "Recent dinner"

    # Restore from cloud backup payload merges back missing entries without duplicating recent ones
    payload = supa.build_backup_payload(user.id)
    payload["transactions"].append({
        "transaction_type": "EXPENSE",
        "amount_paise": 600_00,
        "transaction_date": (date.today() - timedelta(days=120)).isoformat(),
        "category_name": "Food",
        "subcategory_name": None,
        "description": "Old trip meal",
        "notes": None,
    })
    restore_res = supa.apply_backup_payload(user.id, payload)
    assert restore_res["restored_transactions"] == 1
    assert len(txns.list_transactions(user.id)) == 2

    # Dialog opens cleanly
    page = MagicMock()
    page.overlay = []
    show_cloud_account_dialog(page)
    assert len(page.overlay) == 1
    assert page.overlay[0].open is True

    # Logout clears session
    with patch("services.supabase_service.httpx.Client", return_value=mock_client):
        supa.logout(user.id)
    assert supa.get_session_info(user.id)["signed_in"] is False


# ------------------------------------------------------------------
# 3. In-App OTA Update Checker
# ------------------------------------------------------------------

def test_ota_update_checker_and_download(tmp_path, monkeypatch):
    assert is_newer_version("v1.0.3", "1.0.2") is True
    assert is_newer_version("1.1.0", "1.0.9") is True
    assert is_newer_version("1.0.2", "1.0.2") is False
    assert is_newer_version("1.0.1", "1.0.2") is False

    svc = UpdateService(repo="Vishnu2444/Leaksee--expense-tracker")
    mock_resp = MagicMock()
    mock_resp.status_code = 200
    mock_resp.json.return_value = {
        "tag_name": "v1.0.5",
        "body": "- Added Subscriptions tab\n- Added Cloud Sync",
        "html_url": "https://github.com/Vishnu2444/Leaksee--expense-tracker/releases/tag/v1.0.5",
        "assets": [
            {
                "name": "leaksee.apk",
                "browser_download_url": "https://example.com/leaksee.apk",
                "size": 1024,
            }
        ],
    }

    mock_client = MagicMock()
    mock_client.__enter__.return_value = mock_client
    mock_client.__exit__.return_value = False
    mock_client.get.return_value = mock_resp

    with patch("services.update_service.httpx.Client", return_value=mock_client):
        res = svc.check_for_updates(current_version="1.0.2")
    assert res.has_update is True
    assert res.latest_version == "1.0.5"
    assert res.download_url == "https://example.com/leaksee.apk"

    # Test streaming download
    monkeypatch.setenv("LEAKSEE_DATA_DIR", str(tmp_path))
    stream_resp = MagicMock()
    stream_resp.__enter__.return_value = stream_resp
    stream_resp.__exit__.return_value = False
    stream_resp.headers = {"content-length": "10"}
    stream_resp.iter_bytes.return_value = [b"hello", b"world"]
    mock_client.stream.return_value = stream_resp

    progress_events = []
    with patch("services.update_service.httpx.Client", return_value=mock_client):
        apk_path = svc.download_update(
            "https://example.com/leaksee.apk",
            "leaksee.apk",
            progress_cb=lambda done, total: progress_events.append((done, total)),
        )
    assert apk_path.exists()
    assert apk_path.read_bytes() == b"helloworld"
    assert progress_events[-1] == (10, 10)

    # OTA dialog renders cleanly
    page = MagicMock()
    page.overlay = []
    show_ota_update_dialog(page, result=res)
    assert len(page.overlay) == 1
    assert page.overlay[0].open is True


# ------------------------------------------------------------------
# 4. Radial Dark Mode Transition Runner & Settings Links
# ------------------------------------------------------------------

def test_theme_manager_transition_runner_and_settings_links(feature_db):
    ProfileService().create_user(name="Vishnu", profession="Developer")
    tm = ThemeManager()
    called = []

    def _fake_runner(target_is_dark: bool, origin: str, commit_fn):
        called.append((target_is_dark, origin))
        commit_fn()

    tm.set_transition_runner(_fake_runner)

    # Without a real ft.Page, commits synchronously without runner
    tm.toggle(page=None, origin="top_right")
    assert tm.is_dark() is False
    assert called == []

    # With a real ft.Page instance, invokes transition runner with origin
    fake_page = MagicMock(spec=ft.Page)
    tm.toggle(page=fake_page, origin="top_right")
    assert called == [(True, "top_right")]
    assert tm.is_dark() is True

    # Settings help button switches to tab 5 (AI Concierge)
    switched = []
    settings = PersonalizationView(switch_to_tab=lambda idx: switched.append(idx))
    ctrl = settings.build()
    assert ctrl is not None
    # Verify OTA & Cloud Account options exist
    texts = []
    def _walk(c):
        if isinstance(c, ft.Text) and c.value:
            texts.append(c.value)
        if hasattr(c, "content") and c.content:
            _walk(c.content)
        if hasattr(c, "controls") and c.controls:
            for ch in c.controls:
                _walk(ch)
    _walk(ctrl)
    assert "Cloud Account & Storage" in texts
    assert "App Updates (OTA)" in texts


def test_supabase_google_oauth_pkce_and_dialog(feature_db):
    from screens.auth.auth_dialog import handle_oauth_route, is_oauth_callback_route

    prof = ProfileService()
    user = prof.create_user(name="Vishnu", profession="Developer")
    supa = SupabaseService()
    supa.set_config(user.id, "https://demo.supabase.co", "anon-key-123")

    # 1. Generate PKCE Google OAuth URL
    auth_url, challenge = supa.create_google_oauth_url(user.id, redirect_to="leaksee://auth-callback")
    assert "https://demo.supabase.co/auth/v1/authorize" in auth_url
    assert "provider=google" in auth_url
    assert "code_challenge_method=s256" in auth_url
    assert challenge in auth_url
    assert prof.get_preference(user.id, "oauth_pkce_verifier")

    # 2. Exchange PKCE auth code via callback URL
    mock_client = MagicMock()
    mock_client.__enter__.return_value = mock_client
    mock_client.__exit__.return_value = False
    token_resp = MagicMock()
    token_resp.status_code = 200
    token_resp.text = '{"access_token":"g_tok"}'
    token_resp.json.return_value = {
        "access_token": "g_tok",
        "refresh_token": "g_ref",
        "expires_in": 3600,
        "user": {"id": "uuid-google-1", "email": "vishnu@gmail.com"},
    }
    mock_client.post.return_value = token_resp

    with patch("services.supabase_service.httpx.Client", return_value=mock_client):
        res = supa.handle_oauth_callback_url(user.id, "leaksee://auth-callback?code=pkce_code_999")
    assert res["signed_in"] is True
    assert res["email"] == "vishnu@gmail.com"
    assert supa.get_session_info(user.id)["signed_in"] is True

    # 3. Handle implicit fragment token callback (#access_token=...)
    supa.logout(user.id)
    user_resp = MagicMock()
    user_resp.status_code = 200
    user_resp.text = '{"id":"uuid-google-2","email":"implicit@gmail.com"}'
    user_resp.json.return_value = {"id": "uuid-google-2", "email": "implicit@gmail.com"}
    mock_client.get.return_value = user_resp

    with patch("services.supabase_service.httpx.Client", return_value=mock_client):
        res2 = supa.handle_oauth_callback_url(
            user.id,
            "leaksee://auth-callback#access_token=imp_tok&refresh_token=imp_ref&expires_in=3600",
        )
    assert res2["signed_in"] is True
    assert res2["email"] == "implicit@gmail.com"

    # 4. Dialog renders "Continue with Google" when signed out and handles deep-link routes
    supa.logout(user.id)
    assert is_oauth_callback_route("/auth-callback?code=abc") is True
    assert is_oauth_callback_route("/home") is False

    fake_page = MagicMock()
    fake_page.overlay = []
    show_cloud_account_dialog(fake_page, initial_mode="LOGIN")
    assert len(fake_page.overlay) == 1

    texts = []
    def _walk(c):
        if isinstance(c, ft.Text) and c.value:
            texts.append(c.value)
        if hasattr(c, "content") and c.content:
            _walk(c.content)
        if hasattr(c, "controls") and c.controls:
            for ch in c.controls:
                _walk(ch)

    _walk(fake_page.overlay[0].content)
    assert "Continue with Google" in texts

    # Active dialog handler receives callback route cleanly
    with patch("services.supabase_service.httpx.Client", return_value=mock_client):
        assert handle_oauth_route(fake_page, "leaksee://auth-callback#access_token=imp_tok2") is True
    assert supa.get_session_info(user.id)["signed_in"] is True
