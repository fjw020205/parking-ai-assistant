"""数据库迁移：按 SQLite `PRAGMA user_version` 顺序执行，执行前自动备份。

新增表结构变更时，在 MIGRATIONS 末尾追加一条即可；已执行过的版本不会重复执行。
"""

from __future__ import annotations

import shutil
from dataclasses import dataclass
from datetime import datetime

from app import db
from app.config import settings


@dataclass(frozen=True)
class Migration:
    version: int
    name: str
    statements: tuple[str, ...] = ()


# 版本 1 是初始表结构，由 db.init_db() 的 SCHEMA 负责创建，这里只占位登记
MIGRATIONS: tuple[Migration, ...] = (
    Migration(1, "baseline"),
)
LATEST_VERSION = MIGRATIONS[-1].version


def current_version() -> int:
    row = db.query_one("PRAGMA user_version")
    return int(row[0]) if row else 0


def pending() -> list[Migration]:
    version = current_version()
    return [item for item in MIGRATIONS if item.version > version]


def status() -> dict:
    return {
        "current": current_version(),
        "latest": LATEST_VERSION,
        "pending": [item.version for item in pending()],
    }


def _backup() -> str | None:
    if not settings.db_path.exists():
        return None
    settings.backup_dir.mkdir(parents=True, exist_ok=True)
    target = settings.backup_dir / f"migrate-{datetime.now():%Y%m%d-%H%M%S-%f}.db"
    shutil.copy2(settings.db_path, target)
    return str(target)


def apply(backup: bool = True) -> dict:
    """执行所有待应用迁移；失败时整批回滚，版本号不变。"""
    db.init_db()
    todo = pending()
    if not todo:
        return {"applied": [], "current": current_version(), "backup": None}

    backup_path = _backup() if backup else None
    # Python sqlite3 默认不会为 DDL 开启事务，这里显式 BEGIN，保证失败时整批回滚
    conn = db._connect()
    try:
        conn.execute("BEGIN IMMEDIATE")
        for item in todo:
            for statement in item.statements:
                conn.execute(statement)
            conn.execute(f"PRAGMA user_version={item.version}")
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()

    return {
        "applied": [item.version for item in todo],
        "current": current_version(),
        "backup": backup_path,
    }
