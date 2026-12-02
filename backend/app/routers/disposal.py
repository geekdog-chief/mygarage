"""出售/报废处置 API（spec 六章末）。创建记录与车辆状态流转在同一事务完成。

spec：出售或报废不改变历史，但车辆状态改为非 active，不能继续添加业务记录。
车辆彻底删除（confirm=true）仍可执行，删除逻辑独立于此。
"""
from __future__ import annotations

import sqlite3
import uuid
from datetime import date, datetime

from fastapi import APIRouter, Depends, HTTPException, Request

from ..auth import require_write
from ..db import db_session
from .transactions import create_txn
from ..schemas import DisposalRecordIn

router = APIRouter(prefix="/vehicles", tags=["disposal"])

COLUMNS = ("id, vehicle_id, disposal_date, method, price_cents, "
           "party, notes, created_at")

STATUS_BY_METHOD = {"sold": "sold", "scrapped": "scrapped"}


def get_db(request: Request):
    with db_session(request.app.state.paths, for_write=True) as conn:
        yield conn


@router.get("/{vehicle_id}/disposal")
def get_disposal(vehicle_id: str, conn: sqlite3.Connection = Depends(get_db)):
    row = conn.execute("SELECT id FROM vehicles WHERE id = ?", (vehicle_id,)).fetchone()
    if row is None:
        raise HTTPException(status_code=404, detail={"code": "vehicle_not_found"})
    rec = conn.execute(
        f"SELECT {COLUMNS} FROM disposal_records WHERE vehicle_id = ?",
        (vehicle_id,),
    ).fetchone()
    if rec is None:
        return None
    d = dict(rec)
    d["disposal_date"] = str(d["disposal_date"])
    return d


@router.post("/{vehicle_id}/disposal", status_code=201)
def create_disposal(vehicle_id: str, body: DisposalRecordIn, request: Request,
                    _w=Depends(require_write),
                    conn: sqlite3.Connection = Depends(get_db)):
    vrow = conn.execute(
        "SELECT id, status FROM vehicles WHERE id = ?", (vehicle_id,)).fetchone()
    if vrow is None:
        raise HTTPException(status_code=404, detail={"code": "vehicle_not_found"})
    if vrow["status"] != "active":
        raise HTTPException(status_code=409,
                            detail={"code": "vehicle_already_disposed"})
    if body.disposal_date > date.today():
        raise HTTPException(
            status_code=422,
            detail={"code": "validation_error",
                    "fields": {"disposal_date": "future_date_not_allowed"}},
        )
    existing = conn.execute(
        "SELECT id FROM disposal_records WHERE vehicle_id = ?", (vehicle_id,),
    ).fetchone()
    if existing is not None:
        raise HTTPException(status_code=409,
                            detail={"code": "vehicle_already_disposed"})
    did = str(uuid.uuid4())
    # 同事务：处置记录 + 车辆状态流转 + 收入流水；任一失败整体回滚
    conn.execute(
        f"INSERT INTO disposal_records ({COLUMNS}) VALUES (?,?,?,?,?,?,?,?)",
        (did, vehicle_id, str(body.disposal_date), body.method, body.price_cents,
         body.party, body.notes,
         datetime.now().isoformat(timespec="seconds")),
    )
    conn.execute(
        "UPDATE vehicles SET status = ?, disposed_at = ?, "
        "updated_at = ? WHERE id = ?",
        (STATUS_BY_METHOD[body.method],
         datetime.now().isoformat(timespec="seconds"),
         datetime.now().isoformat(timespec="seconds"), vehicle_id),
    )
    if body.price_cents is not None and body.price_cents > 0:
        inc_cat = "sale" if body.method == "sold" else "scrap"
        create_txn(conn, vehicle_id, str(body.disposal_date),
                   "income", inc_cat, body.price_cents,
                   "disposal_records", did, None)
    rec = conn.execute(
        f"SELECT {COLUMNS} FROM disposal_records WHERE id = ?", (did,)).fetchone()
    d = dict(rec)
    d["disposal_date"] = str(d["disposal_date"])
    return d
