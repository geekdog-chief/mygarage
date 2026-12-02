"""提醒引擎（spec 十七章）。本地轮询、不依赖外部服务、不联网。

设计裁决（本模块内）：
- 引擎为读计算 + 显式状态写：GET 同步把"当前到期项"落 reminders 表（开部分唯一索引，
  同来源不重复挂），用户操作走 PATCH 状态机（已读/延后/已完成）。
- 同步只 INSERT 新到期项与 DELETE 不再到期项，已存在行保留用户状态（已读/延后不丢）。
- 四类来源：保养周期规则（时间/里程双条件，达任一触发；无真实里程只按时间，不凭空推算）、
  故障（未终态且 expected_date 非空）、保险（每车最近到期保单）、年检（最近记录 next_date）。
- 仅 active 车辆参与（spec 十三章：处置后停常规提醒，历史全保留）。
- 提前天数来自 app_settings：maintenance/insurance/inspection/fault_reminder_days。
"""
from __future__ import annotations

import sqlite3
import uuid
from datetime import date, datetime, timedelta

from fastapi import APIRouter, Depends, HTTPException, Request

from ..auth import require_write
from ..db import db_session
from ..schemas import ReminderPatchIn

router = APIRouter(prefix="/reminders", tags=["reminders"])

OPEN_STATUSES = ("unread", "read", "snoozed")
FAULT_OPEN = ("pending", "scheduled", "repairing")

LEAD_KEY = {
    "maintenance": "maintenance_reminder_days",
    "fault": "fault_reminder_days",
    "insurance": "insurance_reminder_days",
    "inspection": "inspection_reminder_days",
}


def get_db(request: Request):
    # 只读连接：GET 端点不得标记脏（审计 P2-5）
    with db_session(request.app.state.paths) as conn:
        yield conn


def get_db_w(request: Request):
    # 写连接：提交后标记脏（触发自动备份）
    with db_session(request.app.state.paths, for_write=True) as conn:
        yield conn


def _today() -> date:
    return date.today()


def _lead(conn: sqlite3.Connection, source_type: str) -> int:
    row = conn.execute(
        "SELECT value FROM app_settings WHERE key = ?", (LEAD_KEY[source_type],)
    ).fetchone()
    try:
        return max(0, int(row["value"])) if row and row["value"] is not None else 0
    except (TypeError, ValueError):
        return 0


def _latest_odometer(conn, vehicle_id: str):
    row = conn.execute(
        "SELECT odometer FROM vehicle_odometer_logs "
        "WHERE vehicle_id = ? ORDER BY record_date DESC, created_at DESC LIMIT 1",
        (vehicle_id,),
    ).fetchone()
    return row["odometer"] if row else None


def _compute_due_items(conn: sqlite3.Connection, today: date) -> list[dict]:
    """计算当前到期/临期提醒项。返回 dict 列表：
    source_type, source_id, vehicle_id, item_label, due_date, due_odometer。
    """
    items: list[dict] = []
    vehicles = conn.execute(
        "SELECT id, brand, model FROM vehicles WHERE status = 'active'"
    ).fetchall()

    # 保养周期规则：锚点 = 该车同项目最近一条保养记录
    lead = _lead(conn, "maintenance")
    rules = conn.execute(
        "SELECT r.id AS rule_id, r.vehicle_id, r.item, r.interval_days, r.interval_km, "
        "r.lead_days, v.brand, v.model FROM maintenance_rules r "
        "JOIN vehicles v ON v.id = r.vehicle_id WHERE v.status = 'active'"
    ).fetchall()
    for r in rules:
        anchor = conn.execute(
            "SELECT record_date, odometer FROM maintenance_records "
            "WHERE vehicle_id = ? AND odometer IS NOT NULL "
            "ORDER BY record_date DESC, created_at DESC LIMIT 1",
            (r["vehicle_id"],),
        ).fetchone()
        if anchor is None:
            # 无锚点不推算（铁律：估算≠真实，数据不足不强行估算）
            continue
        due_date = None
        if r["interval_days"] is not None:
            anchor_date = date.fromisoformat(str(anchor["record_date"]))
            due_date = anchor_date + timedelta(days=r["interval_days"])
        due_odometer = None
        if r["interval_km"] is not None and anchor["odometer"] is not None:
            due_odometer = anchor["odometer"] + r["interval_km"]
        if due_date is None and due_odometer is None:
            continue
        mileage_hit = False
        if due_odometer is not None:
            latest_od = _latest_odometer(conn, r["vehicle_id"])
            mileage_hit = latest_od is not None and latest_od >= due_odometer
        rule_lead = r["lead_days"] if r["lead_days"] is not None else lead
        time_hit = due_date is not None and today >= due_date - timedelta(days=rule_lead)
        if time_hit or mileage_hit:
            items.append({
                "source_type": "maintenance",
                "source_id": r["rule_id"],
                "vehicle_id": r["vehicle_id"],
                "item_label": f"{r['brand']} {r['model']} · {r['item']}",
                "due_date": str(due_date) if due_date else None,
                "due_odometer": due_odometer,
            })

    # 故障：未终态 + expected_date
    lead = _lead(conn, "fault")
    rows = conn.execute(
        "SELECT f.id, f.vehicle_id, f.symptom, f.expected_date, v.brand, v.model "
        "FROM fault_records f JOIN vehicles v ON v.id = f.vehicle_id "
        "WHERE v.status = 'active' AND f.status IN (?, ?, ?) "
        "AND f.expected_date IS NOT NULL",
        FAULT_OPEN,
    ).fetchall()
    for r in rows:
        d = date.fromisoformat(str(r["expected_date"]))
        if today >= d - timedelta(days=lead):
            symptom = (r["symptom"] or "")[:50]
            items.append({
                "source_type": "fault",
                "source_id": r["id"],
                "vehicle_id": r["vehicle_id"],
                "item_label": f"{r['brand']} {r['model']} · {symptom}",
                "due_date": str(d),
                "due_odometer": None,
            })

    # 保险：每车 end_date 最大的保单
    lead = _lead(conn, "insurance")
    rows = conn.execute(
        "SELECT i.id, i.vehicle_id, i.company, i.coverage, i.end_date, v.brand, v.model "
        "FROM insurance_records i "
        "JOIN vehicles v ON v.id = i.vehicle_id WHERE v.status = 'active' "
        "AND i.end_date = (SELECT MAX(end_date) FROM insurance_records "
        "WHERE vehicle_id = i.vehicle_id)"
    ).fetchall()
    for r in rows:
        d = date.fromisoformat(str(r["end_date"]))
        if today >= d - timedelta(days=lead):
            items.append({
                "source_type": "insurance",
                "source_id": r["id"],
                "vehicle_id": r["vehicle_id"],
                "item_label": f"{r['brand']} {r['model']} · {r['company']} {r['coverage']}",
                "due_date": str(d),
                "due_odometer": None,
            })

    # 年检：最近一条记录的 next_date
    lead = _lead(conn, "inspection")
    rows = conn.execute(
        "SELECT i.id, i.vehicle_id, i.next_date, v.brand, v.model "
        "FROM inspection_records i "
        "JOIN vehicles v ON v.id = i.vehicle_id WHERE v.status = 'active' "
        "AND i.inspect_date = (SELECT MAX(inspect_date) FROM inspection_records "
        "WHERE vehicle_id = i.vehicle_id) AND i.next_date IS NOT NULL"
    ).fetchall()
    for r in rows:
        d = date.fromisoformat(str(r["next_date"]))
        if today >= d - timedelta(days=lead):
            items.append({
                "source_type": "inspection",
                "source_id": r["id"],
                "vehicle_id": r["vehicle_id"],
                "item_label": f"{r['brand']} {r['model']} · 年检",
                "due_date": str(d),
                "due_odometer": None,
            })
    return items


def _sync(conn: sqlite3.Connection, items: list[dict], today: date) -> None:
    """把到期项落到 reminders 表：新到期 INSERT（unread），不再到期 DELETE（保留用户状态的
    前提是它仍到期；done 行不受唯一索引约束，下一周期自然重建）。"""
    open_rows = conn.execute(
        "SELECT id, source_type, source_id, status, snooze_until FROM reminders "
        "WHERE status != 'done'"
    ).fetchall()
    existing = {(r["source_type"], r["source_id"]): r for r in open_rows}
    done_rows = conn.execute(
        "SELECT source_type, source_id, due_date, due_odometer FROM reminders "
        "WHERE status = 'done'"
    ).fetchall()
    # done 抑制：用户标记完成后，到期条件未变则不再挂新提醒（防完成即重弹）；
    # 锚点变化导致到期值变化（=新周期）时允许重建。
    done_map = {(r["source_type"], r["source_id"]):
                (r["due_date"], r["due_odometer"]) for r in done_rows}
    due_keys = {(it["source_type"], it["source_id"]) for it in items}
    now = datetime.now().isoformat(timespec="seconds")

    for key, row in existing.items():
        if key not in due_keys:
            conn.execute("DELETE FROM reminders WHERE id = ?", (row["id"],))
    for it in items:
        key = (it["source_type"], it["source_id"])
        if key in existing:
            conn.execute(
                "UPDATE reminders SET due_date = ?, due_odometer = ?, "
                "item_label = ? WHERE id = ?",
                (it["due_date"], it["due_odometer"], it["item_label"],
                 existing[key]["id"]),
            )
        elif done_map.get(key) != (it["due_date"], it["due_odometer"]):
            conn.execute(
                "INSERT INTO reminders (id, source_type, source_id, vehicle_id, "
                "item_label, due_date, due_odometer, status, snooze_until, "
                "fired_at, created_at) VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                (str(uuid.uuid4()), it["source_type"], it["source_id"],
                 it["vehicle_id"], it["item_label"], it["due_date"],
                 it["due_odometer"], "unread", None, now, now),
            )


@router.get("")
def list_reminders(conn: sqlite3.Connection = Depends(get_db)):
    today = _today()
    items = _compute_due_items(conn, today)
    _sync(conn, items, today)
    rows = conn.execute(
        "SELECT id, source_type, source_id, vehicle_id, item_label, due_date, "
        "due_odometer, status, snooze_until, fired_at, created_at FROM reminders "
        "WHERE status != 'done' ORDER BY due_date IS NULL, due_date, created_at"
    ).fetchall()
    result = []
    for r in rows:
        d = dict(r)
        d["overdue"] = (d["due_date"] is not None
                        and date.fromisoformat(d["due_date"]) < today)
        result.append(d)
    return result


@router.patch("/{reminder_id}")
def update_reminder(reminder_id: str, body: ReminderPatchIn,
                    _w=Depends(require_write),
                    conn: sqlite3.Connection = Depends(get_db)):
    row = conn.execute(
        "SELECT id, status FROM reminders WHERE id = ?", (reminder_id,)
    ).fetchone()
    if row is None:
        raise HTTPException(status_code=404, detail={"code": "reminder_not_found"})
    if row["status"] == "done":
        raise HTTPException(status_code=422,
                            detail={"code": "validation_error",
                                    "fields": {"status": "already_done"}})
    if body.status == "snoozed":
        assert body.snooze_until is not None
        if body.snooze_until < _today():
            raise HTTPException(
                status_code=422,
                detail={"code": "validation_error",
                        "fields": {"snooze_until": "past_date_not_allowed"}})
        conn.execute(
            "UPDATE reminders SET status = 'snoozed', snooze_until = ? WHERE id = ?",
            (str(body.snooze_until), reminder_id),
        )
    elif body.status == "read":
        conn.execute(
            "UPDATE reminders SET status = 'read', snooze_until = NULL WHERE id = ?",
            (reminder_id,),
        )
    else:  # done
        conn.execute(
            "UPDATE reminders SET status = 'done', snooze_until = NULL WHERE id = ?",
            (reminder_id,),
        )
    return dict(conn.execute(
        "SELECT id, source_type, source_id, vehicle_id, item_label, due_date, "
        "due_odometer, status, snooze_until, fired_at, created_at "
        "FROM reminders WHERE id = ?",
        (reminder_id,),
    ).fetchone())
