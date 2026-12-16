"""
Spendora (Trackz) — Flet 1.0 Compatibility Layer.

Ensures seamless interoperability between Material Design 3 and Flet 1.0
control specifications:
- Maps Padding, BorderRadius, Border, Alignment
- Patches TextButton, ElevatedButton, and OutlinedButton to support both
  content, text, and border_radius keyword arguments.
- Patches Row and Column to accept main_axis_alignment.
"""

from __future__ import annotations

import flet as ft

# 1. Structural styling compatibility
import sys

ft.padding = ft.Padding
ft.border_radius = ft.BorderRadius
ft.border = ft.Border
ft.alignment = ft.Alignment
ft.alignment.center = ft.Alignment.CENTER
ft.alignment.bottom_center = ft.Alignment.BOTTOM_CENTER
ft.alignment.top_center = ft.Alignment.TOP_CENTER
ft.alignment.top_left = ft.Alignment.TOP_LEFT
ft.alignment.bottom_left = ft.Alignment.BOTTOM_LEFT
ft.alignment.center_left = ft.Alignment.CENTER_LEFT
ft.alignment.center_right = ft.Alignment.CENTER_RIGHT

try:
    import flet.controls.border as _b_mod
    _b_mod.all = ft.Border.all
    _b_mod.only = ft.Border.only
    _b_mod.symmetric = ft.Border.symmetric
except Exception:
    pass

try:
    import flet.controls.padding as _p_mod
    _p_mod.all = ft.Padding.all
    _p_mod.only = ft.Padding.only
    _p_mod.symmetric = ft.Padding.symmetric
except Exception:
    pass

try:
    import flet.controls.border_radius as _br_mod
    _br_mod.all = ft.BorderRadius.all
    _br_mod.only = ft.BorderRadius.only
    _br_mod.horizontal = ft.BorderRadius.horizontal
    _br_mod.vertical = ft.BorderRadius.vertical
except Exception:
    pass

try:
    import flet.controls.alignment as _a_mod
    _a_mod.center = ft.Alignment.CENTER
    _a_mod.top_center = ft.Alignment.TOP_CENTER
    _a_mod.bottom_center = ft.Alignment.BOTTOM_CENTER
    _a_mod.top_left = ft.Alignment.TOP_LEFT
    _a_mod.bottom_left = ft.Alignment.BOTTOM_LEFT
    _a_mod.center_left = ft.Alignment.CENTER_LEFT
    _a_mod.center_right = ft.Alignment.CENTER_RIGHT
except Exception:
    pass



def _apply_border_radius(kwargs: dict) -> None:
    br = kwargs.pop("border_radius", None)
    if br is not None:
        style = kwargs.get("style") or ft.ButtonStyle()
        style.shape = ft.RoundedRectangleBorder(radius=br)
        kwargs["style"] = style


# 2. Button class compatibility
class CompatibleElevatedButton(ft.FilledButton):
    def __init__(self, text=None, *args, **kwargs):
        content = kwargs.pop("content", text)
        _apply_border_radius(kwargs)
        super().__init__(content, *args, **kwargs)


class CompatibleTextButton(ft.TextButton):
    def __init__(self, text=None, *args, **kwargs):
        content = kwargs.pop("content", text)
        _apply_border_radius(kwargs)
        super().__init__(content, *args, **kwargs)


class CompatibleOutlinedButton(ft.OutlinedButton):
    def __init__(self, text=None, *args, **kwargs):
        content = kwargs.pop("content", text)
        _apply_border_radius(kwargs)
        super().__init__(content, *args, **kwargs)


# 3. Clickable Container click & hover reaction enhancement
_orig_container = ft.Container


def _compute_hover_bg(base_bg: str | None) -> str:
    """Return a subtle highlight background color for hovered clickable containers."""
    if not base_bg or str(base_bg).lower() in ("transparent", "none"):
        return ft.Colors.with_opacity(0.10, "#2A5BFF")
    s = str(base_bg).strip()
    if "," in s:
        try:
            col_part, op_part = s.split(",", 1)
            new_op = min(0.95, round(float(op_part) + 0.08, 2))
            return f"{col_part},{new_op}"
        except Exception:
            return ft.Colors.with_opacity(0.18, "#2A5BFF")
    if s.startswith("#") and len(s) == 7:
        try:
            r, g, b = int(s[1:3], 16), int(s[3:5], 16), int(s[5:7], 16)
            # Blend 12% toward white on dark surfaces, toward brand blue on light surfaces
            lum = 0.299 * r + 0.587 * g + 0.114 * b
            tr, tg, tb = (255, 255, 255) if lum < 128 else (42, 91, 255)
            nr = int(r + (tr - r) * 0.12)
            ng = int(g + (tg - g) * 0.12)
            nb = int(b + (tb - b) * 0.12)
            return f"#{nr:02X}{ng:02X}{nb:02X}"
        except Exception:
            return ft.Colors.with_opacity(0.10, "#2A5BFF")
    return ft.Colors.with_opacity(0.10, "#2A5BFF")


class CompatibleContainer(_orig_container):
    """Automatically enables click ink ripples and cursor hover highlights on clickable Containers."""

    def __init__(self, *args, **kwargs):
        has_click = kwargs.get("on_click") is not None or kwargs.get("on_tap_down") is not None
        if has_click:
            kwargs.setdefault("ink", True)
            if "ink_color" not in kwargs:
                kwargs["ink_color"] = (
                    ft.Colors.with_opacity(0.22, "#FFFFFF")
                    if kwargs.get("gradient") is not None
                    else ft.Colors.with_opacity(0.16, "#2A5BFF")
                )
            if kwargs.get("on_hover") is None:
                is_gradient = kwargs.get("gradient") is not None

                def _auto_hover(e, grad=is_gradient):
                    entering = str(getattr(e, "data", "")).lower() == "true"
                    if grad:
                        self.scale = 1.03 if entering else 1.0
                    else:
                        if entering:
                            applied = getattr(self, "_compat_hover_bg", None)
                            if self.bgcolor != applied:
                                setattr(self, "_compat_base_bg", self.bgcolor)
                            hover_bg = _compute_hover_bg(getattr(self, "_compat_base_bg", self.bgcolor))
                            setattr(self, "_compat_hover_bg", hover_bg)
                            self.bgcolor = hover_bg
                        else:
                            if self.bgcolor == getattr(self, "_compat_hover_bg", None):
                                self.bgcolor = getattr(self, "_compat_base_bg", self.bgcolor)
                    try:
                        self.update()
                    except Exception:
                        pass

                kwargs["on_hover"] = _auto_hover
        super().__init__(*args, **kwargs)


# 4. Row & Column layout compatibility
_orig_row = ft.Row


class CompatibleRow(_orig_row):
    def __init__(self, *args, **kwargs):
        if "main_axis_alignment" in kwargs:
            kwargs["alignment"] = kwargs.pop("main_axis_alignment")
        super().__init__(*args, **kwargs)


_orig_col = ft.Column


class CompatibleColumn(_orig_col):
    def __init__(self, *args, **kwargs):
        if "main_axis_alignment" in kwargs:
            kwargs["alignment"] = kwargs.pop("main_axis_alignment")
        super().__init__(*args, **kwargs)


_orig_text_field = ft.TextField


class CompatibleTextField(_orig_text_field):
    """Ensures TextField typed text, hint, and labels remain clearly legible in dark mode."""

    def __init__(self, *args, **kwargs):
        try:
            from config.settings import COLOR_ON_SURFACE, COLOR_SURFACE_CARD
            from config.theme_manager import theme_manager

            if theme_manager.is_dark():
                ts = kwargs.get("text_style")
                if ts is None:
                    kwargs.setdefault("color", "#FFFFFF")
                    kwargs["text_style"] = ft.TextStyle(color="#FFFFFF")
                elif getattr(ts, "color", None) in (None, COLOR_ON_SURFACE):
                    kwargs["text_style"] = ft.TextStyle(
                        color="#FFFFFF",
                        size=getattr(ts, "size", None),
                        weight=getattr(ts, "weight", None),
                    )
                    kwargs.setdefault("color", "#FFFFFF")
                else:
                    kwargs.setdefault("color", getattr(ts, "color", "#FFFFFF"))

                if kwargs.get("hint_style") is None:
                    kwargs["hint_style"] = ft.TextStyle(color="#94A3B8")
                if kwargs.get("label_style") is None:
                    kwargs["label_style"] = ft.TextStyle(color="#94A3B8")
                if kwargs.get("bgcolor") == COLOR_SURFACE_CARD:
                    kwargs["bgcolor"] = "#151D30"
                kwargs.setdefault("cursor_color", "#8B5CF6")
        except Exception:
            pass
        super().__init__(*args, **kwargs)


ft.Container = CompatibleContainer
ft.TextField = CompatibleTextField
ft.ElevatedButton = CompatibleElevatedButton
ft.TextButton = CompatibleTextButton
ft.OutlinedButton = CompatibleOutlinedButton
ft.Row = CompatibleRow
ft.Column = CompatibleColumn

if hasattr(ft, "NavigationBarDestination"):
    ft.NavigationDestination = ft.NavigationBarDestination

if not hasattr(ft, "app") and hasattr(ft, "run"):
    def _compat_app(target=None, *args, **kwargs):
        if target:
            return ft.run(target, *args, **kwargs)
        return ft.run(*args, **kwargs)
    ft.app = _compat_app


