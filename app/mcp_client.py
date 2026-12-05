"""MCP 客户端：连接停车助手 MCP 服务，统一超时与错误降级。"""

from __future__ import annotations

import asyncio
import json
import time
from dataclasses import dataclass, field

from fastmcp import Client

from app.config import settings


@dataclass
class ToolResult:
    ok: bool
    data: dict = field(default_factory=dict)
    status: str = "ok"  # ok / error / timeout
    latency_ms: int = 0
    error: str = ""


def _extract(result) -> dict:
    """兼容 fastmcp 不同版本的返回结构。"""
    data = getattr(result, "data", None)
    if isinstance(data, dict):
        return data
    structured = getattr(result, "structured_content", None)
    if isinstance(structured, dict):
        if len(structured) == 1 and isinstance(next(iter(structured.values())), dict):
            return next(iter(structured.values()))
        return structured
    content = getattr(result, "content", None) or []
    text = "".join(getattr(item, "text", "") for item in content).strip()
    if text.startswith(("{", "[")):
        try:
            parsed = json.loads(text)
            if isinstance(parsed, dict):
                return parsed
            return {"items": parsed}
        except json.JSONDecodeError:
            pass
    return {"text": text}


async def call_tool(name: str, args: dict, timeout: float | None = None) -> ToolResult:
    start = time.perf_counter()
    limit = timeout if timeout is not None else settings.mcp_timeout
    try:
        async with asyncio.timeout(limit):
            async with Client(settings.mcp_url) as client:
                result = await client.call_tool(name, args)
        latency = int((time.perf_counter() - start) * 1000)
        is_error = bool(getattr(result, "is_error", False) or getattr(result, "isError", False))
        if is_error:
            content = getattr(result, "content", None) or []
            message = "".join(getattr(item, "text", "") for item in content) or "工具返回错误"
            return ToolResult(False, {}, "error", latency, message[:300])
        return ToolResult(True, _extract(result), "ok", latency)
    except TimeoutError:
        return ToolResult(False, {}, "timeout", int((time.perf_counter() - start) * 1000), "工具调用超时")
    except Exception as exc:  # 连接失败、服务未启动等都走降级
        return ToolResult(False, {}, "error", int((time.perf_counter() - start) * 1000), str(exc)[:300])
