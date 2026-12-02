"""保养记录 API。

历史默认追加式；2026-12-03 起开放纠错编辑（用户批准）：PATCH 可改
日期/里程/项目/金额/备注/附件，每次修改写 edit_audits 审计（旧值留痕），
金额变动在同事务内联动镜像流水。仍无删除端点。"""
from __future__ import annotations

import sqlite3
import uuid
from datetime import date, datetime

from fastapi import APIRouter, Depends, HTTPException, Request

from ..auth import require_write
from ..db import db_session, require_active
from .transactions import create_txn
from ..schemas import MaintenanceRecordIn, MaintenanceRecordPatch

router = APIRouter(prefix="/vehicles", tags=["maintenance"])

COLUMNS = ("id, vehicle_id, record_date, odometer, item, amount_cents, "
           "component_id, transaction_id, attachment_id, notes, created_at, "
           "edited_at")


def get_db(request: Request):
    # 只读：GET 列表不标记脏（修原误用写连接缺陷）
    with db_session(request.app.state.paths) as conn:
        yield conn


def get_db_w(request: Request):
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
                  conn: sqlite3.Connection = Depends(get_db_w)):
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
        f"INSERT INTO maintenance_records ({COLUMNS}) VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
        (rid, vehicle_id, str(body.record_date), body.odometer, body.item,
         body.amount_cents, None, None, body.attachment_id, body.notes,
         datetime.now().isoformat(timespec="seconds"), None),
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


@router.patch("/{vehicle_id}/maintenance/{record_id}")
def update_record(vehicle_id: str, record_id: str,
                  body: MaintenanceRecordPatch,
                  _w=Depends(require_write),
                  conn: sqlite3.Connection = Depends(get_db_w)):
    """纠错编辑保养记录：改值+审计+金额联动镜像流水，单事务幂等。"""
    _get_vehicle_or_404(conn, vehicle_id)
    require_active(conn, vehicle_id)
    row = conn.execute(
        f"SELECT {COLUMNS} FROM maintenance_records "
        "WHERE id = ? AND vehicle_id = ?",
        (record_id, vehicle_id),
    ).fetchone()
    if row is None:
        raise HTTPException(status_code=404, detail={"code": "record_not_found"})
    cur = dict(row)
    updates = body.model_dump(exclude_unset=True)
    if not updates:
        raise HTTPException(status_code=400, detail={"code": "empty_patch"})
    if updates.get("record_date") is not None and updates["record_date"] > date.today():
        raise HTTPException(
            status_code=422,
            detail={"code": "validation_error",
                    "fields": {"record_date": "future_date_not_allowed"}})
    if updates.get("attachment_id") is not None:
        att = conn.execute("SELECT id FROM attachments WHERE id = ?",
                           (updates["attachment_id"],)).fetchone()
        if att is None:
            raise HTTPException(
                status_code=422,
                detail={"code": "validation_error",
                        "fields": {"attachment_id": "not_found"}})
    changes = {k: v for k, v in updates.items() if v != cur.get(k)}
    if not changes:
        return _row_to_dict(row)  # 幂等：同值重复提交=无操作成功
    merged = {**cur, **changes}
    now = datetime.now().isoformat(timespec="seconds")
    conn.execute(
        "UPDATE maintenance_records SET record_date = ?, odometer = ?, "
        "item = ?, amount_cents = ?, notes = ?, attachment_id = ?, "
        "edited_at = ? WHERE id = ?",
        (str(merged["record_date"]), merged["odometer"], merged["item"],
         merged["amount_cents"], merged["notes"], merged["attachment_id"],
         now, record_id),
    )
    txn_id = merged["transaction_id"]
    if "amount_cents" in changes:
        new_amt = changes["amount_cents"]
        if txn_id is not None:
            if new_amt is not None and new_amt > 0:
                conn.execute("UPDATE transactions SET amount_cents = ? "
                             "WHERE id = ?", (new_amt, txn_id))
            else:
                conn.execute("DELETE FROM transactions WHERE id = ?", (txn_id,))
                conn.execute("UPDATE maintenance_records SET transaction_id = NULL "
                             "WHERE id = ?", (record_id,))
                txn_id = None
        elif new_amt is not None and new_amt > 0:
            tid = create_txn(conn, vehicle_id, str(merged["record_date"]),
                             "expense", "maintenance", new_amt,
                             "maintenance_records", record_id, None)
            conn.execute("UPDATE maintenance_records SET transaction_id = ? "
                         "WHERE id = ?", (tid, record_id))
            txn_id = tid
    if "record_date" in changes and txn_id is not None:
        conn.execute("UPDATE transactions SET txn_date = ? WHERE id = ?",
                     (str(changes["record_date"]), txn_id))
    import json as _json
    for k, v in changes.items():
        conn.execute(
            "INSERT INTO edit_audits (id, table_name, record_id, field_name, "
            "old_value, new_value, edited_at) VALUES (?,?,?,?,?,?,?)",
            (str(uuid.uuid4()), "maintenance_records", record_id, k,
             _json.dumps(cur.get(k), ensure_ascii=False, default=str),
             _json.dumps(v, ensure_ascii=False, default=str), now),
        )
    row = conn.execute(
        f"SELECT {COLUMNS} FROM maintenance_records WHERE id = ?",
        (record_id,)).fetchone()
    return _row_to_dict(row)
