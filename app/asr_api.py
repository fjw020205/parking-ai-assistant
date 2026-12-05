"""语音转写接口：前端直接上传 WAV 二进制（8k 单声道），返回识别文字与耗时。"""

from __future__ import annotations

import logging
import time

from fastapi import APIRouter, HTTPException, Request

from app import asr, auth
from app.config import settings

router = APIRouter()
logger = logging.getLogger("parking.asr")


@router.post("/api/asr")
async def transcribe_audio(request: Request, _: auth.authed):
    if not settings.asr_enabled:
        raise HTTPException(status_code=503, detail="语音识别未配置，请改用文字输入")
    received_at = time.perf_counter()
    raw = await request.body()
    upload_ms = int((time.perf_counter() - received_at) * 1000)
    if not raw:
        raise HTTPException(status_code=400, detail="没有录到声音，请重试或改用文字输入")
    if len(raw) > asr.MAX_AUDIO_BYTES:
        raise HTTPException(status_code=400, detail="录音太长，请控制在 30 秒内")

    started = time.perf_counter()
    try:
        text = await asr.transcribe(raw)
    except asr.AsrError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc
    elapsed_ms = int((time.perf_counter() - started) * 1000)
    logger.info(
        "ASR 转写完成 %d 字节，上传接收 %d ms，服务端转写 %d ms",
        len(raw), upload_ms, elapsed_ms,
    )
    return {"text": text, "elapsed_ms": elapsed_ms, "upload_ms": upload_ms}

