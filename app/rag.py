"""中文检索：jieba + BM25 与本地向量混合，结果带文档出处。"""

from __future__ import annotations

import asyncio
import logging
import math
import re
import threading
from collections import Counter
from dataclasses import dataclass

import jieba

from app import db, embedder
from app.config import settings

logger = logging.getLogger("parking.rag")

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
RRF_K = 60
CANDIDATE_LIMIT = 20

_lock = threading.Lock()
_index: list[dict] = []
_vectors: list[list[float]] = []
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


def _normalize(vector: list[float]) -> list[float]:
    norm = math.sqrt(sum(value * value for value in vector)) or 1.0
    return [value / norm for value in vector]


def rebuild_index() -> None:
    """从数据库全量重建 BM25 与向量索引。"""
    global _index, _vectors, _df, _avg_len, _doc_count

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

    vectors: list[list[float]] = []
    if items and settings.embedding_enabled:
        raw_vectors = embedder.embed_documents([item["content"] for item in items])
        if raw_vectors and len(raw_vectors) == len(items):
            vectors = [_normalize(vector) for vector in raw_vectors]
        elif raw_vectors is not None:
            logger.warning("向量数量与分块不一致，本次仅使用 BM25")

    with _lock:
        _index = items
        _vectors = vectors
        _df = df
        _avg_len = (total_len / len(items)) if items else 0.0
        _doc_count = len(items)


def _bm25_rank(
    query_tokens: list[str],
    items: list[dict],
    df: Counter,
    avg_len: float,
    doc_count: int,
) -> list[tuple[float, set[str], int]]:
    scored: list[tuple[float, set[str], int]] = []
    for index, item in enumerate(items):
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
            scored.append((score, matched, index))
    scored.sort(key=lambda entry: entry[0], reverse=True)
    return scored


def _vector_rank(query: str, vectors: list[list[float]]) -> list[tuple[float, int]]:
    query_vector = embedder.embed_query(query)
    if not query_vector:
        return []
    normalized = _normalize(query_vector)
    scored = [
        (sum(left * right for left, right in zip(normalized, vector)), index)
        for index, vector in enumerate(vectors)
    ]
    scored = [entry for entry in scored if entry[0] >= settings.embedding_min_score]
    scored.sort(key=lambda entry: entry[0], reverse=True)
    return scored[:CANDIDATE_LIMIT]


def _to_hits(items: list[dict], ranked: list[tuple[float, int]]) -> list[Hit]:
    return [
        Hit(
            doc_id=items[index]["doc_id"],
            chunk_id=items[index]["chunk_id"],
            title=items[index]["title"],
            filename=items[index]["filename"],
            content=items[index]["content"],
            score=round(score, 3),
        )
        for score, index in ranked
    ]


def retrieve(query: str, top_k: int = 3) -> list[Hit]:
    """BM25 与向量混合检索；相关性不足时返回空列表，由调用方走兜底话术。"""
    if not query.strip():
        return []
    query_tokens = tokenize(query)
    with _lock:
        items = list(_index)
        vectors = list(_vectors)
        df = Counter(_df)
        avg_len = _avg_len
        doc_count = max(1, _doc_count)

    if not items:
        return []

    bm25_ranked = _bm25_rank(query_tokens, items, df, avg_len, doc_count) if query_tokens else []
    bm25_confident = bool(bm25_ranked) and (
        bm25_ranked[0][0] >= MIN_SCORE or len(bm25_ranked[0][1]) >= 2
    )
    vector_ranked = _vector_rank(query, vectors) if vectors else []

    if not bm25_confident and not vector_ranked:
        return []

    if not vector_ranked:
        return _to_hits(items, [(score, index) for score, _matched, index in bm25_ranked[:top_k]])

    fused: dict[int, float] = {}
    for rank, (_score, index) in enumerate(vector_ranked):
        fused[index] = fused.get(index, 0.0) + 1.0 / (RRF_K + rank + 1)
    if bm25_confident:
        for rank, (_score, _matched, index) in enumerate(bm25_ranked[:CANDIDATE_LIMIT]):
            fused[index] = fused.get(index, 0.0) + 1.0 / (RRF_K + rank + 1)

    ranked = [
        (score, index)
        for index, score in sorted(fused.items(), key=lambda entry: entry[1], reverse=True)[:top_k]
    ]
    return _to_hits(items, ranked)


async def retrieve_async(query: str, top_k: int = 3) -> list[Hit]:
    """在线程池执行检索，避免向量编码阻塞事件循环。"""
    return await asyncio.to_thread(retrieve, query, top_k)


async def rebuild_index_async() -> None:
    """在线程池重建索引，避免上传文档时阻塞其他请求。"""
    await asyncio.to_thread(rebuild_index)
