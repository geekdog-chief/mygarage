"""AI 录入 API（spec 十六章）。上传附件→本地识别→候选 JSON→校验→重复检测→
用户确认表单（前端）→经业务端点写入。AI 不直写业务表。"""
from __future__ import annotations

import json
import sqlite3
import uuid
from datetime import datetime
from pathlib import Path

from fastapi import APIRouter, Depends, HTTPException, Request

from .. import ai
from ..auth import require_write
from ..db import db_session
from ..schemas import AiBatchIn, AiRecognizeIn, AiResolveIn

router = APIRouter(prefix="/ai", tags=["ai"])


def get_db(request: Request):
    with db_session(request.app.state.paths) as conn:
        yield conn


def _attachment_file(request: Request, conn, attachment_id: str) -> Path:
    row = conn.execute(
        "SELECT id, category, stored_name FROM attachments WHERE id = ?",
        (attachment_id,),
    ).fetchone()
    if row is None:
        raise HTTPException(status_code=422, detail={
            "code": "validation_error",
            "fields": {"attachment_id": "not_found"}})
    return (request.app.state.paths["attachments"]
            / row["category"] / row["stored_name"])


def _check_duplicate(conn, attachment_id: str) -> bool:
    """重复检测：同附件或同内容（sha256）已确认导入过 -> 提示。"""
    row = conn.execute(
        "SELECT sha256 FROM attachments WHERE id = ?", (attachment_id,)).fetchone()
    if row is None or not row["sha256"]:
        return False
    hit = conn.execute(
        "SELECT i.id FROM ai_imports i JOIN attachments a ON a.id = i.attachment_id "
        "WHERE i.status = 'confirmed' AND a.sha256 = ? LIMIT 1",
        (row["sha256"],),
    ).fetchone()
    return hit is not None


def _insert_import(conn, doc_type: str, attachment_id: str,
                   status: str, raw: dict | None, candidates: dict | None,
                   error: str | None) -> str:
    iid = str(uuid.uuid4())
    conn.execute(
        "INSERT INTO ai_imports (id, doc_type, attachment_id, status, raw_json, "
        "candidates_json, error, created_at) VALUES (?,?,?,?,?,?,?,?)",
        (iid, doc_type, attachment_id, status,
         json.dumps(raw, ensure_ascii=False) if raw is not None else None,
         json.dumps(candidates, ensure_ascii=False) if candidates is not None else None,
         error, datetime.now().isoformat(timespec="seconds")),
    )
    return iid


def _one(request: Request, conn, attachment_id: str, doc_type: str) -> dict:
    """识别单图：返回 {import_id, status, candidates?, error?, duplicate?}。"""
    if doc_type not in ai.DOC_TYPES:
        raise HTTPException(status_code=422, detail={
            "code": "validation_error",
            "fields": {"doc_type": "unknown_doc_type"}})
    path = _attachment_file(request, conn, attachment_id)
    duplicate = _check_duplicate(conn, attachment_id)
    cfg = ai.get_settings(conn)
    try:
        candidates = ai.recognize(path, doc_type, cfg)
    except ai.AiError as e:
        iid = _insert_import(conn, doc_type, attachment_id, "failed", None, None, str(e))
        return {"import_id": iid, "status": "failed",
                "error": str(e), "duplicate": duplicate}
    iid = _insert_import(conn, doc_type, attachment_id, "pending",
                         None, candidates, None)
    return {"import_id": iid, "status": "pending",
            "candidates": candidates, "duplicate": duplicate}


@router.post("/recognize")
def recognize_one(body: AiRecognizeIn, request: Request,
                  _w=Depends(require_write),
                  conn: sqlite3.Connection = Depends(get_db)):
    return _one(request, conn, body.attachment_id, body.doc_type)


@router.post("/recognize/batch")
def recognize_batch(body: AiBatchIn, request: Request,
                    _w=Depends(require_write),
                    conn: sqlite3.Connection = Depends(get_db)):
    if body.doc_type not in ai.DOC_TYPES:
        raise HTTPException(status_code=422, detail={
            "code": "validation_error",
            "fields": {"doc_type": "unknown_doc_type"}})
    results = []
    for aid in body.attachment_ids:
        # 单图失败互不影响：附件不存在记 failed，不中断批次
        try:
            results.append(_one(request, conn, aid, body.doc_type))
        except HTTPException as e:
            # 附件不存在：无外键可挂，不入库，只记失败结果
            results.append({"import_id": None, "attachment_id": aid,
                            "status": "failed",
                            "error": e.detail.get("fields", {}).get(
                                "attachment_id", "not_found")})
    return {"results": results}


@router.get("/imports")
def list_imports(conn: sqlite3.Connection = Depends(get_db)):
    rows = conn.execute(
        "SELECT i.id, i.doc_type, i.attachment_id, i.status, i.candidates_json, "
        "i.error, i.created_at, i.resolved_at, a.original_name "
        "FROM ai_imports i JOIN attachments a ON a.id = i.attachment_id "
        "ORDER BY i.created_at DESC LIMIT 200"
    ).fetchall()
    out = []
    for r in rows:
        d = dict(r)
        d["candidates"] = (json.loads(d.pop("candidates_json"))
                           if d.get("candidates_json") else None)
        out.append(d)
    return out


@router.post("/imports/{import_id}/resolve")
def resolve_import(import_id: str, body: AiResolveIn,
                   _w=Depends(require_write),
                   conn: sqlite3.Connection = Depends(get_db)):
    row = conn.execute(
        "SELECT id, status FROM ai_imports WHERE id = ?", (import_id,)).fetchone()
    if row is None:
        raise HTTPException(status_code=404, detail={"code": "import_not_found"})
    if row["status"] in ("confirmed", "cancelled"):
        raise HTTPException(status_code=422, detail={
            "code": "validation_error",
            "fields": {"action": "already_resolved"}})
    now = datetime.now().isoformat(timespec="seconds")
    conn.execute(
        "UPDATE ai_imports SET status = ?, resolved_at = ? WHERE id = ?",
        (body.action, now, import_id),
    )
    return dict(conn.execute(
        "SELECT id, doc_type, attachment_id, status, error, created_at, resolved_at "
        "FROM ai_imports WHERE id = ?", (import_id,)).fetchone())


@router.get("/config")
def ai_config(conn: sqlite3.Connection = Depends(get_db)):
    """识别配置（配置位，不写死；密码等敏感项永不经过此端点）。"""
    return ai.get_settings(conn)
