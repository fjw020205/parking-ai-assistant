"""语音转写接口：前端上传 base64 WAV，返回识别文字。"""

from __future__ import annotations

import base64
import binascii

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from app import asr, auth
from app.config import settings

router = APIRouter()


class AsrBody(BaseModel):
    audio: str = ""
    format: str = "wav"


@router.post("/api/asr")
async def transcribe_audio(body: AsrBody, _: auth.authed):
    if not settings.asr_enabled:
        raise HTTPException(status_code=503, detail="语音识别未配置，请改用文字输入")
    if body.format.lower() != "wav":
        raise HTTPException(status_code=400, detail="仅支持 wav 格式的录音")
    try:
        raw = base64.b64decode(body.audio, validate=True)
    except (binascii.Error, ValueError) as exc:
        raise HTTPException(status_code=400, detail="录音数据不完整，请重试") from exc
    if not raw:
        raise HTTPException(status_code=400, detail="没有录到声音，请重试或改用文字输入")
    if len(raw) > asr.MAX_AUDIO_BYTES:
        raise HTTPException(status_code=400, detail="录音太长，请控制在 30 秒内")

    try:
        text = await asr.transcribe(raw)
    except asr.AsrError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc
    return {"text": text}
