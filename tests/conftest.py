"""测试公共夹具：使用独立临时数据目录，避免污染本地演示数据。"""

from __future__ import annotations

import os
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

# 必须在导入 app 之前设置环境变量
_TEST_DATA = Path(tempfile.mkdtemp(prefix="parking_test_"))
os.environ["PARKING_DATA_DIR"] = str(_TEST_DATA)
os.environ["PARKING_ACCESS_CODE"] = "test-code"
os.environ["PARKING_LLM_PROVIDER"] = "mock"
os.environ["PARKING_EMBEDDING"] = "off"  # 单测不下载模型，混合检索用假向量单独验证
os.environ["PARKING_MCP_URL"] = "http://127.0.0.1:1/mcp"  # 默认不可达，测试按需打桩

import pytest
from fastapi.testclient import TestClient


@pytest.fixture()
def client():
    """启动完整应用（含 lifespan）。"""
    from app.main import app

    with TestClient(app) as test_client:
        yield test_client


@pytest.fixture(autouse=True)
def _clean_state(client):
    """每个用例前清空业务数据，保留知识库种子文档。"""
    from app import db

    for table in ("messages", "session_context", "sessions", "tickets", "audit_log", "login_guard"):
        db.execute(f"DELETE FROM {table}")
    yield


@pytest.fixture()
def authed_client(client):
    """已登录的客户端。"""
    resp = client.post("/api/login", json={"code": "test-code"})
    assert resp.status_code == 200, resp.text
    return client
