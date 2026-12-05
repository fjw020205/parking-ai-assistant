"""语音转写：鉴权、参数校验、成功与失败分支（腾讯云调用打桩），以及腾讯云签名格式。"""

from __future__ import annotations

import asyncio
from types import SimpleNamespace

import pytest

from app import asr, asr_api

WAV = {"Content-Type": "audio/wav"}


def _fake_settings(enabled: bool = True) -> SimpleNamespace:
    return SimpleNamespace(
        asr_enabled=enabled,
        asr_secret_id="AKIDtest",
        asr_secret_key="secret",
        asr_region="ap-shanghai",
        asr_timeout=5.0,
    )


def test_asr_requires_login(client):
    resp = client.post("/api/asr", content=b"wav", headers=WAV)
    assert resp.status_code == 401


def test_asr_disabled_returns_503(authed_client, monkeypatch):
    monkeypatch.setattr(asr_api, "settings", _fake_settings(enabled=False))
    resp = authed_client.post("/api/asr", content=b"wav", headers=WAV)
    assert resp.status_code == 503
    assert "未配置" in resp.json()["detail"]


def test_asr_rejects_empty_audio(authed_client, monkeypatch):
    monkeypatch.setattr(asr_api, "settings", _fake_settings())
    resp = authed_client.post("/api/asr", content=b"", headers=WAV)
    assert resp.status_code == 400


def test_asr_rejects_oversize_audio(authed_client, monkeypatch):
    monkeypatch.setattr(asr_api, "settings", _fake_settings())
    resp = authed_client.post(
        "/api/asr", content=b"0" * (asr.MAX_AUDIO_BYTES + 10), headers=WAV
    )
    assert resp.status_code == 400
    assert "太长" in resp.json()["detail"]


def test_asr_success_returns_text(authed_client, monkeypatch):
    monkeypatch.setattr(asr_api, "settings", _fake_settings())

    async def fake_transcribe(raw: bytes) -> str:
        assert raw == b"fake-wav"
        return "中央广场停车场还有多少空位"

    monkeypatch.setattr(asr, "transcribe", fake_transcribe)
    resp = authed_client.post("/api/asr", content=b"fake-wav", headers=WAV)
    assert resp.status_code == 200
    body = resp.json()
    assert body["text"] == "中央广场停车场还有多少空位"
    assert isinstance(body["elapsed_ms"], int)


def test_asr_upstream_error_returns_friendly_detail(authed_client, monkeypatch):
    monkeypatch.setattr(asr_api, "settings", _fake_settings())

    async def fake_transcribe(raw: bytes) -> str:
        raise asr.AsrError("语音识别服务暂时不可用，请改用文字输入")

    monkeypatch.setattr(asr, "transcribe", fake_transcribe)
    resp = authed_client.post("/api/asr", content=b"fake-wav", headers=WAV)
    assert resp.status_code == 502
    assert "改用文字" in resp.json()["detail"]


def test_transcribe_without_config_raises(monkeypatch):
    monkeypatch.setattr(asr, "settings", _fake_settings(enabled=False))
    with pytest.raises(asr.AsrError):
        asyncio.run(asr.transcribe(b"fake-wav"))


def test_build_headers_matches_tc3_format():
    # 2026-12-06 00:00:00 UTC
    headers = asr.build_headers("AKIDtest", "secret", '{"a":1}', 1796515200, "ap-shanghai")
    auth_header = headers["Authorization"]
    assert auth_header.startswith(
        "TC3-HMAC-SHA256 Credential=AKIDtest/2026-12-06/asr/tc3_request, "
        "SignedHeaders=content-type;host, Signature="
    )
    assert len(auth_header.rsplit("Signature=", 1)[1]) == 64
    assert headers["X-TC-Action"] == "SentenceRecognition"
    assert headers["X-TC-Version"] == "2019-06-14"
