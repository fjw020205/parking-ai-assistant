"""FastAPI 入口：页面路由、静态资源、健康检查。"""

from __future__ import annotations

import asyncio
import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.responses import FileResponse, JSONResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles

from app import asr_api, audit, auth, chat_api, db, kb_api, tickets
from app.config import settings

logger = logging.getLogger("parking")
logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")

STATIC_DIR = settings.root / "static"


@asynccontextmanager
async def lifespan(app: FastAPI):
    db.init_db()
    task = None
    try:
        from app import backup, rag, seed_docs

        seed_docs.seed_if_empty()
        rag.rebuild_index()
        backup.run_backup_if_due()
        task = asyncio.create_task(backup.backup_loop())
    except Exception:  # pragma: no cover - 启动阶段不阻塞主流程
        logger.exception("启动初始化失败")
    yield
    if task is not None:
        task.cancel()


app = FastAPI(title="智慧停车 AI 运营助手", version=settings.version, lifespan=lifespan,
              docs_url=None, redoc_url=None, openapi_url=None)
app.include_router(auth.router)
app.include_router(chat_api.router)
app.include_router(asr_api.router)
app.include_router(tickets.router)
app.include_router(kb_api.router)
app.include_router(audit.router)
app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")


def _page(name: str) -> FileResponse:
    return FileResponse(STATIC_DIR / name, headers={"Cache-Control": "no-store"})


@app.get("/login")
def login_page(request: Request):
    if auth.is_authed(request):
        return RedirectResponse("/", status_code=302)
    return _page("login.html")


@app.get("/")
def index_page(request: Request):
    if not auth.is_authed(request):
        return RedirectResponse("/login", status_code=302)
    return _page("index.html")


@app.get("/admin")
def admin_page(request: Request):
    if not auth.is_authed(request):
        return RedirectResponse("/login", status_code=302)
    return _page("admin.html")


@app.get("/api/health")
def health():
    return {
        "status": "ok",
        "version": settings.version,
        "demo_mode": settings.demo_mode,
        "model": "mock" if settings.demo_mode else settings.llm_model,
        "asr": settings.asr_provider if settings.asr_enabled else "off",
    }


@app.exception_handler(Exception)
async def unhandled_exception(request: Request, exc: Exception):
    logger.exception("未处理异常: %s %s", request.method, request.url.path)
    return JSONResponse(status_code=500, content={"detail": "服务暂时不可用，请稍后重试"})
