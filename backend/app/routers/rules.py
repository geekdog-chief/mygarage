"""保养周期规则 API（spec 十章）。追加式，无修改/删除端点。

规则要点：
- 时间间隔与里程间隔至少填一个，达任一条件即触发提醒（计算在 reminders 引擎）。
- source 区分厂家参考（reference）与用户自定义（custom），分开保存互不覆盖。
- 无可靠里程不得凭空推算：引擎只使用真实保养记录/里程日志中的 odometer。
"""
from __future__ import annotations

import sqlite3
import uuid
from datetime import datetime

from fastapi import APIRouter, Depends, HTTPException, Request

from ..auth import require_write
from ..db import db_session, require_active
from ..schemas import MaintenanceRuleIn, MaintenanceRulePatch

router = APIRouter(prefix="/vehicles", tags=["maintenance-rules"])

COLUMNS = ("id, vehicle_id, item, interval_days, interval_km, "
           "lead_days, source, notes, created_at")


def get_db(request: Request):
    # 只读连接：GET 端点不得标记脏（审计 P2-5）
    with db_session(request.app.state.paths) as conn:
        yield conn


def get_db_w(request: Request):
    # 写连接：提交后标记脏（触发自动备份）
    with db_session(request.app.state.paths, for_write=True) as conn:
        yield conn


def _get_vehicle_or_404(conn, vehicle_id: str) -> None:
    row = conn.execute("SELECT id FROM vehicles WHERE id = ?", (vehicle_id,)).fetchone()
    if row is None:
        raise HTTPException(status_code=404, detail={"code": "vehicle_not_found"})


def _row_to_dict(row: sqlite3.Row) -> dict:
    return dict(row)


@router.get("/{vehicle_id}/rules")
def list_rules(vehicle_id: str, conn: sqlite3.Connection = Depends(get_db)):
    _get_vehicle_or_404(conn, vehicle_id)
    rows = conn.execute(
        f"SELECT {COLUMNS} FROM maintenance_rules "
        "WHERE vehicle_id = ? ORDER BY created_at DESC",
        (vehicle_id,),
    ).fetchall()
    return [_row_to_dict(r) for r in rows]


@router.post("/{vehicle_id}/rules", status_code=201)
def create_rule(vehicle_id: str, body: MaintenanceRuleIn, _w=Depends(require_write),
                conn: sqlite3.Connection = Depends(get_db_w)):
    _get_vehicle_or_404(conn, vehicle_id)
    require_active(conn, vehicle_id)
    rid = str(uuid.uuid4())
    conn.execute(
        f"INSERT INTO maintenance_rules ({COLUMNS}) VALUES (?,?,?,?,?,?,?,?,?)",
        (rid, vehicle_id, body.item, body.interval_days, body.interval_km,
         body.lead_days, body.source, body.notes,
         datetime.now().isoformat(timespec="seconds")),
    )
    row = conn.execute(
        f"SELECT {COLUMNS} FROM maintenance_rules WHERE id = ?", (rid,)
    ).fetchone()
    return _row_to_dict(row)

def _get_rule_or_404(conn, vehicle_id: str, rule_id: str):
    row = conn.execute(
        "SELECT * FROM maintenance_rules WHERE id = ? AND vehicle_id = ?",
        (rule_id, vehicle_id),
    ).fetchone()
    if row is None:
        raise HTTPException(status_code=404, detail={"code": "rule_not_found"})
    return row


@router.patch("/{vehicle_id}/rules/{rule_id}")
def update_rule(vehicle_id: str, rule_id: str, body: MaintenanceRulePatch,
                _w=Depends(require_write),
                conn: sqlite3.Connection = Depends(get_db_w)):
    """修改保养规则：部分字段更新，改后仍须至少一个条件。"""
    _get_vehicle_or_404(conn, vehicle_id)
    require_active(conn, vehicle_id)
    row = _get_rule_or_404(conn, vehicle_id, rule_id)
    cur = dict(row)
    updates = body.model_dump(exclude_unset=True)
    if not updates:
        raise HTTPException(status_code=400, detail={"code": "empty_patch"})
    for k, v in updates.items():
        cur[k] = v
    if cur["interval_days"] is None and cur["interval_km"] is None:
        raise HTTPException(status_code=422,
                            detail={"code": "no_interval"})
    conn.execute(
        "UPDATE maintenance_rules SET item = ?, interval_days = ?, "
        "interval_km = ?, lead_days = ?, notes = ? WHERE id = ?",
        (cur["item"], cur["interval_days"], cur["interval_km"],
         cur["lead_days"], cur["notes"], rule_id),
    )
    return _row_to_dict(conn.execute(
        f"SELECT {COLUMNS} FROM maintenance_rules WHERE id = ?",
        (rule_id,)).fetchone())


@router.delete("/{vehicle_id}/rules/{rule_id}", status_code=204)
def delete_rule(vehicle_id: str, rule_id: str, _w=Depends(require_write),
                conn: sqlite3.Connection = Depends(get_db_w)):
    """删除保养规则。规则仅被总览/提醒引擎动态引用，无 FK，删除安全；
    删除后相关计算退回"未设置保养周期"。"""
    _get_vehicle_or_404(conn, vehicle_id)
    require_active(conn, vehicle_id)
    _get_rule_or_404(conn, vehicle_id, rule_id)
    conn.execute("DELETE FROM maintenance_rules WHERE id = ?", (rule_id,))
