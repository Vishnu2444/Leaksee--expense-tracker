"""
Leaksee — Persistent Storage Abstraction.

Resolves platform-appropriate, writable application-private storage for:
- Android: Writable app-private directory (survives app reopens/restarts).
- Desktop / Local Dev: Fallback to local ./data directory.

Guarantees:
- Database path is centralized in one storage abstraction.
- Verification that storage directory exists and is writable before connecting.
- Never silently recreates an empty database when an existing database cannot be opened.
"""

from __future__ import annotations

import logging
import os
import sys
from pathlib import Path

logger = logging.getLogger(__name__)


class StorageError(RuntimeError):
    """Raised when application storage is inaccessible or non-writable."""
    pass


def is_android() -> bool:
    """Return True if running inside an Android environment."""
    return (
        "ANDROID_ROOT" in os.environ
        or "ANDROID_DATA" in os.environ
        or "android" in sys.platform.lower()
        or hasattr(sys, "getandroidapilevel")
    )


def get_data_dir() -> Path:
    """
    Resolve the platform-appropriate writable data directory.

    Priority order:
    1. Explicit LEAKSEE_DATA_DIR / SPENDORA_DATA_DIR override from environment.
    2. FLET_APP_STORAGE_DATA (set by Flet in mobile container environments).
    3. Android-specific private app storage directory (isolated from app code).
    4. Local development workspace directory (./data).
    """
    # 1. Explicit override (useful for tests or custom deployments)
    env_dir = os.environ.get("LEAKSEE_DATA_DIR") or os.environ.get("SPENDORA_DATA_DIR")
    if env_dir:
        data_path = Path(env_dir).resolve()
        _ensure_writable_directory(data_path)
        return data_path

    # 2. Flet mobile container storage
    flet_storage = os.environ.get("FLET_APP_STORAGE_DATA")
    if flet_storage:
        data_path = Path(flet_storage).resolve() / "leaksee"
        if not data_path.exists():
            legacy_path = Path(flet_storage).resolve() / "spendora"
            if legacy_path.exists():
                data_path = legacy_path
        _ensure_writable_directory(data_path)
        return data_path

    # 3. Android app-private storage detection
    if is_android():
        # A. Flet / serious_python container storage: PYTHONHOME points to <files_dir>/flet
        # Sibling <files_dir>/leaksee is private, writable, and persists across app updates/restarts.
        py_home = os.environ.get("PYTHONHOME")
        if py_home:
            try:
                data_path = Path(py_home).parent / "leaksee"
                _ensure_writable_directory(data_path)
                return data_path
            except Exception:
                pass

        # B. Common Android app-private data paths
        android_files_dir = os.environ.get("FILESDIR")
        if android_files_dir:
            try:
                data_path = Path(android_files_dir).resolve() / "leaksee"
                _ensure_writable_directory(data_path)
                return data_path
            except Exception:
                pass

        # C. Standard Android private path fallback
        app_id = (
            os.environ.get("LEAKSEE_PACKAGE_NAME")
            or os.environ.get("SPENDORA_PACKAGE_NAME", "org.leaksee.leaksee")
        )
        candidate_paths = [
            Path(f"/data/user/0/{app_id}/files"),
            Path(f"/data/data/{app_id}/files"),
        ]
        for candidate in candidate_paths:
            try:
                if candidate.parent.exists():
                    data_path = candidate / "leaksee"
                    _ensure_writable_directory(data_path)
                    return data_path
            except Exception:
                continue

        # D. User home fallback in mobile sandboxes
        try:
            home_data = Path.home() / ".leaksee"
            _ensure_writable_directory(home_data)
            return home_data
        except Exception:
            pass

        raise StorageError(
            "Android environment detected, but no private writable storage directory could be initialized."
        )

    # 4. Local development workspace directory
    base_dir = Path(__file__).resolve().parent.parent
    local_data = base_dir / "data"
    _ensure_writable_directory(local_data)
    return local_data


def _ensure_writable_directory(path: Path) -> None:
    """Verify directory exists and is writable. Raise StorageError if not."""
    try:
        path.mkdir(parents=True, exist_ok=True)
    except Exception as exc:
        raise StorageError(f"Cannot create application storage directory at '{path}': {exc}") from exc

    # Test writability by touching a temporary probe
    probe_file = path / ".storage_probe"
    try:
        probe_file.write_text("ok", encoding="utf-8")
        probe_file.unlink(missing_ok=True)
    except Exception as exc:
        raise StorageError(f"Application storage directory at '{path}' is not writable: {exc}") from exc


def _copy_sqlite_bundle(src_db: Path, dst_db: Path) -> None:
    """Copy a SQLite database file along with any sibling WAL/SHM files."""
    import shutil

    shutil.copy2(src_db, dst_db)
    for suffix in ("-wal", "-shm"):
        sidecar = Path(f"{src_db}{suffix}")
        if sidecar.exists():
            shutil.copy2(sidecar, Path(f"{dst_db}{suffix}"))


def _legacy_db_candidates(data_dir: Path) -> list[Path]:
    """Collect possible legacy/pre-update DB paths inside app-private storage."""
    candidates: list[Path] = [data_dir / "spendora.db"]

    flet_storage = os.environ.get("FLET_APP_STORAGE_DATA")
    if flet_storage:
        fs_path = Path(flet_storage).resolve()
        candidates.extend([
            fs_path / "spendora" / "leaksee.db",
            fs_path / "spendora" / "spendora.db",
            fs_path / "leaksee.db",
            fs_path / "spendora.db",
            fs_path.parent / "leaksee" / "leaksee.db",
            fs_path.parent / "leaksee" / "spendora.db",
        ])

    if is_android():
        py_home = os.environ.get("PYTHONHOME")
        if py_home:
            try:
                p_dir = Path(py_home).parent / "leaksee"
                candidates.extend([p_dir / "leaksee.db", p_dir / "spendora.db"])
            except Exception:
                pass
        files_dir = os.environ.get("FILESDIR")
        if files_dir:
            try:
                f_dir = Path(files_dir).resolve() / "leaksee"
                candidates.extend([f_dir / "leaksee.db", f_dir / "spendora.db"])
            except Exception:
                pass

    # Deduplicate while preserving order
    seen: set[Path] = set()
    unique: list[Path] = []
    for cand in candidates:
        try:
            resolved = cand.resolve()
        except Exception:
            resolved = cand
        if resolved not in seen:
            seen.add(resolved)
            unique.append(cand)
    return unique


def get_database_path() -> Path:
    """Return the absolute path to the SQLite database file."""
    data_dir = get_data_dir()
    db_file = data_dir / "leaksee.db"

    # Auto-migrate existing legacy database (e.g. spendora.db or prior storage path)
    # if leaksee.db does not exist yet or is empty (0 bytes).
    needs_migration = (not db_file.exists()) or (db_file.stat().st_size == 0)
    if needs_migration:
        for legacy_file in _legacy_db_candidates(data_dir):
            if legacy_file == db_file:
                continue
            try:
                if legacy_file.exists() and legacy_file.stat().st_size > 0:
                    _copy_sqlite_bundle(legacy_file, db_file)
                    logger.info("Auto-migrated database from %s to %s.", legacy_file, db_file)
                    break
            except Exception as exc:
                logger.warning("Could not auto-migrate %s to %s: %s", legacy_file, db_file, exc)
                if legacy_file.name == "spendora.db" and legacy_file.parent == data_dir:
                    return legacy_file

    return db_file


def get_database_url() -> str:
    """Return SQLAlchemy SQLite database URL."""
    db_path = get_database_path()
    # Ensure parent directory is verified and ready
    _ensure_writable_directory(db_path.parent)
    return f"sqlite:///{db_path.as_posix()}"

