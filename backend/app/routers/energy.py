"""能源记录 API（spec 六章）。金额整数分；单价 = 金额/量 自动计算。"""
from __future__ import annotations

import sqlite3
import uuid
from datetime import datetime

from fastapi import APIRouter, Depends, HTTPException, Request

from ..auth import require_write
from ..db import db_session, require_active
from .transactions import create_txn
from ..schemas import EnergyRecordIn

router = APIRouter(prefix="/vehicles", tags=["energy"])

COLUMNS = ("id, vehicle_id, energy_time, energy_type, amount_cents, "
           "quantity, unit, unit_price, is_full, transaction_id, notes, created_at")


def get_db(request: Request):
    with db_session(request.app.state.paths, for_write=True) as conn:
        yield conn


def _get_vehicle_or_404(conn, vehicle_id: str) -> None:
    row = conn.execute("SELECT id FROM vehicles WHERE id = ?", (vehicle_id,)).fetchone()
    if row is None:
        raise HTTPException(status_code=404, detail={"code": "vehicle_not_found"})


def _row_to_dict(row: sqlite3.Row) -> dict:
    return dict(row)


DEFAULT_UNITS = {"fuel": "L", "charging": "kWh"}


@router.get("/{vehicle_id}/energy")
def list_energy(vehicle_id: str, conn: sqlite3.Connection = Depends(get_db)):
    _get_vehicle_or_404(conn, vehicle_id)
    rows = conn.execute(
        f"SELECT {COLUMNS} FROM energy_records "
        "WHERE vehicle_id = ? ORDER BY energy_time DESC, created_at DESC",
        (vehicle_id,),
    ).fetchall()
    return [_row_to_dict(r) for r in rows]


@router.post("/{vehicle_id}/energy", status_code=201)
def create_energy(vehicle_id: str, body: EnergyRecordIn, request: Request,
                  _w=Depends(require_write),
                  conn: sqlite3.Connection = Depends(get_db)):
    _get_vehicle_or_404(conn, vehicle_id)
    require_active(conn, vehicle_id)
    # 能源类型与动力类型匹配校验（后端最终校验）
    vrow = conn.execute(
        "SELECT power_type FROM vehicles WHERE id = ?", (vehicle_id,)).fetchone()
    pt = vrow["power_type"]
    if pt == "ev" and body.energy_type == "fuel":
        raise HTTPException(
            status_code=422,
            detail={"code": "validation_error",
                    "fields": {"energy_type": "ev_cannot_use_fuel"}},
        )
    if pt in ("gasoline", "diesel") and body.energy_type == "charging":
        raise HTTPException(
            status_code=422,
            detail={"code": "validation_error",
                    "fields": {"energy_type": "ice_cannot_use_charging"}},
        )
    # phev / hybrid / other：允许对应能源记录
    if body.energy_time > datetime.now():
        raise HTTPException(
            status_code=422,
            detail={"code": "validation_error",
                    "fields": {"energy_time": "future_time_not_allowed"}},
        )
    # 单价自动计算：金额与量齐全且未显式填单价
    unit_price = body.unit_price
    if unit_price is None and body.amount_cents is not None \
            and body.quantity is not None and body.quantity > 0:
        unit_price = body.amount_cents / body.quantity
    unit = body.unit or DEFAULT_UNITS.get(body.energy_type)
    eid = str(uuid.uuid4())
    conn.execute(
        f"INSERT INTO energy_records ({COLUMNS}) VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
        (eid, vehicle_id, body.energy_time.isoformat(timespec="seconds"),
         body.energy_type, body.amount_cents, body.quantity, unit, unit_price,
         int(body.is_full), None, body.notes,
         datetime.now().isoformat(timespec="seconds")),
    )
    if body.amount_cents is not None and body.amount_cents > 0:
        tid = create_txn(conn, vehicle_id, str(body.energy_time)[:10],
                         "expense", "energy", body.amount_cents,
                         "energy_records", eid, None)
        conn.execute("UPDATE energy_records SET transaction_id = ? WHERE id = ?",
                     (tid, eid))
    row = conn.execute(
        f"SELECT {COLUMNS} FROM energy_records WHERE id = ?", (eid,)
    ).fetchone()
    return _row_to_dict(row)
