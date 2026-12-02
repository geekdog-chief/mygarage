"""保养记录 API。追加式历史，不提供修改与删除端点（规格书 5、19.1）。"""
from __future__ import annotations

import sqlite3
import uuid
from datetime import date, datetime

from fastapi import APIRouter, Depends, HTTPException, Request

from ..auth import require_write
from ..db import db_session, require_active
from .transactions import create_txn
from ..schemas import MaintenanceRecordIn

router = APIRouter(prefix="/vehicles", tags=["maintenance"])

COLUMNS = ("id, vehicle_id, record_date, odometer, item, amount_cents, "
           "component_id, transaction_id, attachment_id, notes, created_at")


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


@router.get("/{vehicle_id}/maintenance")
def list_records(vehicle_id: str, conn: sqlite3.Connection = Depends(get_db)):
    _get_vehicle_or_404(conn, vehicle_id)
    rows = conn.execute(
        f"SELECT {COLUMNS} FROM maintenance_records "
        "WHERE vehicle_id = ? ORDER BY record_date DESC, created_at DESC",
        (vehicle_id,),
    ).fetchall()
    return [_row_to_dict(r) for r in rows]


@router.post("/{vehicle_id}/maintenance", status_code=201)
def create_record(vehicle_id: str, body: MaintenanceRecordIn, request: Request,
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
    rid = str(uuid.uuid4())
    conn.execute(
        f"INSERT INTO maintenance_records ({COLUMNS}) VALUES (?,?,?,?,?,?,?,?,?,?,?)",
        (rid, vehicle_id, str(body.record_date), body.odometer, body.item,
         body.amount_cents, None, None, body.attachment_id, body.notes,
         datetime.now().isoformat(timespec="seconds")),
    )
    if body.amount_cents is not None and body.amount_cents > 0:
        tid = create_txn(conn, vehicle_id, str(body.record_date),
                         "expense", "maintenance", body.amount_cents,
                         "maintenance_records", rid, None)
        conn.execute("UPDATE maintenance_records SET transaction_id = ? WHERE id = ?",
                     (tid, rid))
    row = conn.execute(
        f"SELECT {COLUMNS} FROM maintenance_records WHERE id = ?", (rid,)
    ).fetchone()
    return _row_to_dict(row)
