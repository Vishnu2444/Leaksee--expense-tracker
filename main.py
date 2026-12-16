"""
Leaksee — Main Application Entry Point (Flet 1.0).

Engineered to match Google Stitch "Trackz AI Expense Tracker" design:
- Dual Responsive Shell: Centers beautifully on Desktop/Web, expands seamlessly on Mobile
- Centralized Dark Mode & Dynamic Theme Toggling
- Responsive 5-Slot Dock Navigation Bar:
    - Tab 0: Home (Dashboard with Balance, Sparkline, Overview, Income/Spending Breakdown, Recent Transactions)
    - Tab 1: History (Searchable & Filterable transactions list with active chips)
    - Tab 2: Subscriptions (Center Dock — Recurring bills, EMIs, auto-logging)
    - Tab 3: Analytics (Net Gain/Loss, Category charts, Ledger History)
    - Tab 4: Settings (Profile edit, Currency picker, Cloud Account & Storage, OTA Updates, Theme)
    - Tab 5: AI Financial Concierge (Opened via Top-Right Floating AI Bubble)

Run with:
    python main.py         # Desktop / Mobile preview
    python main.py --web   # Web browser mode
"""

from __future__ import annotations

import asyncio
import logging
import os
import sys
import threading
import warnings
from typing import Optional

# Clean console warnings for Flet 1.0
warnings.filterwarnings("ignore", category=DeprecationWarning)

from datetime import datetime
import flet as ft
import utils.flet_compat  # Flet 1.0 structural and control compatibility layer

from services.clock_service import clock_service

from config.settings import (
    COLOR_BACKGROUND,
    COLOR_ON_PRIMARY,
    COLOR_ON_SURFACE,
    COLOR_OUTLINE_VARIANT,
    COLOR_PRIMARY,
    COLOR_PRIMARY_CONTAINER,
    COLOR_SECONDARY,
    COLOR_SURFACE_CARD,
    COLOR_SURFACE_CONTAINER,
    COLOR_SURFACE_LOW,
    DEBUG,
    LOG_LEVEL,
)
from config.theme_manager import ThemeMode, theme_manager
from database.database import init_db
from database.models import Transaction
from screens.analytics.analytics_screen import AnalyticsView
from screens.assistant.assistant_screen import AssistantView
from screens.auth.auth_dialog import handle_oauth_route, set_account_change_hook
from screens.dashboard.dashboard_screen import DashboardView
from screens.onboarding.welcome_screen import WelcomeView
from screens.personalization.personalization_screen import PersonalizationView
from screens.subscriptions.subscriptions_screen import SubscriptionsView
from screens.transactions.add_edit_transaction_screen import AddEditTransactionView
from screens.transactions.transactions_screen import TransactionsView
from services.profile_service import ProfileService
from services.subscription_service import SubscriptionService
from services.update_service import UpdateService, show_ota_update_dialog

logging.basicConfig(
    level=getattr(logging, LOG_LEVEL, logging.INFO),
    format="%(levelname)s [%(name)s] %(message)s",
)
logger = logging.getLogger(__name__)


def main(page: ft.Page) -> None:
    """Flet application bootstrap with responsive Web and Mobile support."""
    # 1. Initialize SQLite Database & Tables
    init_db()

    # 2. Window & Page Settings
    page.title = "LEAKSEE — Intelligent Financial AI"
    page.padding = 0
    page.spacing = 0

    try:
        url_launcher = ft.UrlLauncher()
        file_picker = ft.FilePicker()
        if hasattr(page, "services") and isinstance(page.services, list):
            page.services.append(url_launcher)
            page.services.append(file_picker)
        setattr(page, "_leaksee_url_launcher", url_launcher)
        setattr(page, "_leaksee_file_picker", file_picker)
    except Exception:
        pass

    def _on_route_change(e=None) -> None:
        route = getattr(e, "route", None) or getattr(page, "route", "") or ""
        if route and handle_oauth_route(page, route):
            try:
                page.route = "/"
            except Exception:
                pass

    page.on_route_change = _on_route_change

    # Mobile viewport defaults (for desktop preview window)
    if hasattr(page, "window") and page.window:
        page.window.width = 440
        page.window.height = 890
        page.window.min_width = 360
        page.window.min_height = 680
        try:
            page.window.icon = "assets/icon.png"
        except Exception:
            pass

    # 3. Theme Initialization
    theme_manager.set_page(page)
    theme_manager.load_saved_preference(page)
    active_colors = theme_manager.get_colors()
    page.bgcolor = active_colors["background"]
    page.theme_mode = ft.ThemeMode.DARK if theme_manager.is_dark() else ft.ThemeMode.LIGHT

    profile_service = ProfileService()

    # 4. Responsive Container Shell
    # On Mobile devices (< 500px width), it stretches fluidly (100% width).
    # On Web/Desktop (>= 500px width), it stays centered within a 440px phone canvas.
    content_switcher = ft.AnimatedSwitcher(
        content=ft.Container(expand=True),
        duration=220,
        reverse_duration=160,
        switch_in_curve=ft.AnimationCurve.EASE_IN_OUT,
        switch_out_curve=ft.AnimationCurve.EASE_IN_OUT,
        transition=ft.AnimatedSwitcherTransition.FADE,
        expand=True,
    )
    content_area = ft.Container(content=content_switcher, expand=True)

    def _set_content(ctrl: ft.Control, key_tag: str) -> None:
        ctrl.key = key_tag
        content_switcher.content = ctrl

    def _is_wide() -> bool:
        return page.width is not None and page.width >= 500

    app_container = ft.Container(
        content=content_area,
        width=440 if _is_wide() else None,
        expand=True,
        alignment=ft.Alignment.TOP_CENTER,
    )

    shell_wrapper = ft.Container(
        content=ft.SafeArea(content=app_container, expand=True),
        alignment=ft.Alignment.TOP_CENTER,
        expand=True,
        bgcolor=active_colors["background"],
        animate=ft.Animation(240, ft.AnimationCurve.EASE_IN_OUT),
    )

    def _on_page_resize(e):
        wide = _is_wide()
        app_container.width = 440 if wide else None
        try:
            app_container.update()
        except Exception:
            pass

    page.on_resize = _on_page_resize

    # 5. Bottom Navigation Dock (Google Stitch 5-Slot Dock)
    # [ Home | History | (Floating AI Assist) | Analytics | Settings ]
    current_tab = [0]
    dock_slot_controls = []

    dock_slot_containers = []

    def _get_dock_colors():
        c = theme_manager.get_colors()
        active_col = c["primary"]
        inactive_col = c["outline"]
        bg_col = c["surface_card"]
        border_col = c["outline_variant"]
        return active_col, inactive_col, bg_col, border_col

    def _update_dock_ui():
        active_col, inactive_col, bg_col, border_col = _get_dock_colors()
        cur = current_tab[0]
        stitch_dock.bgcolor = bg_col
        stitch_dock.border = ft.Border.only(top=ft.BorderSide(1, border_col))
        for idx, (icon_ctrl, dot_ctrl) in enumerate(dock_slot_controls):
            is_active = (idx == cur)
            if icon_ctrl is not None:
                icon_ctrl.color = active_col if is_active else inactive_col
            if dot_ctrl is not None:
                dot_ctrl.bgcolor = active_col if is_active else "transparent"
            if idx < len(dock_slot_containers):
                slot_box = dock_slot_containers[idx]
                slot_box.bgcolor = ft.Colors.with_opacity(0.12, active_col) if is_active else "transparent"
                slot_box.ink_color = ft.Colors.with_opacity(0.18, active_col)
                setattr(slot_box, "_compat_base_bg", slot_box.bgcolor)
        try:
            stitch_dock.update()
        except Exception:
            pass

    def _build_dock_slot(idx: int, icon_name: str, tooltip_str: str) -> ft.Container:
        active_col, inactive_col, _, _ = _get_dock_colors()
        is_active = (idx == current_tab[0])
        icon_ctrl = ft.Icon(icon_name, size=24, color=active_col if is_active else inactive_col)
        dot_ctrl = ft.Container(
            width=5,
            height=5,
            border_radius=3,
            bgcolor=active_col if is_active else "transparent",
            margin=ft.Margin(top=2, left=0, right=0, bottom=0),
        )
        dock_slot_controls.append((icon_ctrl, dot_ctrl))
        slot_box = ft.Container(
            expand=True,
            ink=True,
            ink_color=ft.Colors.with_opacity(0.18, active_col),
            bgcolor=ft.Colors.with_opacity(0.12, active_col) if is_active else "transparent",
            border_radius=16,
            padding=ft.Padding.symmetric(horizontal=6, vertical=8),
            alignment=ft.Alignment.CENTER,
            tooltip=tooltip_str,
            on_click=lambda e, i=idx: _switch_tab(i),
            content=ft.Column(
                spacing=0,
                horizontal_alignment=ft.CrossAxisAlignment.CENTER,
                alignment=ft.MainAxisAlignment.CENTER,
                tight=True,
                controls=[icon_ctrl, dot_ctrl],
            ),
        )
        dock_slot_containers.append(slot_box)
        return slot_box

    # All 5 dock slots aligned uniformly on one centered horizontal baseline
    slot_0 = _build_dock_slot(0, ft.Icons.HOME, "Home")
    slot_1 = _build_dock_slot(1, ft.Icons.RECEIPT_LONG, "History")
    slot_2_sub = _build_dock_slot(2, ft.Icons.AUTORENEW, "Subscriptions & Recurring")
    slot_3 = _build_dock_slot(3, ft.Icons.BAR_CHART, "Analytics")
    slot_4 = _build_dock_slot(4, ft.Icons.SETTINGS, "Settings")

    stitch_dock = ft.Container(
        bgcolor=active_colors["surface_card"],
        border=ft.Border.only(top=ft.BorderSide(1, active_colors["outline_variant"])),
        border_radius=ft.BorderRadius(top_left=28, top_right=28, bottom_left=0, bottom_right=0),
        shadow=ft.BoxShadow(spread_radius=1, blur_radius=20, color="#00000018", offset=ft.Offset(0, -4)),
        padding=ft.Padding.symmetric(horizontal=10, vertical=6),
        animate=ft.Animation(240, ft.AnimationCurve.EASE_IN_OUT),
        content=ft.Row(
            alignment=ft.MainAxisAlignment.SPACE_EVENLY,
            vertical_alignment=ft.CrossAxisAlignment.CENTER,
            controls=[slot_0, slot_1, slot_2_sub, slot_3, slot_4],
        ),
    )

    # 5.5 Universal Real-Time Top Status Bar (Visible everywhere across all views)
    status_day_date_text = ft.Text(
        clock_service.format_day_and_date(),
        size=11,
        weight=ft.FontWeight.W_600,
        color=active_colors["on_surface_variant"],
    )
    status_time_text = ft.Text(
        clock_service.get_time_formatted(),
        size=11,
        weight=ft.FontWeight.W_800,
        color=active_colors["primary"],
    )
    status_live_chip = ft.Container(
        bgcolor="#10B9811A",
        border=ft.Border.all(1, "#10B98144"),
        border_radius=8,
        padding=ft.Padding.symmetric(horizontal=6, vertical=2),
        content=ft.Row(
            spacing=4,
            tight=True,
            vertical_alignment=ft.CrossAxisAlignment.CENTER,
            controls=[
                ft.Container(width=5, height=5, border_radius=2.5, bgcolor="#10B981"),
                ft.Text("LIVE", size=9, weight=ft.FontWeight.W_800, color="#10B981"),
            ],
        ),
    )
    universal_status_bar = ft.Container(
        bgcolor=active_colors["surface_card"],
        border=ft.Border.only(bottom=ft.BorderSide(1, active_colors["outline_variant"])),
        padding=ft.Padding.symmetric(horizontal=16, vertical=5),
        animate=ft.Animation(240, ft.AnimationCurve.EASE_IN_OUT),
        content=ft.Row(
            alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
            vertical_alignment=ft.CrossAxisAlignment.CENTER,
            controls=[
                ft.Row(
                    spacing=5,
                    tight=True,
                    vertical_alignment=ft.CrossAxisAlignment.CENTER,
                    controls=[
                        ft.Icon(ft.Icons.CALENDAR_MONTH, size=13, color=active_colors["primary"]),
                        status_day_date_text,
                    ],
                ),
                ft.Row(
                    spacing=5,
                    tight=True,
                    vertical_alignment=ft.CrossAxisAlignment.CENTER,
                    controls=[
                        ft.Icon(ft.Icons.SCHEDULE, size=13, color=active_colors["primary"]),
                        status_time_text,
                    ],
                ),
                status_live_chip,
            ],
        ),
    )

    def _on_clock_tick_global(now: datetime) -> None:
        new_date = clock_service.format_day_and_date(now)
        new_time = clock_service.get_time_formatted(now)
        updated = False
        if status_day_date_text.value != new_date:
            status_day_date_text.value = new_date
            updated = True
        if status_time_text.value != new_time:
            status_time_text.value = new_time
            updated = True
        if updated and clock_service.is_control_attached(universal_status_bar):
            try:
                status_day_date_text.update()
                status_time_text.update()
            except Exception:
                pass

    clock_service.subscribe(_on_clock_tick_global)

    app_layout = ft.Column(
        spacing=0,
        expand=True,
        controls=[
            universal_status_bar,
            content_area,
            stitch_dock,
        ],
    )

    # Bottom-Right Floating AI Concierge Bubble (positioned right above Settings dock icon)
    floating_ai_bubble = ft.Container(
        right=16,
        bottom=64,
        width=46,
        height=46,
        border_radius=23,
        gradient=ft.LinearGradient(
            begin=ft.Alignment.TOP_LEFT,
            end=ft.Alignment.BOTTOM_RIGHT,
            colors=["#1E58FF", "#712AE2"],
        ),
        shadow=ft.BoxShadow(
            spread_radius=1,
            blur_radius=14,
            color="#712AE266",
            offset=ft.Offset(0, 4),
        ),
        alignment=ft.Alignment.CENTER,
        ink=True,
        ink_color="#FFFFFF38",
        animate_scale=ft.Animation(140, ft.AnimationCurve.EASE_OUT),
        tooltip="Leaksee AI Concierge",
        visible=True,
        animate_opacity=ft.Animation(180, ft.AnimationCurve.EASE_IN_OUT),
        on_click=lambda e: _switch_tab(5),
        content=ft.Icon(ft.Icons.AUTO_AWESOME, color="#FFFFFF", size=20),
    )

    # Subtle Radial Dark/Light Mode Ripple Overlay expanding from toggle button
    # Uses low translucency so underlying content stays 100% visible during transitions.
    theme_wave_circle = ft.Container(
        width=64,
        height=64,
        border_radius=32,
        bgcolor="#712AE2",
        scale=0.01,
        opacity=0.0,
        animate_scale=ft.Animation(240, ft.AnimationCurve.EASE_OUT_CUBIC),
        animate_opacity=ft.Animation(180, ft.AnimationCurve.EASE_IN_OUT),
    )
    theme_wave_overlay = ft.Container(
        expand=True,
        visible=False,
        alignment=ft.Alignment.TOP_RIGHT,
        padding=ft.Padding.only(top=18, right=18),
        clip_behavior=ft.ClipBehavior.HARD_EDGE,
        content=theme_wave_circle,
    )

    app_stack = ft.Stack(
        expand=True,
        controls=[
            app_layout,
            floating_ai_bubble,
            theme_wave_overlay,
        ],
    )
    app_container.content = app_stack

    wave_seq = [0]

    def _run_radial_theme_transition(target_is_dark: bool, origin: str, commit_fn) -> None:
        if not hasattr(page, "run_task"):
            commit_fn()
            return
        wave_seq[0] += 1
        my_seq = wave_seq[0]

        async def _animate_wave():
            try:
                # Apply the new theme immediately so content never disappears behind a blank screen.
                commit_fn()
                theme_wave_circle.bgcolor = "#712AE2" if target_is_dark else "#2A5BFF"
                if origin == "center":
                    theme_wave_overlay.alignment = ft.Alignment.CENTER
                    theme_wave_overlay.padding = ft.Padding.all(0)
                else:
                    theme_wave_overlay.alignment = ft.Alignment.TOP_RIGHT
                    theme_wave_overlay.padding = ft.Padding.only(top=18, right=18)
                theme_wave_circle.scale = 0.01
                theme_wave_circle.opacity = 0.16
                theme_wave_overlay.visible = True
                page.update()

                await asyncio.sleep(0.015)
                if wave_seq[0] != my_seq:
                    return
                theme_wave_circle.scale = 26.0
                theme_wave_circle.opacity = 0.0
                page.update()

                await asyncio.sleep(0.24)
                if wave_seq[0] != my_seq:
                    return
                theme_wave_overlay.visible = False
                theme_wave_circle.scale = 0.01
                page.update()
            except Exception:
                theme_wave_overlay.visible = False
                commit_fn()

        try:
            page.run_task(_animate_wave)
        except Exception:
            commit_fn()

    theme_manager.set_transition_runner(_run_radial_theme_transition)

    # 6. Navigation State & Helpers
    current_tab = [0]
    current_nav_state = {"view": "tab", "txn": None, "type": "EXPENSE"}
    welcome_view_ref: list[Optional[WelcomeView]] = [None]
    stale_tabs: set[int] = set()

    def _update_floating_ai_visibility() -> None:
        floating_ai_bubble.visible = (
            current_nav_state["view"] == "tab"
            and current_tab[0] != 5
            and profile_service.has_profile()
        )

    def _rebuild_tab(index: int) -> ft.Control:
        nonlocal dashboard_control, transactions_control, subscriptions_control, analytics_control, personalization_control, assistant_control
        stale_tabs.discard(index)
        if index == 0:
            dashboard_control = dashboard_view.build()
            return dashboard_control
        if index == 1:
            transactions_control = transactions_view.build()
            return transactions_control
        if index == 2:
            subscriptions_control = subscriptions_view.build()
            return subscriptions_control
        if index == 3:
            analytics_control = analytics_view.build()
            return analytics_control
        if index == 4:
            personalization_control = personalization_view.build()
            return personalization_control
        assistant_control = assistant_view.build()
        return assistant_control

    def _get_tab_control(index: int) -> ft.Control:
        if index == 0:
            return dashboard_control
        if index == 1:
            return transactions_control
        if index == 2:
            return subscriptions_control
        if index == 3:
            return analytics_control
        if index == 4:
            return personalization_control
        return assistant_control

    def _refresh_tab(index: int) -> None:
        if index == 0:
            dashboard_view.refresh()
        elif index == 1:
            transactions_view.refresh()
        elif index == 2:
            subscriptions_view.refresh()
        elif index == 3:
            analytics_view.refresh()
        elif index == 4:
            personalization_view.refresh()
        elif index == 5:
            assistant_view.refresh()

    def _switch_tab(index: int) -> None:
        current_tab[0] = index
        current_nav_state["view"] = "tab"
        current_nav_state["txn"] = None
        _update_dock_ui()
        _update_floating_ai_visibility()
        theme_tag = "d" if theme_manager.is_dark() else "l"
        if index in stale_tabs:
            ctrl = _rebuild_tab(index)
            if index in (0, 1, 2, 4, 5):
                _refresh_tab(index)
        else:
            ctrl = _get_tab_control(index)
            _refresh_tab(index)
        _set_content(ctrl, f"tab_{index}_{theme_tag}")
        try:
            page.update()
        except Exception:
            content_area.update()

    def _navigate_to_add(txn_type: str = "EXPENSE") -> None:
        current_nav_state["view"] = "add_edit"
        current_nav_state["txn"] = None
        current_nav_state["type"] = txn_type
        _update_floating_ai_visibility()
        theme_tag = "d" if theme_manager.is_dark() else "l"
        _set_content(add_edit_view.build(None, initial_type=txn_type), f"add_{txn_type}_{theme_tag}")
        try:
            page.update()
        except Exception:
            content_area.update()

    def _navigate_to_edit(txn: Transaction) -> None:
        current_nav_state["view"] = "add_edit"
        current_nav_state["txn"] = txn
        t_type = txn.transaction_type.value if hasattr(txn.transaction_type, "value") else str(txn.transaction_type)
        current_nav_state["type"] = t_type
        _update_floating_ai_visibility()
        theme_tag = "d" if theme_manager.is_dark() else "l"
        _set_content(add_edit_view.build(txn), f"edit_{txn.id}_{theme_tag}")
        try:
            page.update()
        except Exception:
            content_area.update()

    def _on_account_switched() -> None:
        stale_tabs.update({0, 1, 2, 3, 4, 5})
        if welcome_view_ref[0] and profile_service.has_profile() and app_container.content is not app_stack:
            welcome_view_ref[0] = None
            _start_main_app()
            return
        idx = current_tab[0]
        ctrl = _rebuild_tab(idx)
        _refresh_tab(idx)
        theme_tag = "d" if theme_manager.is_dark() else "l"
        _set_content(ctrl, f"tab_{idx}_{theme_tag}")
        try:
            page.update()
        except Exception:
            pass

    set_account_change_hook(page, _on_account_switched)

    def _go_back() -> None:
        current_nav_state["view"] = "tab"
        current_nav_state["txn"] = None
        _switch_tab(current_tab[0])

    def _on_logout() -> None:
        """Reset session to welcome screen."""
        page.clean()
        welcome_view = WelcomeView(on_complete=_start_main_app)
        welcome_view.set_page(page)
        welcome_view_ref[0] = welcome_view
        floating_ai_bubble.visible = False
        _set_content(welcome_view.build(), "welcome")
        app_container.content = ft.Stack(expand=True, controls=[content_area, theme_wave_overlay])
        page.add(shell_wrapper)
        page.update()

    # 7. Instantiate Views
    dashboard_view = DashboardView(
        navigate_to_add_txn=_navigate_to_add,
        navigate_to_edit_txn=_navigate_to_edit,
        switch_to_tab=_switch_tab,
    )
    dashboard_view.set_page(page)

    transactions_view = TransactionsView(
        navigate_to_add_txn=_navigate_to_add,
        navigate_to_edit_txn=_navigate_to_edit,
        switch_to_tab=_switch_tab,
    )
    transactions_view.set_page(page)

    add_edit_view = AddEditTransactionView(go_back_fn=_go_back)
    add_edit_view.set_page(page)

    subscriptions_view = SubscriptionsView(switch_to_tab=_switch_tab)
    subscriptions_view.set_page(page)

    analytics_view = AnalyticsView(switch_to_tab=_switch_tab)
    analytics_view.set_page(page)

    assistant_view = AssistantView(switch_to_tab=_switch_tab)
    assistant_view.set_page(page)

    personalization_view = PersonalizationView(
        switch_to_tab=_switch_tab,
        on_logout=_on_logout,
    )
    personalization_view.set_page(page)

    dashboard_control = dashboard_view.build()
    transactions_control = transactions_view.build()
    subscriptions_control = subscriptions_view.build()
    add_edit_control = add_edit_view.build()
    analytics_control = analytics_view.build()
    assistant_control = assistant_view.build()
    personalization_control = personalization_view.build()

    # 8. Smooth Lazy Theme Switching Listener
    def _on_app_theme_changed(is_dark: bool):
        c = theme_manager.get_colors()
        page.theme_mode = ft.ThemeMode.DARK if is_dark else ft.ThemeMode.LIGHT
        page.bgcolor = c["background"]
        shell_wrapper.bgcolor = c["background"]
        universal_status_bar.bgcolor = c["surface_card"]
        universal_status_bar.border = ft.Border.only(bottom=ft.BorderSide(1, c["outline_variant"]))
        status_day_date_text.color = c["on_surface_variant"]
        status_time_text.color = c["primary"]
        _update_dock_ui()
        _update_floating_ai_visibility()

        # Defer rebuilding hidden tabs until visited for an instant, lag-free toggle
        stale_tabs.update({0, 1, 2, 3, 4, 5})
        theme_tag = "d" if is_dark else "l"

        if not profile_service.has_profile() and welcome_view_ref[0]:
            _set_content(welcome_view_ref[0].build(), f"welcome_{theme_tag}")
        elif current_nav_state["view"] == "add_edit":
            add_edit_ctrl = add_edit_view.build(
                current_nav_state["txn"],
                initial_type=current_nav_state["type"],
            )
            _set_content(add_edit_ctrl, f"add_edit_{theme_tag}")
        else:
            idx = current_tab[0]
            active_ctrl = _rebuild_tab(idx)
            if idx in (0, 1, 2, 4, 5):
                _refresh_tab(idx)
            _set_content(active_ctrl, f"tab_{idx}_{theme_tag}")

    theme_manager.register_listener(_on_app_theme_changed)

    def _run_startup_background_tasks() -> None:
        # 1. Auto-process any due recurring subscriptions
        try:
            u = profile_service.get_current_user()
            if u:
                SubscriptionService().process_due_subscriptions(u.id)
        except Exception as ex:
            logger.debug("Startup subscription processing skipped: %s", ex)

        # 2. Non-blocking OTA update check against GitHub Releases
        def _ota_worker():
            try:
                res = UpdateService().check_for_updates()
                if res.has_update:
                    sb = ft.SnackBar(
                        content=ft.Text(f"Leaksee v{res.latest_version} is available!", color="#FFFFFF"),
                        action="Update",
                        on_action=lambda e: show_ota_update_dialog(page, res),
                        bgcolor="#1E58FF",
                        duration=6000,
                    )
                    if hasattr(page, "overlay"):
                        page.overlay.append(sb)
                    page.snack_bar = sb
                    sb.open = True
                    page.update()
            except Exception:
                pass

        threading.Thread(target=_ota_worker, daemon=True).start()

    # 8.5 Exit Confirmation ("Are you sure you want to exit?")
    exit_dialog_open = [False]

    def _show_exit_confirmation_dialog(from_pop: bool = False) -> None:
        if exit_dialog_open[0]:
            return
        exit_dialog_open[0] = True
        is_dark = theme_manager.is_dark()
        card_bg = "#151D30" if is_dark else COLOR_SURFACE_CARD
        text_col = "#FFFFFF" if is_dark else COLOR_ON_SURFACE

        def _stay(e=None):
            exit_dialog_open[0] = False
            exit_dlg.open = False
            try:
                page.update()
            except Exception:
                pass
            if from_pop and getattr(page, "views", None):
                async def _deny():
                    try:
                        await page.views[0].confirm_pop(False)
                    except Exception:
                        pass
                try:
                    page.run_task(_deny)
                except Exception:
                    pass

        def _confirm_exit(e=None):
            exit_dialog_open[0] = False
            exit_dlg.open = False
            try:
                page.update()
            except Exception:
                pass
            if from_pop and getattr(page, "views", None):
                async def _allow():
                    try:
                        await page.views[0].confirm_pop(True)
                    except Exception:
                        pass
                try:
                    page.run_task(_allow)
                    return
                except Exception:
                    pass
            try:
                if hasattr(page, "window") and page.window:
                    page.window.prevent_close = False
                    page.run_task(page.window.close)
            except Exception:
                pass

        exit_dlg = ft.AlertDialog(
            modal=True,
            bgcolor=card_bg,
            title=ft.Row(
                spacing=8,
                controls=[
                    ft.Icon(ft.Icons.EXIT_TO_APP, color="#FF5A36", size=22),
                    ft.Text("Exit Leaksee", size=17, weight=ft.FontWeight.W_800, color=text_col),
                ],
            ),
            content=ft.Text("Are you sure you want to exit?", size=14, color=text_col),
            actions=[
                ft.TextButton("No, Stay", on_click=_stay),
                ft.ElevatedButton("Yes, Exit", bgcolor="#FF5A36", color="#FFFFFF", on_click=_confirm_exit),
            ],
            actions_alignment=ft.MainAxisAlignment.END,
        )
        if hasattr(page, "overlay"):
            page.overlay.append(exit_dlg)
        exit_dlg.open = True
        try:
            page.update()
        except Exception:
            pass

    def _on_confirm_pop(e=None) -> None:
        # 1. Close any open modal dialog first
        if hasattr(page, "overlay") and page.overlay:
            open_dlgs = [d for d in page.overlay if isinstance(d, ft.AlertDialog) and getattr(d, "open", False)]
            if open_dlgs:
                for d in open_dlgs:
                    d.open = False
                exit_dialog_open[0] = False
                try:
                    page.update()
                except Exception:
                    pass
                async def _cancel_pop():
                    try:
                        await page.views[0].confirm_pop(False)
                    except Exception:
                        pass
                page.run_task(_cancel_pop)
                return

        # 2. Navigate back from Add/Edit or non-Home tabs before prompting exit
        if current_nav_state["view"] == "add_edit":
            _go_back()
            page.run_task(lambda: page.views[0].confirm_pop(False))
            return
        if current_tab[0] != 0:
            _switch_tab(0)
            page.run_task(lambda: page.views[0].confirm_pop(False))
            return

        # 3. At Home root -> ask "Are you sure you want to exit?"
        _show_exit_confirmation_dialog(from_pop=True)

    try:
        if getattr(page, "views", None):
            page.views[0].can_pop = False
            page.views[0].on_confirm_pop = _on_confirm_pop
    except Exception:
        pass

    try:
        if hasattr(page, "window") and page.window:
            page.window.prevent_close = True

            def _on_window_event(e):
                if getattr(e, "data", "") == "close":
                    _show_exit_confirmation_dialog(from_pop=False)

            page.window.on_event = _on_window_event
    except Exception:
        pass

    # 9. App Router: Onboarding vs Main Application
    def _start_main_app() -> None:
        page.clean()
        theme_tag = "d" if theme_manager.is_dark() else "l"
        _set_content(dashboard_control, f"tab_0_{theme_tag}")
        dashboard_view.refresh()
        app_container.content = app_stack
        _update_dock_ui()
        _update_floating_ai_visibility()
        page.add(shell_wrapper)
        page.update()
        _run_startup_background_tasks()

    if not profile_service.has_profile():
        welcome_view = WelcomeView(on_complete=_start_main_app)
        welcome_view.set_page(page)
        welcome_view_ref[0] = welcome_view
        floating_ai_bubble.visible = False
        _set_content(welcome_view.build(), "welcome_init")
        app_container.content = ft.Stack(expand=True, controls=[content_area, theme_wave_overlay])
        page.add(shell_wrapper)
        page.update()
    else:
        _start_main_app()


if __name__ == "__main__":
    is_web = "--web" in sys.argv or "-w" in sys.argv or os.environ.get("LEAKSEE_WEB") == "1" or os.environ.get("SPENDORA_WEB") == "1"
    if is_web:
        port = int(os.environ.get("PORT", 8550))
        print(f"🚀 Launching LEAKSEE on Web browser at http://localhost:{port}")
        ft.run(main, view=ft.AppView.WEB_BROWSER, port=port)
    else:
        ft.run(main)
