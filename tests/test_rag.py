"""卡 3 验收：分块、检索、出处、兜底阈值。"""

from __future__ import annotations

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
