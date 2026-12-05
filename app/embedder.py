"""本地向量模型封装：fastembed + ONNX，不可用时自动退回 BM25。"""

from __future__ import annotations

import logging
import threading

from app.config import settings

logger = logging.getLogger("parking.embedding")

_lock = threading.Lock()
_model = None
_unavailable = False


def _load_model():
    global _model, _unavailable
    if _model is not None:
        return _model
    if _unavailable or not settings.embedding_enabled:
        return None
    with _lock:
        if _model is None and not _unavailable:
            try:
                from fastembed import TextEmbedding

                logger.info("加载向量模型 %s", settings.embedding_model)
                _model = TextEmbedding(model_name=settings.embedding_model)
            except Exception:
                logger.exception("向量模型加载失败，检索退化为 BM25")
                _unavailable = True
    return _model


def embed_documents(texts: list[str]) -> list[list[float]] | None:
    """批量编码；模型不可用或编码失败时返回 None。"""
    global _unavailable
    if not texts:
        return []
    model = _load_model()
    if model is None:
        return None
    try:
        return [[float(value) for value in vector] for vector in model.embed(texts)]
    except Exception:
        logger.exception("文本向量化失败，检索退化为 BM25")
        _unavailable = True
        return None


def embed_query(text: str) -> list[float] | None:
    vectors = embed_documents([text])
    return vectors[0] if vectors else None
