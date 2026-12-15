"""
Leaksee — In-App OTA Update System (GitHub Releases).

Checks ``Vishnu2444/Leaksee--expense-tracker`` GitHub Releases for newer
versions, compares semantic version numbers against ``APP_VERSION``,
streams APK downloads with progress reporting, and opens the downloaded APK
or release page for installation.
"""

from __future__ import annotations

import logging
import re
import threading
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Optional, Tuple

import flet as ft
import httpx

from config.settings import (
    APP_VERSION,
    COLOR_EMERALD_ACCENT,
    COLOR_ERROR,
    COLOR_ON_SURFACE,
    COLOR_OUTLINE,
    COLOR_OUTLINE_VARIANT,
    COLOR_PRIMARY,
    COLOR_SURFACE_CARD,
    COLOR_SURFACE_LOW,
    GITHUB_REPO,
)
from config.theme_manager import theme_manager
from utils.storage import get_data_dir

logger = logging.getLogger(__name__)


def parse_semver(version_str: str) -> Tuple[int, ...]:
    """Parse version strings like 'v1.0.2' or '1.0.2-beta' into numeric tuples."""
    cleaned = (version_str or "").strip().lstrip("vV")
    nums = re.findall(r"\d+", cleaned)
    if not nums:
        return (0,)
    return tuple(int(n) for n in nums[:4])


def is_newer_version(latest: str, current: str) -> bool:
    """Return True if ``latest`` is strictly newer than ``current``."""
    a = parse_semver(latest)
    b = parse_semver(current)
    max_len = max(len(a), len(b))
    a_pad = a + (0,) * (max_len - len(a))
    b_pad = b + (0,) * (max_len - len(b))
    return a_pad > b_pad


@dataclass
class UpdateCheckResult:
    current_version: str
    latest_version: str
    has_update: bool
    release_notes: str = ""
    download_url: str = ""
    asset_name: str = ""
    asset_size_bytes: int = 0
    html_url: str = ""
    error: str = ""


class UpdateService:
    """GitHub Releases OTA update checker and APK downloader."""

    def __init__(self, repo: Optional[str] = None, timeout_seconds: float = 8.0) -> None:
        self._repo = (repo or GITHUB_REPO).strip()
        self._timeout = timeout_seconds

    @property
    def latest_release_api_url(self) -> str:
        return f"https://api.github.com/repos/{self._repo}/releases/latest"

    def check_for_updates(self, current_version: str = APP_VERSION) -> UpdateCheckResult:
        headers = {
            "Accept": "application/vnd.github+json",
            "User-Agent": f"Leaksee/{current_version}",
        }
        try:
            with httpx.Client(timeout=self._timeout, follow_redirects=True) as client:
                resp = client.get(self.latest_release_api_url, headers=headers)
            if resp.status_code == 404:
                return UpdateCheckResult(
                    current_version=current_version,
                    latest_version=current_version,
                    has_update=False,
                    error="No published GitHub release found yet.",
                )
            if resp.status_code >= 400:
                return UpdateCheckResult(
                    current_version=current_version,
                    latest_version=current_version,
                    has_update=False,
                    error=f"Update check failed (HTTP {resp.status_code}).",
                )

            data = resp.json()
            tag = str(data.get("tag_name") or "").strip()
            latest = tag.lstrip("vV") or current_version
            has_upd = is_newer_version(latest, current_version)

            apk_url = ""
            apk_name = ""
            apk_size = 0
            for asset in data.get("assets") or []:
                name = str(asset.get("name") or "")
                if name.lower().endswith(".apk"):
                    apk_url = str(asset.get("browser_download_url") or "")
                    apk_name = name
                    apk_size = int(asset.get("size") or 0)
                    break

            return UpdateCheckResult(
                current_version=current_version,
                latest_version=latest,
                has_update=has_upd,
                release_notes=str(data.get("body") or "Bug fixes and improvements.").strip(),
                download_url=apk_url,
                asset_name=apk_name or f"leaksee-v{latest}.apk",
                asset_size_bytes=apk_size,
                html_url=str(data.get("html_url") or f"https://github.com/{self._repo}/releases"),
            )
        except Exception as ex:
            logger.debug("OTA update check error: %s", ex)
            return UpdateCheckResult(
                current_version=current_version,
                latest_version=current_version,
                has_update=False,
                error=f"Could not reach update server: {ex}",
            )

    def download_update(
        self,
        download_url: str,
        asset_name: str = "leaksee-update.apk",
        progress_cb: Optional[Callable[[int, int], None]] = None,
    ) -> Path:
        if not download_url:
            raise ValueError("No APK download URL available for this release.")

        updates_dir = get_data_dir() / "updates"
        updates_dir.mkdir(parents=True, exist_ok=True)
        dest_path = updates_dir / asset_name

        with httpx.Client(timeout=120.0, follow_redirects=True) as client:
            with client.stream("GET", download_url) as resp:
                resp.raise_for_status()
                total = int(resp.headers.get("content-length") or 0)
                downloaded = 0
                with open(dest_path, "wb") as f:
                    for chunk in resp.iter_bytes(chunk_size=65536):
                        if not chunk:
                            continue
                        f.write(chunk)
                        downloaded += len(chunk)
                        if progress_cb:
                            progress_cb(downloaded, total)
        return dest_path


def show_ota_update_dialog(page: ft.Page, result: Optional[UpdateCheckResult] = None) -> None:
    """Open the interactive In-App OTA Update Checker modal."""
    if not page:
        return

    svc = UpdateService()
    is_dark = theme_manager.is_dark()
    card_bg = "#151D30" if is_dark else COLOR_SURFACE_CARD
    input_bg = "#0F1726" if is_dark else COLOR_SURFACE_LOW
    border_col = "#222E48" if is_dark else COLOR_OUTLINE_VARIANT
    text_col = "#FFFFFF" if is_dark else COLOR_ON_SURFACE
    sub_col = "#94A3B8" if is_dark else COLOR_OUTLINE

    res = result or svc.check_for_updates()
    progress_bar = ft.ProgressBar(value=0, visible=False, color=COLOR_PRIMARY)
    status_lbl = ft.Text("", size=11, color=sub_col, visible=False)
    downloaded_path: list[Optional[Path]] = [None]

    def _close(e=None):
        dialog.open = False
        try:
            page.update()
        except Exception:
            pass

    def _open_url(url: str):
        if url and hasattr(page, "launch_url"):
            try:
                page.launch_url(url)
            except Exception as ex:
                logger.warning("Could not launch URL %s: %s", url, ex)

    def _start_download(e):
        if not res.download_url:
            _open_url(res.html_url)
            return

        download_btn.disabled = True
        progress_bar.visible = True
        progress_bar.value = None
        status_lbl.visible = True
        status_lbl.value = "Downloading update package..."
        try:
            page.update()
        except Exception:
            pass

        def _worker():
            try:
                def _on_prog(done: int, total: int):
                    if total > 0:
                        progress_bar.value = min(1.0, done / total)
                        status_lbl.value = f"Downloaded {done / (1024 * 1024):.1f} / {total / (1024 * 1024):.1f} MB"
                    else:
                        status_lbl.value = f"Downloaded {done / (1024 * 1024):.1f} MB..."
                    try:
                        page.update()
                    except Exception:
                        pass

                path = svc.download_update(res.download_url, res.asset_name, progress_cb=_on_prog)
                downloaded_path[0] = path
                progress_bar.value = 1.0
                status_lbl.value = f"Ready to install: {path.name}"
                status_lbl.color = COLOR_EMERALD_ACCENT
                download_btn.disabled = False
                install_btn.visible = True
                try:
                    page.update()
                except Exception:
                    pass
            except Exception as ex:
                status_lbl.value = f"Download failed: {ex}"
                status_lbl.color = COLOR_ERROR
                download_btn.disabled = False
                try:
                    page.update()
                except Exception:
                    pass

        threading.Thread(target=_worker, daemon=True).start()

    def _install_downloaded(e):
        if downloaded_path[0]:
            _open_url(downloaded_path[0].resolve().as_uri())

    if res.error:
        headline = "Update Check Unavailable"
        badge_txt = "OFFLINE"
        badge_col = COLOR_OUTLINE
        msg = res.error
    elif res.has_update:
        headline = f"Leaksee v{res.latest_version} Available!"
        badge_txt = "UPDATE READY"
        badge_col = COLOR_EMERALD_ACCENT
        size_mb = f" ({res.asset_size_bytes / (1024 * 1024):.1f} MB)" if res.asset_size_bytes else ""
        msg = f"Current: v{res.current_version} → Latest: v{res.latest_version}{size_mb}\n\n{res.release_notes}"
    else:
        headline = "You're Up to Date"
        badge_txt = "LATEST"
        badge_col = COLOR_PRIMARY
        msg = f"Leaksee v{res.current_version} is the latest available release."

    download_btn = ft.ElevatedButton(
        "Download APK" if res.download_url else "View Release",
        bgcolor=COLOR_EMERALD_ACCENT,
        color="#FFFFFF",
        visible=res.has_update,
        on_click=_start_download,
    )
    install_btn = ft.ElevatedButton(
        "Install APK",
        bgcolor=COLOR_PRIMARY,
        color="#FFFFFF",
        visible=False,
        on_click=_install_downloaded,
    )

    dialog = ft.AlertDialog(
        modal=True,
        bgcolor=card_bg,
        title=ft.Row(
            alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
            controls=[
                ft.Row(
                    spacing=8,
                    controls=[
                        ft.Icon(ft.Icons.SYSTEM_UPDATE, color=COLOR_PRIMARY, size=22),
                        ft.Text("App Updates (OTA)", size=17, weight=ft.FontWeight.W_800, color=text_col),
                    ],
                ),
                ft.Container(
                    bgcolor=f"{badge_col}1A",
                    border_radius=10,
                    padding=ft.Padding.symmetric(horizontal=8, vertical=3),
                    content=ft.Text(badge_txt, size=9, weight=ft.FontWeight.W_800, color=badge_col),
                ),
            ],
        ),
        content=ft.Container(
            width=360,
            content=ft.Column(
                spacing=10,
                tight=True,
                controls=[
                    ft.Text(headline, size=15, weight=ft.FontWeight.W_700, color=text_col),
                    ft.Container(
                        bgcolor=input_bg,
                        border=ft.Border.all(1, border_col),
                        border_radius=12,
                        padding=ft.Padding.all(10),
                        content=ft.Text(msg, size=12, color=sub_col),
                    ),
                    progress_bar,
                    status_lbl,
                ],
            ),
        ),
        actions=[
            ft.TextButton("Close", on_click=_close),
            download_btn,
            install_btn,
        ],
        actions_alignment=ft.MainAxisAlignment.END,
    )
    page.overlay.append(dialog)
    dialog.open = True
    try:
        page.update()
    except Exception:
        pass
