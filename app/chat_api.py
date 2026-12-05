"""对话与会话历史接口。"""

from __future__ import annotations

import uuid

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from app import auth, db, orchestrator
from app.config import settings

router = APIRouter()


class ChatBody(BaseModel):
    session_id: str | None = None
    message: str = ""


def _session_dict(row) -> dict:
    return {
        "id": row["id"],
        "title": row["title"],
        "created_at": row["created_at"],
        "updated_at": row["updated_at"],
        "message_count": int(row["message_count"]) if "message_count" in row.keys() else 0,
    }


@router.get("/api/sessions")
def list_sessions(_: auth.authed):
    rows = db.query_all(
        "SELECT s.id, s.title, s.created_at, s.updated_at, "
        "(SELECT COUNT(*) FROM messages m WHERE m.session_id = s.id) AS message_count "
        "FROM sessions s ORDER BY s.updated_at DESC, s.created_at DESC"
    )
    return {"items": [_session_dict(row) for row in rows]}


@router.post("/api/sessions")
def create_session(_: auth.authed):
    session_id = uuid.uuid4().hex
    now = db.now_str()
    db.execute(
        "INSERT INTO sessions(id, title, created_at, updated_at) VALUES (?, '新会话', ?, ?)",
        (session_id, now, now),
    )
    row = db.query_one("SELECT id, title, created_at, updated_at FROM sessions WHERE id = ?", (session_id,))
    return _session_dict(row)


@router.get("/api/sessions/{session_id}/messages")
def list_messages(session_id: str, _: auth.authed):
    session = db.query_one("SELECT id FROM sessions WHERE id = ?", (session_id,))
    if session is None:
        raise HTTPException(status_code=404, detail="会话不存在")
    rows = db.query_all(
        "SELECT id, role, content, meta_json, created_at FROM messages "
        "WHERE session_id = ? ORDER BY id ASC",
        (session_id,),
    )
    return {
        "session_id": session_id,
        "items": [
            {
                "id": row["id"],
                "role": row["role"],
                "content": row["content"],
                "meta": orchestrator.parse_meta(row["meta_json"]),
                "created_at": row["created_at"],
            }
            for row in rows
        ],
    }


@router.post("/api/chat")
async def chat(body: ChatBody, _: auth.authed):
    text = body.message.strip()
    if not text:
        raise HTTPException(status_code=400, detail="请输入消息内容")
    if len(text) > settings.max_message_len:
        raise HTTPException(status_code=400, detail=f"消息不能超过 {settings.max_message_len} 字")

    session_id = body.session_id
    if session_id:
        exists = await db.aquery_one("SELECT id FROM sessions WHERE id = ?", (session_id,))
        if exists is None:
            raise HTTPException(status_code=404, detail="会话不存在，请新建会话")
    else:
        session_id = uuid.uuid4().hex
        now = db.now_str()
        await db.aexecute(
            "INSERT INTO sessions(id, title, created_at, updated_at) VALUES (?, '新会话', ?, ?)",
            (session_id, now, now),
        )

    try:
        return await orchestrator.handle_message(session_id, text)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
