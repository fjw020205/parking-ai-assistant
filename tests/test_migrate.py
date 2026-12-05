"""卡 12 验收：数据库迁移的版本标记、执行、幂等与备份。"""

from __future__ import annotations

import pytest

from app import db, migrations


@pytest.fixture(autouse=True)
def _clean_tables():
    """迁移用例会建表，结束后清掉，避免影响其他用例。"""
    yield
    db.execute("DROP TABLE IF EXISTS demo")
    db.execute("DROP TABLE IF EXISTS half_done")
    db.execute("PRAGMA user_version=1")


def test_fresh_database_is_at_latest_version(client):
    assert migrations.current_version() == migrations.LATEST_VERSION
    assert migrations.pending() == []
    assert migrations.status()["pending"] == []


def test_apply_runs_pending_migration_and_backs_up(client, monkeypatch):
    fake = migrations.Migration(2, "add_demo_table", ("CREATE TABLE demo(id INTEGER PRIMARY KEY)",))
    monkeypatch.setattr(migrations, "MIGRATIONS", migrations.MIGRATIONS + (fake,))
    monkeypatch.setattr(migrations, "LATEST_VERSION", 2)

    db.execute("PRAGMA user_version=1")
    backups_before = len(list(db.settings.backup_dir.glob("migrate-*.db")))

    result = migrations.apply(backup=True)

    assert result["applied"] == [2]
    assert result["current"] == 2
    assert result["backup"] is not None
    assert len(list(db.settings.backup_dir.glob("migrate-*.db"))) == backups_before + 1
    assert db.query_one("SELECT name FROM sqlite_master WHERE type='table' AND name='demo'") is not None


def test_apply_is_idempotent(client, monkeypatch):
    fake = migrations.Migration(2, "add_demo_table", ("CREATE TABLE demo(id INTEGER PRIMARY KEY)",))
    monkeypatch.setattr(migrations, "MIGRATIONS", migrations.MIGRATIONS + (fake,))
    monkeypatch.setattr(migrations, "LATEST_VERSION", 2)
    db.execute("PRAGMA user_version=1")

    first = migrations.apply(backup=False)
    second = migrations.apply(backup=True)

    assert first["applied"] == [2]
    assert second["applied"] == []
    assert second["backup"] is None
    assert migrations.current_version() == 2


def test_failed_migration_rolls_back(client, monkeypatch):
    fake = migrations.Migration(
        2,
        "broken",
        (
            "CREATE TABLE half_done(id INTEGER PRIMARY KEY)",
            "ALTER TABLE not_exists ADD COLUMN boom TEXT",
        ),
    )
    monkeypatch.setattr(migrations, "MIGRATIONS", migrations.MIGRATIONS + (fake,))
    monkeypatch.setattr(migrations, "LATEST_VERSION", 2)
    db.execute("PRAGMA user_version=1")

    try:
        migrations.apply(backup=False)
        raised = False
    except Exception:
        raised = True

    assert raised, "坏迁移必须抛错，否则版本号会被错误推进"
    assert migrations.current_version() == 1
    assert db.query_one("SELECT name FROM sqlite_master WHERE type='table' AND name='half_done'") is None
