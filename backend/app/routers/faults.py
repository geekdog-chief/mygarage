"""故障记录 API（spec 六章）。与维修分模块；状态流转走受限 PATCH，历史字段追加式。"""
from __future__ import annotations

import sqlite3
import uuid
from datetime import date, datetime

from fastapi import APIRouter, Depends, HTTPException, Request

from ..auth import require_write
from ..db import db_session, require_active
from ..schemas import FaultRecordIn, FaultStatusPatch

router = APIRouter(prefix="/vehicles", tags=["faults"])

COLUMNS = ("id, vehicle_id, found_date, odometer, symptom, initial_diagnosis, "
           "severity, affects_driving, status, expected_date, "
           "attachment_id, notes, created_at")


def get_db(request: Request):
    with db_session(request.app.state.paths, for_write=True) as conn:
        yield conn


def _get_vehicle_or_404(conn, vehicle_id: str) -> None:
    row = conn.execute("SELECT id FROM vehicles WHERE id = ?", (vehicle_id,)).fetchone()
    if row is None:
        raise HTTPException(status_code=404, detail={"code": "vehicle_not_found"})


def _get_fault_or_404(conn, fault_id: str,
                      vehicle_id: str | None = None) -> sqlite3.Row:
    if vehicle_id is None:
        row = conn.execute(
            f"SELECT {COLUMNS} FROM fault_records WHERE id = ?", (fault_id,)
        ).fetchone()
    else:
        row = conn.execute(
            f"SELECT {COLUMNS} FROM fault_records "
            "WHERE id = ? AND vehicle_id = ?", (fault_id, vehicle_id)
        ).fetchone()
    if row is None:
        raise HTTPException(status_code=404, detail={"code": "fault_not_found"})
    return row


def _row_to_dict(row: sqlite3.Row) -> dict:
    d = dict(row)
    d["found_date"] = str(d["found_date"])
    if d["expected_date"] is not None:
        d["expected_date"] = str(d["expected_date"])
    return d


def _check_date_not_future(d: date) -> None:
    if d > date.today():
        raise HTTPException(
            status_code=422,
            detail={"code": "validation_error",
                    "fields": {"date": "future_date_not_allowed"}},
        )


def _check_attachment(conn, attachment_id: str | None) -> None:
    if attachment_id is None:
        return
    row = conn.execute(
        "SELECT id FROM attachments WHERE id = ?", (attachment_id,)
    ).fetchone()
    if row is None:
        raise HTTPException(
            status_code=422,
            detail={"code": "validation_error",
                    "fields": {"attachment_id": "not_found"}},
        )


@router.get("/{vehicle_id}/faults")
def list_faults(vehicle_id: str, conn: sqlite3.Connection = Depends(get_db)):
    _get_vehicle_or_404(conn, vehicle_id)
    rows = conn.execute(
        f"SELECT {COLUMNS} FROM fault_records "
        "WHERE vehicle_id = ? ORDER BY found_date DESC, created_at DESC",
        (vehicle_id,),
    ).fetchall()
    return [_row_to_dict(r) for r in rows]


@router.post("/{vehicle_id}/faults", status_code=201)
def create_fault(vehicle_id: str, body: FaultRecordIn, request: Request,
                 _w=Depends(require_write),
                 conn: sqlite3.Connection = Depends(get_db)):
    _get_vehicle_or_404(conn, vehicle_id)
    require_active(conn, vehicle_id)
    _check_date_not_future(body.found_date)  # 发现日期禁止未来；预计处理日期允许未来
    _check_attachment(conn, body.attachment_id)
    fid = str(uuid.uuid4())
    conn.execute(
        f"INSERT INTO fault_records ({COLUMNS}) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
        (fid, vehicle_id, str(body.found_date), body.odometer, body.symptom,
         body.initial_diagnosis, body.severity, int(body.affects_driving),
         body.status,
         str(body.expected_date) if body.expected_date else None,
         body.attachment_id, body.notes,
         datetime.now().isoformat(timespec="seconds")),
    )
    return _row_to_dict(_get_fault_or_404(conn, fid))


@router.patch("/{vehicle_id}/faults/{fault_id}")
def update_status(vehicle_id: str, fault_id: str, body: FaultStatusPatch,
                  request: Request, _w=Depends(require_write),
                  conn: sqlite3.Connection = Depends(get_db)):
    _get_vehicle_or_404(conn, vehicle_id)
    _get_fault_or_404(conn, fault_id, vehicle_id)
    if "expected_date" in body.model_fields_set:
        # 显式提交：date=更新（允许未来），None=清空；未提交字段则不触碰
        new_date = body.expected_date
        conn.execute(
            "UPDATE fault_records SET status = ?, expected_date = ? WHERE id = ?",
            (body.status, str(new_date) if new_date else None, fault_id),
        )
    else:
        conn.execute(
            "UPDATE fault_records SET status = ? WHERE id = ?",
            (body.status, fault_id),
        )
    return _row_to_dict(_get_fault_or_404(conn, fault_id))
