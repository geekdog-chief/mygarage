"""附件管理 API。

裁决 H 项：物理文件名 = UUID，原始文件名仅存元数据；禁止同名覆盖；禁止以原始文件名拼接路径。
上传协议：POST JSON {filename, category, mime_type?, content_base64}。
本地单用户场景下 base64 的体积代价（+33%）可接受，换取实现与测试的确定性。
"""
from __future__ import annotations

import base64
import binascii
import hashlib
import re
import sqlite3
import uuid
from datetime import datetime
from pathlib import Path
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.responses import FileResponse

from .. import config
from ..auth import require_write
from ..db import db_session
from ..schemas import AttachmentIn

router = APIRouter(prefix="/attachments", tags=["attachments"])


def get_db(request: Request):
    # 只读连接：GET 端点不得标记脏（审计 P2-5）
    with db_session(request.app.state.paths) as conn:
        yield conn


def get_db_w(request: Request):
    # 写连接：提交后标记脏（触发自动备份）
    with db_session(request.app.state.paths, for_write=True) as conn:
        yield conn


def _ext_of(filename: str) -> str:
    m = re.search(r"\.([A-Za-z0-9]{1,10})$", filename)
    return ("." + m.group(1).lower()) if m else ""


def _row_to_dict(row: sqlite3.Row) -> dict:
    d = dict(row)
    d.pop("stored_name", None)  # 内部字段不对外
    return d


def _get_row_or_404(conn, attachment_id: str) -> sqlite3.Row:
    row = conn.execute(
        "SELECT * FROM attachments WHERE id = ?", (attachment_id,)
    ).fetchone()
    if row is None:
        raise HTTPException(status_code=404, detail={"code": "attachment_not_found"})
    return row


@router.get("")
def list_attachments(
    category: Optional[str] = Query(default=None),
    conn: sqlite3.Connection = Depends(get_db),
):
    if category:
        rows = conn.execute(
            "SELECT * FROM attachments WHERE category = ? ORDER BY created_at DESC",
            (category,),
        ).fetchall()
    else:
        rows = conn.execute(
            "SELECT * FROM attachments ORDER BY created_at DESC"
        ).fetchall()
    return [_row_to_dict(r) for r in rows]


@router.post("", status_code=201)
def upload_attachment(body: AttachmentIn, request: Request,
                      _w=Depends(require_write),
                      conn: sqlite3.Connection = Depends(get_db_w)):
    try:
        content = base64.b64decode(body.content_base64, validate=True)
    except (binascii.Error, ValueError):
        raise HTTPException(
            status_code=422,
            detail={"code": "validation_error",
                    "fields": {"content_base64": "invalid_base64"}},
        )
    if len(content) > config.MAX_ATTACHMENT_BYTES:
        raise HTTPException(
            status_code=422,
            detail={"code": "validation_error",
                    "fields": {"content_base64": "file_too_large"}},
        )
    attachment_id = str(uuid.uuid4())
    stored_name = attachment_id + _ext_of(body.filename)
    target_dir: Path = request.app.state.paths["attachments"] / body.category
    target = target_dir / stored_name
    target.write_bytes(content)
    sha = hashlib.sha256(content).hexdigest()
    now = datetime.now().isoformat(timespec="seconds")
    try:
        conn.execute(
            "INSERT INTO attachments (id, category, original_name, stored_name, "
            "mime_type, size_bytes, sha256, created_at) VALUES (?,?,?,?,?,?,?,?)",
            (attachment_id, body.category, body.filename, stored_name,
             body.mime_type, len(content), sha, now),
        )
    except Exception:
        # 插入失败：回删已写文件，避免孤立文件
        if target.exists():
            target.unlink()
        raise
    return _row_to_dict(_get_row_or_404(conn, attachment_id))


@router.get("/{attachment_id}")
def get_attachment(attachment_id: str, conn: sqlite3.Connection = Depends(get_db)):
    return _row_to_dict(_get_row_or_404(conn, attachment_id))


@router.get("/{attachment_id}/file")
def download_attachment(attachment_id: str, request: Request,
                        inline: bool = Query(default=False),
                        conn: sqlite3.Connection = Depends(get_db)):
    row = _get_row_or_404(conn, attachment_id)
    target = request.app.state.paths["attachments"] / row["category"] / row["stored_name"]
    if not target.exists():
        raise HTTPException(status_code=410, detail={"code": "file_missing"})
    mime = row["mime_type"] or "application/octet-stream"
    # 预览白名单：仅常见位图可内联；SVG 等可执行内容一律下载
    INLINE_MIMES = {"image/png", "image/jpeg", "image/webp", "image/gif"}
    disposition = "inline" if (inline and mime in INLINE_MIMES) else "attachment"
    return FileResponse(
        str(target),
        media_type=mime,
        filename=row["original_name"],
        content_disposition_type=disposition,
    )


@router.delete("/{attachment_id}", status_code=204)
def delete_attachment(attachment_id: str, request: Request,
                      _w=Depends(require_write),
                      conn: sqlite3.Connection = Depends(get_db_w)):
    row = _get_row_or_404(conn, attachment_id)
    # 引用守卫：被任何业务记录引用时禁止删除，保证库记录与实际文件一致。
    # 统一约束：新业务模块（故障/维修/零部件/能源/保险/年检/事故）落地时必须加入此清单。
    REF_CHECKS = [
        ("vehicles", "photo_attachment_id"),
        ("vehicle_odometer_logs", "attachment_id"),
        ("maintenance_records", "attachment_id"),
        ("fault_records", "attachment_id"),
        ("repair_records", "attachment_id"),
        ("insurance_records", "attachment_id"),
        ("inspection_records", "attachment_id"),
        ("accident_records", "attachment_id"),
        ("ai_imports", "attachment_id"),
    ]
    refs = {}
    for table, col in REF_CHECKS:
        hits = conn.execute(
            f"SELECT id FROM {table} WHERE {col} = ?", (attachment_id,)
        ).fetchall()
        if hits:
            refs[table] = [h["id"] for h in hits]
    if refs:
        raise HTTPException(
            status_code=409,
            detail={"code": "attachment_in_use", "fields": refs},
        )
    # 顺序：库记录删除并显式提交成功后，再删物理文件。
    # 文件删除失败仅留孤儿文件；库已删记录，无"DB 引用文件已消失"。
    conn.execute("DELETE FROM attachments WHERE id = ?", (attachment_id,))
    conn.commit()
    target = request.app.state.paths["attachments"] / row["category"] / row["stored_name"]
    if target.exists():
        try:
            target.unlink()
        except OSError:
            pass
