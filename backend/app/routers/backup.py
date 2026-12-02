"""备份与恢复 API（spec 二十）。"""
from __future__ import annotations

import sqlite3

from fastapi import APIRouter, Depends, HTTPException, Request

from .. import backup
from ..auth import require_write
from ..db import db_session
from ..schemas import BackupRestoreIn

router = APIRouter(prefix="/backups", tags=["backups"])


def get_db(request: Request):
    with db_session(request.app.state.paths) as conn:
        yield conn


def _err(e: backup.BackupError, status: int = 422):
    return HTTPException(status_code=status,
                         detail={"code": "backup_error", "message": str(e)})


@router.post("", status_code=201)
def create_backup(request: Request, _w=Depends(require_write),
                  conn: sqlite3.Connection = Depends(get_db)):
    try:
        return backup.do_backup(request.app.state.paths, "manual")
    except backup.BackupError as e:
        raise _err(e)


@router.get("")
def list_backups(request: Request):
    return backup.list_backups(request.app.state.paths)


@router.post("/restore")
def restore(request: Request, body: BackupRestoreIn,
            _w=Depends(require_write)):
    # 不走 get_db 依赖：restore_backup 自管事务与 DB_LOCK，避免依赖在换库后二次 commit
    try:
        return backup.restore_backup(request.app.state.paths, body.filename)
    except backup.BackupError as e:
        status = 404 if "not_found" in str(e) else 422
        raise _err(e, status)
