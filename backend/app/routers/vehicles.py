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
from ..routers.transactions import create_txn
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
    # 只读连接：GET 端点不得标记脏（审计 P2-5）
    with db_session(request.app.state.paths) as conn:
        yield conn


def get_db_w(request: Request):
    # 写连接：提交后标记脏（触发自动备份）
    with db_session(request.app.state.paths, for_write=True) as conn:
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
def create_vehicle(body: VehicleIn, _w=Depends(require_write), conn: sqlite3.Connection = Depends(get_db_w)):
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
    # 审计整改：购车成本合计进账本（purchase 类），金额>0 才记账（整数分）
    cost_sum = sum(data[k] or 0 for k in COST_FIELDS)
    if cost_sum > 0:
        create_txn(conn, vehicle_id,
                   data["purchase_date"] or now[:10],
                   "expense", "purchase", cost_sum,
                   "vehicles", vehicle_id, "购车成本合计")
    return _get_vehicle_or_404(conn, vehicle_id)


@router.get("/{vehicle_id}")
def get_vehicle(vehicle_id: str, conn: sqlite3.Connection = Depends(get_db_w)):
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
    # 购车成本字段变更：差额补记（追加式纪律，不改历史流水）
    cost_keys_in_update = [k for k in updates if k in COST_FIELDS]
    if cost_keys_in_update:
        old = conn.execute(
            f"SELECT {', '.join(COST_FIELDS)} FROM vehicles WHERE id = ?",
            (vehicle_id,)).fetchone()
        old_sum = sum(old[k] or 0 for k in COST_FIELDS)
        new_sum = old_sum
        for k in cost_keys_in_update:
            new_sum += (updates[k] or 0) - (old[k] or 0)
        diff = new_sum - old_sum
        # 独立 ref：主记录已占 (vehicles, vid)，补记须用不同 ref 否则被复用吞掉
        cost_ref = f"vehicles_cost:{vehicle_id}:{_now()[:10]}"
        if diff > 0:
            create_txn(conn, vehicle_id, _now()[:10],
                       "expense", "purchase", diff,
                       "vehicles_cost", cost_ref, "购车成本补记")
        elif diff < 0:
            create_txn(conn, vehicle_id, _now()[:10],
                       "income", "other_income", -diff,
                       "vehicles_cost", cost_ref, "购车成本调减对冲")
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
    # 审计整改：sold/scrapped 只能通过处置模块（生成处置记录+售车/报废流水），
    # 本接口直接置处置态会架空正式流程并漏账 -> 409
    if body.status in config.DISPOSAL_STATUSES:
        raise HTTPException(status_code=409, detail={
            "code": "use_disposal_module",
            "message": "sold/scrapped must go through the disposal module"})
    conn.execute(
        "UPDATE vehicles SET status = ?, disposed_at = NULL, updated_at = ? WHERE id = ?",
        (body.status, _now(), vehicle_id),
    )
    return _get_vehicle_or_404(conn, vehicle_id)


@router.delete("/{vehicle_id}", status_code=204)
def delete_vehicle(
    vehicle_id: str,
    request: Request,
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
    # 统一约束（审计整改）：新业务模块落地时必须加入 BUSINESS_TABLES 及附件引用检查，
    # 否则彻底删除会因外键失败。顺序按外键依赖：被引用的表在后
    # （component_records 引用 repairs/maintenance；reminders 引用 vehicles）。
    # transactions 含 vehicle_id 外键，必须在 vehicles 之前清；
    # 它只引用 vehicles，顺序置于业务表之后即可
    BUSINESS_TABLES = ["component_records", "vehicle_odometer_logs",
                       "maintenance_records", "fault_records", "repair_records", "energy_records", "insurance_records", "inspection_records", "accident_records", "disposal_records",
                       "maintenance_rules", "reminders", "transactions"]
    # 仅含 attachment_id 列的表才参与附件收集；新模块无附件列时只加 BUSINESS_TABLES
    ATTACH_COL_TABLES = ["vehicle_odometer_logs", "maintenance_records",
                         "fault_records", "repair_records", "insurance_records", "inspection_records", "accident_records"]
    ATTACHMENT_REFS = [
        ("vehicles", "photo_attachment_id"),
        ("vehicle_odometer_logs", "attachment_id"),
        ("maintenance_records", "attachment_id"),
        ("fault_records", "attachment_id"),
        ("repair_records", "attachment_id"),
        ("insurance_records", "attachment_id"),
        ("inspection_records", "attachment_id"),
        ("accident_records", "attachment_id"),
        ("ai_imports", "attachment_id"),
    ]
    vehicle = conn.execute(
        "SELECT photo_attachment_id FROM vehicles WHERE id = ?", (vehicle_id,)
    ).fetchone()
    attached = set()
    if vehicle["photo_attachment_id"]:
        attached.add(vehicle["photo_attachment_id"])
    for t in ATTACH_COL_TABLES:
        rows = conn.execute(
            f"SELECT attachment_id FROM {t} WHERE vehicle_id = ? "
            "AND attachment_id IS NOT NULL", (vehicle_id,),
        ).fetchall()
        attached.update(r["attachment_id"] for r in rows)
    # 同一事务：先业务行、后车辆行、再清孤儿附件记录；异常整体回滚
    # repair_fault_links 无 vehicle_id 列，须先于 repair_records 显式清理
    conn.execute(
        "DELETE FROM repair_fault_links WHERE repair_id IN "
        "(SELECT id FROM repair_records WHERE vehicle_id = ?)", (vehicle_id,))
    for t in BUSINESS_TABLES:
        conn.execute(f"DELETE FROM {t} WHERE vehicle_id = ?", (vehicle_id,))
    conn.execute("DELETE FROM vehicles WHERE id = ?", (vehicle_id,))
    orphan_files = []
    for aid in attached:
        ref_count = sum(
            conn.execute(
                f"SELECT COUNT(*) AS c FROM {tbl} WHERE {col} = ?", (aid,)
            ).fetchone()["c"]
            for tbl, col in ATTACHMENT_REFS
        )
        if ref_count == 0:  # 专属附件才删；被其他记录共享的保留
            row = conn.execute(
                "SELECT category, stored_name FROM attachments WHERE id = ?", (aid,)
            ).fetchone()
            if row is not None:
                conn.execute("DELETE FROM attachments WHERE id = ?", (aid,))
                orphan_files.append(row)
    # 事务先显式提交；提交成功后再清理物理文件。
    # 文件删除失败仅留孤儿文件；库记录已删，无"DB 引用文件已消失"。
    conn.commit()
    for row in orphan_files:
        f = (request.app.state.paths["attachments"]
             / row["category"] / row["stored_name"])
        if f.exists():
            try:
                f.unlink()
            except OSError:
                pass