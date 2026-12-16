"""
Leaksee — Subscriptions & Recurring Expenses Screen (Flet).

Dedicated center-dock tab for recurring bills, EMIs, OTT, and rent:
- Monthly recurring burn hero card with annual projection & active count
- Auto-process due subscriptions on load/refresh
- Filter chips: All, Active, Due Soon (<= 7 days), Paused
- Add / Edit / Pause-Resume / Log Now / Delete recurring subscriptions
- Full light & dark mode support
"""

from __future__ import annotations

import calendar
import logging
from datetime import date, datetime, timedelta
from typing import Callable, Dict, List, Optional

import flet as ft

from components.transaction_card import _resolve_icon
from config.settings import (
    COLOR_CORAL_ACCENT,
    COLOR_EMERALD_ACCENT,
    COLOR_ERROR,
    COLOR_ON_PRIMARY,
    COLOR_ON_SURFACE,
    COLOR_OUTLINE,
    COLOR_OUTLINE_VARIANT,
    COLOR_PRIMARY,
    COLOR_PRIMARY_CONTAINER,
    COLOR_SECONDARY,
    COLOR_SURFACE_CARD,
    COLOR_SURFACE_LOW,
    CURRENCY_SYMBOLS,
    DEFAULT_CURRENCY,
)
from config.theme_manager import theme_manager
from database.models import RecurringSubscription, SubscriptionFrequency, TransactionType, User
from services.category_service import CategoryService
from services.clock_service import clock_service
from services.profile_service import ProfileService
from services.subscription_service import SubscriptionService, monthly_equivalent_paise
from utils.formatting import format_currency

logger = logging.getLogger(__name__)


class SubscriptionsView:
    """Subscriptions / Recurring Expenses tab view."""

    def __init__(
        self,
        switch_to_tab: Optional[Callable[[int], None]] = None,
    ) -> None:
        self._sub_service = SubscriptionService()
        self._profile_service = ProfileService()
        self._category_service = CategoryService()
        self._switch_to_tab = switch_to_tab
        self._page: Optional[ft.Page] = None
        self._user: Optional[User] = None

        self._filter_mode: str = "ALL"  # ALL, ACTIVE, DUE_SOON, PAUSED
        self._view_mode: str = "LIST"   # LIST or CALENDAR
        today_d = date.today()
        self._cal_year: int = today_d.year
        self._cal_month: int = today_d.month
        self._selected_cal_date: date = today_d

        # Header controls
        self._theme_icon = ft.IconButton(
            icon=ft.Icons.LIGHT_MODE if theme_manager.is_dark() else ft.Icons.DARK_MODE,
            icon_color=COLOR_ON_SURFACE,
            icon_size=20,
            tooltip="Toggle Dark Mode",
            on_click=lambda e: theme_manager.toggle(self._page, origin="top_right"),
        )
        theme_manager.register_listener(self._on_theme_changed)

        self._live_time_text = ft.Text(
            clock_service.format_short_status(),
            size=10,
            color=COLOR_OUTLINE,
            weight=ft.FontWeight.W_500,
        )
        clock_service.subscribe(self._on_clock_tick)

        # Summary & list containers
        self._monthly_burn_text = ft.Text("₹0.00", size=28, weight=ft.FontWeight.W_800, color="#FFFFFF")
        self._summary_subtext = ft.Text(
            "0 active • ₹0.00 / year",
            size=12,
            weight=ft.FontWeight.W_600,
            color="#FFFFFFDD",
        )
        self._view_switch_row = ft.Row(spacing=8)
        self._reminders_banner = ft.Container(visible=False)
        self._filter_row = ft.Row(scroll=ft.ScrollMode.HIDDEN, spacing=8)
        self._calendar_column = ft.Column(spacing=12, visible=False)
        self._list_column = ft.Column(spacing=12)

    def set_page(self, page: ft.Page) -> None:
        self._page = page

    def _on_clock_tick(self, now: datetime) -> None:
        if hasattr(self, "_live_time_text") and self._live_time_text:
            new_val = clock_service.format_short_status(now)
            if self._live_time_text.value != new_val:
                self._live_time_text.value = new_val
            if clock_service.is_control_attached(self._live_time_text):
                try:
                    self._live_time_text.update()
                except Exception:
                    pass

    def _on_theme_changed(self, is_dark: bool) -> None:
        self._theme_icon.icon = ft.Icons.LIGHT_MODE if is_dark else ft.Icons.DARK_MODE
        self._theme_icon.icon_color = "#F8FAFC" if is_dark else COLOR_ON_SURFACE
        if hasattr(self, "_live_time_text") and self._live_time_text:
            self._live_time_text.color = "#908FA0" if is_dark else COLOR_OUTLINE

    def _show_snackbar(self, message: str, bgcolor: str = COLOR_EMERALD_ACCENT) -> None:
        if not self._page:
            return
        sb = ft.SnackBar(ft.Text(message, color="#FFFFFF"), bgcolor=bgcolor, duration=2600)
        try:
            if hasattr(self._page, "overlay"):
                self._page.overlay.append(sb)
            self._page.snack_bar = sb
            sb.open = True
            self._page.update()
        except Exception:
            pass

    def _set_filter(self, mode: str) -> None:
        self._filter_mode = mode
        self.refresh()

    def _set_view_mode(self, view_mode: str) -> None:
        self._view_mode = view_mode
        self.refresh()

    def _prev_cal_month(self) -> None:
        if self._cal_month == 1:
            self._cal_month = 12
            self._cal_year -= 1
        else:
            self._cal_month -= 1
        self._selected_cal_date = date(self._cal_year, self._cal_month, 1)
        self.refresh()

    def _next_cal_month(self) -> None:
        if self._cal_month == 12:
            self._cal_month = 1
            self._cal_year += 1
        else:
            self._cal_month += 1
        self._selected_cal_date = date(self._cal_year, self._cal_month, 1)
        self.refresh()

    def _jump_cal_today(self) -> None:
        today_d = date.today()
        self._cal_year = today_d.year
        self._cal_month = today_d.month
        self._selected_cal_date = today_d
        self.refresh()

    def _select_cal_day(self, picked: date) -> None:
        self._selected_cal_date = picked
        self.refresh()

    def _open_google_calendar(self, sub: RecurringSubscription) -> None:
        if not self._page:
            return
        user_id = self._user.id if self._user else 1
        currency = self._user.currency if (self._user and self._user.currency) else DEFAULT_CURRENCY
        cfg = self._sub_service.get_reminder_config(user_id, sub.id)
        url = self._sub_service.build_google_calendar_event_url(
            sub,
            currency=currency,
            remind_days_before=cfg["days_before"],
            remind_time=cfg["remind_time"],
        )
        from screens.auth.auth_dialog import _launch_external_url
        _launch_external_url(self._page, url)
        self._show_snackbar(f"Opening Google Calendar reminder for '{sub.name}'...", COLOR_PRIMARY)

    def _export_ics_reminder(self, sub: RecurringSubscription) -> None:
        if not self._page:
            return
        import asyncio
        from screens.auth.auth_dialog import _ensure_page_file_picker

        user_id = self._user.id if self._user else 1
        currency = self._user.currency if (self._user and self._user.currency) else DEFAULT_CURRENCY
        cfg = self._sub_service.get_reminder_config(user_id, sub.id)
        ics_bytes = self._sub_service.export_subscription_ics(
            sub,
            currency=currency,
            remind_days_before=cfg["days_before"],
            remind_time=cfg["remind_time"],
        )
        safe_name = "".join(ch if ch.isalnum() else "_" for ch in sub.name.lower()).strip("_") or "payment"
        fp, newly_created = _ensure_page_file_picker(self._page)

        async def _save():
            try:
                if newly_created:
                    try:
                        self._page.update()
                    except Exception:
                        pass
                    await asyncio.sleep(0.05)
                saved = await fp.save_file(
                    dialog_title="Save Calendar Reminder (.ics)",
                    file_name=f"leaksee_{safe_name}.ics",
                    file_type=ft.FilePickerFileType.ANY,
                    src_bytes=ics_bytes,
                )
                if saved:
                    self._show_snackbar("Calendar .ics reminder saved!", COLOR_EMERALD_ACCENT)
            except Exception as ex:
                self._show_snackbar(f"Could not save .ics: {ex}", COLOR_ERROR)

        if hasattr(self._page, "run_task"):
            self._page.run_task(_save)

    def _open_reminder_dialog(self, sub: RecurringSubscription) -> None:
        if not self._page:
            return
        is_dark = theme_manager.is_dark()
        card_bg = "#151D30" if is_dark else COLOR_SURFACE_CARD
        input_bg = "#0F1726" if is_dark else COLOR_SURFACE_LOW
        border_col = "#222E48" if is_dark else COLOR_OUTLINE_VARIANT
        text_col = "#FFFFFF" if is_dark else COLOR_ON_SURFACE
        sub_col = "#94A3B8" if is_dark else COLOR_OUTLINE
        primary_col = "#8B5CF6" if is_dark else COLOR_PRIMARY

        user_id = self._user.id if self._user else 1
        cfg = self._sub_service.get_reminder_config(user_id, sub.id)

        rem_switch = ft.Switch(
            label="Enable payment reminder",
            value=cfg["enabled"],
            active_color=primary_col,
        )
        lead_dd = ft.Dropdown(
            label="Remind Me",
            width=340,
            dense=True,
            border_color=border_col,
            value=str(cfg["days_before"]),
            options=[
                ft.dropdown.Option(key="0", text="On due date (Same day)"),
                ft.dropdown.Option(key="1", text="1 day before"),
                ft.dropdown.Option(key="3", text="3 days before"),
                ft.dropdown.Option(key="7", text="1 week before"),
            ],
        )
        time_dd = ft.Dropdown(
            label="Reminder Time",
            width=340,
            dense=True,
            border_color=border_col,
            value=cfg["remind_time"] if cfg["remind_time"] in ("08:00", "09:00", "12:00", "18:00", "20:00") else "09:00",
            options=[
                ft.dropdown.Option(key="08:00", text="08:00 AM"),
                ft.dropdown.Option(key="09:00", text="09:00 AM"),
                ft.dropdown.Option(key="12:00", text="12:00 PM"),
                ft.dropdown.Option(key="18:00", text="06:00 PM"),
                ft.dropdown.Option(key="20:00", text="08:00 PM"),
            ],
        )

        def _close(e=None):
            dlg.open = False
            try:
                self._page.update()
            except Exception:
                pass

        def _save_rem(e=None):
            self._sub_service.set_reminder_config(
                user_id=user_id,
                sub_id=sub.id,
                enabled=bool(rem_switch.value),
                days_before=int(lead_dd.value or "1"),
                remind_time=time_dd.value or "09:00",
            )
            _close()
            self.refresh()
            self._show_snackbar(f"Saved payment reminder for '{sub.name}'.", COLOR_EMERALD_ACCENT)

        def _sync_gcal(e=None):
            _save_rem()
            self._open_google_calendar(sub)

        dlg = ft.AlertDialog(
            modal=True,
            bgcolor=card_bg,
            title=ft.Row(
                spacing=8,
                controls=[
                    ft.Icon(ft.Icons.NOTIFICATIONS_ACTIVE, color=primary_col, size=22),
                    ft.Text("Payment Reminder", size=17, weight=ft.FontWeight.W_800, color=text_col),
                ],
            ),
            content=ft.Container(
                width=340,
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
                                spacing=2,
                                controls=[
                                    ft.Text(sub.name, size=14, weight=ft.FontWeight.W_700, color=text_col),
                                    ft.Text(
                                        f"Next Due: {sub.next_due_date.strftime('%a, %d %b %Y')} • {sub.frequency.value.title()}",
                                        size=11,
                                        color=sub_col,
                                    ),
                                ],
                            ),
                        ),
                        rem_switch,
                        lead_dd,
                        time_dd,
                        ft.OutlinedButton(
                            content=ft.Row(
                                spacing=8,
                                alignment=ft.MainAxisAlignment.CENTER,
                                controls=[
                                    ft.Icon(ft.Icons.EVENT, size=17, color=primary_col),
                                    ft.Text("Add to Google Calendar", size=12, weight=ft.FontWeight.W_700, color=text_col),
                                ],
                            ),
                            on_click=_sync_gcal,
                        ),
                        ft.TextButton(
                            "Save Offline Calendar Invite (.ics)",
                            on_click=lambda e: (_save_rem(), self._export_ics_reminder(sub)),
                        ),
                    ],
                ),
            ),
            actions=[
                ft.TextButton("Cancel", on_click=_close),
                ft.ElevatedButton("Save Reminder", bgcolor=COLOR_EMERALD_ACCENT, color="#FFFFFF", on_click=_save_rem),
            ],
            actions_alignment=ft.MainAxisAlignment.END,
        )
        self._page.overlay.append(dlg)
        dlg.open = True
        try:
            self._page.update()
        except Exception:
            pass

    def _open_add_edit_dialog(
        self,
        existing: Optional[RecurringSubscription] = None,
        default_due_date: Optional[date] = None,
    ) -> None:
        if not self._page:
            return

        is_dark = theme_manager.is_dark()
        card_bg = "#151D30" if is_dark else COLOR_SURFACE_CARD
        border_col = "#222E48" if is_dark else COLOR_OUTLINE_VARIANT
        text_col = "#FFFFFF" if is_dark else COLOR_ON_SURFACE

        user = self._profile_service.get_current_user()
        user_id = user.id if user else 1
        currency = user.currency if user and user.currency else DEFAULT_CURRENCY
        sym = CURRENCY_SYMBOLS.get(currency, "₹")

        cats = self._category_service.list_categories(user_id) or []
        cats_by_key = {str(c.id): c for c in cats}

        def _subcat_opts(cat_key: Optional[str]) -> list[ft.dropdown.Option]:
            opts = [ft.dropdown.Option(text="None (Optional)", key="")]
            c = cats_by_key.get(str(cat_key)) if cat_key else None
            if c and getattr(c, "subcategories", None):
                for s in c.subcategories:
                    if getattr(s, "is_active", True):
                        opts.append(ft.dropdown.Option(text=s.name, key=str(s.id)))
            return opts

        init_cat_key = (
            str(existing.category_id)
            if (existing and existing.category_id and str(existing.category_id) in cats_by_key)
            else (str(cats[0].id) if cats else None)
        )
        init_sub_key = (
            str(existing.subcategory_id)
            if (existing and existing.subcategory_id)
            else ""
        )

        name_input = ft.TextField(
            label="Subscription / Recurring Name",
            hint_text="e.g. Netflix, PG Rent, Broadband, Gym",
            value=existing.name if existing else "",
            border_color=border_col,
            focused_border_color=COLOR_PRIMARY,
            dense=True,
            autofocus=True,
        )
        amt_input = ft.TextField(
            label=f"Amount ({sym})",
            hint_text="e.g. 649",
            value=f"{existing.amount_paise / 100:.2f}" if existing else "",
            keyboard_type=ft.KeyboardType.NUMBER,
            border_color=border_col,
            focused_border_color=COLOR_PRIMARY,
            dense=True,
        )
        freq_dropdown = ft.Dropdown(
            label="Billing Cycle",
            width=360,
            dense=True,
            border_color=border_col,
            value=existing.frequency.value if existing else "MONTHLY",
            options=[
                ft.dropdown.Option(text="Weekly", key="WEEKLY"),
                ft.dropdown.Option(text="Monthly", key="MONTHLY"),
                ft.dropdown.Option(text="Quarterly", key="QUARTERLY"),
                ft.dropdown.Option(text="Yearly", key="YEARLY"),
            ],
        )
        init_due = existing.next_due_date if existing else (default_due_date or date.today())
        due_input = ft.TextField(
            label="Next Due Date (YYYY-MM-DD)",
            value=init_due.strftime("%Y-%m-%d"),
            border_color=border_col,
            focused_border_color=COLOR_PRIMARY,
            dense=True,
            expand=True,
        )

        def _on_sub_date_picked(ev):
            if due_picker.value:
                val = due_picker.value
                picked_d = val.date() if hasattr(val, "date") else val
                due_input.value = picked_d.strftime("%Y-%m-%d")
                try:
                    due_input.update()
                except Exception:
                    pass

        due_picker = ft.DatePicker(value=init_due, on_change=_on_sub_date_picked)

        def _pick_due_date(ev):
            if self._page:
                if due_picker not in self._page.overlay:
                    self._page.overlay.append(due_picker)
                due_picker.open = True
                try:
                    self._page.update()
                except Exception:
                    pass

        due_date_row = ft.Row(
            spacing=8,
            vertical_alignment=ft.CrossAxisAlignment.CENTER,
            controls=[
                due_input,
                ft.IconButton(
                    icon=ft.Icons.CALENDAR_MONTH,
                    icon_color=COLOR_PRIMARY,
                    tooltip="Pick Due Date",
                    on_click=_pick_due_date,
                ),
            ],
        )
        cat_dropdown = ft.Dropdown(
            label="Category",
            width=360,
            dense=True,
            border_color=border_col,
            value=init_cat_key,
            options=[ft.dropdown.Option(text=c.name, key=str(c.id)) for c in cats],
        )
        subcat_dropdown = ft.Dropdown(
            label="Subcategory (Optional)",
            width=360,
            dense=True,
            border_color=border_col,
            value=init_sub_key,
            options=_subcat_opts(init_cat_key),
        )

        def _on_cat_select(ev=None):
            subcat_dropdown.options = _subcat_opts(cat_dropdown.value)
            subcat_dropdown.value = ""
            try:
                subcat_dropdown.update()
            except Exception:
                pass

        cat_dropdown.on_select = _on_cat_select

        existing_rem = (
            self._sub_service.get_reminder_config(user_id, existing.id)
            if existing
            else {"enabled": True, "days_before": 1, "remind_time": "09:00"}
        )
        auto_log_switch = ft.Switch(
            label="Auto-log expense on due date",
            value=existing.auto_log if existing else True,
            active_color=COLOR_PRIMARY,
        )
        rem_enable_switch = ft.Switch(
            label="Payment reminder alert",
            value=existing_rem["enabled"],
            active_color=COLOR_EMERALD_ACCENT,
        )
        rem_days_dd = ft.Dropdown(
            label="Remind Before",
            width=170,
            dense=True,
            border_color=border_col,
            value=str(existing_rem["days_before"]),
            options=[
                ft.dropdown.Option(key="0", text="Same day"),
                ft.dropdown.Option(key="1", text="1 day before"),
                ft.dropdown.Option(key="3", text="3 days before"),
                ft.dropdown.Option(key="7", text="1 week before"),
            ],
        )
        rem_time_dd = ft.Dropdown(
            label="Time",
            width=170,
            dense=True,
            border_color=border_col,
            value=existing_rem["remind_time"] if existing_rem["remind_time"] in ("08:00", "09:00", "12:00", "18:00", "20:00") else "09:00",
            options=[
                ft.dropdown.Option(key="08:00", text="08:00 AM"),
                ft.dropdown.Option(key="09:00", text="09:00 AM"),
                ft.dropdown.Option(key="12:00", text="12:00 PM"),
                ft.dropdown.Option(key="18:00", text="06:00 PM"),
                ft.dropdown.Option(key="20:00", text="08:00 PM"),
            ],
        )
        notes_input = ft.TextField(
            label="Notes (Optional)",
            value=existing.notes or "" if existing else "",
            border_color=border_col,
            dense=True,
        )
        err_text = ft.Text("", color=COLOR_ERROR, size=12, visible=False)

        def _close(ev=None):
            dialog.open = False
            try:
                self._page.update()
            except Exception:
                pass

        def _save(ev):
            try:
                due_d = datetime.strptime((due_input.value or "").strip(), "%Y-%m-%d").date()
            except ValueError:
                err_text.value = "Enter Next Due Date as YYYY-MM-DD"
                err_text.visible = True
                try:
                    self._page.update()
                except Exception:
                    pass
                return

            c_id = int(cat_dropdown.value) if (cat_dropdown.value and str(cat_dropdown.value).isdigit()) else None
            s_id = int(subcat_dropdown.value) if (subcat_dropdown.value and str(subcat_dropdown.value).isdigit()) else None

            try:
                if existing:
                    saved_sub = self._sub_service.update_subscription(
                        subscription_id=existing.id,
                        user_id=user_id,
                        name=name_input.value or "",
                        amount_str=amt_input.value or "",
                        frequency=freq_dropdown.value or "MONTHLY",
                        next_due_date=due_d,
                        category_id=c_id,
                        subcategory_id=s_id,
                        clear_subcategory=(s_id is None),
                        auto_log=bool(auto_log_switch.value),
                        notes=notes_input.value or "",
                        currency=currency,
                    )
                    msg = f"Updated subscription '{name_input.value}'"
                else:
                    saved_sub = self._sub_service.create_subscription(
                        user_id=user_id,
                        name=name_input.value or "",
                        amount_str=amt_input.value or "",
                        frequency=freq_dropdown.value or "MONTHLY",
                        next_due_date=due_d,
                        category_id=c_id,
                        subcategory_id=s_id,
                        auto_log=bool(auto_log_switch.value),
                        notes=notes_input.value or "",
                        currency=currency,
                    )
                    msg = f"Added subscription '{name_input.value}'"

                self._sub_service.set_reminder_config(
                    user_id=user_id,
                    sub_id=saved_sub.id,
                    enabled=bool(rem_enable_switch.value),
                    days_before=int(rem_days_dd.value or "1"),
                    remind_time=rem_time_dd.value or "09:00",
                )
                _close()
                self.refresh()
                self._show_snackbar(msg, COLOR_EMERALD_ACCENT)
            except Exception as ex:
                err_text.value = str(ex)
                err_text.visible = True
                try:
                    self._page.update()
                except Exception:
                    pass

        dialog = ft.AlertDialog(
            modal=True,
            bgcolor=card_bg,
            title=ft.Row(
                spacing=8,
                controls=[
                    ft.Icon(ft.Icons.AUTORENEW, color=COLOR_PRIMARY, size=22),
                    ft.Text(
                        "Edit Subscription" if existing else "New Subscription",
                        size=18,
                        weight=ft.FontWeight.W_800,
                        color=text_col,
                    ),
                ],
            ),
            content=ft.Container(
                width=360,
                content=ft.Column(
                    spacing=10,
                    tight=True,
                    scroll=ft.ScrollMode.ADAPTIVE,
                    controls=[
                        name_input,
                        amt_input,
                        freq_dropdown,
                        due_date_row,
                        cat_dropdown,
                        subcat_dropdown,
                        auto_log_switch,
                        rem_enable_switch,
                        ft.Row(spacing=8, controls=[rem_days_dd, rem_time_dd]),
                        notes_input,
                        err_text,
                    ],
                ),
            ),
            actions=[
                ft.TextButton("Cancel", on_click=_close),
                ft.ElevatedButton(
                    "Save Subscription",
                    bgcolor=COLOR_PRIMARY,
                    color="#FFFFFF",
                    on_click=_save,
                ),
            ],
            actions_alignment=ft.MainAxisAlignment.END,
        )
        self._page.overlay.append(dialog)
        dialog.open = True
        self._page.update()

    def _log_now(self, sub: RecurringSubscription) -> None:
        user_id = self._user.id if self._user else 1
        try:
            self._sub_service.log_subscription_payment(sub.id, user_id=user_id)
            self.refresh()
            self._show_snackbar(f"Logged payment for '{sub.name}'!", COLOR_EMERALD_ACCENT)
        except Exception as ex:
            self._show_snackbar(f"Could not log payment: {ex}", COLOR_ERROR)

    def _toggle_pause(self, sub: RecurringSubscription) -> None:
        user_id = self._user.id if self._user else 1
        try:
            updated = self._sub_service.toggle_active(sub.id, user_id=user_id)
            self.refresh()
            state_txt = "resumed" if updated.is_active else "paused"
            self._show_snackbar(f"'{sub.name}' {state_txt}.", COLOR_PRIMARY)
        except Exception as ex:
            self._show_snackbar(f"Error: {ex}", COLOR_ERROR)

    def _delete_sub(self, sub: RecurringSubscription) -> None:
        user_id = self._user.id if self._user else 1
        try:
            self._sub_service.delete_subscription(sub.id, user_id=user_id)
            self.refresh()
            self._show_snackbar(f"Deleted '{sub.name}'.", COLOR_CORAL_ACCENT)
        except Exception as ex:
            self._show_snackbar(f"Error: {ex}", COLOR_ERROR)

    def build(self) -> ft.Control:
        is_dark = theme_manager.is_dark()
        card_bg = "#151D30" if is_dark else COLOR_SURFACE_CARD
        border_col = "#222E48" if is_dark else COLOR_OUTLINE_VARIANT
        text_col = "#FFFFFF" if is_dark else COLOR_ON_SURFACE
        sub_col = "#94A3B8" if is_dark else COLOR_OUTLINE

        self._theme_icon.icon = ft.Icons.LIGHT_MODE if is_dark else ft.Icons.DARK_MODE
        self._theme_icon.icon_color = "#F8FAFC" if is_dark else COLOR_ON_SURFACE
        self._live_time_text.color = sub_col

        top_bar = ft.Container(
            bgcolor=card_bg,
            border=ft.Border.only(bottom=ft.BorderSide(1, border_col)),
            padding=ft.Padding.symmetric(horizontal=16, vertical=10),
            content=ft.Row(
                alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
                vertical_alignment=ft.CrossAxisAlignment.CENTER,
                controls=[
                    ft.IconButton(
                        icon=ft.Icons.CHEVRON_LEFT,
                        icon_color=text_col,
                        icon_size=24,
                        tooltip="Back to Home",
                        on_click=lambda e: self._switch_to_tab(0) if self._switch_to_tab else None,
                    ),
                    ft.Column(
                        horizontal_alignment=ft.CrossAxisAlignment.CENTER,
                        spacing=1,
                        controls=[
                            ft.Text("Subscriptions", color=text_col, size=17, weight=ft.FontWeight.W_800),
                            self._live_time_text,
                        ],
                    ),
                    self._theme_icon,
                ],
            ),
        )

        hero_card = ft.Container(
            border_radius=24,
            padding=ft.Padding.all(20),
            gradient=ft.LinearGradient(
                begin=ft.Alignment.TOP_LEFT,
                end=ft.Alignment.BOTTOM_RIGHT,
                colors=["#1E58FF", "#712AE2"],
            ),
            shadow=ft.BoxShadow(spread_radius=1, blur_radius=20, color="#712AE244", offset=ft.Offset(0, 8)),
            content=ft.Column(
                spacing=12,
                controls=[
                    ft.Row(
                        alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
                        controls=[
                            ft.Text("MONTHLY RECURRING BURN", size=11, weight=ft.FontWeight.W_800, color="#FFFFFFCC"),
                            ft.Container(
                                bgcolor=ft.Colors.with_opacity(0.16, "#FFFFFF"),
                                border_radius=12,
                                padding=ft.Padding.symmetric(horizontal=10, vertical=4),
                                content=ft.Row(
                                    spacing=4,
                                    tight=True,
                                    controls=[
                                        ft.Icon(ft.Icons.AUTORENEW, size=12, color="#FFFFFF"),
                                        ft.Text("Recurring", size=10, weight=ft.FontWeight.W_700, color="#FFFFFF"),
                                    ],
                                ),
                            ),
                        ],
                    ),
                    self._monthly_burn_text,
                    self._summary_subtext,
                    ft.Row(
                        spacing=10,
                        controls=[
                            ft.Container(
                                bgcolor="#FFFFFF",
                                border_radius=16,
                                padding=ft.Padding.symmetric(horizontal=14, vertical=8),
                                ink=True,
                                on_click=lambda e: self._open_add_edit_dialog(None),
                                content=ft.Row(
                                    spacing=6,
                                    tight=True,
                                    controls=[
                                        ft.Icon(ft.Icons.ADD_CIRCLE, size=16, color=COLOR_PRIMARY),
                                        ft.Text("Add Subscription", size=12, weight=ft.FontWeight.W_700, color=COLOR_PRIMARY),
                                    ],
                                ),
                            ),
                            ft.Container(
                                bgcolor=ft.Colors.with_opacity(0.18, "#FFFFFF"),
                                border=ft.Border.all(1, ft.Colors.with_opacity(0.40, "#FFFFFF")),
                                border_radius=16,
                                padding=ft.Padding.symmetric(horizontal=14, vertical=8),
                                ink=True,
                                on_click=lambda e: self._set_view_mode("CALENDAR" if self._view_mode == "LIST" else "LIST"),
                                content=ft.Row(
                                    spacing=6,
                                    tight=True,
                                    controls=[
                                        ft.Icon(ft.Icons.CALENDAR_MONTH, size=16, color="#FFFFFF"),
                                        ft.Text("Payment Calendar", size=12, weight=ft.FontWeight.W_700, color="#FFFFFF"),
                                    ],
                                ),
                            ),
                        ],
                    ),
                ],
            ),
        )

        scroll_content = ft.ListView(
            expand=True,
            spacing=14,
            padding=ft.Padding.symmetric(horizontal=16, vertical=12),
            controls=[
                hero_card,
                self._view_switch_row,
                self._reminders_banner,
                self._filter_row,
                self._calendar_column,
                self._list_column,
                ft.Container(height=80),
            ],
        )

        return ft.Column(
            expand=True,
            spacing=0,
            controls=[
                top_bar,
                scroll_content,
            ],
        )

    def refresh(self) -> None:
        try:
            self._user = self._profile_service.get_current_user()
            user_id = self._user.id if self._user else 1
            currency = self._user.currency if (self._user and self._user.currency) else DEFAULT_CURRENCY

            # Process any auto_log subscriptions due today or earlier
            auto_logged = self._sub_service.process_due_subscriptions(user_id=user_id)
            if auto_logged:
                self._show_snackbar(
                    f"Auto-logged {len(auto_logged)} due recurring expense(s).",
                    COLOR_PRIMARY,
                )

            all_subs = self._sub_service.list_subscriptions(user_id=user_id, active_only=False)
            active_subs = [s for s in all_subs if s.is_active]
            monthly_burn = sum(
                monthly_equivalent_paise(s.amount_paise, s.frequency)
                for s in active_subs
                if s.transaction_type == TransactionType.EXPENSE
            )
            self._monthly_burn_text.value = format_currency(monthly_burn, currency)
            self._summary_subtext.value = (
                f"{len(active_subs)} active • {format_currency(monthly_burn * 12, currency)} / year"
            )

            is_dark = theme_manager.is_dark()
            card_bg = "#151D30" if is_dark else COLOR_SURFACE_CARD
            input_bg = "#0F1726" if is_dark else COLOR_SURFACE_LOW
            border_col = "#222E48" if is_dark else COLOR_OUTLINE_VARIANT
            text_col = "#FFFFFF" if is_dark else COLOR_ON_SURFACE
            sub_col = "#94A3B8" if is_dark else COLOR_OUTLINE
            primary_col = "#8B5CF6" if is_dark else COLOR_PRIMARY

            # View Mode Switcher: List vs Google Calendar View
            is_cal = self._view_mode == "CALENDAR"
            self._view_switch_row.controls.clear()
            self._view_switch_row.controls.extend([
                ft.Container(
                    expand=True,
                    bgcolor=primary_col if not is_cal else card_bg,
                    border=None if not is_cal else ft.Border.all(1, border_col),
                    border_radius=14,
                    padding=ft.Padding.symmetric(vertical=9),
                    alignment=ft.Alignment.CENTER,
                    ink=True,
                    on_click=lambda e: self._set_view_mode("LIST"),
                    content=ft.Row(
                        spacing=6,
                        alignment=ft.MainAxisAlignment.CENTER,
                        controls=[
                            ft.Icon(ft.Icons.VIEW_AGENDA_OUTLINED, size=15, color="#FFFFFF" if not is_cal else text_col),
                            ft.Text("Subscriptions List", size=12, weight=ft.FontWeight.W_700, color="#FFFFFF" if not is_cal else text_col),
                        ],
                    ),
                ),
                ft.Container(
                    expand=True,
                    bgcolor=primary_col if is_cal else card_bg,
                    border=None if is_cal else ft.Border.all(1, border_col),
                    border_radius=14,
                    padding=ft.Padding.symmetric(vertical=9),
                    alignment=ft.Alignment.CENTER,
                    ink=True,
                    on_click=lambda e: self._set_view_mode("CALENDAR"),
                    content=ft.Row(
                        spacing=6,
                        alignment=ft.MainAxisAlignment.CENTER,
                        controls=[
                            ft.Icon(ft.Icons.CALENDAR_MONTH, size=15, color="#FFFFFF" if is_cal else text_col),
                            ft.Text("Payment Calendar", size=12, weight=ft.FontWeight.W_700, color="#FFFFFF" if is_cal else text_col),
                        ],
                    ),
                ),
            ])

            # Upcoming Payment Reminders Banner
            upcoming_rems = self._sub_service.get_upcoming_reminders(user_id=user_id)
            if upcoming_rems:
                rem_rows = []
                for item in upcoming_rems[:3]:
                    r_sub = item["subscription"]
                    d_left = item["days_until"]
                    if d_left < 0:
                        when_txt = f"Overdue {abs(d_left)}d"
                        badge_c = COLOR_ERROR
                    elif d_left == 0:
                        when_txt = "Due Today"
                        badge_c = COLOR_CORAL_ACCENT
                    elif d_left == 1:
                        when_txt = "Tomorrow"
                        badge_c = COLOR_PRIMARY
                    else:
                        when_txt = f"In {d_left} days"
                        badge_c = COLOR_EMERALD_ACCENT

                    rem_rows.append(
                        ft.Container(
                            bgcolor=input_bg,
                            border=ft.Border.all(1, border_col),
                            border_radius=12,
                            padding=ft.Padding.symmetric(horizontal=10, vertical=8),
                            content=ft.Row(
                                alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
                                vertical_alignment=ft.CrossAxisAlignment.CENTER,
                                controls=[
                                    ft.Column(
                                        spacing=1,
                                        expand=True,
                                        controls=[
                                            ft.Text(
                                                f"{r_sub.name} • {format_currency(r_sub.amount_paise, currency)}",
                                                size=12,
                                                weight=ft.FontWeight.W_700,
                                                color=text_col,
                                                max_lines=1,
                                                overflow=ft.TextOverflow.ELLIPSIS,
                                            ),
                                            ft.Text(
                                                f"{when_txt} ({r_sub.next_due_date.strftime('%d %b')}) • {item['reminder']['remind_time']}",
                                                size=10,
                                                color=badge_c,
                                                weight=ft.FontWeight.W_600,
                                            ),
                                        ],
                                    ),
                                    ft.Row(
                                        spacing=4,
                                        tight=True,
                                        controls=[
                                            ft.IconButton(
                                                icon=ft.Icons.EVENT,
                                                icon_size=17,
                                                icon_color=primary_col,
                                                tooltip="Add to Google Calendar",
                                                on_click=lambda e, s=r_sub: self._open_google_calendar(s),
                                            ),
                                            ft.IconButton(
                                                icon=ft.Icons.CHECK_CIRCLE_OUTLINE,
                                                icon_size=17,
                                                icon_color=COLOR_EMERALD_ACCENT,
                                                tooltip="Log Payment Now",
                                                on_click=lambda e, s=r_sub: self._log_now(s),
                                            ),
                                        ],
                                    ),
                                ],
                            ),
                        )
                    )

                self._reminders_banner.visible = True
                self._reminders_banner.bgcolor = card_bg
                self._reminders_banner.border = ft.Border.all(1, ft.Colors.with_opacity(0.45, COLOR_CORAL_ACCENT))
                self._reminders_banner.border_radius = 18
                self._reminders_banner.padding = ft.Padding.all(12)
                self._reminders_banner.content = ft.Column(
                    spacing=8,
                    controls=[
                        ft.Row(
                            spacing=6,
                            controls=[
                                ft.Icon(ft.Icons.NOTIFICATIONS_ACTIVE, color=COLOR_CORAL_ACCENT, size=16),
                                ft.Text(
                                    f"UPCOMING PAYMENT REMINDERS ({len(upcoming_rems)})",
                                    size=10,
                                    weight=ft.FontWeight.W_800,
                                    color=COLOR_CORAL_ACCENT,
                                ),
                            ],
                        ),
                        *rem_rows,
                    ],
                )
            else:
                self._reminders_banner.visible = False

            # Filter chips (List view)
            self._filter_row.visible = not is_cal
            self._list_column.visible = not is_cal
            self._calendar_column.visible = is_cal

            # Google-Calendar-Style Payment Calendar Grid & Agenda
            self._calendar_column.controls.clear()
            if is_cal:
                today_d = date.today()
                by_day = self._sub_service.project_due_dates_in_month(
                    all_subs, self._cal_year, self._cal_month, include_paused=False
                )
                month_total_paise = sum(s.amount_paise for items in by_day.values() for s in items)
                month_count = sum(len(items) for items in by_day.values())
                month_label = date(self._cal_year, self._cal_month, 1).strftime("%B %Y")

                cal_header = ft.Row(
                    alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
                    vertical_alignment=ft.CrossAxisAlignment.CENTER,
                    controls=[
                        ft.IconButton(
                            icon=ft.Icons.CHEVRON_LEFT,
                            icon_color=text_col,
                            icon_size=20,
                            on_click=lambda e: self._prev_cal_month(),
                        ),
                        ft.Column(
                            horizontal_alignment=ft.CrossAxisAlignment.CENTER,
                            spacing=1,
                            controls=[
                                ft.Text(month_label, size=15, weight=ft.FontWeight.W_800, color=text_col),
                                ft.Text(
                                    f"{month_count} scheduled • {format_currency(month_total_paise, currency)}",
                                    size=11,
                                    color=sub_col,
                                ),
                            ],
                        ),
                        ft.Row(
                            spacing=2,
                            tight=True,
                            controls=[
                                ft.Container(
                                    bgcolor=ft.Colors.with_opacity(0.14, primary_col),
                                    border_radius=10,
                                    padding=ft.Padding.symmetric(horizontal=8, vertical=4),
                                    ink=True,
                                    on_click=lambda e: self._jump_cal_today(),
                                    content=ft.Text("Today", size=10, weight=ft.FontWeight.W_700, color=primary_col),
                                ),
                                ft.IconButton(
                                    icon=ft.Icons.CHEVRON_RIGHT,
                                    icon_color=text_col,
                                    icon_size=20,
                                    on_click=lambda e: self._next_cal_month(),
                                ),
                            ],
                        ),
                    ],
                )

                weekday_row = ft.Row(
                    spacing=4,
                    controls=[
                        ft.Container(
                            expand=True,
                            alignment=ft.Alignment.CENTER,
                            content=ft.Text(lbl, size=11, weight=ft.FontWeight.W_700, color=sub_col),
                        )
                        for lbl in ["S", "M", "T", "W", "T", "F", "S"]
                    ],
                )

                cal = calendar.Calendar(firstweekday=6)  # Sunday first like Google Calendar
                weeks = cal.monthdatescalendar(self._cal_year, self._cal_month)
                week_rows = []
                for wk in weeks:
                    day_cells = []
                    for d_obj in wk:
                        in_month = (d_obj.month == self._cal_month)
                        is_sel_day = (d_obj == self._selected_cal_date)
                        is_today = (d_obj == today_d)
                        day_subs = by_day.get(d_obj, []) if in_month else []

                        dots = []
                        for ds in day_subs[:3]:
                            dot_c = (
                                "#FFFFFF"
                                if is_sel_day
                                else (ds.category.color if ds.category and ds.category.color else COLOR_CORAL_ACCENT)
                            )
                            dots.append(ft.Container(width=5, height=5, border_radius=3, bgcolor=dot_c))

                        cell_bg = (
                            primary_col
                            if is_sel_day
                            else (
                                ft.Colors.with_opacity(0.10, COLOR_CORAL_ACCENT)
                                if day_subs
                                else ("transparent")
                            )
                        )
                        cell_border = (
                            ft.Border.all(1.5, primary_col)
                            if (is_today and not is_sel_day)
                            else None
                        )
                        day_cells.append(
                            ft.Container(
                                expand=True,
                                height=44,
                                bgcolor=cell_bg,
                                border=cell_border,
                                border_radius=12,
                                alignment=ft.Alignment.CENTER,
                                ink=in_month,
                                on_click=(lambda e, dt=d_obj: self._select_cal_day(dt)) if in_month else None,
                                content=ft.Column(
                                    spacing=2,
                                    horizontal_alignment=ft.CrossAxisAlignment.CENTER,
                                    alignment=ft.MainAxisAlignment.CENTER,
                                    tight=True,
                                    controls=[
                                        ft.Text(
                                            str(d_obj.day),
                                            size=12,
                                            weight=ft.FontWeight.W_800 if (is_sel_day or is_today or day_subs) else ft.FontWeight.W_500,
                                            color="#FFFFFF" if is_sel_day else (text_col if in_month else border_col),
                                        ),
                                        ft.Row(
                                            spacing=2,
                                            alignment=ft.MainAxisAlignment.CENTER,
                                            controls=dots,
                                        ) if dots else ft.Container(height=5),
                                    ],
                                ),
                            )
                        )
                    week_rows.append(ft.Row(spacing=4, controls=day_cells))

                cal_card = ft.Container(
                    bgcolor=card_bg,
                    border=ft.Border.all(1, border_col),
                    border_radius=20,
                    padding=ft.Padding.all(14),
                    content=ft.Column(
                        spacing=8,
                        controls=[cal_header, weekday_row, *week_rows],
                    ),
                )

                # Day Agenda for _selected_cal_date
                sel_subs = by_day.get(self._selected_cal_date, [])
                agenda_items = []
                if not sel_subs:
                    agenda_items.append(
                        ft.Container(
                            bgcolor=input_bg,
                            border=ft.Border.all(1, border_col),
                            border_radius=14,
                            padding=ft.Padding.all(14),
                            content=ft.Row(
                                alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
                                controls=[
                                    ft.Text(
                                        "No recurring payments scheduled on this date.",
                                        size=12,
                                        color=sub_col,
                                        expand=True,
                                    ),
                                    ft.TextButton(
                                        "+ Schedule",
                                        on_click=lambda e, dt=self._selected_cal_date: self._open_add_edit_dialog(None, default_due_date=dt),
                                    ),
                                ],
                            ),
                        )
                    )
                else:
                    for s in sel_subs:
                        rem_cfg = self._sub_service.get_reminder_config(user_id, s.id)
                        rem_label = (
                            f"🔔 {rem_cfg['days_before']}d before • {rem_cfg['remind_time']}"
                            if rem_cfg["enabled"]
                            else "🔕 Reminder Off"
                        )
                        agenda_items.append(
                            ft.Container(
                                bgcolor=input_bg,
                                border=ft.Border.all(1, border_col),
                                border_radius=14,
                                padding=ft.Padding.all(12),
                                content=ft.Column(
                                    spacing=8,
                                    controls=[
                                        ft.Row(
                                            alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
                                            controls=[
                                                ft.Column(
                                                    spacing=2,
                                                    expand=True,
                                                    controls=[
                                                        ft.Text(s.name, size=14, weight=ft.FontWeight.W_700, color=text_col),
                                                        ft.Text(
                                                            f"{s.frequency.value.title()} • {rem_label}",
                                                            size=11,
                                                            color=COLOR_EMERALD_ACCENT if rem_cfg["enabled"] else sub_col,
                                                        ),
                                                    ],
                                                ),
                                                ft.Text(
                                                    format_currency(s.amount_paise, currency),
                                                    size=14,
                                                    weight=ft.FontWeight.W_800,
                                                    color=text_col,
                                                ),
                                            ],
                                        ),
                                        ft.Row(
                                            spacing=6,
                                            wrap=True,
                                            controls=[
                                                ft.Container(
                                                    bgcolor=ft.Colors.with_opacity(0.14, primary_col),
                                                    border_radius=10,
                                                    padding=ft.Padding.symmetric(horizontal=10, vertical=6),
                                                    ink=True,
                                                    on_click=lambda e, sub_item=s: self._open_google_calendar(sub_item),
                                                    content=ft.Row(
                                                        spacing=4,
                                                        tight=True,
                                                        controls=[
                                                            ft.Icon(ft.Icons.EVENT, size=14, color=primary_col),
                                                            ft.Text("Google Calendar", size=11, weight=ft.FontWeight.W_700, color=primary_col),
                                                        ],
                                                    ),
                                                ),
                                                ft.Container(
                                                    bgcolor=ft.Colors.with_opacity(0.12, COLOR_CORAL_ACCENT),
                                                    border_radius=10,
                                                    padding=ft.Padding.symmetric(horizontal=10, vertical=6),
                                                    ink=True,
                                                    on_click=lambda e, sub_item=s: self._open_reminder_dialog(sub_item),
                                                    content=ft.Row(
                                                        spacing=4,
                                                        tight=True,
                                                        controls=[
                                                            ft.Icon(ft.Icons.NOTIFICATIONS_ACTIVE, size=14, color=COLOR_CORAL_ACCENT),
                                                            ft.Text("Reminder", size=11, weight=ft.FontWeight.W_700, color=COLOR_CORAL_ACCENT),
                                                        ],
                                                    ),
                                                ),
                                                ft.Container(
                                                    bgcolor=ft.Colors.with_opacity(0.14, COLOR_EMERALD_ACCENT),
                                                    border_radius=10,
                                                    padding=ft.Padding.symmetric(horizontal=10, vertical=6),
                                                    ink=True,
                                                    on_click=lambda e, sub_item=s: self._log_now(sub_item),
                                                    content=ft.Text("Log Paid", size=11, weight=ft.FontWeight.W_700, color=COLOR_EMERALD_ACCENT),
                                                ),
                                            ],
                                        ),
                                    ],
                                ),
                            )
                        )

                agenda_card = ft.Container(
                    bgcolor=card_bg,
                    border=ft.Border.all(1, border_col),
                    border_radius=20,
                    padding=ft.Padding.all(14),
                    content=ft.Column(
                        spacing=10,
                        controls=[
                            ft.Row(
                                alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
                                controls=[
                                    ft.Text(
                                        self._selected_cal_date.strftime("%a, %d %b %Y"),
                                        size=14,
                                        weight=ft.FontWeight.W_800,
                                        color=text_col,
                                    ),
                                    ft.TextButton(
                                        "+ Add Payment",
                                        on_click=lambda e, dt=self._selected_cal_date: self._open_add_edit_dialog(None, default_due_date=dt),
                                    ),
                                ],
                            ),
                            *agenda_items,
                        ],
                    ),
                )
                self._calendar_column.controls.extend([cal_card, agenda_card])

            # Filter chips
            self._filter_row.controls.clear()
            for key, label in [
                ("ALL", f"All ({len(all_subs)})"),
                ("ACTIVE", f"Active ({len(active_subs)})"),
                ("DUE_SOON", "Due Soon"),
                ("PAUSED", f"Paused ({len(all_subs) - len(active_subs)})"),
            ]:
                is_sel = self._filter_mode == key
                self._filter_row.controls.append(
                    ft.Container(
                        bgcolor=primary_col if is_sel else card_bg,
                        border=None if is_sel else ft.Border.all(1, border_col),
                        border_radius=18,
                        padding=ft.Padding.symmetric(horizontal=14, vertical=7),
                        ink=True,
                        on_click=lambda e, k=key: self._set_filter(k),
                        content=ft.Text(
                            label,
                            size=12,
                            weight=ft.FontWeight.W_700 if is_sel else ft.FontWeight.W_500,
                            color="#FFFFFF" if is_sel else text_col,
                        ),
                    )
                )

            today_d = date.today()
            if self._filter_mode == "ACTIVE":
                visible_subs = active_subs
            elif self._filter_mode == "PAUSED":
                visible_subs = [s for s in all_subs if not s.is_active]
            elif self._filter_mode == "DUE_SOON":
                visible_subs = [s for s in active_subs if s.next_due_date <= today_d + timedelta(days=7)]
            else:
                visible_subs = all_subs

            self._list_column.controls.clear()
            if not visible_subs:
                self._list_column.controls.append(
                    ft.Container(
                        bgcolor=card_bg,
                        border=ft.Border.all(1, border_col),
                        border_radius=20,
                        padding=ft.Padding.symmetric(vertical=36, horizontal=20),
                        alignment=ft.Alignment.CENTER,
                        content=ft.Column(
                            horizontal_alignment=ft.CrossAxisAlignment.CENTER,
                            spacing=10,
                            controls=[
                                ft.Icon(ft.Icons.AUTORENEW, size=36, color=sub_col),
                                ft.Text("No subscriptions yet", size=15, weight=ft.FontWeight.W_800, color=text_col),
                                ft.Text(
                                    "Add recurring bills like rent, WiFi, OTT, or gym memberships to track monthly burn and auto-log payments.",
                                    size=12,
                                    color=sub_col,
                                    text_align=ft.TextAlign.CENTER,
                                ),
                            ],
                        ),
                    )
                )
            else:
                for sub in visible_subs:
                    cat_name = sub.category.name if sub.category else "Recurring"
                    if getattr(sub, "subcategory", None):
                        cat_name = f"{cat_name} • {sub.subcategory.name}"
                    cat_col = (sub.category.color if sub.category and sub.category.color else primary_col)
                    icon_val = _resolve_icon(sub.category.icon if sub.category else "payments")

                    days_left = (sub.next_due_date - today_d).days
                    if not sub.is_active:
                        due_badge = "PAUSED"
                        due_col = sub_col
                    elif days_left < 0:
                        due_badge = f"OVERDUE ({abs(days_left)}d)"
                        due_col = COLOR_ERROR
                    elif days_left == 0:
                        due_badge = "DUE TODAY"
                        due_col = COLOR_CORAL_ACCENT
                    elif days_left <= 7:
                        due_badge = f"IN {days_left}D"
                        due_col = COLOR_PRIMARY
                    else:
                        due_badge = sub.next_due_date.strftime("%d %b")
                        due_col = COLOR_EMERALD_ACCENT

                    card = ft.Container(
                        bgcolor=card_bg,
                        border=ft.Border.all(1, border_col),
                        border_radius=18,
                        padding=ft.Padding.all(14),
                        opacity=1.0 if sub.is_active else 0.72,
                        content=ft.Column(
                            spacing=10,
                            controls=[
                                ft.Row(
                                    alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
                                    vertical_alignment=ft.CrossAxisAlignment.CENTER,
                                    controls=[
                                        ft.Row(
                                            spacing=10,
                                            expand=True,
                                            controls=[
                                                ft.Container(
                                                    width=42,
                                                    height=42,
                                                    border_radius=14,
                                                    bgcolor=ft.Colors.with_opacity(0.14, cat_col),
                                                    alignment=ft.Alignment.CENTER,
                                                    content=ft.Icon(icon_val, color=cat_col, size=20),
                                                ),
                                                ft.Column(
                                                    spacing=2,
                                                    expand=True,
                                                    controls=[
                                                        ft.Text(
                                                            sub.name,
                                                            size=15,
                                                            weight=ft.FontWeight.W_700,
                                                            color=text_col,
                                                            max_lines=1,
                                                            overflow=ft.TextOverflow.ELLIPSIS,
                                                        ),
                                                        ft.Text(
                                                            f"{cat_name} • {sub.frequency.value.title()}",
                                                            size=11,
                                                            color=sub_col,
                                                            max_lines=1,
                                                            overflow=ft.TextOverflow.ELLIPSIS,
                                                        ),
                                                    ],
                                                ),
                                            ],
                                        ),
                                        ft.Column(
                                            horizontal_alignment=ft.CrossAxisAlignment.END,
                                            spacing=3,
                                            controls=[
                                                ft.Text(
                                                    format_currency(sub.amount_paise, currency),
                                                    size=15,
                                                    weight=ft.FontWeight.W_800,
                                                    color=text_col,
                                                ),
                                                ft.Container(
                                                    bgcolor=ft.Colors.with_opacity(0.12, due_col),
                                                    border_radius=8,
                                                    padding=ft.Padding.symmetric(horizontal=7, vertical=2),
                                                    content=ft.Text(
                                                        due_badge,
                                                        size=9,
                                                        weight=ft.FontWeight.W_800,
                                                        color=due_col,
                                                    ),
                                                ),
                                            ],
                                        ),
                                    ],
                                ),
                                ft.Row(
                                    alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
                                    vertical_alignment=ft.CrossAxisAlignment.CENTER,
                                    controls=[
                                        ft.Text(
                                            f"Next: {sub.next_due_date.strftime('%d %b %Y')}"
                                            + (" • Auto" if sub.auto_log else " • Manual"),
                                            size=11,
                                            color=sub_col,
                                        ),
                                        ft.Row(
                                            spacing=2,
                                            tight=True,
                                            controls=[
                                                ft.Container(
                                                    bgcolor=ft.Colors.with_opacity(0.14, COLOR_EMERALD_ACCENT),
                                                    border_radius=10,
                                                    padding=ft.Padding.symmetric(horizontal=9, vertical=5),
                                                    ink=True,
                                                    on_click=lambda e, s=sub: self._log_now(s),
                                                    content=ft.Text(
                                                        "Log Now",
                                                        size=11,
                                                        weight=ft.FontWeight.W_700,
                                                        color=COLOR_EMERALD_ACCENT,
                                                    ),
                                                ),
                                                ft.IconButton(
                                                    icon=ft.Icons.NOTIFICATIONS_ACTIVE_OUTLINED,
                                                    icon_size=18,
                                                    icon_color=COLOR_CORAL_ACCENT,
                                                    tooltip="Payment Reminder",
                                                    on_click=lambda e, s=sub: self._open_reminder_dialog(s),
                                                ),
                                                ft.IconButton(
                                                    icon=ft.Icons.EVENT,
                                                    icon_size=18,
                                                    icon_color=primary_col,
                                                    tooltip="Add to Google Calendar",
                                                    on_click=lambda e, s=sub: self._open_google_calendar(s),
                                                ),
                                                ft.IconButton(
                                                    icon=ft.Icons.PAUSE_CIRCLE_OUTLINE if sub.is_active else ft.Icons.PLAY_CIRCLE_OUTLINE,
                                                    icon_size=18,
                                                    icon_color=sub_col,
                                                    tooltip="Pause / Resume",
                                                    on_click=lambda e, s=sub: self._toggle_pause(s),
                                                ),
                                                ft.IconButton(
                                                    icon=ft.Icons.EDIT_OUTLINED,
                                                    icon_size=18,
                                                    icon_color=primary_col,
                                                    tooltip="Edit",
                                                    on_click=lambda e, s=sub: self._open_add_edit_dialog(s),
                                                ),
                                                ft.IconButton(
                                                    icon=ft.Icons.DELETE_OUTLINE,
                                                    icon_size=18,
                                                    icon_color=COLOR_ERROR,
                                                    tooltip="Delete",
                                                    on_click=lambda e, s=sub: self._delete_sub(s),
                                                ),
                                            ],
                                        ),
                                    ],
                                ),
                            ],
                        ),
                    )
                    self._list_column.controls.append(card)

            try:
                self._monthly_burn_text.update()
                self._summary_subtext.update()
                self._view_switch_row.update()
                self._reminders_banner.update()
                self._filter_row.update()
                self._calendar_column.update()
                self._list_column.update()
            except Exception:
                pass
        except Exception as ex:
            logger.error("Failed refreshing subscriptions view: %s", ex, exc_info=True)
