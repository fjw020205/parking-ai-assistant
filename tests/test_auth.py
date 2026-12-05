"""卡 1 验收：访问控制、口令登录、锁定、退出、免责声明。"""

from __future__ import annotations


def test_root_requires_login(client):
    resp = client.get("/", follow_redirects=False)
    assert resp.status_code in (302, 307)
    assert "/login" in resp.headers["location"]


def test_admin_requires_login(client):
    resp = client.get("/admin", follow_redirects=False)
    assert resp.status_code in (302, 307)
    assert "/login" in resp.headers["location"]


def test_login_page_has_disclaimer_and_no_business_data(client):
    resp = client.get("/login")
    assert resp.status_code == 200
    assert "AI 回答仅供参考" in resp.text
    assert "session" not in resp.text.lower()


def test_wrong_code_reports_remaining_attempts(client):
    resp = client.post("/api/login", json={"code": "bad"})
    assert resp.status_code == 401
    assert "还可尝试 4 次" in resp.json()["detail"]


def test_five_failures_lock_and_correct_code_rejected(client):
    for _ in range(5):
        client.post("/api/login", json={"code": "bad"})
    resp = client.post("/api/login", json={"code": "test-code"})
    assert resp.status_code == 423
    assert "分钟" in resp.json()["detail"]


def test_login_success_sets_cookie_and_keeps_after_reload(authed_client):
    resp = authed_client.get("/")
    assert resp.status_code == 200
    assert "AI 回答仅供参考" in resp.text
    cookie = authed_client.cookies.get("parking_session")
    assert cookie


def test_logout_clears_session(authed_client):
    resp = authed_client.post("/api/logout")
    assert resp.status_code == 200
    resp = authed_client.get("/", follow_redirects=False)
    assert resp.status_code in (302, 307)


def test_health_endpoint(client):
    resp = client.get("/api/health")
    assert resp.status_code == 200
    body = resp.json()
    assert body["status"] == "ok"
    assert body["demo_mode"] is True
    assert "version" in body


def test_login_requires_any_code(client):
    resp = client.post("/api/login", json={"code": "   "})
    assert resp.status_code == 400
