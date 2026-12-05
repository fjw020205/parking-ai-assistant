"""SQLite 数据层：WAL 模式、单连接即用即关，写操作串行由 busy_timeout 兜底。"""

from __future__ import annotations

import asyncio
import sqlite3
from collections.abc import Iterable
from contextlib import contextmanager
from datetime import datetime
from typing import Any

from app.config import settings

SCHEMA = """
CREATE TABLE IF NOT EXISTS meta (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS sessions (
    id TEXT PRIMARY KEY,
    title TEXT NOT NULL DEFAULT '新会话',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS messages (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    session_id TEXT NOT NULL,
    role TEXT NOT NULL,
    content TEXT NOT NULL,
    meta_json TEXT,
    created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_messages_session ON messages(session_id, id);

CREATE TABLE IF NOT EXISTS tickets (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    ticket_no TEXT NOT NULL UNIQUE,
    session_id TEXT,
    category TEXT NOT NULL,
    summary TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT '待处理',
    needs_human INTEGER NOT NULL DEFAULT 0,
    dedup_key TEXT,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_tickets_created ON tickets(created_at DESC);
CREATE INDEX IF NOT EXISTS idx_tickets_dedup ON tickets(session_id, dedup_key, created_at);

CREATE TABLE IF NOT EXISTS audit_log (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    session_id TEXT,
    tool TEXT NOT NULL,
    args_json TEXT,
    status TEXT NOT NULL,
    latency_ms INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_audit_created ON audit_log(created_at DESC);

CREATE TABLE IF NOT EXISTS kb_docs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    filename TEXT NOT NULL,
    title TEXT NOT NULL,
    content TEXT NOT NULL,
    size INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS kb_chunks (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    doc_id INTEGER NOT NULL,
    seq INTEGER NOT NULL,
    content TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_chunks_doc ON kb_chunks(doc_id);

CREATE TABLE IF NOT EXISTS session_context (
    session_id TEXT PRIMARY KEY,
    last_lot TEXT,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS login_guard (
    key TEXT PRIMARY KEY,
    failures INTEGER NOT NULL DEFAULT 0,
    locked_until REAL NOT NULL DEFAULT 0
);
"""


def now_str() -> str:
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S.%f")[:-3]


def _connect() -> sqlite3.Connection:
    settings.db_path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(settings.db_path), timeout=5.0)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA busy_timeout=5000")
    conn.execute("PRAGMA foreign_keys=ON")
    return conn


@contextmanager
def get_conn():
    conn = _connect()
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def init_db() -> None:
    settings.data_dir.mkdir(parents=True, exist_ok=True)
    settings.kb_dir.mkdir(parents=True, exist_ok=True)
    settings.backup_dir.mkdir(parents=True, exist_ok=True)
    with get_conn() as conn:
        # WAL 是持久化设置，初始化时执行一次即可；每次连接都执行会争抢排他锁
        conn.execute("PRAGMA journal_mode=WAL")
        conn.executescript(SCHEMA)
        # 全新库（或旧库）没有版本标记时，视为已具备当前完整表结构
        if int(conn.execute("PRAGMA user_version").fetchone()[0]) == 0:
            from app import migrations

            conn.execute(f"PRAGMA user_version={migrations.LATEST_VERSION}")


def execute(sql: str, params: Iterable[Any] = ()) -> int:
    with get_conn() as conn:
        cur = conn.execute(sql, tuple(params))
        return int(cur.lastrowid or 0)


def executemany(sql: str, rows: list[tuple]) -> None:
    with get_conn() as conn:
        conn.executemany(sql, rows)


def query_all(sql: str, params: Iterable[Any] = ()) -> list[sqlite3.Row]:
    with get_conn() as conn:
        return list(conn.execute(sql, tuple(params)).fetchall())


def query_one(sql: str, params: Iterable[Any] = ()) -> sqlite3.Row | None:
    with get_conn() as conn:
        return conn.execute(sql, tuple(params)).fetchone()


# 异步包装：SQLite 的 connect/commit/close 是同步阻塞的，放入工作线程避免卡住事件循环
async def aexecute(sql: str, params: Iterable[Any] = ()) -> int:
    return await asyncio.to_thread(execute, sql, params)


async def aexecutemany(sql: str, rows: list[tuple]) -> None:
    await asyncio.to_thread(executemany, sql, rows)


async def aquery_all(sql: str, params: Iterable[Any] = ()) -> list[sqlite3.Row]:
    return await asyncio.to_thread(query_all, sql, params)


async def aquery_one(sql: str, params: Iterable[Any] = ()) -> sqlite3.Row | None:
    return await asyncio.to_thread(query_one, sql, params)
