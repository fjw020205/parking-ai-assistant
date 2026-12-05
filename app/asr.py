"""语音转写：腾讯云一句话识别（SentenceRecognition），手写 TC3 签名，不引入 SDK。"""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import logging
from datetime import UTC, datetime

import httpx

from app.config import settings

logger = logging.getLogger("parking.asr")

HOST = "asr.tencentcloudapi.com"
SERVICE = "asr"
VERSION = "2019-06-14"
ACTION = "SentenceRecognition"
MAX_AUDIO_BYTES = 2 * 1024 * 1024
CONTENT_TYPE = "application/json; charset=utf-8"


class AsrError(Exception):
    """语音转写失败，message 可直接展示给用户。"""


def _hmac(key: bytes, msg: str) -> bytes:
    return hmac.new(key, msg.encode("utf-8"), hashlib.sha256).digest()


def build_headers(secret_id: str, secret_key: str, payload: str, timestamp: int, region: str) -> dict[str, str]:
    """按腾讯云 TC3-HMAC-SHA256 规范生成请求头。"""
    date = datetime.fromtimestamp(timestamp, tz=UTC).strftime("%Y-%m-%d")
    canonical_headers = f"content-type:{CONTENT_TYPE}\nhost:{HOST}\n"
    signed_headers = "content-type;host"
    hashed_payload = hashlib.sha256(payload.encode("utf-8")).hexdigest()
    canonical_request = (
        f"POST\n/\n\n{canonical_headers}\n{signed_headers}\n{hashed_payload}"
    )
    scope = f"{date}/{SERVICE}/tc3_request"
    string_to_sign = (
        "TC3-HMAC-SHA256\n"
        f"{timestamp}\n"
        f"{scope}\n"
        f"{hashlib.sha256(canonical_request.encode('utf-8')).hexdigest()}"
    )
    secret_date = _hmac(("TC3" + secret_key).encode("utf-8"), date)
    secret_service = _hmac(secret_date, SERVICE)
    secret_signing = _hmac(secret_service, "tc3_request")
    signature = hmac.new(secret_signing, string_to_sign.encode("utf-8"), hashlib.sha256).hexdigest()
    return {
        "Authorization": (
            f"TC3-HMAC-SHA256 Credential={secret_id}/{scope}, "
            f"SignedHeaders={signed_headers}, Signature={signature}"
        ),
        "Content-Type": CONTENT_TYPE,
        "Host": HOST,
        "X-TC-Action": ACTION,
        "X-TC-Timestamp": str(timestamp),
        "X-TC-Version": VERSION,
        "X-TC-Region": region,
    }


async def _call(wav_bytes: bytes) -> dict:
    """调用腾讯云「一句话识别」，返回 Response 字典（含 Error 时由调用方处理）。"""
    data_b64 = base64.b64encode(wav_bytes).decode("ascii")
    body = {
        "ProjectId": 0,
        "SubServiceType": 2,
        "EngSerViceType": "16k_zh",
        "SourceType": 1,
        "VoiceFormat": "wav",
        "Data": data_b64,
        "DataLen": len(wav_bytes),
        "FilterDirty": 1,
        "FilterModal": 1,
        "ConvertNumMode": 1,
    }
    payload = json.dumps(body, ensure_ascii=False, separators=(",", ":"))
    timestamp = int(datetime.now(tz=UTC).timestamp())
    headers = build_headers(
        settings.asr_secret_id, settings.asr_secret_key, payload, timestamp, settings.asr_region
    )
    async with httpx.AsyncClient(timeout=settings.asr_timeout) as client:
        resp = await client.post(f"https://{HOST}", content=payload.encode("utf-8"), headers=headers)
    resp.raise_for_status()
    return resp.json().get("Response", {})


async def transcribe(wav_bytes: bytes) -> str:
    """把 16k 单声道 WAV 转成文字；失败抛 AsrError。"""
    if not settings.asr_enabled:
        raise AsrError("语音识别未配置")
    if not wav_bytes:
        raise AsrError("没有录到声音，请重试或改用文字输入")
    if len(wav_bytes) > MAX_AUDIO_BYTES:
        raise AsrError("录音太长，请控制在 30 秒内")

    try:
        response = await _call(wav_bytes)
    except httpx.HTTPError as exc:
        logger.warning("ASR 请求失败: %s", exc)
        raise AsrError("语音识别服务暂时不可用，请改用文字输入") from exc
    except ValueError as exc:
        logger.warning("ASR 响应解析失败: %s", exc)
        raise AsrError("语音识别服务返回异常，请改用文字输入") from exc

    error = response.get("Error") or {}
    if error:
        logger.warning("ASR 返回错误: %s %s", error.get("Code"), error.get("Message"))
        code = str(error.get("Code", ""))
        if "AuthFailure" in code:
            raise AsrError("语音识别鉴权失败，请检查密钥配置")
        if "LimitExceeded" in code:
            raise AsrError("录音太长或请求过于频繁，请稍后重试")
        raise AsrError("语音识别服务暂时不可用，请改用文字输入")

    return str(response.get("Result", "")).strip()
