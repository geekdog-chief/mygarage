"""年检记录 API（spec 六章）。结果枚举 pass/fail；到期提醒归 Phase 4。"""
from __future__ import annotations

import sqlite3
import uuid
from datetime import date, datetime

from fastapi import APIRouter, Depends, HTTPException, Request

from ..auth import require_write
from ..db import db_session, require_active
from ..schemas import InspectionRecordIn

router = APIRouter(prefix="/vehicles", tags=["inspection"])

COLUMNS = ("id, vehicle_id, inspect_date, result, next_date, "
           "attachment_id, notes, created_at")


def get_db(request: Request):
    with db_session(request.app.state.paths, for_write=True) as conn:
        yield conn


def _get_vehicle_or_404(conn, vehicle_id: str) -> None:
    row = conn.execute("SELECT id FROM vehicles WHERE id = ?", (vehicle_id,)).fetchone()
    if row is None:
        raise HTTPException(status_code=404, detail={"code": "vehicle_not_found"})


def _row_to_dict(row: sqlite3.Row) -> dict:
    d = dict(row)
    d["inspect_date"] = str(d["inspect_date"])
    if d["next_date"] is not None:
        d["next_date"] = str(d["next_date"])
    return d


@router.get("/{vehicle_id}/inspections")
def list_inspections(vehicle_id: str, conn: sqlite3.Connection = Depends(get_db)):
    _get_vehicle_or_404(conn, vehicle_id)
    rows = conn.execute(
        f"SELECT {COLUMNS} FROM inspection_records "
        "WHERE vehicle_id = ? ORDER BY inspect_date DESC, created_at DESC",
        (vehicle_id,),
    ).fetchall()
    return [_row_to_dict(r) for r in rows]


@router.post("/{vehicle_id}/inspections", status_code=201)
def create_inspection(vehicle_id: str, body: InspectionRecordIn, request: Request,
                      _w=Depends(require_write),
                      conn: sqlite3.Connection = Depends(get_db)):
    _get_vehicle_or_404(conn, vehicle_id)
    require_active(conn, vehicle_id)
    if body.inspect_date > date.today():
        raise HTTPException(
            status_code=422,
            detail={"code": "validation_error",
                    "fields": {"inspect_date": "future_date_not_allowed"}},
        )
    if body.next_date is not None and body.next_date < body.inspect_date:
        raise HTTPException(
            status_code=422,
            detail={"code": "validation_error",
                    "fields": {"next_date": "before_inspect_date"}},
        )
    if body.attachment_id is not None:
        row = conn.execute(
            "SELECT id, category FROM attachments WHERE id = ?", (body.attachment_id,)
        ).fetchone()
        if row is None:
            raise HTTPException(
                status_code=422,
                detail={"code": "validation_error",
                        "fields": {"attachment_id": "not_found"}},
            )
        if row["category"] != "inspection":
            raise HTTPException(
                status_code=422,
                detail={"code": "validation_error",
                        "fields": {"attachment_id": "category_must_be_inspection"}},
            )
    iid = str(uuid.uuid4())
    conn.execute(
        f"INSERT INTO inspection_records ({COLUMNS}) VALUES (?,?,?,?,?,?,?,?)",
        (iid, vehicle_id, str(body.inspect_date), body.result,
         str(body.next_date) if body.next_date else None,
         body.attachment_id, body.notes,
         datetime.now().isoformat(timespec="seconds")),
    )
    row = conn.execute(
        f"SELECT {COLUMNS} FROM inspection_records WHERE id = ?", (iid,)
    ).fetchone()
    return _row_to_dict(row)
