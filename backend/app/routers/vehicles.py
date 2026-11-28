"""车辆档案 API。第一版范围：增删改查 + 状态流转。

裁决 D 项：ownership_records 删除，出售/报废为 status + disposed_at + 财务流水（流水在第三阶段）。
NULL/0 区分：base_price_cents 等 Optional 字段原样入库，不做任何默认值转换。
"""
from __future__ import annotations

import sqlite3
import uuid
from datetime import datetime
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query, Request

from .. import config
from ..db import db_session
from ..auth import require_write
from ..schemas import StatusIn, VehicleIn, VehiclePatch

router = APIRouter(prefix="/vehicles", tags=["vehicles"])

COST_FIELDS = (
    "base_price_cents", "purchase_tax_cents", "registration_fee_cents",
    "first_year_insurance_cents", "options_accessories_cents", "loan_interest_cents",
)

VEHICLE_COLUMNS = (
    "id, brand, model, year, trim, plate_no, vin, power_type, "
    "purchase_date, purchase_odometer, base_price_cents, "
    "purchase_tax_cents, registration_fee_cents, first_year_insurance_cents, "
    "options_accessories_cents, loan_interest_cents, "
    "photo_attachment_id, notes, status, disposed_at, created_at, updated_at"
)


def get_db(request: Request):
    with db_session(request.app.state.paths) as conn:
        yield conn


def _now() -> str:
    return datetime.now().isoformat(timespec="seconds")


def _row_to_dict(row: sqlite3.Row) -> dict:
    d = dict(row)
    if d.get("purchase_date"):
        d["purchase_date"] = str(d["purchase_date"])
    return d


def _get_vehicle_or_404(conn: sqlite3.Connection, vehicle_id: str) -> dict:
    row = conn.execute(
        f"SELECT {VEHICLE_COLUMNS} FROM vehicles WHERE id = ?", (vehicle_id,)
    ).fetchone()
    if row is None:
        raise HTTPException(status_code=404, detail={"code": "vehicle_not_found"})
    return _row_to_dict(row)


def _check_photo_ref(conn, photo_attachment_id: Optional[str]) -> None:
    if photo_attachment_id is None:
        return
    row = conn.execute(
        "SELECT id FROM attachments WHERE id = ?", (photo_attachment_id,)
    ).fetchone()
    if row is None:
        raise HTTPException(
            status_code=422,
            detail={"code": "validation_error", "fields": {"photo_attachment_id": "not_found"}},
        )


@router.get("")
def list_vehicles(
    include_archived: bool = Query(default=False),
    conn: sqlite3.Connection = Depends(get_db),
):
    if include_archived:
        rows = conn.execute(
            f"SELECT {VEHICLE_COLUMNS} FROM vehicles ORDER BY created_at DESC"
        ).fetchall()
    else:
        rows = conn.execute(
            f"SELECT {VEHICLE_COLUMNS} FROM vehicles WHERE status = 'active' "
            "ORDER BY created_at DESC"
        ).fetchall()
    return [_row_to_dict(r) for r in rows]


@router.post("", status_code=201)
def create_vehicle(body: VehicleIn, _w=Depends(require_write), conn: sqlite3.Connection = Depends(get_db)):
    _check_photo_ref(conn, body.photo_attachment_id)
    vehicle_id = str(uuid.uuid4())
    now = _now()
    data = body.model_dump()
    data["purchase_date"] = str(data["purchase_date"]) if data["purchase_date"] else None
    conn.execute(
        f"""INSERT INTO vehicles ({VEHICLE_COLUMNS})
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'active', NULL, ?, ?)""",
        (
            vehicle_id, data["brand"], data["model"], data["year"], data["trim"],
            data["plate_no"], data["vin"], data["power_type"], data["purchase_date"],
            data["purchase_odometer"],
            data["base_price_cents"], data["purchase_tax_cents"],
            data["registration_fee_cents"], data["first_year_insurance_cents"],
            data["options_accessories_cents"], data["loan_interest_cents"],
            data["photo_attachment_id"], data["notes"], now, now,
        ),
    )
    return _get_vehicle_or_404(conn, vehicle_id)


@router.get("/{vehicle_id}")
def get_vehicle(vehicle_id: str, conn: sqlite3.Connection = Depends(get_db)):
    return _get_vehicle_or_404(conn, vehicle_id)


@router.patch("/{vehicle_id}")
def update_vehicle(
    vehicle_id: str,
    body: VehiclePatch,
    _w=Depends(require_write),
    conn: sqlite3.Connection = Depends(get_db),
):
    _get_vehicle_or_404(conn, vehicle_id)
    updates = body.model_dump(exclude_unset=True)
    if not updates:
        raise HTTPException(
            status_code=422,
            detail={"code": "validation_error", "fields": {"body": "empty"}},
        )
    if "purchase_date" in updates:
        updates["purchase_date"] = (
            str(updates["purchase_date"]) if updates["purchase_date"] else None
        )
    if "photo_attachment_id" in updates:
        _check_photo_ref(conn, updates["photo_attachment_id"])
    updates["updated_at"] = _now()
    sets = ", ".join(f"{k} = ?" for k in updates)
    conn.execute(
        f"UPDATE vehicles SET {sets} WHERE id = ?",
        (*updates.values(), vehicle_id),
    )
    return _get_vehicle_or_404(conn, vehicle_id)


@router.post("/{vehicle_id}/status")
def set_status(
    vehicle_id: str,
    body: StatusIn,
    _w=Depends(require_write),
    conn: sqlite3.Connection = Depends(get_db),
):
    _get_vehicle_or_404(conn, vehicle_id)
    disposed_at = _now() if body.status in config.DISPOSAL_STATUSES else None
    conn.execute(
        "UPDATE vehicles SET status = ?, disposed_at = ?, updated_at = ? WHERE id = ?",
        (body.status, disposed_at, _now(), vehicle_id),
    )
    return _get_vehicle_or_404(conn, vehicle_id)


@router.delete("/{vehicle_id}", status_code=204)
def delete_vehicle(
    vehicle_id: str,
    confirm: bool = Query(default=False),
    _w=Depends(require_write),
    conn: sqlite3.Connection = Depends(get_db),
):
    _get_vehicle_or_404(conn, vehicle_id)
    if not confirm:
        raise HTTPException(
            status_code=409,
            detail={"code": "confirm_required",
                    "message": "permanent delete requires confirm=true"},
        )
    conn.execute("DELETE FROM vehicles WHERE id = ?", (vehicle_id,))
