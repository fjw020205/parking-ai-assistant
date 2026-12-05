"""卡 11 验收：数据层异步包装在工作线程执行，不阻塞事件循环。"""

from __future__ import annotations

import asyncio
import threading
import time

from app import db


def test_async_execute_runs_in_worker_thread(monkeypatch):
    seen: dict[str, int] = {}
    real_execute = db.execute

    def spy(sql, params=()):
        seen["thread"] = threading.get_ident()
        return real_execute(sql, params)

    monkeypatch.setattr(db, "execute", spy)
    asyncio.run(db.aexecute("INSERT OR REPLACE INTO meta(key, value) VALUES ('t1', 'v1')"))
    assert seen["thread"] != threading.get_ident()


def test_async_query_loop_stays_responsive_while_db_is_slow(client, monkeypatch):
    real_connect = db._connect

    def slow_connect():
        time.sleep(0.2)
        return real_connect()

    monkeypatch.setattr(db, "_connect", slow_connect)
    ticks = {"n": 0}

    async def ticker():
        while True:
            ticks["n"] += 1
            await asyncio.sleep(0.01)

    async def main():
        task = asyncio.create_task(ticker())
        try:
            row = await db.aquery_one("SELECT 1 AS ok")
            return row["ok"]
        finally:
            task.cancel()

    started = time.perf_counter()
    value = asyncio.run(main())
    elapsed = time.perf_counter() - started
    assert value == 1
    assert elapsed >= 0.18, "慢查询必须真的发生，否则用例无效"
    assert ticks["n"] >= 5, f"事件循环被阻塞，只推进了 {ticks['n']} 次"


def test_async_query_results_match_sync(client):
    db.execute("INSERT INTO meta(key, value) VALUES ('t2', 'v2')")

    async def main():
        one = await db.aquery_one("SELECT value FROM meta WHERE key = 't2'")
        all_rows = await db.aquery_all("SELECT key FROM meta ORDER BY key")
        return one["value"], [row["key"] for row in all_rows]

    value, keys = asyncio.run(main())
    assert value == db.query_one("SELECT value FROM meta WHERE key = 't2'")["value"]
    assert keys == [row["key"] for row in db.query_all("SELECT key FROM meta ORDER BY key")]
