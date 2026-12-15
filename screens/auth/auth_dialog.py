"""
Leaksee — Cloud Account (Register / Login), Backup & Storage Optimization Dialog.

Provides a clean modal UI for:
- User Registration & Sign In (Supabase Auth)
- Supabase URL & Anon Key configuration
- One-tap Cloud Backup, Restore from Cloud, and Cloud Storage Optimization
"""

from __future__ import annotations

import logging
import threading
import webbrowser
from http.server import BaseHTTPRequestHandler, HTTPServer
from typing import Callable, Dict, Optional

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
)
from config.theme_manager import theme_manager
from services.profile_service import ProfileService
from services.supabase_service import SupabaseService
from utils.storage import is_android

logger = logging.getLogger(__name__)

_ACTIVE_OAUTH_HANDLERS: Dict[int, Callable[[str], None]] = {}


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
    """Dispatch an incoming deep-link / OAuth route to the open dialog or service."""
    if not is_oauth_callback_route(route):
        return False

    handler = _ACTIVE_OAUTH_HANDLERS.get(id(page))
    if handler:
        handler(route)
        return True

    try:
        prof = ProfileService()
        user = prof.get_current_user()
        local_user_id = user.id if user else 1
        res = SupabaseService().handle_oauth_callback_url(local_user_id, route)
        if page is not None:
            sb = ft.SnackBar(
                content=ft.Text(
                    f"Signed in with Google ({res.get('email') or 'Cloud Account'})!",
                    color="#FFFFFF",
                ),
                bgcolor=COLOR_EMERALD_ACCENT,
            )
            if hasattr(page, "overlay"):
                page.overlay.append(sb)
            page.snack_bar = sb
            sb.open = True
            page.update()
        return True
    except Exception as ex:
        logger.warning("OAuth route handling failed: %s", ex)
        if page is not None:
            sb = ft.SnackBar(
                content=ft.Text(f"Google sign-in error: {ex}", color="#FFFFFF"),
                bgcolor=COLOR_ERROR,
            )
            if hasattr(page, "overlay"):
                page.overlay.append(sb)
            page.snack_bar = sb
            sb.open = True
            page.update()
        return False


def _launch_external_url(page: ft.Page, url: str) -> None:
    """Open an external URL cleanly in Flet 1.0 (Android & Desktop)."""
    launched = False
    try:
        launcher = ft.UrlLauncher()
        if hasattr(page, "services") and isinstance(page.services, list) and launcher not in page.services:
            page.services.append(launcher)
        if hasattr(page, "run_task"):
            async def _do_launch():
                await launcher.launch_url(url, mode=ft.LaunchMode.EXTERNAL_APPLICATION)
            page.run_task(_do_launch)
            launched = True
    except Exception as ex:
        logger.debug("UrlLauncher task failed (%s), falling back to webbrowser", ex)

    if not launched and not is_android():
        webbrowser.open(url)


def _start_desktop_oauth_listener(on_callback: Callable[[str], None]) -> str:
    """Start a temporary 127.0.0.1 HTTP server for Desktop Google OAuth redirect."""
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
                    logger.warning("Desktop OAuth callback processing error: %s", ex)
                return

            # Implicit fragment (#access_token=...) bridge: forward fragment via query string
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


def show_cloud_account_dialog(
    page: ft.Page,
    on_change: Optional[Callable[[], None]] = None,
    initial_mode: str = "LOGIN",
) -> None:
    """Open the Cloud Account (Register / Login / Backup / Storage Optimization) modal."""
    if not page:
        return

    supa = SupabaseService()
    prof = ProfileService()
    user = prof.get_current_user()
    local_user_id = user.id if user else 1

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

    def _close(e=None) -> None:
        _ACTIVE_OAUTH_HANDLERS.pop(id(page), None)
        dialog.open = False
        try:
            page.update()
        except Exception:
            pass
        if on_change:
            on_change()

    url_val, key_val = supa.get_config(local_user_id)
    url_field = ft.TextField(
        label="Supabase Project URL",
        hint_text="https://xyzproject.supabase.co",
        value=url_val,
        border_color=border_col,
        dense=True,
    )
    key_field = ft.TextField(
        label="Supabase Anon Key",
        hint_text="eyJhbGciOiJI...",
        value=key_val,
        password=True,
        can_reveal_password=True,
        border_color=border_col,
        dense=True,
    )
    show_cfg = [not supa.is_configured(local_user_id)]

    def _save_cfg(e=None) -> None:
        try:
            supa.set_config(local_user_id, url_field.value or "", key_field.value or "")
            _show_status("Supabase credentials saved.", COLOR_EMERALD_ACCENT)
        except Exception as ex:
            _show_status(str(ex), COLOR_ERROR)

    def _rebuild_body() -> None:
        body_col.controls.clear()
        sess_info = supa.get_session_info(local_user_id)
        stats = supa.get_storage_stats(local_user_id)

        def _cfg_section() -> ft.Control:
            if not show_cfg[0]:
                return ft.Row(
                    alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
                    controls=[
                        ft.Text("Cloud Server: Supabase Ready", size=11, color=COLOR_EMERALD_ACCENT, weight=ft.FontWeight.W_600),
                        ft.TextButton("Configure", on_click=lambda e: _toggle_cfg()),
                    ],
                )
            return ft.Container(
                bgcolor=input_bg,
                border=ft.Border.all(1, border_col),
                border_radius=12,
                padding=ft.Padding.all(10),
                content=ft.Column(
                    spacing=8,
                    controls=[
                        ft.Row(
                            alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
                            controls=[
                                ft.Text("Supabase Cloud Config", size=12, weight=ft.FontWeight.W_700, color=text_col),
                                ft.TextButton("Hide", on_click=lambda e: _toggle_cfg()) if supa.is_configured(local_user_id) else ft.Container(),
                            ],
                        ),
                        url_field,
                        key_field,
                        ft.ElevatedButton("Save Cloud Config", bgcolor=primary_col, color="#FFFFFF", on_click=_save_cfg),
                    ],
                ),
            )

        if sess_info["signed_in"]:
            body_col.controls.extend([
                ft.Container(
                    bgcolor=f"{COLOR_EMERALD_ACCENT}15",
                    border=ft.Border.all(1, f"{COLOR_EMERALD_ACCENT}44"),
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
                                    ft.Text(sess_info["email"], size=13, weight=ft.FontWeight.W_700, color=text_col),
                                ],
                            ),
                            ft.TextButton("Sign Out", on_click=lambda e: _do_logout()),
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
                                    ft.ElevatedButton(
                                        "Backup Now",
                                        expand=True,
                                        bgcolor=primary_col,
                                        color="#FFFFFF",
                                        on_click=lambda e: _do_backup(),
                                    ),
                                    ft.OutlinedButton(
                                        "Restore",
                                        expand=True,
                                        on_click=lambda e: _do_restore(),
                                    ),
                                ],
                            ),
                            ft.ElevatedButton(
                                f"Optimize Storage (Move {stats['archivable_count']} >90d to Cloud)",
                                bgcolor=COLOR_SECONDARY,
                                color="#FFFFFF",
                                on_click=lambda e: _do_optimize(),
                            ),
                            ft.TextButton(
                                "Restore Archived History from Cloud",
                                on_click=lambda e: _do_restore_archived(),
                            ) if stats["cloud_archived_count"] > 0 else ft.Container(),
                        ],
                    ),
                ),
                _cfg_section(),
                status_text,
            ])
        else:
            is_reg = mode[0] == "REGISTER"
            name_field = ft.TextField(
                label="Full Name",
                value=user.name if user else "",
                border_color=border_col,
                dense=True,
                visible=is_reg,
            )
            email_field = ft.TextField(
                label="Email Address",
                hint_text="you@example.com",
                value=prof.get_preference(local_user_id, "cloud_user_email") or "",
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
                    if url_field.value or key_field.value:
                        supa.set_config(local_user_id, url_field.value or "", key_field.value or "")
                    if is_reg:
                        res = supa.register(
                            local_user_id=local_user_id,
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
                            _show_status("Account created & signed in!", COLOR_EMERALD_ACCENT)
                            _rebuild_body()
                    else:
                        supa.login(local_user_id, email_field.value or "", pass_field.value or "")
                        _show_status("Signed in to Supabase Cloud!", COLOR_EMERALD_ACCENT)
                        _rebuild_body()
                except Exception as ex:
                    _show_status(str(ex), COLOR_ERROR)

            def _switch_mode(new_mode: str):
                mode[0] = new_mode
                status_text.visible = False
                _rebuild_body()

            oauth_callback_field = ft.TextField(
                label="Paste redirect URL or code (if browser didn't auto-return)",
                hint_text="leaksee://auth-callback?code=...",
                border_color=border_col,
                dense=True,
                text_size=12,
            )

            def _complete_oauth(raw_callback: str) -> None:
                try:
                    res = supa.handle_oauth_callback_url(local_user_id, raw_callback)
                    show_manual_oauth[0] = False
                    _show_status(
                        f"Signed in with Google ({res.get('email') or 'Cloud Account'})!",
                        COLOR_EMERALD_ACCENT,
                    )
                    _rebuild_body()
                    if on_change:
                        on_change()
                except Exception as ex:
                    _show_status(f"Google sign-in failed: {ex}", COLOR_ERROR)

            _ACTIVE_OAUTH_HANDLERS[id(page)] = _complete_oauth

            def _start_google_oauth(ev=None) -> None:
                try:
                    if url_field.value or key_field.value:
                        supa.set_config(local_user_id, url_field.value or "", key_field.value or "")
                    if is_android():
                        redirect_to = "leaksee://auth-callback"
                    else:
                        redirect_to = _start_desktop_oauth_listener(_complete_oauth)
                    auth_url, _verifier = supa.create_google_oauth_url(
                        local_user_id,
                        redirect_to=redirect_to,
                    )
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
                            on_click=lambda e: _complete_oauth(oauth_callback_field.value or ""),
                        ),
                    ],
                ),
            )

            body_col.controls.extend([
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
                _cfg_section(),
                name_field,
                email_field,
                pass_field,
                ft.ElevatedButton(
                    "Create Cloud Account" if is_reg else "Sign In",
                    bgcolor=COLOR_EMERALD_ACCENT if is_reg else primary_col,
                    color="#FFFFFF",
                    on_click=_submit_auth,
                ),
                ft.Row(
                    spacing=8,
                    vertical_alignment=ft.CrossAxisAlignment.CENTER,
                    controls=[
                        ft.Container(expand=True, height=1, bgcolor=border_col),
                        ft.Text("OR", size=10, weight=ft.FontWeight.W_700, color=sub_col),
                        ft.Container(expand=True, height=1, bgcolor=border_col),
                    ],
                ),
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
                        side=ft.BorderSide(1, border_col),
                        shape=ft.RoundedRectangleBorder(radius=12),
                        padding=ft.Padding.symmetric(vertical=12, horizontal=12),
                    ),
                    on_click=_start_google_oauth,
                ),
                manual_oauth_box,
                status_text,
            ])

        try:
            page.update()
        except Exception:
            pass

    def _toggle_cfg() -> None:
        show_cfg[0] = not show_cfg[0]
        _rebuild_body()

    def _do_logout() -> None:
        supa.logout(local_user_id)
        _show_status("Signed out.", sub_col)
        _rebuild_body()

    def _do_backup() -> None:
        try:
            res = supa.backup_to_cloud(local_user_id)
            _show_status(
                f"Backed up {res['transactions_backed_up']} txns & {res['subscriptions_backed_up']} subscriptions!",
                COLOR_EMERALD_ACCENT,
            )
            _rebuild_body()
        except Exception as ex:
            _show_status(f"Backup failed: {ex}", COLOR_ERROR)

    def _do_restore() -> None:
        try:
            res = supa.restore_from_cloud(local_user_id)
            _show_status(
                f"Restored {res['restored_transactions']} txns & {res['restored_subscriptions']} subscriptions.",
                COLOR_EMERALD_ACCENT,
            )
            _rebuild_body()
        except Exception as ex:
            _show_status(f"Restore failed: {ex}", COLOR_ERROR)

    def _do_optimize() -> None:
        try:
            res = supa.optimize_local_storage(local_user_id, keep_days=90)
            _show_status(
                f"Archived {res['archived_count']} old entries to Cloud ({res['reclaimed_bytes'] / 1024:.1f} KB freed).",
                COLOR_EMERALD_ACCENT,
            )
            _rebuild_body()
        except Exception as ex:
            _show_status(f"Optimization failed: {ex}", COLOR_ERROR)

    def _do_restore_archived() -> None:
        try:
            res = supa.restore_archived_transactions(local_user_id)
            _show_status(f"Restored {res['restored_count']} archived entries locally.", COLOR_EMERALD_ACCENT)
            _rebuild_body()
        except Exception as ex:
            _show_status(f"Restore failed: {ex}", COLOR_ERROR)

    dialog = ft.AlertDialog(
        modal=True,
        bgcolor=card_bg,
        title=ft.Row(
            spacing=8,
            controls=[
                ft.Icon(ft.Icons.CLOUD_DONE, color=primary_col, size=22),
                ft.Text("Cloud Account & Storage", size=17, weight=ft.FontWeight.W_800, color=text_col),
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
