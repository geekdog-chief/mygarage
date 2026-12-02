"""保险记录 API（spec 六章）。起止日期可未来；到期提醒归 Phase 4。"""
from __future__ import annotations

import sqlite3
import uuid
from datetime import datetime

from fastapi import APIRouter, Depends, HTTPException, Request

from ..auth import require_write
from ..db import db_session, require_active
from .transactions import create_txn
from ..schemas import InsuranceRecordIn

router = APIRouter(prefix="/vehicles", tags=["insurance"])

COLUMNS = ("id, vehicle_id, company, coverage, policy_no, start_date, "
           "end_date, premium_cents, transaction_id, attachment_id, notes, created_at")


def get_db(request: Request):
    with db_session(request.app.state.paths, for_write=True) as conn:
        yield conn


def _get_vehicle_or_404(conn, vehicle_id: str) -> None:
    row = conn.execute("SELECT id FROM vehicles WHERE id = ?", (vehicle_id,)).fetchone()
    if row is None:
        raise HTTPException(status_code=404, detail={"code": "vehicle_not_found"})


def _row_to_dict(row: sqlite3.Row) -> dict:
    d = dict(row)
    d["start_date"] = str(d["start_date"])
    d["end_date"] = str(d["end_date"])
    return d


@router.get("/{vehicle_id}/insurance")
def list_insurance(vehicle_id: str, conn: sqlite3.Connection = Depends(get_db)):
    _get_vehicle_or_404(conn, vehicle_id)
    rows = conn.execute(
        f"SELECT {COLUMNS} FROM insurance_records "
        "WHERE vehicle_id = ? ORDER BY end_date DESC, created_at DESC",
        (vehicle_id,),
    ).fetchall()
    return [_row_to_dict(r) for r in rows]


@router.post("/{vehicle_id}/insurance", status_code=201)
def create_insurance(vehicle_id: str, body: InsuranceRecordIn, request: Request,
                     _w=Depends(require_write),
                     conn: sqlite3.Connection = Depends(get_db)):
    _get_vehicle_or_404(conn, vehicle_id)
    require_active(conn, vehicle_id)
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
        if row["category"] != "insurance":
            raise HTTPException(
                status_code=422,
                detail={"code": "validation_error",
                        "fields": {"attachment_id": "category_must_be_insurance"}},
            )
    iid = str(uuid.uuid4())
    conn.execute(
        f"INSERT INTO insurance_records ({COLUMNS}) VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
        (iid, vehicle_id, body.company, body.coverage, body.policy_no,
         str(body.start_date), str(body.end_date), body.premium_cents, None,
         body.attachment_id, body.notes,
         datetime.now().isoformat(timespec="seconds")),
    )
    if body.premium_cents is not None and body.premium_cents > 0:
        tid = create_txn(conn, vehicle_id, str(body.start_date),
                         "expense", "insurance", body.premium_cents,
                         "insurance_records", iid, None)
        conn.execute("UPDATE insurance_records SET transaction_id = ? WHERE id = ?",
                     (tid, iid))
    row = conn.execute(
        f"SELECT {COLUMNS} FROM insurance_records WHERE id = ?", (iid,)
    ).fetchone()
    return _row_to_dict(row)
