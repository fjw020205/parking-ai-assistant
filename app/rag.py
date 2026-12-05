"""中文检索：jieba 分词 + BM25，结果带文档出处。"""

from __future__ import annotations

import math
import re
import threading
from collections import Counter
from dataclasses import dataclass

import jieba

from app import db

STOPWORDS = {
    "的", "了", "吗", "呢", "是", "在", "有", "和", "与", "及", "或", "就", "都", "也",
    "我", "你", "他", "她", "它", "我们", "你们", "他们", "这", "那", "这个", "那个",
    "怎么", "如何", "什么", "多少", "哪些", "哪里", "请问", "一下", "可以", "能否",
    "今天", "现在", "目前", "还有", "一个", "以及", "关于", "需要", "想要", "帮我",
    "请", "嘛", "吧", "啊", "呀", "哦", "嗯",
}

TOKEN_RE = re.compile(r"[\u4e00-\u9fff]+|[a-zA-Z0-9]+")
SENTENCE_RE = re.compile(r"(?<=[。！？；])")
MIN_SCORE = 1.0
K1 = 1.5
B = 0.75

_lock = threading.Lock()
_index: list[dict] = []
_df: Counter = Counter()
_avg_len = 0.0
_doc_count = 1


@dataclass
class Hit:
    doc_id: int
    chunk_id: int
    title: str
    filename: str
    content: str
    score: float


def split_chunks(content: str, max_len: int = 360) -> list[str]:
    """按标题段落分块，过长的小节再按句子切分。"""
    sections: list[str] = []
    current: list[str] = []
    for block in re.split(r"\n\s*\n", content.strip()):
        block = block.strip()
        if not block:
            continue
        if block.startswith("#") and current:
            sections.append("\n\n".join(current))
            current = []
        current.append(block)
    if current:
        sections.append("\n\n".join(current))

    chunks: list[str] = []
    for section in sections:
        if len(section) <= max_len:
            chunks.append(section)
            continue
        heading = section.splitlines()[0] if section.startswith("#") else ""
        buffer = ""
        for sentence in SENTENCE_RE.split(section):
            if not sentence:
                continue
            if buffer and len(buffer) + len(sentence) > max_len:
                chunks.append(buffer.strip())
                buffer = f"{heading}\n{sentence}" if heading else sentence
            else:
                buffer += sentence
        if buffer.strip():
            chunks.append(buffer.strip())
    return chunks or [content.strip()]


def tokenize(text: str) -> list[str]:
    tokens: list[str] = []
    for match in TOKEN_RE.finditer(text):
        raw = match.group(0)
        if "\u4e00" <= raw[0] <= "\u9fff":
            tokens.extend(
                word for word in jieba.lcut(raw)
                if word.strip() and word not in STOPWORDS and len(word) > 1
            )
        else:
            tokens.append(raw.lower())
    return tokens


def rebuild_index() -> None:
    """从数据库全量重建 BM25 索引。"""
    global _index, _df, _avg_len, _doc_count

    rows = db.query_all(
        "SELECT c.id AS chunk_id, c.doc_id, c.content, d.title, d.filename "
        "FROM kb_chunks c JOIN kb_docs d ON d.id = c.doc_id ORDER BY c.id"
    )
    items: list[dict] = []
    df: Counter = Counter()
    total_len = 0
    for row in rows:
        tokens = tokenize(row["content"])
        if not tokens:
            continue
        tf = Counter(tokens)
        items.append({
            "chunk_id": int(row["chunk_id"]),
            "doc_id": int(row["doc_id"]),
            "title": row["title"],
            "filename": row["filename"],
            "content": row["content"],
            "tokens": tokens,
            "tf": tf,
            "length": len(tokens),
        })
        for term in tf:
            df[term] += 1
        total_len += len(tokens)

    with _lock:
        _index = items
        _df = df
        _avg_len = (total_len / len(items)) if items else 0.0
        _doc_count = len(items)


def retrieve(query: str, top_k: int = 3) -> list[Hit]:
    """检索最相关片段；相关性不足时返回空列表，由调用方走兜底话术。"""
    query_tokens = tokenize(query)
    if not query_tokens:
        return []
    with _lock:
        items = list(_index)
        df = Counter(_df)
        avg_len = _avg_len
        doc_count = max(1, _doc_count)

    scored: list[tuple[float, set[str], dict]] = []
    for item in items:
        score = 0.0
        matched: set[str] = set()
        for term in query_tokens:
            freq = item["tf"].get(term, 0)
            if not freq:
                continue
            matched.add(term)
            idf = math.log(1 + (doc_count - df[term] + 0.5) / (df[term] + 0.5))
            denom = freq + K1 * (1 - B + B * item["length"] / (avg_len or 1))
            score += idf * (freq * (K1 + 1)) / denom
        if score > 0:
            scored.append((score, matched, item))

    scored.sort(key=lambda entry: entry[0], reverse=True)
    top = scored[:top_k]
    if not top:
        return []
    best_score, best_matched, _ = top[0]
    if best_score < MIN_SCORE and len(best_matched) < 2:
        return []
    return [
        Hit(
            doc_id=item["doc_id"],
            chunk_id=item["chunk_id"],
            title=item["title"],
            filename=item["filename"],
            content=item["content"],
            score=round(score, 3),
        )
        for score, _matched, item in top
    ]
