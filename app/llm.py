"""模型 Provider：默认 Mock（演示模式），可切换 OpenAI 兼容接口。"""

from __future__ import annotations

import asyncio
import re

import httpx

from app.config import settings
from app.lots import LOT_NAMES
from app.rag import Hit


class MockProvider:
    """不依赖外部模型：从检索片段中抽取结论 + 原文。"""

    name = "mock"
    is_mock = True

    async def answer(self, question: str, hits: list[Hit], demo_note: str = "") -> str:
        best = hits[0]
        content = best.content.strip()
        heading = content.splitlines()[0].lstrip("# ").strip() if content.startswith("#") else best.title
        body = "\n".join(content.splitlines()[1:]).strip() if content.startswith("#") else content

        lot = next((name for name in LOT_NAMES if name in question), "")
        rate_match = re.search(r"每小时\s*(\d+(?:\.\d+)?)\s*元", body)
        prefix = ""
        if lot and rate_match and any(word in question for word in ("收费", "多少钱", "价格", "费用", "标准")):
            prefix = f"{lot}的收费标准为每小时 {rate_match.group(1)} 元，不足一小时按一小时计算。"

        snippet = body[:220].strip()
        if prefix:
            return f"{prefix}\n\n知识库原文：{snippet}"
        return f"根据《{heading}》的内容：\n{snippet}"


_client: httpx.AsyncClient | None = None


def _get_client() -> httpx.AsyncClient:
    """复用同一个 HTTP 客户端：每次新建会同步重建 SSL 上下文，阻塞事件循环。"""
    global _client
    if _client is None:
        _client = httpx.AsyncClient(timeout=settings.llm_timeout)
    return _client


class OpenAIProvider:
    """OpenAI 兼容的 Chat Completions 接口。"""

    name = "openai"
    is_mock = False

    async def answer(self, question: str, hits: list[Hit], demo_note: str = "") -> str:
        context = "\n\n".join(f"【{hit.title}】\n{hit.content}" for hit in hits)
        system = (
            "你是智慧停车运营助手。只能依据用户提供的资料回答，资料没有覆盖时明确说不知道，"
            "不得编造收费规则或制度。回答使用简体中文，简洁准确。"
        )
        payload = {
            "model": settings.llm_model,
            "temperature": 0.2,
            "messages": [
                {"role": "system", "content": system},
                {"role": "user", "content": f"问题：{question}\n\n资料：\n{context}"},
            ],
        }
        headers = {"Authorization": f"Bearer {settings.llm_api_key}"}
        resp = await _get_client().post(
            f"{settings.llm_base_url}/chat/completions", json=payload, headers=headers
        )
        resp.raise_for_status()
        data = resp.json()
        return data["choices"][0]["message"]["content"].strip()


def get_provider():
    if settings.demo_mode:
        return MockProvider()
    return OpenAIProvider()


async def answer_with_timeout(question: str, hits: list[Hit]) -> str:
    provider = get_provider()
    return await asyncio.wait_for(provider.answer(question, hits), timeout=settings.llm_timeout)
