"""投诉工单：分类、防重复、列表分页筛选、状态流转。"""

from __future__ import annotations

import asyncio
import hashlib
import math
import re
import threading
import uuid
from datetime import datetime, timedelta

from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel

from app import auth, db

router = APIRouter()
_create_lock = threading.Lock()

CATEGORIES = ("乱收费", "道闸故障", "车牌识别错误", "其他")
STATUSES = ("待处理", "处理中", "已完结")
TRANSITIONS = {"待处理": "处理中", "处理中": "已完结"}
DUPLICATE_WINDOW = timedelta(minutes=10)

CATEGORY_RULES: list[tuple[str, tuple[str, ...]]] = [
    ("乱收费", ("乱收费", "多扣", "重复扣费", "乱扣", "多收", "收费不对", "费用不对", "扣错")),
    ("道闸故障", ("道闸", "闸机", "栏杆", "抬杆", "起落杆", "出不去", "进不来", "杆子")),
    ("车牌识别错误", ("车牌识别", "识别错", "识别不了", "车牌")),
]


def classify(text: str) -> tuple[str, bool]:
    """返回 (分类, 是否转人工)。规则按优先级匹配，无法判断归入其他。"""
    for category, patterns in CATEGORY_RULES:
        if any(pattern in text for pattern in patterns):
            return category, False
    return "其他", True


def _normalize(text: str) -> str:
    return re.sub(r"\s+", "", text).strip()


def _to_dict(row) -> dict:
    return {
        "id": row["id"],
        "ticket_no": row["ticket_no"],
        "session_id": row["session_id"],
        "category": row["category"],
        "summary": row["summary"],
        "status": row["status"],
        "needs_human": bool(row["needs_human"]),
        "created_at": row["created_at"],
        "updated_at": row["updated_at"],
    }


def create_ticket(session_id: str, text: str) -> dict:
    """创建工单；同一会话 10 分钟内相同内容返回原工单。"""
    normalized = _normalize(text)
    dedup_key = hashlib.sha1(normalized.encode("utf-8")).hexdigest()
    cutoff = (datetime.now() - DUPLICATE_WINDOW).strftime("%Y-%m-%d %H:%M:%S")

    with _create_lock:
        existing = db.query_one(
            "SELECT * FROM tickets WHERE session_id = ? AND dedup_key = ? AND created_at >= ? "
            "ORDER BY id DESC LIMIT 1",
            (session_id, dedup_key, cutoff),
        )
        if existing is not None:
            ticket = _to_dict(existing)
            ticket["duplicate"] = True
            return ticket

        category, needs_human = classify(text)
        summary = re.sub(r"\s+", " ", text).strip()[:60]
        ticket_no = f"TK{datetime.now().strftime('%Y%m%d')}{uuid.uuid4().hex[:4].upper()}"
        now = db.now_str()
        ticket_id = db.execute(
            "INSERT INTO tickets(ticket_no, session_id, category, summary, status, needs_human, "
            "dedup_key, created_at, updated_at) VALUES (?, ?, ?, ?, '待处理', ?, ?, ?, ?)",
            (ticket_no, session_id, category, summary, 1 if needs_human else 0, dedup_key, now, now),
        )
        row = db.query_one("SELECT * FROM tickets WHERE id = ?", (ticket_id,))
        ticket = _to_dict(row)
        ticket["duplicate"] = False
        return ticket


async def acreate_ticket(session_id: str, text: str) -> dict:
    """异步建单：查重与写入都在工作线程完成，避免阻塞事件循环。"""
    return await asyncio.to_thread(create_ticket, session_id, text)


def list_tickets(status: str | None = None, page: int = 1) -> dict:
    if status and status not in STATUSES:
        raise ValueError("状态筛选值不合法")
    page = max(1, int(page))
    page_size = 20
    where = "WHERE status = ?" if status else ""
    params: tuple = (status,) if status else ()
    total_row = db.query_one(f"SELECT COUNT(*) AS c FROM tickets {where}", params)
    total = int(total_row["c"]) if total_row else 0
    rows = db.query_all(
        f"SELECT * FROM tickets {where} ORDER BY created_at DESC, id DESC LIMIT ? OFFSET ?",
        params + (page_size, (page - 1) * page_size),
    )
    return {
        "items": [_to_dict(row) for row in rows],
        "total": total,
        "page": page,
        "page_size": page_size,
        "pages": max(1, math.ceil(total / page_size)),
        "status": status or "",
    }


def update_status(ticket_id: int, new_status: str) -> dict:
    row = db.query_one("SELECT * FROM tickets WHERE id = ?", (ticket_id,))
    if row is None:
        raise ValueError("工单不存在")
    if new_status not in STATUSES:
        raise ValueError("目标状态不合法")
    current = row["status"]
    if new_status == current:
        raise ValueError(f"工单已经是“{current}”状态")
    if TRANSITIONS.get(current) != new_status:
        raise ValueError(f"非法状态流转：{current} 不能变更为 {new_status}")
    db.execute(
        "UPDATE tickets SET status = ?, updated_at = ? WHERE id = ?",
        (new_status, db.now_str(), ticket_id),
    )
    updated = db.query_one("SELECT * FROM tickets WHERE id = ?", (ticket_id,))
    return _to_dict(updated)


class StatusBody(BaseModel):
    status: str = ""


@router.get("/api/tickets")
def api_list_tickets(_: auth.authed, status: str = Query(""), page: int = Query(1, ge=1)):
    try:
        return list_tickets(status or None, page)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.patch("/api/tickets/{ticket_id}/status")
def api_update_status(ticket_id: int, body: StatusBody, _: auth.authed):
    try:
        return update_status(ticket_id, body.status.strip())
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
