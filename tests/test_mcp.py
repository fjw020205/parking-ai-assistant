"""卡 5 验收：MCP 工具、超时/失败降级、审计。"""

from __future__ import annotations

import asyncio

from app import mcp_client
from app.orchestrator import TOOL_ERROR_TEXT
from parking_assistant import PARKING_LOTS, get_available_spots, get_daily_revenue


def test_available_spots_tool_matches_mock_data():
    data = get_available_spots("中央广场")
    lot = next(item for item in PARKING_LOTS if item["name"] == "中央广场停车场")
    assert data["lot_name"] == "中央广场停车场"
    assert data["available"] == lot["available"]
    assert data["total"] == lot["total"]
    assert data["simulated"] is True
    assert data["updated_at"]


def test_unknown_lot_raises():
    try:
        get_available_spots("不存在的停车场")
    except ValueError as exc:
        assert "未找到停车场" in str(exc)
    else:  # pragma: no cover
        raise AssertionError("应当抛出 ValueError")


def test_daily_revenue_tool_marks_simulated():
    data = get_daily_revenue()
    assert data["simulated"] is True
    assert data["total_revenue"] > 0
    assert data["orders"] > 0
    assert data["date"]


def test_tool_unavailable_returns_friendly_message(authed_client):
    chat = authed_client.post("/api/chat", json={"message": "中央广场还有多少空位"}).json()
    assert chat["meta"]["type"] == "error"
    assert chat["reply"] == TOOL_ERROR_TEXT
    assert "Traceback" not in chat["reply"]
    assert "127.0.0.1" not in chat["reply"]


def test_tool_failure_is_audited(authed_client):
    authed_client.post("/api/chat", json={"message": "中央广场还有多少空位"})
    audit = authed_client.get("/api/audit").json()["items"]
    assert audit
    entry = audit[0]
    assert entry["tool"] == "get_available_spots"
    assert entry["status"] in {"error", "timeout"}
    assert entry["latency_ms"] >= 0
    assert entry["args"].get("lot_name") == "中央广场停车场"


def test_audit_limit_validation(authed_client):
    assert authed_client.get("/api/audit?limit=9999").status_code == 200
    assert authed_client.get("/api/audit?limit=0").status_code == 422


def test_tool_success_path_replaces_error(authed_client, monkeypatch):
    """反向验证：把工具改成成功返回后，页面必须给出数据而不是降级提示。"""

    async def fake_call(name, args, timeout=None):
        return mcp_client.ToolResult(
            True,
            {"lot_name": "中央广场停车场", "total": 200, "available": 48,
             "updated_at": "2026-12-05 10:00:00", "simulated": True},
            "ok",
            12,
        )

    monkeypatch.setattr(mcp_client, "call_tool", fake_call)
    chat = authed_client.post("/api/chat", json={"message": "中央广场还有多少空位"}).json()
    assert chat["meta"]["type"] == "tool"
    assert "48" in chat["reply"]
    assert "数据时间" in chat["reply"]


def test_client_timeout_returns_timeout_status(monkeypatch):
    class SlowClient:
        def __init__(self, url):
            self.url = url

        async def __aenter__(self):
            return self

        async def __aexit__(self, exc_type, exc, tb):
            return False

        async def call_tool(self, name, args):
            await asyncio.sleep(0.5)
            return {"ok": True}

    monkeypatch.setattr(mcp_client, "Client", SlowClient)
    result = asyncio.run(mcp_client.call_tool("get_available_spots", {"lot_name": "中央广场"}, timeout=0.05))
    assert result.ok is False
    assert result.status == "timeout"
    assert result.latency_ms >= 0

