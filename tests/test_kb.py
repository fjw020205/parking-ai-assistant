"""卡 4 验收：知识库上传、列表、删除、格式与大小校验。"""

from __future__ import annotations

from app.orchestrator import FALLBACK_TEXT


def test_list_seed_docs(authed_client):
    items = authed_client.get("/api/kb/docs").json()["items"]
    assert len(items) >= 5
    assert all(item["chunks"] > 0 for item in items)
    assert any(item["filename"] == "01-停车收费标准.md" for item in items)


def test_upload_makes_content_searchable(authed_client):
    content = "# 夜班值守说明\n\n夜班值守电话是 8888-6666，异常抬杆请联系值班班长。".encode("utf-8")
    resp = authed_client.post(
        "/api/kb/docs",
        files={"file": ("夜班值守说明.md", content, "text/markdown")},
    )
    assert resp.status_code == 200, resp.text
    doc = resp.json()
    assert doc["filename"] == "夜班值守说明.md"
    assert doc["chunks"] >= 1

    chat = authed_client.post("/api/chat", json={"message": "夜班值守电话是多少"}).json()
    assert chat["meta"]["type"] == "kb"
    assert "8888-6666" in chat["reply"]
    assert any("夜班值守说明" in item["title"] for item in chat["meta"]["sources"])


def test_reject_non_text_file(authed_client):
    resp = authed_client.post(
        "/api/kb/docs",
        files={"file": ("说明.pdf", b"%PDF-1.4 fake", "application/pdf")},
    )
    assert resp.status_code == 400
    assert "md" in resp.json()["detail"] or "txt" in resp.json()["detail"]


def test_empty_file_rejected(authed_client):
    resp = authed_client.post(
        "/api/kb/docs",
        files={"file": ("空.md", b"   ", "text/markdown")},
    )
    assert resp.status_code == 400


def test_delete_removes_from_search(authed_client):
    content = "# 临时公告\n\n临时公告编号 QWER-9527，仅用于删除测试。".encode("utf-8")
    doc = authed_client.post(
        "/api/kb/docs",
        files={"file": ("临时公告.md", content, "text/markdown")},
    ).json()

    chat = authed_client.post("/api/chat", json={"message": "临时公告编号是多少"}).json()
    assert "QWER-9527" in chat["reply"]

    deleted = authed_client.delete(f"/api/kb/docs/{doc['id']}")
    assert deleted.status_code == 200

    chat = authed_client.post("/api/chat", json={"message": "临时公告编号是多少"}).json()
    assert chat["reply"] == FALLBACK_TEXT


def test_delete_missing_doc_returns_404(authed_client):
    assert authed_client.delete("/api/kb/docs/999999").status_code == 404
