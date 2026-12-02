"""里程记录 API。追加式日志，不提供修改与删除端点（规格书 19.1）。

当前显示值 = 最近一次已确认记录（规格书 9.1：默认显示最后一次真实录入，不主动推算）。
"""
from __future__ import annotations

import sqlite3
import uuid
from datetime import date, datetime

from fastapi import APIRouter, Depends, HTTPException, Request

from ..auth import require_write
from ..db import db_session, require_active
from ..schemas import OdometerLogIn

router = APIRouter(prefix="/vehicles", tags=["odometer"])

LOG_COLUMNS = ("id, vehicle_id, record_date, odometer, source, "
               "attachment_id, is_confirmed, notes, created_at")


def get_db(request: Request):
    with db_session(request.app.state.paths, for_write=True) as conn:
        yield conn


def _get_vehicle_or_404(conn, vehicle_id: str) -> None:
    row = conn.execute("SELECT id FROM vehicles WHERE id = ?", (vehicle_id,)).fetchone()
    if row is None:
        raise HTTPException(status_code=404, detail={"code": "vehicle_not_found"})


def _row_to_dict(row: sqlite3.Row) -> dict:
    d = dict(row)
    d["record_date"] = str(d["record_date"])
    return d


@router.get("/{vehicle_id}/odometer")
def list_logs(vehicle_id: str, conn: sqlite3.Connection = Depends(get_db)):
    _get_vehicle_or_404(conn, vehicle_id)
    rows = conn.execute(
        f"SELECT {LOG_COLUMNS} FROM vehicle_odometer_logs "
        "WHERE vehicle_id = ? ORDER BY record_date DESC, created_at DESC",
        (vehicle_id,),
    ).fetchall()
    return [_row_to_dict(r) for r in rows]


@router.get("/{vehicle_id}/odometer/current")
def current(vehicle_id: str, conn: sqlite3.Connection = Depends(get_db)):
    """最后一次已确认的真实里程。无记录返回 null，不制造估算值。"""
    _get_vehicle_or_404(conn, vehicle_id)
    row = conn.execute(
        f"SELECT {LOG_COLUMNS} FROM vehicle_odometer_logs "
        "WHERE vehicle_id = ? AND is_confirmed = 1 "
        "ORDER BY record_date DESC, created_at DESC LIMIT 1",
        (vehicle_id,),
    ).fetchone()
    result = _row_to_dict(row) if row else None
    stale_days = None
    if result:
        last = date.fromisoformat(result["record_date"])
        stale_days = (date.today() - last).days
    return {"current": result, "stale_days": stale_days}


@router.post("/{vehicle_id}/odometer", status_code=201)
def create_log(vehicle_id: str, body: OdometerLogIn, request: Request,
               _w=Depends(require_write),
               conn: sqlite3.Connection = Depends(get_db)):
    _get_vehicle_or_404(conn, vehicle_id)
    require_active(conn, vehicle_id)
    if body.record_date > date.today():
        raise HTTPException(
            status_code=422,
            detail={"code": "validation_error",
                    "fields": {"record_date": "future_date_not_allowed"}},
        )
    if body.attachment_id is not None:
        row = conn.execute(
            "SELECT id FROM attachments WHERE id = ?", (body.attachment_id,)
        ).fetchone()
        if row is None:
            raise HTTPException(
                status_code=422,
                detail={"code": "validation_error",
                        "fields": {"attachment_id": "not_found"}},
            )
    log_id = str(uuid.uuid4())
    conn.execute(
        f"INSERT INTO vehicle_odometer_logs ({LOG_COLUMNS}) VALUES (?,?,?,?,?,?,1,?,?)",
        (log_id, vehicle_id, str(body.record_date), body.odometer, body.source,
         body.attachment_id, body.notes, datetime.now().isoformat(timespec="seconds")),
    )
    row = conn.execute(
        f"SELECT {LOG_COLUMNS} FROM vehicle_odometer_logs WHERE id = ?", (log_id,)
    ).fetchone()
    return _row_to_dict(row)
