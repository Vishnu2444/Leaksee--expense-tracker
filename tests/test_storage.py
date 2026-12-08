"""
Tests for Spendora persistent storage abstraction and database initialization.
"""

import os
from pathlib import Path
from unittest.mock import patch
import pytest

from utils.storage import (
    get_data_dir,
    get_database_path,
    get_database_url,
    is_android,
    StorageError,
    _ensure_writable_directory,
)
from database.database import init_db, DatabaseCorruptionError, _ensure_schema_migrations


def test_legacy_db_migrates_without_losing_data(tmp_path):
    """Ensure existing data from legacy spendora.db or FLET_APP_STORAGE_DATA survives APK updates."""
    import sqlite3

    flet_storage = tmp_path / "app_support_data"
    legacy_dir = flet_storage / "spendora"
    legacy_dir.mkdir(parents=True, exist_ok=True)
    legacy_db = legacy_dir / "spendora.db"

    with sqlite3.connect(str(legacy_db)) as conn:
        conn.execute("CREATE TABLE sample_keep (id INTEGER PRIMARY KEY, label TEXT)")
        conn.execute("INSERT INTO sample_keep (id, label) VALUES (1, 'old-user-data')")
        conn.commit()

    with patch.dict(os.environ, {"FLET_APP_STORAGE_DATA": str(flet_storage), "LEAKSEE_DATA_DIR": "", "SPENDORA_DATA_DIR": ""}):
        migrated_path = get_database_path()
        assert migrated_path == legacy_dir / "leaksee.db"
        assert migrated_path.exists()
        with sqlite3.connect(str(migrated_path)) as conn:
            row = conn.execute("SELECT label FROM sample_keep WHERE id=1").fetchone()
            assert row == ("old-user-data",)

    # Also verify migration when target leaksee/ dir already exists empty
    flet_storage2 = tmp_path / "app_support_data_2"
    (flet_storage2 / "leaksee").mkdir(parents=True, exist_ok=True)
    (flet_storage2 / "spendora").mkdir(parents=True, exist_ok=True)
    with sqlite3.connect(str(flet_storage2 / "spendora" / "spendora.db")) as conn:
        conn.execute("CREATE TABLE sample_keep (id INTEGER PRIMARY KEY, label TEXT)")
        conn.execute("INSERT INTO sample_keep (id, label) VALUES (1, 'old-user-data-2')")
        conn.commit()

    with patch.dict(os.environ, {"FLET_APP_STORAGE_DATA": str(flet_storage2), "LEAKSEE_DATA_DIR": "", "SPENDORA_DATA_DIR": ""}):
        migrated_path2 = get_database_path()
        assert migrated_path2 == flet_storage2 / "leaksee" / "leaksee.db"
        with sqlite3.connect(str(migrated_path2)) as conn:
            row = conn.execute("SELECT label FROM sample_keep WHERE id=1").fetchone()
            assert row == ("old-user-data-2",)


def test_schema_migration_preserves_existing_rows(tmp_path):
    """Ensure _ensure_schema_migrations adds missing columns without wiping existing data."""
    from sqlalchemy import create_engine, text
    from database.models import Base

    db_file = tmp_path / "old_schema.db"
    engine = create_engine(f"sqlite:///{db_file}", connect_args={"check_same_thread": False})
    with engine.begin() as conn:
        # Simulate an older schema version of users missing 'profession_custom' and 'fixed_expenses_paise'
        conn.execute(text(
            "CREATE TABLE users ("
            "id INTEGER PRIMARY KEY AUTOINCREMENT, "
            "name VARCHAR(100) NOT NULL, "
            "profession VARCHAR(100) NOT NULL, "
            "monthly_income_paise INTEGER, "
            "currency VARCHAR(3) NOT NULL DEFAULT 'INR', "
            "is_onboarding_complete BOOLEAN NOT NULL DEFAULT 0, "
            "created_at DATETIME NOT NULL, "
            "updated_at DATETIME NOT NULL)"
        ))
        conn.execute(text(
            "INSERT INTO users (name, profession, monthly_income_paise, currency, is_onboarding_complete, created_at, updated_at) "
            "VALUES ('Vishnu', 'Developer', 5000000, 'INR', 1, '2026-01-01 00:00:00', '2026-01-01 00:00:00')"
        ))

    Base.metadata.create_all(engine)
    _ensure_schema_migrations(engine)

    with engine.connect() as conn:
        row = conn.execute(text("SELECT name, profession, profession_custom FROM users WHERE id=1")).fetchone()
        assert row == ("Vishnu", "Developer", None)
    engine.dispose()


def test_storage_default_resolution():
    data_dir = get_data_dir()
    assert isinstance(data_dir, Path)
    assert data_dir.exists()
    assert data_dir.is_dir()

    db_path = get_database_path()
    assert db_path.name in ("leaksee.db", "spendora.db")
    assert db_path.parent == data_dir

    db_url = get_database_url()
    assert db_url.startswith("sqlite:///")


def test_storage_override_via_env(tmp_path):
    custom_dir = tmp_path / "custom_leaksee_data"
    with patch.dict(os.environ, {"LEAKSEE_DATA_DIR": str(custom_dir)}):
        resolved = get_data_dir()
        assert resolved == custom_dir
        assert resolved.exists()

        db_path = get_database_path()
        assert db_path == custom_dir / "leaksee.db"

    # Backward compatibility with SPENDORA_DATA_DIR
    custom_legacy = tmp_path / "custom_legacy_data"
    with patch.dict(os.environ, {"SPENDORA_DATA_DIR": str(custom_legacy), "LEAKSEE_DATA_DIR": ""}):
        resolved = get_data_dir()
        assert resolved == custom_legacy
        assert resolved.exists()


def test_android_environment_detection():
    # Without Android env vars
    with patch.dict(os.environ, {}, clear=True):
        assert not is_android()

    # With ANDROID_ROOT
    with patch.dict(os.environ, {"ANDROID_ROOT": "/system"}):
        assert is_android()

    # With ANDROID_DATA
    with patch.dict(os.environ, {"ANDROID_DATA": "/data"}):
        assert is_android()


def test_non_writable_directory_raises_storage_error(tmp_path):
    readonly_dir = tmp_path / "readonly_test"
    readonly_dir.mkdir(parents=True, exist_ok=True)

    # Mock open/write failure on probe
    with patch("pathlib.Path.write_text", side_effect=PermissionError("Permission denied")):
        with pytest.raises(StorageError, match="not writable"):
            _ensure_writable_directory(readonly_dir)


def test_init_db_idempotency():
    # Calling init_db multiple times should never raise an error
    init_db()
    init_db()
    init_db()
    assert get_database_path().exists()
