"""
Leaksee — Google Sign-In, Google Drive Permission, Cloud Sync & Account Switcher Dialogs.

Provides:
- Direct Google OAuth login (step 1: identity) followed by optional Google Drive
  backup permission prompt (step 2: drive.file scope, 15 GB private per user)
- Email/Password registration & sign-in (when Supabase backend is configured)
- Multi-account switching & "+ Add Another Leaksee Account"
"""

from __future__ import annotations

import asyncio
import logging
import threading
import webbrowser
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from typing import Any, Callable, Dict, Optional

import flet as ft

from config.settings import (
    COLOR_CORAL_ACCENT,
    COLOR_EMERALD_ACCENT,
    COLOR_ERROR,
    COLOR_ON_SURFACE,
    COLOR_OUTLINE,
    COLOR_OUTLINE_VARIANT,
    COLOR_PRIMARY,
    COLOR_SECONDARY,
    COLOR_SURFACE_CARD,
    COLOR_SURFACE_LOW,
    CURRENCY_SYMBOLS,
    DEFAULT_CURRENCY,
    PROFESSIONS,
)
from config.theme_manager import theme_manager
from services.google_drive_service import GoogleDriveService
from services.profile_service import ProfileService
from services.supabase_service import SupabaseService
from utils.storage import is_android

logger = logging.getLogger(__name__)

_ACTIVE_OAUTH_HANDLERS: Dict[int, Callable[[str], None]] = {}
_ACCOUNT_CHANGE_HOOKS: Dict[int, Callable[[], None]] = {}


def set_account_change_hook(page: ft.Page, fn: Optional[Callable[[], None]]) -> None:
    """Register an app-wide callback invoked whenever the active Leaksee account shifts."""
    if page is None:
        return
    if fn is None:
        _ACCOUNT_CHANGE_HOOKS.pop(id(page), None)
    else:
        _ACCOUNT_CHANGE_HOOKS[id(page)] = fn


def notify_account_changed(page: ft.Page) -> None:
    """Notify main shell listeners that the active Leaksee account changed."""
    hook = _ACCOUNT_CHANGE_HOOKS.get(id(page))
    if hook:
        try:
            hook()
        except Exception as ex:
            logger.debug("Account change hook error: %s", ex)


def is_oauth_callback_route(route: str) -> bool:
    """Return True if a Flet route string carries an OAuth redirect payload."""
    r = (route or "").strip()
    return (
        "auth-callback" in r
        or "code=" in r
        or "access_token=" in r
        or "error_description=" in r
    )


def handle_oauth_route(page: ft.Page, route: str) -> bool:
    """Dispatch an incoming deep-link / OAuth route to the active dialog or Google service."""
    if not is_oauth_callback_route(route):
        return False

    handler = _ACTIVE_OAUTH_HANDLERS.get(id(page))
    if handler:
        handler(route)
        return True

    try:
        prof = ProfileService()
        user = prof.get_current_user()
        uid = user.id if user else 1
        res = GoogleDriveService().handle_oauth_callback_url(uid, route)
        if page is not None:
            sb = ft.SnackBar(
                content=ft.Text(
                    f"Signed in with Google ({res.get('email') or 'Google Account'})!",
                    color="#FFFFFF",
                ),
                bgcolor=COLOR_EMERALD_ACCENT,
            )
            if hasattr(page, "overlay"):
                page.overlay.append(sb)
            page.snack_bar = sb
            sb.open = True
            notify_account_changed(page)
            page.update()
        return True
    except Exception as ex:
        logger.warning("OAuth route handling failed: %s", ex)
        return False


def _launch_external_url(page: ft.Page, url: str) -> None:
    """Open an external URL cleanly in Flet 1.0 (Android & Desktop)."""
    launched = False
    try:
        launcher = getattr(page, "_leaksee_url_launcher", None)
        newly_created = launcher is None
        if newly_created:
            launcher = ft.UrlLauncher()
            setattr(page, "_leaksee_url_launcher", launcher)
        if hasattr(page, "services") and isinstance(page.services, list) and launcher not in page.services:
            page.services.append(launcher)
        if hasattr(page, "run_task"):
            async def _do_launch():
                if newly_created:
                    try:
                        page.update()
                    except Exception:
                        pass
                    await asyncio.sleep(0.05)
                await launcher.launch_url(url, mode=ft.LaunchMode.EXTERNAL_APPLICATION)
            page.run_task(_do_launch)
            launched = True
    except Exception as ex:
        logger.debug("UrlLauncher task failed (%s), falling back to webbrowser", ex)

    if not launched and not is_android():
        webbrowser.open(url)


def _ensure_page_file_picker(page: ft.Page) -> tuple[ft.FilePicker, bool]:
    """Attach and return a cached Flet 1.0 FilePicker service on the Page."""
    fp = getattr(page, "_leaksee_file_picker", None)
    newly_created = fp is None
    if newly_created:
        fp = ft.FilePicker()
        setattr(page, "_leaksee_file_picker", fp)
    if hasattr(page, "services") and isinstance(page.services, list) and fp not in page.services:
        page.services.append(fp)
    return fp, newly_created


def trigger_backup_to_drive_files(
    page: ft.Page,
    user_id: int,
    on_success: Optional[Callable[[str], None]] = None,
    on_error: Optional[Callable[[str], None]] = None,
) -> None:
    """Open Android/Desktop system Save File dialog (including Google Drive) with backup JSON bytes."""
    if not page:
        return
    try:
        filename, backup_bytes = GoogleDriveService().export_backup_bytes(user_id)
        fp, newly_created = _ensure_page_file_picker(page)

        async def _run_save():
            try:
                if newly_created:
                    try:
                        page.update()
                    except Exception:
                        pass
                    await asyncio.sleep(0.05)
                saved = await fp.save_file(
                    dialog_title="Save Leaksee Backup to Google Drive / Files",
                    file_name=filename,
                    file_type=ft.FilePickerFileType.ANY,
                    src_bytes=backup_bytes,
                )
                if not saved:
                    return
                # Desktop fallback: ensure file bytes exist on disk if save_file only returned a path
                try:
                    p = Path(saved)
                    if not p.exists() and not is_android():
                        p.write_bytes(backup_bytes)
                except Exception:
                    pass
                if on_success:
                    on_success(str(saved))
            except Exception as ex:
                if on_error:
                    on_error(str(ex))

        if hasattr(page, "run_task"):
            page.run_task(_run_save)
        else:
            raise RuntimeError("Async task runner unavailable.")
    except Exception as ex:
        if on_error:
            on_error(str(ex))


def trigger_restore_from_drive_files(
    page: ft.Page,
    user_id: int,
    on_success: Optional[Callable[[Dict[str, Any]], None]] = None,
    on_error: Optional[Callable[[str], None]] = None,
) -> None:
    """Open Android/Desktop system File Picker (including Google Drive) to restore a Leaksee JSON backup."""
    if not page:
        return
    try:
        fp, newly_created = _ensure_page_file_picker(page)

        async def _run_pick():
            try:
                if newly_created:
                    try:
                        page.update()
                    except Exception:
                        pass
                    await asyncio.sleep(0.05)
                picked = await fp.pick_files(
                    dialog_title="Select Leaksee Backup JSON (Google Drive / Files)",
                    file_type=ft.FilePickerFileType.ANY,
                    allow_multiple=False,
                    with_data=True,
                )
                if not picked:
                    return
                chosen = picked[0]
                raw_bytes = getattr(chosen, "bytes", None)
                if not raw_bytes and getattr(chosen, "path", None):
                    raw_bytes = Path(chosen.path).read_bytes()
                res = GoogleDriveService().import_backup_bytes(user_id, raw_bytes or b"")
                notify_account_changed(page)
                if on_success:
                    on_success(res)
            except Exception as ex:
                if on_error:
                    on_error(str(ex))

        if hasattr(page, "run_task"):
            page.run_task(_run_pick)
        else:
            raise RuntimeError("Async task runner unavailable.")
    except Exception as ex:
        if on_error:
            on_error(str(ex))


def _start_loopback_oauth_listener(on_callback: Callable[[str], None]) -> str:
    """Start a temporary 127.0.0.1 HTTP server to capture Google OAuth redirect."""
    done_event = threading.Event()

    class _OAuthCallbackHandler(BaseHTTPRequestHandler):
        def log_message(self, format: str, *args) -> None:  # noqa: A002
            return

        def do_GET(self) -> None:  # noqa: N802
            path = self.path or "/"
            if "code=" in path or "access_token=" in path or "error=" in path or "error_description=" in path:
                html = (
                    "<html><body style='font-family:sans-serif;text-align:center;padding:48px;'>"
                    "<h2>Signed in to Leaksee</h2>"
                    "<p>You can close this browser tab and return to Leaksee.</p>"
                    "</body></html>"
                ).encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.end_headers()
                self.wfile.write(html)
                done_event.set()
                try:
                    on_callback(path)
                except Exception as ex:
                    logger.warning("OAuth callback processing error: %s", ex)
                return

            bridge_html = (
                "<html><body style='font-family:sans-serif;text-align:center;padding:48px;'>"
                "<h3>Completing Leaksee Google Sign-In...</h3>"
                "<script>"
                "if (window.location.hash && window.location.hash.length > 1) {"
                "  window.location.replace('/callback?' + window.location.hash.substring(1));"
                "}"
                "</script>"
                "</body></html>"
            ).encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.end_headers()
            self.wfile.write(bridge_html)

    server = HTTPServer(("127.0.0.1", 0), _OAuthCallbackHandler)
    port = server.server_address[1]
    server.timeout = 1.0

    def _serve():
        try:
            import time as _time
            deadline = _time.time() + 180.0
            while not done_event.is_set() and _time.time() < deadline:
                server.handle_request()
        finally:
            try:
                server.server_close()
            except Exception:
                pass

    threading.Thread(target=_serve, daemon=True).start()
    return f"http://127.0.0.1:{port}/callback"


def show_google_drive_permission_dialog(
    page: ft.Page,
    user_id: int,
    email: str = "",
    on_done: Optional[Callable[[], None]] = None,
) -> None:
    """
    Ask user permission to access Google Drive after successful Google login.
    If granted, requests incremental ``drive.file`` OAuth permission and restores
    any existing Drive backup for that account. If skipped, finishes cleanly.
    """
    if not page:
        return

    gdrive = GoogleDriveService()
    is_dark = theme_manager.is_dark()
    card_bg = "#151D30" if is_dark else COLOR_SURFACE_CARD
    input_bg = "#0F1726" if is_dark else COLOR_SURFACE_LOW
    border_col = "#222E48" if is_dark else COLOR_OUTLINE_VARIANT
    text_col = "#FFFFFF" if is_dark else COLOR_ON_SURFACE
    sub_col = "#94A3B8" if is_dark else COLOR_OUTLINE
    primary_col = "#8B5CF6" if is_dark else COLOR_PRIMARY

    status_lbl = ft.Text("", size=11, visible=False)
    code_field = ft.TextField(
        label="Paste redirect URL or code (if needed)",
        border_color=border_col,
        dense=True,
        text_size=12,
    )
    fallback_box = ft.Container(visible=False, content=code_field)

    def _finish():
        _ACTIVE_OAUTH_HANDLERS.pop(id(page), None)
        dlg.open = False
        try:
            page.update()
        except Exception:
            pass
        notify_account_changed(page)
        if on_done:
            on_done()

    def _on_skip(e=None):
        gdrive.set_drive_skipped(user_id, True)
        _finish()

    def _complete_drive_grant(raw_cb: str):
        try:
            res = gdrive.handle_oauth_callback_url(user_id, raw_cb)
            target_uid = res.get("local_user_id", user_id)
            try:
                gdrive.restore_from_drive(target_uid)
            except Exception as ex:
                logger.debug("Drive initial restore check skipped: %s", ex)
            _finish()
        except Exception as ex:
            status_lbl.value = f"Google Drive permission error: {ex}"
            status_lbl.color = COLOR_ERROR
            status_lbl.visible = True
            try:
                page.update()
            except Exception:
                pass

    def _on_allow(e=None):
        try:
            redirect_to = _start_loopback_oauth_listener(_complete_drive_grant)
            auth_url, _ = gdrive.create_oauth_url(
                user_id,
                redirect_to=redirect_to,
                include_drive=True,
                login_hint=email,
            )
            _ACTIVE_OAUTH_HANDLERS[id(page)] = _complete_drive_grant
            fallback_box.visible = True
            status_lbl.value = "Approve Google Drive backup access in your browser..."
            status_lbl.color = primary_col
            status_lbl.visible = True
            try:
                page.update()
            except Exception:
                pass
            _launch_external_url(page, auth_url)
        except Exception as ex:
            status_lbl.value = str(ex)
            status_lbl.color = COLOR_ERROR
            status_lbl.visible = True
            try:
                page.update()
            except Exception:
                pass

    dlg = ft.AlertDialog(
        modal=True,
        bgcolor=card_bg,
        title=ft.Row(
            spacing=8,
            controls=[
                ft.Icon(ft.Icons.ADD_TO_DRIVE, color=COLOR_EMERALD_ACCENT, size=24),
                ft.Text("Connect Google Drive?", size=17, weight=ft.FontWeight.W_800, color=text_col),
            ],
        ),
        content=ft.Container(
            width=350,
            content=ft.Column(
                spacing=10,
                tight=True,
                controls=[
                    ft.Container(
                        bgcolor=input_bg,
                        border=ft.Border.all(1, border_col),
                        border_radius=12,
                        padding=ft.Padding.all(10),
                        content=ft.Column(
                            spacing=4,
                            controls=[
                                ft.Text(
                                    f"Signed in as {email or 'Google Account'}",
                                    size=12,
                                    weight=ft.FontWeight.W_700,
                                    color=COLOR_EMERALD_ACCENT,
                                ),
                                ft.Text(
                                    "Allow Leaksee to save encrypted backups & old transactions inside a private 'Leaksee' folder in your own 15 GB Google Drive.",
                                    size=11,
                                    color=sub_col,
                                ),
                                ft.Text(
                                    "Privacy: Leaksee can only access files it creates.",
                                    size=10,
                                    weight=ft.FontWeight.W_600,
                                    color=text_col,
                                ),
                            ],
                        ),
                    ),
                    fallback_box,
                    status_lbl,
                ],
            ),
        ),
        actions=[
            ft.TextButton("Skip for Now", on_click=_on_skip),
            ft.ElevatedButton(
                "Allow Drive Access",
                bgcolor=COLOR_EMERALD_ACCENT,
                color="#FFFFFF",
                on_click=_on_allow,
            ),
        ],
        actions_alignment=ft.MainAxisAlignment.END,
    )
    page.overlay.append(dlg)
    dlg.open = True
    try:
        page.update()
    except Exception:
        pass


def start_google_login_flow(
    page: ft.Page,
    on_complete: Optional[Callable[[], None]] = None,
    on_error: Optional[Callable[[str], None]] = None,
    include_drive: bool = False,
) -> bool:
    """
    Launch direct Google OAuth PKCE flow from Welcome, Account Dialog, or Settings.
    After login succeeds, asks Google Drive permission via dialog (unless already granted).
    """
    if not page:
        return False

    prof = ProfileService()
    curr = prof.get_current_user()
    uid = curr.id if curr else 1
    gdrive = GoogleDriveService()

    def _on_cb(raw_cb: str):
        try:
            res = gdrive.handle_oauth_callback_url(uid, raw_cb)
            target_uid = res.get("local_user_id", uid)
            if include_drive or res.get("drive_connected"):
                try:
                    gdrive.restore_from_drive(target_uid)
                except Exception:
                    pass
                notify_account_changed(page)
                if on_complete:
                    on_complete()
            else:
                notify_account_changed(page)
                show_google_drive_permission_dialog(
                    page,
                    user_id=target_uid,
                    email=res.get("email", ""),
                    on_done=on_complete,
                )
        except Exception as ex:
            if on_error:
                on_error(str(ex))

    try:
        redirect_to = _start_loopback_oauth_listener(_on_cb)
        auth_url, _ = gdrive.create_oauth_url(uid, redirect_to=redirect_to, include_drive=include_drive)
        _ACTIVE_OAUTH_HANDLERS[id(page)] = _on_cb
        _launch_external_url(page, auth_url)
        return True
    except Exception as ex:
        if on_error:
            on_error(str(ex))
        else:
            sb = ft.SnackBar(content=ft.Text(str(ex), color="#FFFFFF"), bgcolor=COLOR_ERROR)
            if hasattr(page, "overlay"):
                page.overlay.append(sb)
            page.snack_bar = sb
            sb.open = True
            try:
                page.update()
            except Exception:
                pass
        return False


def show_cloud_account_dialog(
    page: ft.Page,
    on_change: Optional[Callable[[], None]] = None,
    initial_mode: str = "LOGIN",
) -> None:
    """Open the Leaksee Account, Google Sign-In, Drive Backup & Account Switcher modal."""
    if not page:
        return

    supa = SupabaseService()
    gdrive = GoogleDriveService()
    prof = ProfileService()
    user = prof.get_current_user()
    active_uid = [user.id if user else 1]

    is_dark = theme_manager.is_dark()
    card_bg = "#151D30" if is_dark else COLOR_SURFACE_CARD
    input_bg = "#0F1726" if is_dark else COLOR_SURFACE_LOW
    border_col = "#222E48" if is_dark else COLOR_OUTLINE_VARIANT
    text_col = "#FFFFFF" if is_dark else COLOR_ON_SURFACE
    sub_col = "#94A3B8" if is_dark else COLOR_OUTLINE
    primary_col = "#8B5CF6" if is_dark else COLOR_PRIMARY

    mode = [initial_mode.upper()]  # "LOGIN" or "REGISTER"
    show_manual_oauth = [False]
    body_col = ft.Column(spacing=12, tight=True, scroll=ft.ScrollMode.ADAPTIVE)
    status_text = ft.Text("", size=12, visible=False)

    def _show_status(msg: str, color: str = COLOR_EMERALD_ACCENT) -> None:
        status_text.value = msg
        status_text.color = color
        status_text.visible = True
        try:
            page.update()
        except Exception:
            pass

    def _notify_all() -> None:
        notify_account_changed(page)
        if on_change:
            on_change()

    def _close(e=None) -> None:
        _ACTIVE_OAUTH_HANDLERS.pop(id(page), None)
        dialog.open = False
        try:
            page.update()
        except Exception:
            pass
        if on_change:
            on_change()

    def _switch_to_local_account(target_uid: int) -> None:
        try:
            switched = prof.set_active_user(target_uid)
            active_uid[0] = switched.id
            _show_status(f"Switched to Leaksee account: {switched.name}", COLOR_EMERALD_ACCENT)
            _rebuild_body()
            _notify_all()
        except Exception as ex:
            _show_status(str(ex), COLOR_ERROR)

    def _open_add_account_modal(e=None) -> None:
        dialog.open = False
        try:
            page.update()
        except Exception:
            pass
        show_add_leaksee_account_dialog(page, on_change=on_change)

    def _rebuild_body() -> None:
        body_col.controls.clear()
        curr_user = prof.get_current_user()
        uid = curr_user.id if curr_user else active_uid[0]
        active_uid[0] = uid
        g_info = gdrive.get_session_info(uid)
        s_info = supa.get_session_info(uid)
        l_info = prof.get_local_email_session(uid)
        stats = gdrive.get_storage_stats(uid)
        all_accounts = prof.list_users()

        def _accounts_section() -> ft.Control:
            chips = []
            for acc in all_accounts:
                is_cur = acc.id == uid
                acc_email = (
                    prof.get_preference(acc.id, "cloud_user_email")
                    or prof.get_preference(acc.id, "user_email")
                    or f"{acc.profession}"
                )
                chips.append(
                    ft.Container(
                        bgcolor=ft.Colors.with_opacity(0.12, primary_col) if is_cur else card_bg,
                        border=ft.Border.all(1.5 if is_cur else 1, primary_col if is_cur else border_col),
                        border_radius=12,
                        padding=ft.Padding.symmetric(horizontal=10, vertical=8),
                        ink=True,
                        on_click=(None if is_cur else (lambda e, aid=acc.id: _switch_to_local_account(aid))),
                        content=ft.Row(
                            alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
                            controls=[
                                ft.Row(
                                    spacing=8,
                                    expand=True,
                                    controls=[
                                        ft.Icon(
                                            ft.Icons.CHECK_CIRCLE if is_cur else ft.Icons.PERSON_OUTLINE,
                                            size=16,
                                            color=primary_col if is_cur else sub_col,
                                        ),
                                        ft.Column(
                                            spacing=1,
                                            expand=True,
                                            controls=[
                                                ft.Text(acc.name, size=12, weight=ft.FontWeight.W_700, color=text_col, max_lines=1, overflow=ft.TextOverflow.ELLIPSIS),
                                                ft.Text(acc_email, size=10, color=sub_col, max_lines=1, overflow=ft.TextOverflow.ELLIPSIS),
                                            ],
                                        ),
                                    ],
                                ),
                                ft.Text(
                                    "ACTIVE" if is_cur else "Switch",
                                    size=10,
                                    weight=ft.FontWeight.W_700,
                                    color=primary_col if is_cur else COLOR_EMERALD_ACCENT,
                                ),
                            ],
                        ),
                    )
                )

            return ft.Container(
                bgcolor=input_bg,
                border=ft.Border.all(1, border_col),
                border_radius=14,
                padding=ft.Padding.all(10),
                content=ft.Column(
                    spacing=6,
                    controls=[
                        ft.Row(
                            alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
                            controls=[
                                ft.Text("LEAKSEE ACCOUNTS", size=10, weight=ft.FontWeight.W_800, color=sub_col),
                                ft.TextButton("+ Add Account", on_click=_open_add_account_modal),
                            ],
                        ),
                        *chips,
                    ],
                ),
            )

        def _file_backup_card() -> ft.Control:
            return ft.Container(
                bgcolor=input_bg,
                border=ft.Border.all(1, border_col),
                border_radius=14,
                padding=ft.Padding.all(10),
                content=ft.Column(
                    spacing=6,
                    controls=[
                        ft.Text(
                            "SAVE / RESTORE VIA GOOGLE DRIVE OR FILES",
                            size=10,
                            weight=ft.FontWeight.W_800,
                            color=sub_col,
                        ),
                        ft.Text(
                            "Uninstall-safe backup using Android's Google Drive / Files picker (zero login or keys needed).",
                            size=11,
                            color=text_col,
                        ),
                        ft.Row(
                            spacing=8,
                            controls=[
                                ft.ElevatedButton(
                                    "Save to Drive / Files",
                                    expand=True,
                                    bgcolor=primary_col,
                                    color="#FFFFFF",
                                    on_click=lambda e: _do_picker_backup(uid),
                                ),
                                ft.OutlinedButton(
                                    "Restore File",
                                    expand=True,
                                    on_click=lambda e: _do_picker_restore(uid),
                                ),
                            ],
                        ),
                    ],
                ),
            )

        if g_info["signed_in"]:
            # Signed in directly with Google Account
            drive_ok = g_info["drive_connected"]
            drive_panel_controls = [
                ft.Text(
                    "GOOGLE DRIVE BACKUP (15 GB PER USER)",
                    size=10,
                    weight=ft.FontWeight.W_800,
                    color=sub_col,
                ),
                ft.Text(
                    f"Local DB: {stats['db_size_kb']} KB • {stats['local_transaction_count']} entries • {stats['archivable_count']} >90d • {stats['drive_archived_count']} archived in Drive",
                    size=11,
                    color=text_col,
                ),
            ]
            if drive_ok:
                drive_panel_controls.extend([
                    ft.Row(
                        spacing=8,
                        controls=[
                            ft.ElevatedButton(
                                "Backup Now",
                                expand=True,
                                bgcolor=primary_col,
                                color="#FFFFFF",
                                on_click=lambda e: _do_drive_backup(),
                            ),
                            ft.OutlinedButton(
                                "Restore",
                                expand=True,
                                on_click=lambda e: _do_drive_restore(),
                            ),
                        ],
                    ),
                    ft.ElevatedButton(
                        f"Optimize Storage (Move {stats['archivable_count']} >90d to Drive)",
                        bgcolor=COLOR_SECONDARY,
                        color="#FFFFFF",
                        on_click=lambda e: _do_drive_optimize(),
                    ),
                    ft.TextButton(
                        "Restore Archived History from Drive",
                        on_click=lambda e: _do_drive_restore_archived(),
                    ) if stats["drive_archived_count"] > 0 else ft.Container(),
                ])
            else:
                drive_panel_controls.extend([
                    ft.Text(
                        "Google Drive permission was skipped. Grant access to back up & optimize storage privately in your Google Drive.",
                        size=11,
                        color=sub_col,
                    ),
                    ft.ElevatedButton(
                        "Allow Google Drive Access",
                        bgcolor=COLOR_EMERALD_ACCENT,
                        color="#FFFFFF",
                        on_click=lambda e: _prompt_drive_now(uid, g_info["email"]),
                    ),
                ])

            body_col.controls.extend([
                ft.Container(
                    bgcolor=ft.Colors.with_opacity(0.10, COLOR_EMERALD_ACCENT),
                    border=ft.Border.all(1, ft.Colors.with_opacity(0.35, COLOR_EMERALD_ACCENT)),
                    border_radius=14,
                    padding=ft.Padding.all(12),
                    content=ft.Row(
                        alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
                        controls=[
                            ft.Column(
                                spacing=2,
                                expand=True,
                                controls=[
                                    ft.Text(
                                        "Google Drive Active" if drive_ok else "Signed In with Google",
                                        size=11,
                                        weight=ft.FontWeight.W_800,
                                        color=COLOR_EMERALD_ACCENT,
                                    ),
                                    ft.Text(g_info["email"] or "Google Account", size=13, weight=ft.FontWeight.W_700, color=text_col),
                                ],
                            ),
                            ft.TextButton("Sign Out", on_click=lambda e: _do_logout(is_google=True)),
                        ],
                    ),
                ),
                ft.Container(
                    bgcolor=input_bg,
                    border=ft.Border.all(1, border_col),
                    border_radius=14,
                    padding=ft.Padding.all(12),
                    content=ft.Column(spacing=6, controls=drive_panel_controls),
                ),
                _file_backup_card(),
                _accounts_section(),
                status_text,
            ])
        elif s_info["signed_in"]:
            body_col.controls.extend([
                ft.Container(
                    bgcolor=ft.Colors.with_opacity(0.10, COLOR_EMERALD_ACCENT),
                    border=ft.Border.all(1, ft.Colors.with_opacity(0.35, COLOR_EMERALD_ACCENT)),
                    border_radius=14,
                    padding=ft.Padding.all(12),
                    content=ft.Row(
                        alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
                        controls=[
                            ft.Column(
                                spacing=2,
                                expand=True,
                                controls=[
                                    ft.Text("Signed In (Cloud Active)", size=11, weight=ft.FontWeight.W_800, color=COLOR_EMERALD_ACCENT),
                                    ft.Text(s_info["email"], size=13, weight=ft.FontWeight.W_700, color=text_col),
                                ],
                            ),
                            ft.TextButton("Sign Out", on_click=lambda e: _do_logout(is_google=False)),
                        ],
                    ),
                ),
                ft.Container(
                    bgcolor=input_bg,
                    border=ft.Border.all(1, border_col),
                    border_radius=14,
                    padding=ft.Padding.all(12),
                    content=ft.Column(
                        spacing=6,
                        controls=[
                            ft.Text("CLOUD BACKUP & STORAGE OPTIMIZER", size=10, weight=ft.FontWeight.W_800, color=sub_col),
                            ft.Text(
                                f"Local DB: {stats['db_size_kb']} KB • {stats['local_transaction_count']} local entries • {stats['archivable_count']} older than 90d • {stats['cloud_archived_count']} archived in cloud",
                                size=11,
                                color=text_col,
                            ),
                            ft.Row(
                                spacing=8,
                                controls=[
                                    ft.ElevatedButton("Backup Now", expand=True, bgcolor=primary_col, color="#FFFFFF", on_click=lambda e: _do_supa_backup()),
                                    ft.OutlinedButton("Restore", expand=True, on_click=lambda e: _do_supa_restore()),
                                ],
                            ),
                            ft.ElevatedButton(
                                f"Optimize Storage (Move {stats['archivable_count']} >90d to Cloud)",
                                bgcolor=COLOR_SECONDARY,
                                color="#FFFFFF",
                                on_click=lambda e: _do_supa_optimize(),
                            ),
                            ft.TextButton(
                                "Restore Archived History from Cloud",
                                on_click=lambda e: _do_supa_restore_archived(),
                            ) if stats["cloud_archived_count"] > 0 else ft.Container(),
                        ],
                    ),
                ),
                _file_backup_card(),
                _accounts_section(),
                status_text,
            ])
        elif l_info["signed_in"]:
            body_col.controls.extend([
                ft.Container(
                    bgcolor=ft.Colors.with_opacity(0.10, COLOR_EMERALD_ACCENT),
                    border=ft.Border.all(1, ft.Colors.with_opacity(0.35, COLOR_EMERALD_ACCENT)),
                    border_radius=14,
                    padding=ft.Padding.all(12),
                    content=ft.Row(
                        alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
                        controls=[
                            ft.Column(
                                spacing=2,
                                expand=True,
                                controls=[
                                    ft.Text("Signed In (Leaksee Account)", size=11, weight=ft.FontWeight.W_800, color=COLOR_EMERALD_ACCENT),
                                    ft.Text(l_info["email"], size=13, weight=ft.FontWeight.W_700, color=text_col),
                                ],
                            ),
                            ft.TextButton("Sign Out", on_click=lambda e: _do_logout(is_local=True)),
                        ],
                    ),
                ),
                ft.OutlinedButton(
                    content=ft.Row(
                        spacing=8,
                        alignment=ft.MainAxisAlignment.CENTER,
                        controls=[
                            ft.Icon(ft.Icons.ADD_TO_DRIVE, size=18, color=primary_col),
                            ft.Text("Connect Google for 15 GB Drive Backup", size=12, weight=ft.FontWeight.W_700, color=text_col),
                        ],
                    ),
                    on_click=lambda e: _start_google_directly(uid),
                ),
                _file_backup_card(),
                _accounts_section(),
                status_text,
            ])
        else:
            is_reg = mode[0] == "REGISTER"
            name_field = ft.TextField(
                label="Full Name",
                value=curr_user.name if curr_user else "",
                border_color=border_col,
                dense=True,
                visible=is_reg,
            )
            email_field = ft.TextField(
                label="Email Address",
                hint_text="you@example.com",
                value=prof.get_preference(uid, "cloud_user_email") or "",
                border_color=border_col,
                dense=True,
            )
            pass_field = ft.TextField(
                label="Password (min 6 chars)",
                password=True,
                can_reveal_password=True,
                border_color=border_col,
                dense=True,
            )

            def _submit_auth(ev=None):
                try:
                    if supa.is_configured(uid):
                        if is_reg:
                            res = supa.register(
                                local_user_id=uid,
                                email=email_field.value or "",
                                password=pass_field.value or "",
                                full_name=name_field.value or "",
                            )
                            if res.get("confirmation_required"):
                                _show_status(
                                    f"Account created! Check {res['email']} to confirm email, then Sign In.",
                                    COLOR_PRIMARY,
                                )
                                mode[0] = "LOGIN"
                                _rebuild_body()
                            else:
                                _show_status("Account created & shifted to your Leaksee profile!", COLOR_EMERALD_ACCENT)
                                _rebuild_body()
                                _notify_all()
                        else:
                            supa.login(uid, email_field.value or "", pass_field.value or "")
                            _show_status("Signed in & switched to your Leaksee account!", COLOR_EMERALD_ACCENT)
                            _rebuild_body()
                            _notify_all()
                    else:
                        if is_reg:
                            acc = prof.register_local_email_account(
                                email=email_field.value or "",
                                password=pass_field.value or "",
                                full_name=name_field.value or "",
                            )
                            active_uid[0] = acc.id
                            _show_status(f"Registered & signed in as {acc.name}!", COLOR_EMERALD_ACCENT)
                        else:
                            acc = prof.login_local_email_account(
                                email=email_field.value or "",
                                password=pass_field.value or "",
                            )
                            active_uid[0] = acc.id
                            _show_status(f"Signed in & switched to {acc.name}!", COLOR_EMERALD_ACCENT)
                        _rebuild_body()
                        _notify_all()
                except Exception as ex:
                    _show_status(str(ex), COLOR_ERROR)

            def _switch_mode(new_mode: str):
                mode[0] = new_mode
                status_text.visible = False
                _rebuild_body()

            oauth_callback_field = ft.TextField(
                label="Paste redirect URL or code (if browser didn't auto-return)",
                hint_text="http://127.0.0.1:.../callback?code=...",
                border_color=border_col,
                dense=True,
                text_size=12,
            )

            def _complete_google_login(raw_callback: str) -> None:
                try:
                    res = gdrive.handle_oauth_callback_url(uid, raw_callback)
                    show_manual_oauth[0] = False
                    target_uid = res.get("local_user_id", uid)
                    _rebuild_body()
                    _notify_all()
                    if not res.get("drive_connected"):
                        dialog.open = False
                        try:
                            page.update()
                        except Exception:
                            pass
                        show_google_drive_permission_dialog(
                            page,
                            user_id=target_uid,
                            email=res.get("email", ""),
                            on_done=on_change,
                        )
                    else:
                        _show_status(
                            f"Signed in with Google ({res.get('email') or 'Google Account'})!",
                            COLOR_EMERALD_ACCENT,
                        )
                except Exception as ex:
                    _show_status(f"Google sign-in failed: {ex}", COLOR_ERROR)

            _ACTIVE_OAUTH_HANDLERS[id(page)] = _complete_google_login

            def _start_google_oauth(ev=None) -> None:
                try:
                    redirect_to = _start_loopback_oauth_listener(_complete_google_login)
                    auth_url, _ = gdrive.create_oauth_url(uid, redirect_to=redirect_to, include_drive=False)
                    show_manual_oauth[0] = True
                    _rebuild_body()
                    _launch_external_url(page, auth_url)
                    _show_status(
                        "Browser opened for Google Sign-In. Return to Leaksee once approved.",
                        primary_col,
                    )
                except Exception as ex:
                    _show_status(str(ex), COLOR_ERROR)

            manual_oauth_box = ft.Container(
                visible=show_manual_oauth[0],
                bgcolor=input_bg,
                border_radius=12,
                padding=10,
                border=ft.Border.all(1, border_col),
                content=ft.Column(
                    spacing=8,
                    tight=True,
                    controls=[
                        ft.Text(
                            "Did the browser stay open? Paste the final URL or code below:",
                            size=11,
                            color=sub_col,
                        ),
                        oauth_callback_field,
                        ft.ElevatedButton(
                            "Complete Google Sign-In",
                            bgcolor=COLOR_EMERALD_ACCENT,
                            color="#FFFFFF",
                            on_click=lambda e: _complete_google_login(oauth_callback_field.value or ""),
                        ),
                    ],
                ),
            )

            body_col.controls.extend([
                ft.OutlinedButton(
                    content=ft.Row(
                        spacing=8,
                        alignment=ft.MainAxisAlignment.CENTER,
                        controls=[
                            ft.Icon(ft.Icons.ACCOUNT_CIRCLE, size=18, color=primary_col),
                            ft.Text("Continue with Google", size=13, weight=ft.FontWeight.W_700, color=text_col),
                        ],
                    ),
                    style=ft.ButtonStyle(
                        side=ft.BorderSide(1.5, primary_col),
                        shape=ft.RoundedRectangleBorder(radius=12),
                        padding=ft.Padding.symmetric(vertical=12, horizontal=12),
                    ),
                    on_click=_start_google_oauth,
                ),
                manual_oauth_box,
                ft.Row(
                    spacing=8,
                    vertical_alignment=ft.CrossAxisAlignment.CENTER,
                    controls=[
                        ft.Container(expand=True, height=1, bgcolor=border_col),
                        ft.Text("OR EMAIL", size=10, weight=ft.FontWeight.W_700, color=sub_col),
                        ft.Container(expand=True, height=1, bgcolor=border_col),
                    ],
                ),
                ft.Row(
                    spacing=8,
                    controls=[
                        ft.Container(
                            expand=True,
                            bgcolor=primary_col if not is_reg else input_bg,
                            border_radius=12,
                            padding=ft.Padding.symmetric(vertical=8),
                            alignment=ft.Alignment.CENTER,
                            ink=True,
                            on_click=lambda e: _switch_mode("LOGIN"),
                            content=ft.Text("Sign In", size=12, weight=ft.FontWeight.W_700, color="#FFFFFF" if not is_reg else text_col),
                        ),
                        ft.Container(
                            expand=True,
                            bgcolor=primary_col if is_reg else input_bg,
                            border_radius=12,
                            padding=ft.Padding.symmetric(vertical=8),
                            alignment=ft.Alignment.CENTER,
                            ink=True,
                            on_click=lambda e: _switch_mode("REGISTER"),
                            content=ft.Text("Register", size=12, weight=ft.FontWeight.W_700, color="#FFFFFF" if is_reg else text_col),
                        ),
                    ],
                ),
                name_field,
                email_field,
                pass_field,
                ft.ElevatedButton(
                    "Create Cloud Account" if is_reg else "Sign In",
                    bgcolor=COLOR_EMERALD_ACCENT if is_reg else primary_col,
                    color="#FFFFFF",
                    on_click=_submit_auth,
                ),
                _file_backup_card(),
                _accounts_section(),
                status_text,
            ])

        try:
            page.update()
        except Exception:
            pass

    def _prompt_drive_now(uid: int, email: str) -> None:
        dialog.open = False
        try:
            page.update()
        except Exception:
            pass
        show_google_drive_permission_dialog(page, user_id=uid, email=email, on_done=on_change)

    def _start_google_directly(uid: int) -> None:
        try:
            def _cb(raw_callback: str) -> None:
                res = gdrive.handle_oauth_callback_url(uid, raw_callback)
                _rebuild_body()
                _notify_all()
                if not res.get("drive_connected"):
                    dialog.open = False
                    try:
                        page.update()
                    except Exception:
                        pass
                    show_google_drive_permission_dialog(
                        page,
                        user_id=res.get("local_user_id", uid),
                        email=res.get("email", ""),
                        on_done=on_change,
                    )

            redirect_to = _start_loopback_oauth_listener(_cb)
            auth_url, _ = gdrive.create_oauth_url(uid, redirect_to=redirect_to, include_drive=False)
            _ACTIVE_OAUTH_HANDLERS[id(page)] = _cb
            _launch_external_url(page, auth_url)
        except Exception as ex:
            _show_status(str(ex), COLOR_ERROR)

    def _do_logout(is_google: bool = False, is_local: bool = False) -> None:
        if is_google:
            gdrive.logout(active_uid[0])
        elif is_local:
            prof.logout_local_email_account(active_uid[0])
        else:
            supa.logout(active_uid[0])
        _show_status("Signed out.", sub_col)
        _rebuild_body()
        _notify_all()

    def _do_picker_backup(uid: int) -> None:
        trigger_backup_to_drive_files(
            page,
            uid,
            on_success=lambda _path: (
                _show_status("Backup saved to Google Drive / Files!", COLOR_EMERALD_ACCENT),
                _rebuild_body(),
            ),
            on_error=lambda msg: _show_status(f"Save failed: {msg}", COLOR_ERROR),
        )

    def _do_picker_restore(uid: int) -> None:
        def _done(res: Dict[str, Any]) -> None:
            _show_status(
                f"Restored {res['restored_transactions']} txns & {res['restored_subscriptions']} subscriptions!",
                COLOR_EMERALD_ACCENT,
            )
            _rebuild_body()
            _notify_all()

        trigger_restore_from_drive_files(
            page,
            uid,
            on_success=_done,
            on_error=lambda msg: _show_status(f"Restore failed: {msg}", COLOR_ERROR),
        )

    def _do_drive_backup() -> None:
        try:
            res = gdrive.backup_to_drive(active_uid[0])
            _show_status(
                f"Backed up {res['transactions_backed_up']} txns & {res['subscriptions_backed_up']} subscriptions to Google Drive!",
                COLOR_EMERALD_ACCENT,
            )
            _rebuild_body()
        except Exception as ex:
            _show_status(f"Drive backup failed: {ex}", COLOR_ERROR)

    def _do_drive_restore() -> None:
        try:
            res = gdrive.restore_from_drive(active_uid[0])
            if not res.get("found"):
                _show_status("No Leaksee backup found yet in this Google Drive.", COLOR_PRIMARY)
            else:
                _show_status(
                    f"Restored {res['restored_transactions']} txns & {res['restored_subscriptions']} subscriptions from Google Drive.",
                    COLOR_EMERALD_ACCENT,
                )
            _rebuild_body()
            _notify_all()
        except Exception as ex:
            _show_status(f"Drive restore failed: {ex}", COLOR_ERROR)

    def _do_drive_optimize() -> None:
        try:
            res = gdrive.optimize_local_storage(active_uid[0], keep_days=90)
            _show_status(
                f"Archived {res['archived_count']} old entries to Google Drive ({res['reclaimed_bytes'] / 1024:.1f} KB freed).",
                COLOR_EMERALD_ACCENT,
            )
            _rebuild_body()
            _notify_all()
        except Exception as ex:
            _show_status(f"Optimization failed: {ex}", COLOR_ERROR)

    def _do_drive_restore_archived() -> None:
        try:
            res = gdrive.restore_archived_from_drive(active_uid[0])
            _show_status(f"Restored {res['restored_count']} archived entries from Google Drive.", COLOR_EMERALD_ACCENT)
            _rebuild_body()
            _notify_all()
        except Exception as ex:
            _show_status(f"Restore failed: {ex}", COLOR_ERROR)

    def _do_supa_backup() -> None:
        try:
            res = supa.backup_to_cloud(active_uid[0])
            _show_status(
                f"Backed up {res['transactions_backed_up']} txns & {res['subscriptions_backed_up']} subscriptions!",
                COLOR_EMERALD_ACCENT,
            )
            _rebuild_body()
        except Exception as ex:
            _show_status(f"Backup failed: {ex}", COLOR_ERROR)

    def _do_supa_restore() -> None:
        try:
            res = supa.restore_from_cloud(active_uid[0])
            _show_status(
                f"Restored {res['restored_transactions']} txns & {res['restored_subscriptions']} subscriptions.",
                COLOR_EMERALD_ACCENT,
            )
            _rebuild_body()
            _notify_all()
        except Exception as ex:
            _show_status(f"Restore failed: {ex}", COLOR_ERROR)

    def _do_supa_optimize() -> None:
        try:
            res = supa.optimize_local_storage(active_uid[0], keep_days=90)
            _show_status(
                f"Archived {res['archived_count']} old entries to Cloud ({res['reclaimed_bytes'] / 1024:.1f} KB freed).",
                COLOR_EMERALD_ACCENT,
            )
            _rebuild_body()
            _notify_all()
        except Exception as ex:
            _show_status(f"Optimization failed: {ex}", COLOR_ERROR)

    def _do_supa_restore_archived() -> None:
        try:
            res = supa.restore_archived_transactions(active_uid[0])
            _show_status(f"Restored {res['restored_count']} archived entries locally.", COLOR_EMERALD_ACCENT)
            _rebuild_body()
            _notify_all()
        except Exception as ex:
            _show_status(f"Restore failed: {ex}", COLOR_ERROR)

    dialog = ft.AlertDialog(
        modal=True,
        bgcolor=card_bg,
        title=ft.Row(
            spacing=8,
            controls=[
                ft.Icon(ft.Icons.ACCOUNT_CIRCLE, color=primary_col, size=22),
                ft.Text("Leaksee Account & Drive", size=17, weight=ft.FontWeight.W_800, color=text_col),
            ],
        ),
        content=ft.Container(width=360, content=body_col),
        actions=[
            ft.TextButton("Close", on_click=_close),
        ],
        actions_alignment=ft.MainAxisAlignment.END,
    )

    _rebuild_body()
    page.overlay.append(dialog)
    dialog.open = True
    try:
        page.update()
    except Exception:
        pass


def show_add_leaksee_account_dialog(
    page: ft.Page,
    on_change: Optional[Callable[[], None]] = None,
) -> None:
    """Open modal to create and switch to another Leaksee account."""
    if not page:
        return

    prof = ProfileService()
    is_dark = theme_manager.is_dark()
    card_bg = "#151D30" if is_dark else COLOR_SURFACE_CARD
    border_col = "#222E48" if is_dark else COLOR_OUTLINE_VARIANT
    text_col = "#FFFFFF" if is_dark else COLOR_ON_SURFACE
    sub_col = "#94A3B8" if is_dark else COLOR_OUTLINE
    primary_col = "#8B5CF6" if is_dark else COLOR_PRIMARY

    name_field = ft.TextField(label="Account / Profile Name", hint_text="e.g. Business or Personal", border_color=border_col, dense=True)
    email_field = ft.TextField(label="Email (Optional)", hint_text="you@example.com", border_color=border_col, dense=True)
    prof_dd = ft.Dropdown(
        label="Profile Type",
        value=PROFESSIONS[0] if PROFESSIONS else "Other",
        options=[ft.dropdown.Option(p) for p in PROFESSIONS],
        border_color=border_col,
        dense=True,
        width=340,
    )
    cur_dd = ft.Dropdown(
        label="Currency",
        value=DEFAULT_CURRENCY,
        options=[ft.dropdown.Option(key=c, text=f"{c} ({sym})") for c, sym in CURRENCY_SYMBOLS.items()],
        border_color=border_col,
        dense=True,
        width=340,
    )
    err_lbl = ft.Text("", size=12, color=COLOR_ERROR, visible=False)

    def _close(e=None):
        dlg.open = False
        try:
            page.update()
        except Exception:
            pass

    def _create_account(e=None):
        try:
            prof.add_account(
                name=name_field.value or "",
                profession=prof_dd.value or "Other",
                profession_custom="Personal",
                currency=cur_dd.value or DEFAULT_CURRENCY,
                email=email_field.value or "",
            )
            dlg.open = False
            try:
                page.update()
            except Exception:
                pass
            notify_account_changed(page)
            if on_change:
                on_change()
        except Exception as ex:
            err_lbl.value = str(ex)
            err_lbl.visible = True
            try:
                page.update()
            except Exception:
                pass

    dlg = ft.AlertDialog(
        modal=True,
        bgcolor=card_bg,
        title=ft.Row(
            spacing=8,
            controls=[
                ft.Icon(ft.Icons.PERSON_ADD, color=primary_col, size=22),
                ft.Text("Add Another Leaksee Account", size=16, weight=ft.FontWeight.W_800, color=text_col),
            ],
        ),
        content=ft.Container(
            width=340,
            content=ft.Column(
                spacing=10,
                tight=True,
                controls=[
                    ft.Text("Each account keeps its own balance, transactions, categories, and subscriptions.", size=11, color=sub_col),
                    name_field,
                    email_field,
                    prof_dd,
                    cur_dd,
                    err_lbl,
                ],
            ),
        ),
        actions=[
            ft.TextButton("Cancel", on_click=_close),
            ft.ElevatedButton("Create & Switch", bgcolor=COLOR_EMERALD_ACCENT, color="#FFFFFF", on_click=_create_account),
        ],
        actions_alignment=ft.MainAxisAlignment.END,
    )
    page.overlay.append(dlg)
    dlg.open = True
    try:
        page.update()
    except Exception:
        pass
