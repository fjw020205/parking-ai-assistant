"""工具调用审计：所有 MCP 调用（成功、失败、超时）都落库。"""

from __future__ import annotations

import asyncio
import json

from fastapi import APIRouter, Query

from app import auth, db

router = APIRouter()


def record(session_id: str | None, tool: str, args: dict, status: str, latency_ms: int) -> None:
    db.execute(
        "INSERT INTO audit_log(session_id, tool, args_json, status, latency_ms, created_at) "
        "VALUES (?, ?, ?, ?, ?, ?)",
        (session_id, tool, json.dumps(args, ensure_ascii=False)[:500], status, int(latency_ms), db.now_str()),
    )


async def arecord(session_id: str | None, tool: str, args: dict, status: str, latency_ms: int) -> None:
    """异步审计写入：落库放到工作线程，避免阻塞事件循环。"""
    await asyncio.to_thread(record, session_id, tool, args, status, latency_ms)


def recent(limit: int = 200) -> list[dict]:
    rows = db.query_all(
        "SELECT id, session_id, tool, args_json, status, latency_ms, created_at "
        "FROM audit_log ORDER BY id DESC LIMIT ?",
        (max(1, min(limit, 500)),),
    )
    items = []
    for row in rows:
        try:
            args = json.loads(row["args_json"]) if row["args_json"] else {}
        except json.JSONDecodeError:
            args = {"raw": row["args_json"]}
        items.append({
            "id": row["id"],
            "session_id": row["session_id"],
            "tool": row["tool"],
            "args": args,
            "status": row["status"],
            "latency_ms": row["latency_ms"],
            "created_at": row["created_at"],
        })
    return items


@router.get("/api/audit")
def api_audit(_: auth.authed, limit: int = Query(200, ge=1)):
    return {"items": recent(limit)}
