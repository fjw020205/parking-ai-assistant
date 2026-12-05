"""卡 2 验收：对话、会话历史、多轮指代、模型降级。"""

from __future__ import annotations

import asyncio
from types import SimpleNamespace

from app import llm
from app.orchestrator import FALLBACK_TEXT, MODEL_TIMEOUT_TEXT


def _chat(client, message: str, session_id: str | None = None) -> dict:
    payload = {"message": message}
    if session_id:
        payload["session_id"] = session_id
    resp = client.post("/api/chat", json=payload)
    assert resp.status_code == 200, resp.text
    return resp.json()


def test_chat_requires_login(client):
    resp = client.post("/api/chat", json={"message": "你好"})
    assert resp.status_code == 401


def test_empty_message_rejected(authed_client):
    resp = authed_client.post("/api/chat", json={"message": "   "})
    assert resp.status_code == 400
    assert "请输入" in resp.json()["detail"]


def test_overlong_message_rejected(authed_client):
    resp = authed_client.post("/api/chat", json={"message": "字" * 2001})
    assert resp.status_code == 400
    assert "2000" in resp.json()["detail"]


def test_message_roundtrip_and_history(authed_client):
    data = _chat(authed_client, "你好")
    assert data["session_id"]
    assert "智慧停车" in data["reply"]
    assert data["meta"]["type"] == "help"

    items = authed_client.get(f"/api/sessions/{data['session_id']}/messages").json()["items"]
    assert [item["role"] for item in items] == ["user", "assistant"]
    assert items[0]["content"] == "你好"


def test_session_list_title_and_new_session(authed_client):
    data = _chat(authed_client, "中央广场停车场怎么收费")
    sessions = authed_client.get("/api/sessions").json()["items"]
    assert sessions[0]["id"] == data["session_id"]
    assert sessions[0]["title"] == "中央广场停车场怎么收费"[:20]
    assert sessions[0]["message_count"] == 2

    created = authed_client.post("/api/sessions").json()
    assert created["title"] == "新会话"
    assert authed_client.get("/api/sessions").json()["items"][0]["id"] == created["id"]


def test_fee_question_has_source_and_rate(authed_client):
    data = _chat(authed_client, "中央广场停车场怎么收费")
    assert data["meta"]["type"] == "kb"
    assert "8" in data["reply"]
    assert "出处" in data["reply"]
    sources = data["meta"]["sources"]
    assert sources and sources[0]["title"] == "停车收费标准"
    assert "8 元" in sources[0]["snippet"]


def test_multi_turn_pronoun_uses_last_lot(authed_client):
    first = _chat(authed_client, "中央广场停车场怎么收费")
    second = _chat(authed_client, "那它多少钱", first["session_id"])
    assert second["meta"]["type"] == "kb"
    assert "8" in second["reply"]
    assert "中央广场" in second["reply"]


def test_fee_question_without_lot_asks_clarification(authed_client):
    data = _chat(authed_client, "怎么收费")
    assert data["meta"]["type"] == "clarification"
    assert "哪个停车场" in data["reply"]


def test_unknown_question_uses_fallback(authed_client):
    data = _chat(authed_client, "今天天气怎么样")
    assert data["meta"]["type"] == "fallback"
    assert data["reply"] == FALLBACK_TEXT


def test_refund_question_matches_kb(authed_client):
    data = _chat(authed_client, "退款一般多久到账")
    assert data["meta"]["type"] == "kb"
    assert "3 个工作日" in data["reply"]


def test_demo_mode_visible(authed_client):
    health = authed_client.get("/api/health").json()
    assert health["demo_mode"] is True
    data = _chat(authed_client, "滨江公园停车场怎么收费")
    assert data["meta"].get("demo") is True
    assert "5" in data["reply"]


class _SlowProvider:
    is_mock = True

    async def answer(self, question, hits, demo_note: str = "") -> str:
        await asyncio.sleep(0.2)
        return "不应返回"


def test_model_timeout_returns_friendly_message(authed_client, monkeypatch):
    monkeypatch.setattr(llm, "get_provider", lambda: _SlowProvider())
    monkeypatch.setattr(llm, "settings", SimpleNamespace(llm_timeout=0.01))
    data = _chat(authed_client, "中央广场停车场怎么收费")
    assert data["reply"] == MODEL_TIMEOUT_TEXT
    assert data["meta"]["type"] == "error"
    assert "Traceback" not in data["reply"]


class _FakeResponse:
    def raise_for_status(self) -> None:
        return None

    def json(self) -> dict:
        return {"choices": [{"message": {"content": "回答"}}]}


def test_openai_provider_reuses_http_client(monkeypatch):
    """真实模型调用复用同一个客户端，避免每次重建 SSL 上下文阻塞事件循环。"""
    created: list[dict] = []

    class _FakeClient:
        def __init__(self, **kwargs):
            created.append(kwargs)

        async def post(self, url, json=None, headers=None):
            return _FakeResponse()

    monkeypatch.setattr(llm.httpx, "AsyncClient", _FakeClient)
    monkeypatch.setattr(llm, "_client", None)

    provider = llm.OpenAIProvider()
    hits = [SimpleNamespace(title="停车收费标准", content="每小时 8 元")]
    assert asyncio.run(provider.answer("中央广场怎么收费", hits)) == "回答"
    assert asyncio.run(provider.answer("中央广场怎么收费", hits)) == "回答"
    assert len(created) == 1
