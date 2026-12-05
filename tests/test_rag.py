"""卡 3 验收：分块、检索、出处、兜底阈值。"""

from __future__ import annotations

import asyncio
import threading

from app import rag


def test_retrieve_central_plaza_rate():
    hits = rag.retrieve("中央广场停车场怎么收费")
    assert hits
    best = hits[0]
    assert best.title == "停车收费标准"
    assert "8 元" in best.content
    assert "中央广场" in best.content


def test_retrieve_unrelated_returns_empty():
    assert rag.retrieve("今天天气怎么样") == []
    assert rag.retrieve("附近有什么好吃的") == []


def test_split_chunks_keeps_sections_separate():
    content = "# 总则\n\n第一段内容。\n\n## 收费\n中央广场每小时 8 元。\n\n## 退费\n三个工作日到账。"
    chunks = rag.split_chunks(content)
    assert len(chunks) >= 2
    assert any("8 元" in chunk for chunk in chunks)
    assert any("三个工作日" in chunk for chunk in chunks)


def test_long_section_is_split():
    content = "# 长文\n\n" + "这是一段用于测试分块的说明文字。" * 40
    chunks = rag.split_chunks(content, max_len=120)
    assert len(chunks) > 1
    assert all(len(chunk) <= 240 for chunk in chunks)


def test_vector_recall_for_colloquial_query(monkeypatch):
    """BM25 只命中“道闸”一个词时，向量仍能召回同义问法。"""
    rag.rebuild_index()
    target = next(
        index for index, item in enumerate(rag._index) if "道闸无法抬杆" in item["content"]
    )
    vectors = [[0.0, 1.0] for _ in rag._index]
    vectors[target] = [1.0, 0.0]
    monkeypatch.setattr(rag, "_vectors", vectors)
    monkeypatch.setattr(rag.embedder, "embed_query", lambda query: [1.0, 0.0])

    hits = rag.retrieve("道闸抬不了杆怎么办")

    assert hits
    assert "道闸" in hits[0].content


def test_vector_below_threshold_returns_empty(monkeypatch):
    """向量相似度低于阈值且 BM25 无命中时，仍走兜底。"""
    rag.rebuild_index()
    monkeypatch.setattr(rag, "_vectors", [[0.0, 1.0] for _ in rag._index])
    monkeypatch.setattr(rag.embedder, "embed_query", lambda query: [1.0, 0.0])

    assert rag.retrieve("今天天气怎么样") == []


def test_retrieve_async_runs_embedding_in_worker_thread(monkeypatch):
    """异步检索把向量编码放到工作线程，避免阻塞事件循环。"""
    rag.rebuild_index()
    target = next(
        index for index, item in enumerate(rag._index) if "道闸无法抬杆" in item["content"]
    )
    vectors = [[0.0, 1.0] for _ in rag._index]
    vectors[target] = [1.0, 0.0]
    monkeypatch.setattr(rag, "_vectors", vectors)
    threads: list[str] = []

    def fake_embed(query: str) -> list[float]:
        threads.append(threading.current_thread().name)
        return [1.0, 0.0]

    monkeypatch.setattr(rag.embedder, "embed_query", fake_embed)

    hits = asyncio.run(rag.retrieve_async("道闸抬不了杆怎么办"))

    assert hits
    assert "道闸" in hits[0].content
    assert threads
    assert threads[0] != threading.main_thread().name


def test_rebuild_index_async_runs_in_worker_thread(monkeypatch):
    rag.rebuild_index()
    threads: list[str] = []

    def fake_rebuild() -> None:
        threads.append(threading.current_thread().name)

    monkeypatch.setattr(rag, "rebuild_index", fake_rebuild)

    asyncio.run(rag.rebuild_index_async())

    assert threads
    assert threads[0] != threading.main_thread().name


def test_embedding_unavailable_falls_back_to_bm25(monkeypatch):
    """编码不可用时检索仍走 BM25。"""
    rag.rebuild_index()
    monkeypatch.setattr(rag, "_vectors", [[1.0, 0.0] for _ in rag._index])
    monkeypatch.setattr(rag.embedder, "embed_query", lambda query: None)

    hits = rag.retrieve("中央广场停车场怎么收费")

    assert hits
    assert hits[0].title == "停车收费标准"
