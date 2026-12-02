"""零部件目录 API（spec 六章前段）。禁止游离：必须经本车维修或保养记录引用。"""
from __future__ import annotations

import sqlite3
import uuid
from datetime import datetime

from fastapi import APIRouter, Depends, HTTPException, Request

from ..auth import require_write
from ..db import db_session, require_active
from .transactions import create_txn
from ..schemas import ComponentRecordIn

router = APIRouter(prefix="/vehicles", tags=["components"])

COLUMNS = ("id, vehicle_id, name, brand, model, part_position, "
           "unit_price_cents, purchase_channel, warranty, notes, "
           "repair_id, maintenance_id, transaction_id, created_at")

SOURCE_SQL = """
SELECT {c},
       r.repair_date  AS src_repair_date,  r.item  AS src_repair_item,
       r.odometer     AS src_repair_odometer,
       m.record_date  AS src_maint_date,   m.item  AS src_maint_item,
       m.odometer     AS src_maint_odometer
FROM component_records c
LEFT JOIN repair_records r      ON r.id = c.repair_id
LEFT JOIN maintenance_records m ON m.id = c.maintenance_id
""".format(c=", ".join("c." + f for f in COLUMNS.split(", ")))


def get_db(request: Request):
    with db_session(request.app.state.paths, for_write=True) as conn:
        yield conn


def _get_vehicle_or_404(conn, vehicle_id: str) -> None:
    row = conn.execute("SELECT id FROM vehicles WHERE id = ?", (vehicle_id,)).fetchone()
    if row is None:
        raise HTTPException(status_code=404, detail={"code": "vehicle_not_found"})


def _row_to_dict(row: sqlite3.Row) -> dict:
    d = dict(row)
    src = []
    if d["repair_id"]:
        odo = d.pop("src_repair_odometer")
        src.append({"kind": "repair",
                    "date": str(d.pop("src_repair_date")),
                    "item": d.pop("src_repair_item"),
                    "odometer": odo})  # 来源记录里程回显，不重复存储
    else:
        d.pop("src_repair_date"); d.pop("src_repair_item")
        d.pop("src_repair_odometer")
    if d["maintenance_id"]:
        odo = d.pop("src_maint_odometer")
        src.append({"kind": "maintenance",
                    "date": str(d.pop("src_maint_date")),
                    "item": d.pop("src_maint_item"),
                    "odometer": odo})
    else:
        d.pop("src_maint_date"); d.pop("src_maint_item")
        d.pop("src_maint_odometer")
    d["sources"] = src
    return d


def _check_source(conn, vehicle_id: str, body: ComponentRecordIn) -> None:
    if body.repair_id is None and body.maintenance_id is None:
        raise HTTPException(
            status_code=422,
            detail={"code": "validation_error",
                    "fields": {"source": "repair_id_or_maintenance_id_required"}},
        )
    if body.repair_id is not None:
        row = conn.execute(
            "SELECT id FROM repair_records WHERE id = ? AND vehicle_id = ?",
            (body.repair_id, vehicle_id),
        ).fetchone()
        if row is None:
            raise HTTPException(
                status_code=422,
                detail={"code": "validation_error",
                        "fields": {"repair_id": "not_found_or_other_vehicle"}},
            )
    if body.maintenance_id is not None:
        row = conn.execute(
            "SELECT id FROM maintenance_records WHERE id = ? AND vehicle_id = ?",
            (body.maintenance_id, vehicle_id),
        ).fetchone()
        if row is None:
            raise HTTPException(
                status_code=422,
                detail={"code": "validation_error",
                        "fields": {"maintenance_id": "not_found_or_other_vehicle"}},
            )


@router.get("/{vehicle_id}/components")
def list_components(vehicle_id: str, conn: sqlite3.Connection = Depends(get_db)):
    _get_vehicle_or_404(conn, vehicle_id)
    rows = conn.execute(
        SOURCE_SQL + "WHERE c.vehicle_id = ? ORDER BY c.created_at DESC",
        (vehicle_id,),
    ).fetchall()
    return [_row_to_dict(r) for r in rows]


@router.post("/{vehicle_id}/components", status_code=201)
def create_component(vehicle_id: str, body: ComponentRecordIn, request: Request,
                     _w=Depends(require_write),
                     conn: sqlite3.Connection = Depends(get_db)):
    _get_vehicle_or_404(conn, vehicle_id)
    require_active(conn, vehicle_id)
    _check_source(conn, vehicle_id, body)
    cid = str(uuid.uuid4())
    conn.execute(
        f"INSERT INTO component_records ({COLUMNS}) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
        (cid, vehicle_id, body.name, body.brand, body.model, body.part_position,
         body.unit_price_cents, body.purchase_channel, body.warranty, body.notes,
         body.repair_id, body.maintenance_id, None,
         datetime.now().isoformat(timespec="seconds")),
    )
    # 零部件不独立生成流水（spec 十五：与业务记录关联同一 transaction_id）
    src_txn = None
    if body.repair_id is not None:
        r = conn.execute("SELECT transaction_id FROM repair_records WHERE id = ?",
                         (body.repair_id,)).fetchone()
        src_txn = r["transaction_id"] if r else None
    if src_txn is None and body.maintenance_id is not None:
        r = conn.execute("SELECT transaction_id FROM maintenance_records WHERE id = ?",
                         (body.maintenance_id,)).fetchone()
        src_txn = r["transaction_id"] if r else None
    if src_txn is not None:
        conn.execute("UPDATE component_records SET transaction_id = ? WHERE id = ?",
                     (src_txn, cid))
    row = conn.execute(
        SOURCE_SQL + "WHERE c.id = ?", (cid,),
    ).fetchone()
    return _row_to_dict(row)
