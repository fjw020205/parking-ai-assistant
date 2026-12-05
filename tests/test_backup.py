"""卡 7 验收：备份生成、保留 7 份、间隔内跳过。"""

from __future__ import annotations

import sqlite3

from app import backup


def test_backup_created_on_startup(client):
    files = backup.list_backups()
    assert files, "启动后应生成至少一份备份"
    newest = files[-1]
    conn = sqlite3.connect(str(newest))
    try:
        tables = {row[0] for row in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    finally:
        conn.close()
    assert {"tickets", "messages", "kb_docs"} <= tables


def test_backup_retention_keeps_seven(authed_client):
    for _ in range(10):
        backup.run_backup_if_due(force=True)
    files = backup.list_backups()
    assert len(files) == 7


def test_backup_skips_within_interval(authed_client):
    backup.run_backup_if_due(force=True)
    before = len(backup.list_backups())
    assert backup.run_backup_if_due(force=False) is None
    assert len(backup.list_backups()) == before
