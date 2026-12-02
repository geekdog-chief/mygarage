"""事故记录 API（spec 六章末段）。追加式历史；损失整数分。"""
from __future__ import annotations

import sqlite3
import uuid
from datetime import date, datetime

from fastapi import APIRouter, Depends, HTTPException, Request

from ..auth import require_write
from ..db import db_session, require_active
from .transactions import create_txn
from ..schemas import AccidentRecordIn

router = APIRouter(prefix="/vehicles", tags=["accidents"])

COLUMNS = ("id, vehicle_id, accident_date, location, description, liability, "
           "loss_cents, counterparty, progress, transaction_id, attachment_id, notes, created_at")


def get_db(request: Request):
    with db_session(request.app.state.paths, for_write=True) as conn:
        yield conn


def _get_vehicle_or_404(conn, vehicle_id: str) -> None:
    row = conn.execute("SELECT id FROM vehicles WHERE id = ?", (vehicle_id,)).fetchone()
    if row is None:
        raise HTTPException(status_code=404, detail={"code": "vehicle_not_found"})


def _row_to_dict(row: sqlite3.Row) -> dict:
    d = dict(row)
    d["accident_date"] = str(d["accident_date"])
    return d


@router.get("/{vehicle_id}/accidents")
def list_accidents(vehicle_id: str, conn: sqlite3.Connection = Depends(get_db)):
    _get_vehicle_or_404(conn, vehicle_id)
    rows = conn.execute(
        f"SELECT {COLUMNS} FROM accident_records "
        "WHERE vehicle_id = ? ORDER BY accident_date DESC, created_at DESC",
        (vehicle_id,),
    ).fetchall()
    return [_row_to_dict(r) for r in rows]


@router.post("/{vehicle_id}/accidents", status_code=201)
def create_accident(vehicle_id: str, body: AccidentRecordIn, request: Request,
                    _w=Depends(require_write),
                    conn: sqlite3.Connection = Depends(get_db)):
    _get_vehicle_or_404(conn, vehicle_id)
    require_active(conn, vehicle_id)
    if body.accident_date > date.today():
        raise HTTPException(
            status_code=422,
            detail={"code": "validation_error",
                    "fields": {"accident_date": "future_date_not_allowed"}},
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
    aid = str(uuid.uuid4())
    conn.execute(
        f"INSERT INTO accident_records ({COLUMNS}) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
        (aid, vehicle_id, str(body.accident_date), body.location, body.description,
         body.liability, body.loss_cents, body.counterparty, body.progress,
         None, body.attachment_id, body.notes,
         datetime.now().isoformat(timespec="seconds")),
    )
    if body.loss_cents is not None and body.loss_cents > 0:
        tid = create_txn(conn, vehicle_id, str(body.accident_date),
                         "expense", "other", body.loss_cents,
                         "accident_records", aid, None)
        conn.execute("UPDATE accident_records SET transaction_id = ? WHERE id = ?",
                     (tid, aid))
    row = conn.execute(
        f"SELECT {COLUMNS} FROM accident_records WHERE id = ?", (aid,)
    ).fetchone()
    return _row_to_dict(row)
    row = conn.execute(
        f"SELECT {COLUMNS} FROM accident_records WHERE id = ?", (aid,)
    ).fetchone()
