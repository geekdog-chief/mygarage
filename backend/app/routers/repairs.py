"""维修记录 API（spec 六章后半）。历史记录追加式；与故障多对多经 repair_fault_links。"""
from __future__ import annotations

import sqlite3
import uuid
from datetime import date, datetime

from fastapi import APIRouter, Depends, HTTPException, Request

from ..auth import require_write
from ..db import db_session, require_active
from .transactions import create_txn
from ..schemas import RepairRecordIn

router = APIRouter(prefix="/vehicles", tags=["repairs"])

COLUMNS = ("id, vehicle_id, repair_date, odometer, item, amount_cents, "
           "result, resolved, recurred, component_id, transaction_id, "
           "attachment_id, notes, created_at")


def get_db(request: Request):
    with db_session(request.app.state.paths, for_write=True) as conn:
        yield conn


def _get_vehicle_or_404(conn, vehicle_id: str) -> None:
    row = conn.execute("SELECT id FROM vehicles WHERE id = ?", (vehicle_id,)).fetchone()
    if row is None:
        raise HTTPException(status_code=404, detail={"code": "vehicle_not_found"})


def _fault_ids(conn, repair_id: str) -> list[str]:
    rows = conn.execute(
        "SELECT fault_id FROM repair_fault_links WHERE repair_id = ? "
        "ORDER BY fault_id", (repair_id,),
    ).fetchall()
    return [r["fault_id"] for r in rows]


def _row_to_dict(conn, row: sqlite3.Row) -> dict:
    d = dict(row)
    d["repair_date"] = str(d["repair_date"])
    d["fault_ids"] = _fault_ids(conn, d["id"])
    return d


@router.get("/{vehicle_id}/repairs")
def list_repairs(vehicle_id: str, conn: sqlite3.Connection = Depends(get_db)):
    _get_vehicle_or_404(conn, vehicle_id)
    rows = conn.execute(
        f"SELECT {COLUMNS} FROM repair_records "
        "WHERE vehicle_id = ? ORDER BY repair_date DESC, created_at DESC",
        (vehicle_id,),
    ).fetchall()
    return [_row_to_dict(conn, r) for r in rows]


@router.post("/{vehicle_id}/repairs", status_code=201)
def create_repair(vehicle_id: str, body: RepairRecordIn, request: Request,
                  _w=Depends(require_write),
                  conn: sqlite3.Connection = Depends(get_db)):
    _get_vehicle_or_404(conn, vehicle_id)
    require_active(conn, vehicle_id)
    if body.repair_date > date.today():
        raise HTTPException(
            status_code=422,
            detail={"code": "validation_error",
                    "fields": {"repair_date": "future_date_not_allowed"}},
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
    # 关联故障必须全部属于本车（防跨车关联）
    for fid in body.fault_ids:
        row = conn.execute(
            "SELECT id FROM fault_records WHERE id = ? AND vehicle_id = ?",
            (fid, vehicle_id),
        ).fetchone()
        if row is None:
            raise HTTPException(
                status_code=422,
                detail={"code": "validation_error",
                        "fields": {"fault_ids": f"not_found_or_other_vehicle:{fid}"}},
            )
    rid = str(uuid.uuid4())
    conn.execute(
        f"INSERT INTO repair_records ({COLUMNS}) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
        (rid, vehicle_id, str(body.repair_date), body.odometer, body.item,
         body.amount_cents, body.result, int(body.resolved), int(body.recurred),
         None, None, body.attachment_id, body.notes,
         datetime.now().isoformat(timespec="seconds")),
    )
    for fid in body.fault_ids:
        conn.execute(
            "INSERT OR IGNORE INTO repair_fault_links (repair_id, fault_id) "
            "VALUES (?, ?)", (rid, fid),
        )

    if body.amount_cents is not None and body.amount_cents > 0:
        tid = create_txn(conn, vehicle_id, str(body.repair_date),
                         "expense", "repair", body.amount_cents,
                         "repair_records", rid, None)
        conn.execute("UPDATE repair_records SET transaction_id = ? WHERE id = ?",
                     (tid, rid))
    row = conn.execute(
        f"SELECT {COLUMNS} FROM repair_records WHERE id = ?", (rid,)
    ).fetchone()
    return _row_to_dict(conn, row)
