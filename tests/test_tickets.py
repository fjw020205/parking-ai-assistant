"""卡 6 验收：工单分类、防重复、列表分页筛选、状态流转。"""

from __future__ import annotations

from app import tickets


def _chat(client, message: str, session_id: str | None = None) -> dict:
    payload = {"message": message}
    if session_id:
        payload["session_id"] = session_id
    resp = client.post("/api/chat", json=payload)
    assert resp.status_code == 200, resp.text
    return resp.json()


def test_classify_three_categories_and_other():
    assert tickets.classify("道闸坏了车出不去")[0] == "道闸故障"
    assert tickets.classify("车牌识别错误，进不了场")[0] == "车牌识别错误"
    assert tickets.classify("这个停车场多扣了我的钱")[0] == "乱收费"
    category, needs_human = tickets.classify("你们服务态度不好")
    assert category == "其他"
    assert needs_human is True


def test_complaint_creates_ticket_card(authed_client):
    data = _chat(authed_client, "道闸坏了车出不去")
    assert data["meta"]["type"] == "ticket"
    ticket = data["meta"]["ticket"]
    assert ticket["category"] == "道闸故障"
    assert ticket["status"] == "待处理"
    assert ticket["ticket_no"].startswith("TK")
    assert ticket["duplicate"] is False
    assert ticket["ticket_no"] in data["reply"]


def test_duplicate_complaint_returns_original_ticket(authed_client):
    first = _chat(authed_client, "道闸坏了车出不去")
    second = _chat(authed_client, "道闸坏了车出不去", first["session_id"])
    first_ticket = first["meta"]["ticket"]
    second_ticket = second["meta"]["ticket"]
    assert second_ticket["duplicate"] is True
    assert second_ticket["ticket_no"] == first_ticket["ticket_no"]
    assert "已经受理" in second["reply"]

    items = authed_client.get("/api/tickets").json()["items"]
    assert len(items) == 1


def test_ticket_list_filter_and_pagination(authed_client):
    for index in range(25):
        tickets.create_ticket("paging-session", f"投诉测试内容 {index}")

    page1 = authed_client.get("/api/tickets?page=1").json()
    assert page1["total"] == 25
    assert page1["pages"] == 2
    assert len(page1["items"]) == 20

    page2 = authed_client.get("/api/tickets?page=2").json()
    assert len(page2["items"]) == 5

    filtered = authed_client.get("/api/tickets?status=待处理").json()
    assert filtered["total"] == 25

    empty = authed_client.get("/api/tickets?status=已完结").json()
    assert empty["total"] == 0

    assert authed_client.get("/api/tickets?status=不存在").status_code == 400


def test_status_flow_and_illegal_transition(authed_client):
    created = _chat(authed_client, "投诉：道闸坏了车出不去")["meta"]["ticket"]
    ticket_id = created["id"]

    moved = authed_client.patch(f"/api/tickets/{ticket_id}/status", json={"status": "处理中"})
    assert moved.status_code == 200
    assert moved.json()["status"] == "处理中"

    closed = authed_client.patch(f"/api/tickets/{ticket_id}/status", json={"status": "已完结"})
    assert closed.status_code == 200
    assert closed.json()["status"] == "已完结"

    illegal = authed_client.patch(f"/api/tickets/{ticket_id}/status", json={"status": "处理中"})
    assert illegal.status_code == 400
    assert "非法状态流转" in illegal.json()["detail"]


def test_cannot_skip_status(authed_client):
    created = _chat(authed_client, "举报乱收费")["meta"]["ticket"]
    resp = authed_client.patch(f"/api/tickets/{created['id']}/status", json={"status": "已完结"})
    assert resp.status_code == 400
    assert "非法状态流转" in resp.json()["detail"]


def test_ticket_endpoints_require_login(client):
    assert client.get("/api/tickets").status_code == 401
    assert client.patch("/api/tickets/1/status", json={"status": "处理中"}).status_code == 401
