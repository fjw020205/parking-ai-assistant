"""数据库备份：启动时与每 24 小时执行，保留最近 7 份。"""

from __future__ import annotations

import asyncio
import logging
import sqlite3
import time
from datetime import datetime
from pathlib import Path

from app import db
from app.config import settings

logger = logging.getLogger("parking.backup")


def list_backups() -> list[Path]:
    if not settings.backup_dir.exists():
        return []
    return sorted(settings.backup_dir.glob("parking-*.db"), key=lambda path: path.name)


def _set_meta(key: str, value: str) -> None:
    db.execute(
        "INSERT INTO meta(key, value) VALUES (?, ?) "
        "ON CONFLICT(key) DO UPDATE SET value = excluded.value",
        (key, value),
    )


def _prune(keep: int) -> None:
    files = list_backups()
    while len(files) > max(1, keep):
        oldest = files.pop(0)
        try:
            oldest.unlink()
        except OSError:
            logger.warning("旧备份删除失败：%s", oldest)


def run_backup_if_due(force: bool = False) -> Path | None:
    """按间隔生成备份；失败只记录告警，不影响对话。"""
    settings.backup_dir.mkdir(parents=True, exist_ok=True)
    backups = list_backups()
    interval_seconds = max(1, settings.backup_interval_hours) * 3600
    if not force and backups:
        latest = backups[-1].stat().st_mtime
        if time.time() - latest < interval_seconds:
            return None

    target = settings.backup_dir / f"parking-{datetime.now().strftime('%Y%m%d-%H%M%S-%f')}.db"
    source = None
    dest = None
    try:
        source = sqlite3.connect(str(settings.db_path))
        dest = sqlite3.connect(str(target))
        with dest:
            source.backup(dest)
    except Exception as exc:  # 备份失败不能影响正常对话
        logger.error("数据库备份失败：%s", exc)
        try:
            _set_meta("last_backup_error", f"{db.now_str()} {exc}")
        except Exception:
            logger.exception("备份失败信息写入失败")
        return None
    finally:
        if source is not None:
            source.close()
        if dest is not None:
            dest.close()

    _prune(settings.backup_keep)
    _set_meta("last_backup_at", db.now_str())
    logger.info("数据库备份完成：%s", target.name)
    return target


async def backup_loop() -> None:
    while True:
        await asyncio.sleep(3600)
        try:
            run_backup_if_due()
        except Exception:  # pragma: no cover - 定时任务兜底
            logger.exception("定时备份任务异常")
