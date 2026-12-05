"""访问口令登录：HMAC 签名 Cookie + 连续失败锁定。"""

from __future__ import annotations

import hashlib
import hmac
import math
import time
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from pydantic import BaseModel

from app import db
from app.config import settings

MAX_FAILURES = 5
LOCK_SECONDS = 600
GUARD_KEY = "global"

router = APIRouter()


class LoginBody(BaseModel):
    code: str = ""


def _sign_key() -> bytes:
    return hashlib.sha256(f"parking-cookie::{settings.access_code}".encode()).digest()


def _sign(payload: str) -> str:
    return hmac.new(_sign_key(), payload.encode("utf-8"), hashlib.sha256).hexdigest()


def make_token() -> str:
    expires = int(time.time()) + settings.session_days * 86400
    payload = str(expires)
    return f"{payload}.{_sign(payload)}"


def verify_token(token: str | None) -> bool:
    if not token or "." not in token:
        return False
    payload, signature = token.rsplit(".", 1)
    if not hmac.compare_digest(signature, _sign(payload)):
        return False
    try:
        return int(payload) > int(time.time())
    except ValueError:
        return False


def is_authed(request: Request) -> bool:
    return verify_token(request.cookies.get(settings.cookie_name))


def require_auth(request: Request) -> None:
    if not is_authed(request):
        raise HTTPException(status_code=401, detail="请先登录")


authed = Annotated[None, Depends(require_auth)]


def _guard_row():
    return db.query_one("SELECT failures, locked_until FROM login_guard WHERE key = ?", (GUARD_KEY,))


def lock_remaining() -> int:
    row = _guard_row()
    if row is None:
        return 0
    return max(0, math.ceil(float(row["locked_until"]) - time.time()))


def record_failure() -> tuple[int, bool]:
    row = _guard_row()
    failures = (int(row["failures"]) if row else 0) + 1
    if failures >= MAX_FAILURES:
        db.execute(
            "INSERT INTO login_guard(key, failures, locked_until) VALUES (?, ?, ?) "
            "ON CONFLICT(key) DO UPDATE SET failures = excluded.failures, locked_until = excluded.locked_until",
            (GUARD_KEY, failures, time.time() + LOCK_SECONDS),
        )
        return failures, True
    db.execute(
        "INSERT INTO login_guard(key, failures, locked_until) VALUES (?, ?, 0) "
        "ON CONFLICT(key) DO UPDATE SET failures = excluded.failures",
        (GUARD_KEY, failures),
    )
    return failures, False


def reset_guard() -> None:
    db.execute("DELETE FROM login_guard WHERE key = ?", (GUARD_KEY,))


@router.post("/api/login")
def login(body: LoginBody, response: Response):
    code = body.code.strip()
    if not code:
        raise HTTPException(status_code=400, detail="请输入访问口令")

    remaining = lock_remaining()
    if remaining > 0:
        minutes = max(1, math.ceil(remaining / 60))
        raise HTTPException(status_code=423, detail=f"尝试次数过多，请 {minutes} 分钟后重试")

    if not hmac.compare_digest(code, settings.access_code):
        failures, locked = record_failure()
        if locked:
            raise HTTPException(status_code=423, detail="口令错误次数过多，已锁定 10 分钟，请稍后重试")
        raise HTTPException(status_code=401, detail=f"口令错误，还可尝试 {MAX_FAILURES - failures} 次")

    reset_guard()
    response.set_cookie(
        key=settings.cookie_name,
        value=make_token(),
        max_age=settings.session_days * 86400,
        httponly=True,
        samesite="lax",
        secure=settings.cookie_secure,
        path="/",
    )
    return {"ok": True}


@router.post("/api/logout")
def logout(response: Response):
    response.delete_cookie(settings.cookie_name, path="/")
    return {"ok": True}
