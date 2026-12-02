"""统一财务账本（spec 十五）：流水查询、手工杂费、多口径汇总。"""
from __future__ import annotations

import sqlite3
import uuid
from datetime import datetime

from fastapi import APIRouter, Depends, HTTPException, Request

from ..auth import require_write
from ..db import db_session
from ..schemas import TransactionIn

router = APIRouter(prefix="/transactions", tags=["finance"])

COLUMNS = ("id, vehicle_id, txn_date, direction, category, "
           "amount_cents, ref_table, ref_id, notes, created_at")


def get_db(request: Request):
    # 只读连接：GET 端点不得标记脏（审计 P2-5）
    with db_session(request.app.state.paths) as conn:
        yield conn


def get_db_w(request: Request):
    # 写连接：提交后标记脏（触发自动备份）
    with db_session(request.app.state.paths, for_write=True) as conn:
        yield conn


def create_txn(conn: sqlite3.Connection, vehicle_id: str, txn_date: str,
               direction: str, category: str, amount_cents: int,
               ref_table: str | None, ref_id: str | None,
               notes: str | None = None) -> str:
    """业务模块同事务调用：生成流水。同 ref 已存在则复用（防重复记账）。"""
    if ref_table is not None:
        existing = conn.execute(
            "SELECT id FROM transactions WHERE ref_table = ? AND ref_id = ?",
            (ref_table, ref_id),
        ).fetchone()
        if existing is not None:
            return existing["id"]
    tid = str(uuid.uuid4())
    conn.execute(
        f"INSERT INTO transactions ({COLUMNS}) VALUES (?,?,?,?,?,?,?,?,?,?)",
        (tid, vehicle_id, txn_date, direction, category, amount_cents,
         ref_table, ref_id, notes, datetime.now().isoformat(timespec="seconds")),
    )
    return tid


def _row_to_dict(row: sqlite3.Row) -> dict:
    d = dict(row)
    d["txn_date"] = str(d["txn_date"])
    return d


@router.get("")
def list_transactions(vehicle_id: str | None = None,
                      year: int | None = None,
                      conn: sqlite3.Connection = Depends(get_db)):
    sql = f"SELECT {COLUMNS} FROM transactions WHERE 1=1"
    params: list = []
    if vehicle_id:
        sql += " AND vehicle_id = ?"
        params.append(vehicle_id)
    if year:
        sql += " AND strftime('%Y', txn_date) = ?"
        params.append(str(year))
    sql += " ORDER BY txn_date DESC, created_at DESC"
    return [_row_to_dict(r) for r in conn.execute(sql, params).fetchall()]


@router.post("", status_code=201)
def create_transaction(body: TransactionIn, request: Request,
                       _w=Depends(require_write),
                       conn: sqlite3.Connection = Depends(get_db)):
    row = conn.execute(
        "SELECT id FROM vehicles WHERE id = ?", (body.vehicle_id,)).fetchone()
    if row is None:
        raise HTTPException(status_code=404, detail={"code": "vehicle_not_found"})
    tid = create_txn(conn, body.vehicle_id, str(body.txn_date), body.direction,
                     body.category, body.amount_cents, None, None, body.notes)
    rec = conn.execute(
        f"SELECT {COLUMNS} FROM transactions WHERE id = ?", (tid,)).fetchone()
    return _row_to_dict(rec)


@router.get("/summary")
def summary(conn: sqlite3.Connection = Depends(get_db_w)):
    """四口径汇总 + 数据覆盖说明（spec 十四：数据不完整必须显示统计限制）。"""
    rows = conn.execute(
        f"SELECT {COLUMNS} FROM transactions ORDER BY txn_date").fetchall()
    by_year: dict = {}
    by_category: dict = {}
    by_vehicle: dict = {}
    total_expense = 0
    total_income = 0
    for r in rows:
        d = _row_to_dict(r)
        year = d["txn_date"][:4]
        for bucket, key in ((by_year, year), (by_category, d["category"]),
                            (by_vehicle, d["vehicle_id"])):
            e = bucket.setdefault(key, {"expense_cents": 0, "income_cents": 0})
            if d["direction"] == "expense":
                e["expense_cents"] += d["amount_cents"]
            else:
                e["income_cents"] += d["amount_cents"]
        if d["direction"] == "expense":
            total_expense += d["amount_cents"]
        else:
            total_income += d["amount_cents"]
    # 审计整改：识别未知数据——有业务记录但无购车流水（成本未进账本）的车辆清单，
    # 以及全库未知计数；不完整账本不得呈现为完整结果
    biz_vehicles = {r["vehicle_id"] for r in conn.execute(
        "SELECT DISTINCT vehicle_id FROM energy_records UNION "
        "SELECT DISTINCT vehicle_id FROM maintenance_records UNION "
        "SELECT DISTINCT vehicle_id FROM repair_records UNION "
        "SELECT DISTINCT vehicle_id FROM insurance_records").fetchall()}
    purchase_vehicles = {r["vehicle_id"] for r in conn.execute(
        "SELECT DISTINCT vehicle_id FROM transactions "
        "WHERE category = 'purchase'").fetchall()}
    missing_purchase = sorted(biz_vehicles - purchase_vehicles)
    unknown_cost_fields = conn.execute(
        "SELECT COUNT(*) AS c FROM vehicles WHERE "
        "base_price_cents IS NULL AND purchase_tax_cents IS NULL AND "
        "registration_fee_cents IS NULL AND first_year_insurance_cents IS NULL AND "
        "options_accessories_cents IS NULL AND loan_interest_cents IS NULL").fetchone()["c"]
    return {
        "by_year": [{"year": k, **v} for k, v in sorted(by_year.items())],
        "by_category": [{"category": k, **v} for k, v in sorted(by_category.items())],
        "by_vehicle": [{"vehicle_id": k, **v} for k, v in sorted(by_vehicle.items())],
        "lifecycle": {
            "expense_cents": total_expense,
            "income_cents": total_income,
            "net_cents": total_income - total_expense,
        },
        "coverage": {
            "txn_count": len(rows),
            "first_date": rows[0]["txn_date"] if rows else None,
            "last_date": rows[-1]["txn_date"] if rows else None,
            "incomplete": bool(missing_purchase or unknown_cost_fields),
            "missing_purchase_vehicle_ids": missing_purchase,
            "vehicles_with_unknown_cost_fields": unknown_cost_fields,
        },
    }
