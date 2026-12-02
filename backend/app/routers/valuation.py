"""车辆折旧估算（spec 二十章）。

直线法：累计折旧 = 购车总成本 × 已持有月数 / 预计使用月数。
- 预计使用月数默认 120（10 年），settings 键 depreciation_months 可调；
- 数据不足（成本全 NULL 或合计为 0）返回 422 不估算（铁律：不编造）；
- 纯估算展示，不写 transactions（非现金流，避免污染账本）。
"""
from __future__ import annotations

import sqlite3
from datetime import date

from fastapi import APIRouter, Depends, HTTPException, Request

from ..db import db_session

router = APIRouter(prefix="/vehicles", tags=["valuation"])

COST_FIELDS = ["base_price_cents", "purchase_tax_cents",
               "registration_fee_cents", "first_year_insurance_cents",
               "options_accessories_cents", "loan_interest_cents"]


def get_db(request: Request):
    with db_session(request.app.state.paths) as conn:
        yield conn


def _months_between(start: date, end: date) -> int:
    return max(0, (end.year - start.year) * 12 + end.month - start.month)


@router.get("/{vehicle_id}/depreciation")
def depreciation(vehicle_id: str,
                 conn: sqlite3.Connection = Depends(get_db)):
    row = conn.execute(
        f"SELECT purchase_date, {', '.join(COST_FIELDS)} "
        "FROM vehicles WHERE id = ?", (vehicle_id,)).fetchone()
    if row is None:
        raise HTTPException(status_code=404, detail={"code": "vehicle_not_found"})
    known = [row[f] for f in COST_FIELDS if row[f] is not None]
    total = sum(known)
    if not known or total <= 0:
        raise HTTPException(status_code=422, detail={
            "code": "insufficient_data",
            "message": "购车成本未录入或为零，无法估算折旧"})
    if not row["purchase_date"]:
        raise HTTPException(status_code=422, detail={
            "code": "insufficient_data",
            "message": "缺少购买日期，无法估算折旧"})
    months_cfg = conn.execute(
        "SELECT value FROM app_settings WHERE key = 'depreciation_months'"
    ).fetchone()
    try:
        useful_months = max(1, int(months_cfg["value"])) if months_cfg else 120
    except (TypeError, ValueError):
        useful_months = 120
    held_months = _months_between(
        date.fromisoformat(str(row["purchase_date"])[:10]), date.today())
    depreciated = min(total, round(total * held_months / useful_months))
    return {
        "vehicle_id": vehicle_id,
        "purchase_cost_cents": total,
        "known_fields": len(known),
        "unknown_fields": len(COST_FIELDS) - len(known),
        "held_months": held_months,
        "useful_months": useful_months,
        "depreciated_cents": depreciated,
        "estimated_value_cents": total - depreciated,
        "monthly_depreciation_cents": round(total / useful_months),
        "method": "straight_line",
    }
