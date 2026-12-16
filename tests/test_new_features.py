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
        if hasattr(c, "content") and isinstance(c.content, str):
            texts.append(c.content)
        elif hasattr(c, "content") and c.content:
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
    supa.logout(prof.get_current_user().id)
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
        if hasattr(c, "content") and isinstance(c.content, str):
            texts.append(c.content)
        elif hasattr(c, "content") and c.content:
            _walk(c.content)
        if hasattr(c, "controls") and c.controls:
            for ch in c.controls:
                _walk(ch)

    _walk(fake_page.overlay[0].content)
    assert "Continue with Google" in texts
    # Supabase Cloud Config must never be shown to end users
    assert "Supabase Cloud Config" not in texts
    assert "Save Cloud Config" not in texts
    assert "LEAKSEE ACCOUNTS" in texts
    assert "+ Add Account" in texts

    # Active dialog handler receives Google PKCE callback route cleanly
    from services.google_drive_service import GoogleDriveService

    gdrive = GoogleDriveService()
    curr_uid = prof.get_current_user().id
    gdrive.set_oauth_config(curr_uid, "demo-google-client-id.apps.googleusercontent.com")
    gdrive.create_oauth_url(curr_uid, redirect_to="http://127.0.0.1:9000/callback", include_drive=False)

    g_token_resp = MagicMock()
    g_token_resp.status_code = 200
    g_token_resp.text = '{"access_token":"goog_tok"}'
    g_token_resp.json.return_value = {
        "access_token": "goog_tok",
        "refresh_token": "goog_ref",
        "expires_in": 3600,
        "scope": "openid email profile",
    }
    g_info_resp = MagicMock()
    g_info_resp.status_code = 200
    g_info_resp.text = '{"sub":"sub-123","email":"vishnu.google@gmail.com","name":"Vishnu G"}'
    g_info_resp.json.return_value = {"sub": "sub-123", "email": "vishnu.google@gmail.com", "name": "Vishnu G"}
    mock_client.post.return_value = g_token_resp
    mock_client.get.return_value = g_info_resp

    with patch("services.google_drive_service.httpx.Client", return_value=mock_client):
        assert handle_oauth_route(fake_page, "http://127.0.0.1:9000/callback?code=google_code_123456") is True
    active_after = prof.get_current_user()
    assert active_after is not None
    assert gdrive.get_session_info(active_after.id)["signed_in"] is True
    assert gdrive.get_session_info(active_after.id)["drive_connected"] is False
    assert active_after.id != user.id  # Created & shifted to vishnu.google@gmail.com's own Leaksee account!
    # Drive permission prompt dialog should now be shown automatically after Google login
    assert any(
        isinstance(d, ft.AlertDialog) and d.open
        for d in fake_page.overlay[1:]
    )


def test_multi_account_add_and_representative_shift(feature_db):
    from screens.auth.auth_dialog import show_add_leaksee_account_dialog

    prof = ProfileService()
    u1 = prof.create_user(name="Vishnu", profession="Developer")
    prof.mark_onboarding_complete(u1.id)
    prof.set_preference(u1.id, "cloud_user_email", "vishnu@gmail.com")

    # Add a second Leaksee account
    u2 = prof.add_account(name="Business", profession="Business Owner", currency="USD", email="biz@leaksee.app")
    assert prof.get_current_user().id == u2.id
    assert len(prof.list_users()) == 2

    # Switch back to first account
    prof.set_active_user(u1.id)
    assert prof.get_current_user().id == u1.id

    # Add Account modal opens cleanly
    fake_page = MagicMock()
    fake_page.overlay = []
    show_add_leaksee_account_dialog(fake_page)
    assert len(fake_page.overlay) == 1
    assert fake_page.overlay[0].open is True


def test_google_drive_two_step_welcome_and_settings(feature_db):
    from screens.onboarding.welcome_screen import WelcomeView
    from screens.auth.auth_dialog import show_google_drive_permission_dialog
    from services.google_drive_service import GoogleDriveService

    def _collect_texts(ctrl):
        out = []
        if isinstance(ctrl, ft.Text) and ctrl.value:
            out.append(ctrl.value)
        if hasattr(ctrl, "content") and isinstance(ctrl.content, str):
            out.append(ctrl.content)
        elif hasattr(ctrl, "content") and ctrl.content:
            out.extend(_collect_texts(ctrl.content))
        if hasattr(ctrl, "controls") and ctrl.controls:
            for ch in ctrl.controls:
                out.extend(_collect_texts(ch))
        return out

    # 1. Welcome screen shows Quick Start with Google + Skip option
    welcome = WelcomeView(on_complete=lambda: None)
    w_ctrl = welcome.build()
    w_texts = _collect_texts(w_ctrl)
    assert "Quick Start with Google" in w_texts
    assert "Continue with Google" in w_texts
    assert "Skip Google Login & configure later" in w_texts

    # 2. If user skipped Google Login on Welcome, Settings shows Continue with Google
    user = ProfileService().create_user(name="Vishnu", profession="Developer")
    ProfileService().mark_onboarding_complete(user.id)
    settings = PersonalizationView()
    settings.build()
    settings.refresh()
    s_texts = _collect_texts(settings._profile_cloud_box)
    assert "Continue with Google" in s_texts

    # 3. After Google Login without Drive permission, Settings shows Allow Google Drive
    gdrive = GoogleDriveService()
    gdrive.set_oauth_config(user.id, "demo-client.apps.googleusercontent.com")
    gdrive._save_session(
        user.id,
        {
            "access_token": "tok_only_id",
            "refresh_token": "ref",
            "expires_at": 9999999999,
            "scope": "openid email profile",
            "email": "vishnu@gmail.com",
            "name": "Vishnu",
            "sub": "sub-1",
            "drive_connected": False,
        },
    )
    settings.refresh()
    s_texts2 = _collect_texts(settings._profile_cloud_box)
    assert "Signed In with Google" in s_texts2
    assert "Allow Google Drive" in s_texts2

    # 4. Drive permission dialog renders Allow Drive Access & Skip for Now
    fake_page = MagicMock()
    fake_page.overlay = []
    show_google_drive_permission_dialog(fake_page, user.id, email="vishnu@gmail.com")
    assert len(fake_page.overlay) == 1
    d_texts = _collect_texts(fake_page.overlay[0].content)
    assert any("Signed in as vishnu@gmail.com" in t for t in d_texts)
    assert gdrive.get_session_info(user.id)["drive_connected"] is False

    # 5. Granting drive_connected enables per-user Drive Backup
    gdrive._save_session(
        user.id,
        {
            "access_token": "tok_with_drive",
            "refresh_token": "ref",
            "expires_at": 9999999999,
            "scope": "openid email profile https://www.googleapis.com/auth/drive.file",
            "email": "vishnu@gmail.com",
            "name": "Vishnu",
            "sub": "sub-1",
            "drive_connected": True,
        },
    )
    mock_client = MagicMock()
    mock_client.__enter__.return_value = mock_client
    mock_client.__exit__.return_value = False
    folder_search = MagicMock(status_code=200, text='{"files":[{"id":"folder-1"}]}')
    folder_search.json.return_value = {"files": [{"id": "folder-1"}]}
    file_search = MagicMock(status_code=200, text='{"files":[]}')
    file_search.json.return_value = {"files": []}
    upload_resp = MagicMock(status_code=200, text='{"id":"backup-file-1"}')
    upload_resp.json.return_value = {"id": "backup-file-1"}
    mock_client.get.side_effect = [folder_search, file_search]
    mock_client.post.return_value = upload_resp

    with patch("services.google_drive_service.httpx.Client", return_value=mock_client):
        b_res = gdrive.backup_to_drive(user.id)
    assert b_res["backed_up"] is True
    assert b_res["file_id"] == "backup-file-1"


def test_clickable_container_ink_and_hover_highlights():
    # Solid clickable container gets ink=True, ink_color, and hover highlight + clean restore
    card = ft.Container(bgcolor="#FFFFFF", on_click=lambda e: None)
    assert card.ink is True
    assert card.ink_color is not None
    assert callable(card.on_hover)

    card.on_hover(type("HoverEvt", (), {"data": "true"})())
    assert card.bgcolor != "#FFFFFF"
    card.on_hover(type("HoverEvt", (), {"data": "false"})())
    assert card.bgcolor == "#FFFFFF"

    # Gradient clickable container scales slightly on hover instead of clobbering gradient
    grad_btn = ft.Container(
        gradient=ft.LinearGradient(colors=["#1E58FF", "#712AE2"]),
        on_click=lambda e: None,
    )
    assert grad_btn.ink is True
    grad_btn.on_hover(type("HoverEvt", (), {"data": "true"})())
    assert grad_btn.scale == 1.03
    grad_btn.on_hover(type("HoverEvt", (), {"data": "false"})())
    assert grad_btn.scale == 1.0


def test_local_email_register_and_login_shift(feature_db):
    prof = ProfileService()
    u1 = prof.create_user(name="First User", profession="Developer")
    prof.mark_onboarding_complete(u1.id)

    # Register & login without Supabase configured
    acc = prof.register_local_email_account("second@example.com", "secret123", full_name="Second User")
    assert prof.get_current_user().id == acc.id
    assert prof.get_local_email_session(acc.id)["signed_in"] is True

    # Logout, switch away, then log back in with password
    prof.logout_local_email_account(acc.id)
    assert prof.get_local_email_session(acc.id)["signed_in"] is False
    prof.set_active_user(u1.id)
    assert prof.get_current_user().id == u1.id

    logged = prof.login_local_email_account("second@example.com", "secret123")
    assert logged.id == acc.id
    assert prof.get_current_user().id == acc.id
    assert prof.get_local_email_session(acc.id)["signed_in"] is True


def test_portable_drive_file_backup_and_reinstall_restore(feature_db):
    from screens.onboarding.welcome_screen import WelcomeView
    from services.google_drive_service import GoogleDriveService

    prof = ProfileService()
    cats = CategoryService()
    txns = TransactionService()
    gdrive = GoogleDriveService()

    u = prof.create_user(name="Vishnu", profession="Developer")
    prof.mark_onboarding_complete(u.id)
    food = cats.create_category(u.id, "Food")
    txns.create_transaction(
        user_id=u.id,
        amount_str="250.00",
        transaction_type="EXPENSE",
        transaction_date=date.today(),
        category_id=food.id,
        description="Lunch Backup Test",
    )

    filename, raw_bytes = gdrive.export_backup_bytes(u.id)
    assert filename.startswith("leaksee_backup_") and filename.endswith(".json")
    assert b"Lunch Backup Test" in raw_bytes

    # Simulate uninstall wipe: clear all rows, then restore into fresh user_id=1
    with feature_db() as s:
        s.query(Transaction).delete()
        from database.models import Category, User
        s.query(Category).delete()
        s.query(User).delete()
        s.commit()

    assert prof.has_profile() is False
    res = gdrive.import_backup_bytes(1, raw_bytes)
    assert res["restored_transactions"] == 1
    assert prof.has_profile() is True
    restored_u = prof.get_current_user()
    assert restored_u is not None
    assert restored_u.name == "Vishnu"
    assert len(txns.list_transactions(restored_u.id)) == 1

    # Welcome screen exposes Restore Backup from Google Drive / Files
    w_ctrl = WelcomeView(on_complete=lambda: None).build()
    w_texts = []
    def _walk(c):
        if isinstance(c, ft.Text) and c.value:
            w_texts.append(c.value)
        if hasattr(c, "content") and isinstance(c.content, str):
            w_texts.append(c.content)
        elif hasattr(c, "content") and c.content:
            _walk(c.content)
        if hasattr(c, "controls") and c.controls:
            for ch in c.controls:
                _walk(ch)
    _walk(w_ctrl)
    assert "Restore Backup from Google Drive / Files" in w_texts


def test_ai_cleanup_dark_mode_textfields_and_history_empty_state(feature_db):
    from screens.assistant.assistant_screen import AssistantView
    from screens.transactions.transactions_screen import TransactionsView
    from screens.transactions.add_edit_transaction_screen import AddEditTransactionView
    from config.theme_manager import ThemeMode, theme_manager

    u = ProfileService().create_user(name="Vishnu", profession="Developer")
    ProfileService().mark_onboarding_complete(u.id)

    prev_dark = theme_manager.is_dark()
    try:
        theme_manager.set_theme(ThemeMode.DARK)

        # 1. CompatibleTextField renders readable white text in dark mode
        tf = ft.TextField(hint_text="Type here")
        assert tf.color == "#FFFFFF"
        assert tf.text_style.color == "#FFFFFF"

        # 2. Assistant screen removed Proactive Insights and uses visible white/light text in dark mode
        ast = AssistantView()
        ast_ctrl = ast.build()
        texts = []
        def _walk(c):
            if isinstance(c, ft.Text) and c.value:
                texts.append(c.value)
            if hasattr(c, "content") and isinstance(c.content, str):
                texts.append(c.content)
            elif hasattr(c, "content") and c.content:
                _walk(c.content)
            if hasattr(c, "controls") and c.controls:
                for ch in c.controls:
                    _walk(ch)
        _walk(ast_ctrl)
        assert "Proactive Insights" not in texts
        assert "Budget Optimization" not in texts
        assert ast._greeting_title.color == "#FFFFFF"
        assert ast._input_field.color == "#FFFFFF"
        assert ast._input_field.text_style.color == "#FFFFFF"

        # 3. History empty state shows helpful prompt + Add Expense & Add Income actions
        txns_view = TransactionsView(navigate_to_add_txn=lambda t: None)
        txns_ctrl = txns_view.build()
        txns_view.refresh()
        texts.clear()
        _walk(txns_ctrl)
        assert "No history entries yet" in texts
        assert "Add Expense" in texts
        assert "Add Income" in texts

        # 4. Edit Entry screen builds cleanly without CrossAxisAlignment.BASELINE assertion
        edit_view = AddEditTransactionView(go_back_fn=lambda: None)
        edit_ctrl = edit_view.build()
        assert edit_ctrl is not None
        assert edit_view._note_field.color == "#FFFFFF"
    finally:
        theme_manager.set_theme(ThemeMode.DARK if prev_dark else ThemeMode.LIGHT)


def test_ui_polish_ai_bubble_scroll_header_profile_auth(feature_db):
    from screens.dashboard.dashboard_screen import DashboardView

    user = ProfileService().create_user(name="Vishnu", profession="Developer")

    # 1. Dashboard returns a ListView containing top_bar as first child so it hides on scroll up
    dash = DashboardView()
    dash_ctrl = dash.build()
    assert isinstance(dash_ctrl, ft.ListView)
    assert dash_ctrl.controls[0] is dash._top_bar

    # 2. Settings profile card includes Login & Register buttons when signed out
    settings = PersonalizationView()
    ctrl = settings.build()
    settings.refresh()

    texts = []
    def _walk(c):
        if isinstance(c, ft.Text) and c.value:
            texts.append(c.value)
        if hasattr(c, "content") and isinstance(c.content, str):
            texts.append(c.content)
        elif hasattr(c, "content") and c.content:
            _walk(c.content)
        if hasattr(c, "controls") and c.controls:
            for ch in c.controls:
                _walk(ch)

    _walk(settings._profile_cloud_box)
    assert "Login" in texts
    assert "Register" in texts

    # When signed in, profile card updates to show connected email
    supa = SupabaseService()
    supa.set_config(user.id, "https://demo.supabase.co", "anon-key-123")
    supa._save_session(
        user.id,
        {"access_token": "tok", "refresh_token": "ref", "expires_in": 3600, "user": {"id": "u1", "email": "vishnu@gmail.com"}},
    )
    settings.refresh()
    texts.clear()
    _walk(settings._profile_cloud_box)
    assert "Cloud Account Connected" in texts
    assert "vishnu@gmail.com" in texts


def test_subscription_calendar_reminders_and_google_calendar(feature_db):
    prof = ProfileService()
    cats = CategoryService()
    subs_svc = SubscriptionService()

    user = prof.create_user(name="Vishnu", profession="Developer")
    cat = cats.create_category(user.id, "Entertainment")

    sub_m = subs_svc.create_subscription(
        user_id=user.id,
        name="Netflix 4K",
        amount_str="649.00",
        frequency="MONTHLY",
        next_due_date=date(2026, 12, 20),
        category_id=cat.id,
        auto_log=True,
    )
    sub_w = subs_svc.create_subscription(
        user_id=user.id,
        name="Weekly Cloud Sync",
        amount_str="99.00",
        frequency="WEEKLY",
        next_due_date=date(2026, 12, 10),
        category_id=cat.id,
        auto_log=False,
    )

    # 1. Monthly projection maps both the monthly date and recurring weekly occurrences
    projected = subs_svc.project_due_dates_in_month([sub_m, sub_w], 2026, 12)
    assert date(2026, 12, 20) in projected
    assert any(s.name == "Netflix 4K" for s in projected[date(2026, 12, 20)])
    assert date(2026, 12, 10) in projected
    assert date(2026, 12, 17) in projected
    assert date(2026, 12, 24) in projected
    assert date(2026, 12, 31) in projected

    # 2. Reminder persistence & upcoming reminders window
    default_cfg = subs_svc.get_reminder_config(user.id, sub_m.id)
    assert default_cfg["enabled"] is True
    assert default_cfg["days_before"] == 1

    saved_cfg = subs_svc.set_reminder_config(
        user.id,
        sub_m.id,
        enabled=True,
        days_before=3,
        remind_time="10:30",
    )
    assert saved_cfg == {"enabled": True, "days_before": 3, "remind_time": "10:30"}
    assert subs_svc.get_reminder_config(user.id, sub_m.id) == saved_cfg

    upcoming = subs_svc.get_upcoming_reminders(user.id, as_of=date(2026, 12, 18))
    assert any(item["subscription"].id == sub_m.id and item["days_until"] == 2 for item in upcoming)

    # 3. Google Calendar template URL and ICS export with VALARM + RRULE
    gcal_url = subs_svc.build_google_calendar_event_url(
        sub_m,
        currency="INR",
        remind_days_before=3,
        remind_time="10:30",
    )
    assert gcal_url.startswith("https://calendar.google.com/calendar/render?action=TEMPLATE")
    assert "Netflix+4K" in gcal_url or "Netflix%204K" in gcal_url
    assert "FREQ%3DMONTHLY" in gcal_url or "FREQ=MONTHLY" in gcal_url
    assert "20261220T103000" in gcal_url

    ics_bytes = subs_svc.export_subscription_ics(
        sub_m,
        currency="INR",
        remind_days_before=3,
        remind_time="10:30",
    )
    ics_text = ics_bytes.decode("utf-8")
    assert "BEGIN:VCALENDAR" in ics_text
    assert "BEGIN:VALARM" in ics_text
    assert "TRIGGER:-P3D" in ics_text
    assert "RRULE:FREQ=MONTHLY" in ics_text

    # 4. SubscriptionsView Calendar mode switches, selects date, and renders reminders + Google Calendar actions
    view = SubscriptionsView()
    ctrl = view.build()
    assert ctrl is not None
    view.refresh()

    view._cal_year = 2026
    view._cal_month = 12
    view._selected_cal_date = date(2026, 12, 20)
    view._set_view_mode("CALENDAR")
    assert view._view_mode == "CALENDAR"
    assert view._calendar_column.visible is True
    assert view._list_column.visible is False

    cal_texts = []
    def _collect(c):
        if isinstance(c, ft.Text) and c.value:
            cal_texts.append(c.value)
        if hasattr(c, "label") and isinstance(c.label, str):
            cal_texts.append(c.label)
        if hasattr(c, "content") and isinstance(c.content, str):
            cal_texts.append(c.content)
        elif hasattr(c, "content") and c.content:
            _collect(c.content)
        if hasattr(c, "controls") and c.controls:
            for ch in c.controls:
                _collect(ch)

    _collect(view._calendar_column)
    _collect(view._view_switch_row)
    joined = " | ".join(cal_texts)
    assert "Payment Calendar" in joined
    assert "Netflix 4K" in joined
    assert "Google Calendar" in joined
    assert "Reminder" in joined
