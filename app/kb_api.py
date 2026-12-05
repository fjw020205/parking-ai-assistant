"""知识库管理：上传、列表、删除、重建索引。"""

from __future__ import annotations

from pathlib import Path

from fastapi import APIRouter, File, HTTPException, UploadFile

from app import auth, db, rag

router = APIRouter()

MAX_BYTES = 10 * 1024 * 1024
ALLOWED_EXT = {".md", ".txt"}


def _doc_dict(row) -> dict:
    return {
        "id": row["id"],
        "filename": row["filename"],
        "title": row["title"],
        "size": row["size"],
        "chunks": int(row["chunks"]) if "chunks" in row.keys() else 0,
        "created_at": row["created_at"],
    }


def _title_of(filename: str, content: str) -> str:
    for line in content.splitlines():
        line = line.strip()
        if line.startswith("# "):
            return line[2:].strip()[:60] or Path(filename).stem
    return Path(filename).stem


@router.get("/api/kb/docs")
def list_docs(_: auth.authed):
    rows = db.query_all(
        "SELECT d.id, d.filename, d.title, d.size, d.created_at, "
        "(SELECT COUNT(*) FROM kb_chunks c WHERE c.doc_id = d.id) AS chunks "
        "FROM kb_docs d ORDER BY d.created_at DESC, d.id DESC"
    )
    return {"items": [_doc_dict(row) for row in rows]}


@router.post("/api/kb/docs")
async def upload_doc(_: auth.authed, file: UploadFile = File(...)):
    filename = Path(file.filename or "未命名.md").name
    ext = Path(filename).suffix.lower()
    if ext not in ALLOWED_EXT:
        raise HTTPException(status_code=400, detail="仅支持 .md 和 .txt 文件")

    raw = await file.read(MAX_BYTES + 1)
    if len(raw) > MAX_BYTES:
        raise HTTPException(status_code=400, detail="文件不能超过 10MB")
    try:
        content = raw.decode("utf-8-sig")
    except UnicodeDecodeError as exc:
        raise HTTPException(status_code=400, detail="文件需为 UTF-8 编码") from exc
    if not content.strip():
        raise HTTPException(status_code=400, detail="文件内容为空")

    title = _title_of(filename, content)
    doc_id = db.execute(
        "INSERT INTO kb_docs(filename, title, content, size, created_at) VALUES (?, ?, ?, ?, ?)",
        (filename, title, content, len(raw), db.now_str()),
    )
    chunks = rag.split_chunks(content)
    db.executemany(
        "INSERT INTO kb_chunks(doc_id, seq, content) VALUES (?, ?, ?)",
        [(doc_id, seq, chunk) for seq, chunk in enumerate(chunks, start=1)],
    )
    # 上传后立即重建索引，保证 5 秒内可检索
    await rag.rebuild_index_async()

    row = db.query_one(
        "SELECT d.id, d.filename, d.title, d.size, d.created_at, "
        "(SELECT COUNT(*) FROM kb_chunks c WHERE c.doc_id = d.id) AS chunks "
        "FROM kb_docs d WHERE d.id = ?",
        (doc_id,),
    )
    return _doc_dict(row)


@router.delete("/api/kb/docs/{doc_id}")
def delete_doc(doc_id: int, _: auth.authed):
    row = db.query_one("SELECT id, filename FROM kb_docs WHERE id = ?", (doc_id,))
    if row is None:
        raise HTTPException(status_code=404, detail="文档不存在")
    db.execute("DELETE FROM kb_chunks WHERE doc_id = ?", (doc_id,))
    db.execute("DELETE FROM kb_docs WHERE id = ?", (doc_id,))
    rag.rebuild_index()
    return {"ok": True, "id": doc_id}
