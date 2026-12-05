"""对话编排：意图路由、多轮指代、RAG、工具调用、工单与降级。"""

from __future__ import annotations

import json

from app import audit, db, llm, mcp_client, rag, tickets
from app.config import settings
from app.lots import lot_names_text, match_lots

FALLBACK_TEXT = (
    "抱歉，我在知识库中没有找到足够依据，无法回答这个问题。"
    "建议您查看官方文件，或联系人工客服（400-800-1234）确认。"
)
GREETING_TEXT = (
    "您好，我是智慧停车 AI 助手，可以帮您：\n"
    "· 查询收费标准、退费流程等内部文档\n"
    "· 查询停车场实时空位和当日营收\n"
    "· 受理乱收费、道闸故障、车牌识别错误投诉\n"
    "直接输入问题即可，也可以点击麦克风语音输入。"
)
TOOL_ERROR_TEXT = "停车数据服务暂时不可用，请稍后重试。"
MODEL_TIMEOUT_TEXT = "模型响应超时，请稍后重试。"
MODEL_ERROR_TEXT = "模型服务暂时不可用，请稍后重试。"

GREETINGS = {"你好", "您好", "在吗", "在么", "hi", "hello", "help", "帮助", "你是谁", "能做什么"}
TICKET_HINTS = (
    "投诉", "举报", "报修", "工单", "乱收费", "多扣", "重复扣费", "乱扣",
    "道闸坏", "道闸故障", "抬不了杆", "出不去", "进不来", "识别错", "车牌识别错误",
    "栏杆坏",
)
PROCESS_HINTS = ("怎么处理", "如何处理", "处理流程", "流程", "规范", "手册", "制度", "规定", "如何")
REVENUE_HINTS = ("营收", "营业额", "收入", "流水", "赚了多少", "进账")
REVENUE_EXCLUDE = ("退费", "退款", "发票")
AVAILABILITY_HINTS = ("空位", "空余", "剩余车位", "车位还有", "几个车位", "多少车位", "有没有车位", "有空车位")
AVAILABILITY_EXCLUDE = ("收费", "价格", "预约", "月卡", "怎么停", "发票")
FEE_HINTS = ("收费", "多少钱", "价格", "费用", "标准", "费率", "计费", "免费", "封顶", "怎么算")


def _has_any(text: str, words: tuple[str, ...]) -> bool:
    return any(word in text for word in words)


async def _last_lot(session_id: str) -> str:
    row = await db.aquery_one("SELECT last_lot FROM session_context WHERE session_id = ?", (session_id,))
    return row["last_lot"] if row and row["last_lot"] else ""


async def _save_lot(session_id: str, lots: list[str]) -> None:
    """只在提到唯一停车场时记住上下文；同时提到多个时清空，避免猜错。"""
    if len(lots) == 1:
        await db.aexecute(
            "INSERT INTO session_context(session_id, last_lot, updated_at) VALUES (?, ?, ?) "
            "ON CONFLICT(session_id) DO UPDATE SET last_lot = excluded.last_lot, updated_at = excluded.updated_at",
            (session_id, lots[0], db.now_str()),
        )
    elif len(lots) > 1:
        await db.aexecute(
            "INSERT INTO session_context(session_id, last_lot, updated_at) VALUES (?, NULL, ?) "
            "ON CONFLICT(session_id) DO UPDATE SET last_lot = NULL, updated_at = excluded.updated_at",
            (session_id, db.now_str()),
        )


def _is_greeting(text: str) -> bool:
    lowered = text.lower().strip(" ?？!！。")
    return lowered in GREETINGS or (len(lowered) <= 4 and lowered.startswith(("你好", "您好")))


def _is_ticket(text: str) -> bool:
    return _has_any(text, TICKET_HINTS) and not _has_any(text, PROCESS_HINTS)


def _is_revenue(text: str) -> bool:
    return _has_any(text, REVENUE_HINTS) and not _has_any(text, REVENUE_EXCLUDE)


def _is_availability(text: str) -> bool:
    return _has_any(text, AVAILABILITY_HINTS) and not _has_any(text, AVAILABILITY_EXCLUDE)


def _is_fee(text: str) -> bool:
    return _has_any(text, FEE_HINTS)


def _has_pronoun(text: str) -> bool:
    return _has_any(text, ("它", "他", "这个", "那个", "该", "这家", "那家"))


async def _save_message(session_id: str, role: str, content: str, meta: dict | None) -> dict:
    now = db.now_str()
    message_id = await db.aexecute(
        "INSERT INTO messages(session_id, role, content, meta_json, created_at) VALUES (?, ?, ?, ?, ?)",
        (session_id, role, content, json.dumps(meta, ensure_ascii=False) if meta else None, now),
    )
    return {"id": message_id, "role": role, "content": content, "meta": meta or {}, "created_at": now}


async def _finish(session_id: str, reply: str, meta: dict) -> dict:
    message = await _save_message(session_id, "assistant", reply, meta)
    await db.aexecute("UPDATE sessions SET updated_at = ? WHERE id = ?", (db.now_str(), session_id))
    return {"session_id": session_id, "reply": reply, "meta": meta, "message": message}


async def _handle_ticket(session_id: str, text: str) -> dict:
    ticket = await tickets.acreate_ticket(session_id, text)
    if ticket["duplicate"]:
        reply = f"您这条投诉已经受理过了，工单号 {ticket['ticket_no']}，无需重复提交。"
    else:
        extra = "（该投诉暂无法自动分类，已标记待人工处理）" if ticket["needs_human"] else ""
        reply = (
            f"已为您生成工单 {ticket['ticket_no']}，类型：{ticket['category']}，"
            f"状态：{ticket['status']}{extra}。我们会尽快处理，请保留工单号。"
        )
    return await _finish(session_id, reply, {"type": "ticket", "ticket": ticket})


async def _handle_availability(session_id: str, text: str, lots: list[str]) -> dict:
    lot = lots[0] if lots else ""
    if not lot and _has_pronoun(text):
        lot = await _last_lot(session_id)
    if not lot:
        return await _finish(
            session_id,
            f"请问您想查询哪个停车场的空位？目前支持：{lot_names_text()}。",
            {"type": "clarification"},
        )

    result = await mcp_client.call_tool("get_available_spots", {"lot_name": lot})
    await audit.arecord(session_id, "get_available_spots", {"lot_name": lot}, result.status, result.latency_ms)
    if not result.ok:
        return await _finish(session_id, TOOL_ERROR_TEXT, {"type": "error", "tool": "get_available_spots"})

    data = result.data
    reply = (
        f"{data.get('lot_name', lot)}当前空余 {data.get('available', 0)} 个车位"
        f"（共 {data.get('total', 0)} 个），数据时间：{data.get('updated_at', '未知')}。"
    )
    return await _finish(
        session_id,
        reply,
        {"type": "tool", "tool": "get_available_spots", "data": data},
    )


async def _handle_revenue(session_id: str) -> dict:
    result = await mcp_client.call_tool("get_daily_revenue", {})
    await audit.arecord(session_id, "get_daily_revenue", {}, result.status, result.latency_ms)
    if not result.ok:
        return await _finish(session_id, TOOL_ERROR_TEXT, {"type": "error", "tool": "get_daily_revenue"})

    data = result.data
    try:
        change = float(data.get("change_pct", 0))
        revenue = float(data.get("total_revenue", 0))
    except (TypeError, ValueError):
        change, revenue = 0.0, 0.0
    reply = (
        f"今日（{data.get('date', '')}）营收简报：总营收 {revenue:.2f} 元，"
        f"共 {data.get('orders', 0)} 笔订单，较昨日 {change:+.1f}%。"
        "以上为模拟数据，仅供参考。"
    )
    return await _finish(
        session_id,
        reply,
        {"type": "tool", "tool": "get_daily_revenue", "data": data},
    )


async def _handle_knowledge(session_id: str, text: str, lots: list[str], fee_question: bool) -> dict:
    lot = lots[0] if lots else ""
    if not lot and fee_question:
        if _has_pronoun(text):
            lot = await _last_lot(session_id)
        if not lot:
            return await _finish(
                session_id,
                f"请问您问的是哪个停车场？目前支持：{lot_names_text()}。",
                {"type": "clarification"},
            )

    query = f"{lot} {text}" if lot and lot not in text else text
    hits = await rag.retrieve_async(query)
    if not hits:
        return await _finish(session_id, FALLBACK_TEXT, {"type": "fallback"})

    try:
        answer = await llm.answer_with_timeout(query, hits)
    except TimeoutError:
        return await _finish(session_id, MODEL_TIMEOUT_TEXT, {"type": "error", "tool": "llm"})
    except Exception:
        return await _finish(session_id, MODEL_ERROR_TEXT, {"type": "error", "tool": "llm"})

    sources = [
        {
            "doc_id": hit.doc_id,
            "title": hit.title,
            "filename": hit.filename,
            "snippet": hit.content[:180],
        }
        for hit in hits
    ]
    best = sources[0]
    reply = f"{answer}\n\n出处：《{best['title']}》（{best['filename']}）"
    return await _finish(
        session_id,
        reply,
        {"type": "kb", "sources": sources, "demo": settings.demo_mode},
    )


async def handle_message(session_id: str, text: str) -> dict:
    session = await db.aquery_one("SELECT * FROM sessions WHERE id = ?", (session_id,))
    if session is None:
        raise ValueError("会话不存在")

    if session["title"] == "新会话":
        count = await db.aquery_one("SELECT COUNT(*) AS c FROM messages WHERE session_id = ?", (session_id,))
        if count and int(count["c"]) == 0:
            await db.aexecute(
                "UPDATE sessions SET title = ?, updated_at = ? WHERE id = ?",
                (text[:20], db.now_str(), session_id),
            )

    await _save_message(session_id, "user", text, None)
    await db.aexecute("UPDATE sessions SET updated_at = ? WHERE id = ?", (db.now_str(), session_id))

    lots = match_lots(text)
    await _save_lot(session_id, lots)

    if _is_greeting(text):
        return await _finish(session_id, GREETING_TEXT, {"type": "help"})
    if _is_ticket(text):
        return await _handle_ticket(session_id, text)
    if _is_revenue(text):
        return await _handle_revenue(session_id)
    if _is_availability(text):
        return await _handle_availability(session_id, text, lots)

    fee_question = _is_fee(text)
    if fee_question and _has_any(text, PROCESS_HINTS + ("退费", "退款", "发票", "月卡")):
        fee_question = False
    return await _handle_knowledge(session_id, text, lots, fee_question)


def parse_meta(raw: str | None) -> dict:
    if not raw:
        return {}
    try:
        value = json.loads(raw)
        return value if isinstance(value, dict) else {}
    except json.JSONDecodeError:
        return {}
