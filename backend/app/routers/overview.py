"""车辆状态总览（只读汇总展示层，spec《车辆状态总览 V1.0》）。

设计裁决（2026-12-02 用户裁定）：
- 纯只读：不建表、不写库，所有状态按请求动态计算（日期/里程状态不落库）。
- 保险险种归类（文本+价格双重验证，无法验证=unknown，绝不硬归类）：
  coverage 含"交强"→compulsory(text)；含"商业"→commercial(text)；
  有交强险价锚点时，更贵→commercial(price)，更便宜或矛盾→unknown；
  无文本锚点时，唯一最低价 < 次低价×0.7 → compulsory(price)，
  其余更贵→commercial(price)；单车单条/保费 NULL/差距不足→unknown。
- 全局异常独立分级（过期/逾期/30 天/90 天），不动 reminders 引擎。
- 处置车辆（sold/scrapped）列入总览并按状态分组，但不产生全局异常。
- 日期口径：date.today() 本地日期，与 reminders 引擎一致。
- NULL≠0≠未记录：所有剩余天数/里程可空，前端按未录入渲染。
"""
from __future__ import annotations

import sqlite3
from datetime import date, timedelta

from fastapi import APIRouter, Depends, HTTPException, Request

from ..db import db_session

router = APIRouter(prefix="/overview", tags=["overview"])

FAULT_OPEN = ("pending", "suspended", "scheduled", "repairing")

TIER_OK = 0
TIER_LATER = 1
TIER_30 = 2
TIER_OVERDUE = 3

TIER_LABEL = {TIER_OK: "ok", TIER_LATER: "due_90", TIER_30: "due_30",
              TIER_OVERDUE: "overdue"}


def get_db(request: Request):
    # 只读连接：GET 端点不得标记脏（审计 P2-5）
    with db_session(request.app.state.paths) as conn:
        yield conn


def _today() -> date:
    return date.today()


def _days_between(today: date, d) -> int | None:
    if d is None:
        return None
    return (date.fromisoformat(str(d)) - today).days


def _display_name(v: dict) -> str:
    parts = [p for p in (v.get("brand"), v.get("model")) if p]
    return " ".join(parts) if parts else ""


def _latest_by(rows):
    """rows 按日期倒序预排，取每车第一行。"""
    latest: dict[str, dict] = {}
    for r in rows:
        vid = r["vehicle_id"]
        if vid not in latest:
            latest[vid] = dict(r)
    return latest


def _tier_from_days(days: int | None) -> int:
    """days<0 已过期；days==0 今天到期（30 天档内，前端 daysText 显示"今天到期"）。"""
    if days is None:
        return TIER_OK
    if days < 0:
        return TIER_OVERDUE
    if days <= 30:
        return TIER_30
    if days <= 90:
        return TIER_LATER
    return TIER_OK


def _vehicle_map(conn) -> list[dict]:
    rows = conn.execute(
        "SELECT id, brand, model, plate_no, status FROM vehicles ORDER BY created_at"
    ).fetchall()
    return [dict(r) for r in rows]


def _latest_odometers(conn) -> dict[str, dict]:
    rows = conn.execute(
        "SELECT vehicle_id, odometer, record_date FROM vehicle_odometer_logs "
        "ORDER BY record_date DESC, created_at DESC"
    ).fetchall()
    return _latest_by([dict(r) for r in rows])


def _open_fault_counts(conn) -> dict[str, int]:
    rows = conn.execute(
        f"SELECT vehicle_id, COUNT(*) AS n FROM fault_records "
        f"WHERE status IN ({','.join('?' * len(FAULT_OPEN))}) GROUP BY vehicle_id",
        FAULT_OPEN,
    ).fetchall()
    return {r["vehicle_id"]: r["n"] for r in rows}


def _last_maintenance(conn) -> dict[str, dict]:
    rows = conn.execute(
        "SELECT vehicle_id, record_date, odometer, item, amount_cents "
        "FROM maintenance_records ORDER BY record_date DESC, created_at DESC"
    ).fetchall()
    return _latest_by([dict(r) for r in rows])


def _maintenance_state(conn, vehicle_id: str, today: date,
                       odometer) -> dict:
    """保养状态：规则集合 → 双条件先到者优先，取最紧迫规则代表整车。"""
    rules = conn.execute(
        "SELECT id, item, interval_days, interval_km FROM maintenance_rules "
        "WHERE vehicle_id = ?",
        (vehicle_id,),
    ).fetchall()
    if not rules:
        return {"state": "not_set", "rule_count": 0}
    best: dict | None = None
    best_tier = -1
    any_anchor = False
    any_computable = False
    for r in rules:
        anchor = conn.execute(
            "SELECT record_date, odometer FROM maintenance_records "
            "WHERE vehicle_id = ? AND odometer IS NOT NULL "
            "ORDER BY record_date DESC, created_at DESC LIMIT 1",
            (vehicle_id,),
        ).fetchone()
        if anchor is None:
            continue  # 无锚点不推算（铁律：估算≠真实）
        any_anchor = True
        due_date = None
        if r["interval_days"] is not None:
            due_date = date.fromisoformat(str(anchor["record_date"])) + \
                timedelta(days=r["interval_days"])
        due_odometer = None
        if r["interval_km"] is not None and anchor["odometer"] is not None:
            due_odometer = anchor["odometer"] + r["interval_km"]
        km_evaluable = due_odometer is not None and odometer is not None
        if due_date is None and not km_evaluable:
            continue  # 仅里程周期且无可靠当前里程 → 不可评估（spec 3.3）
        any_computable = True
        remaining_days = (due_date - today).days if due_date else None
        remaining_km = (due_odometer - odometer) \
            if (due_odometer is not None and odometer is not None) else None
        time_tier = _tier_from_days(remaining_days)
        km_tier = TIER_OK
        if remaining_km is not None and remaining_km <= 0:
            km_tier = TIER_OVERDUE
        tier = max(time_tier, km_tier)
        if tier > best_tier or (tier == best_tier and best is not None and
                                ((remaining_days or 10**9) <
                                 (best["remaining_days"] or 10**9))):
            best_tier = tier
            best = {
                "rule_id": r["id"], "item": r["item"],
                "due_date": str(due_date) if due_date else None,
                "due_odometer": due_odometer,
                "remaining_days": remaining_days,
                "remaining_km": remaining_km,
            }
    if not any_anchor:
        return {"state": "no_anchor", "rule_count": len(rules)}
    if not any_computable:
        # 有锚点但全部算不出到期值（如仅里程周期且无当前里程）
        return {"state": "no_data", "rule_count": len(rules)}
    state = TIER_LABEL[best_tier] if best_tier >= 0 else "ok"
    return {"state": state, "rule_count": len(rules),
            "next": best}


def _classify_insurance(records: list[dict]) -> list[dict]:
    """险种归类（2026-12-03 用户铁律，废掉 unknown 类别）：
    1. 文本含"商业"→商业险；含"交强"→交强险（text 确认）。
    2. 其余按价格：有价中最贵→商业险，其余（含无价）→交强险（price 推断）。
    3. 只有一张保单→交强险（不上交强不能上路，单车单买交强险是常态）。
    一辆车只有交强险/商业险两种，不存在第三种。
    """
    for r in records:
        cov = r.get("coverage") or ""
        r["group"] = None
        r["basis"] = None
        if "商业" in cov:
            r["group"], r["basis"] = "commercial", "text"
        elif "交强" in cov:
            r["group"], r["basis"] = "compulsory", "text"
    rest = [r for r in records if r["group"] is None]
    has_text_commercial = any(r["group"] == "commercial" for r in records)
    if len(records) == 1 and records[0]["group"] is None:
        records[0]["group"], records[0]["basis"] = "compulsory", "price"
    elif rest:
        priced = [r for r in rest if r["premium_cents"] is not None]
        # 文本已确认商业险存在时，不再从其余保单提价（避免双商业）；
        # 否则有价中最贵→商业险，其余（含无价）→交强险。
        has_text_compulsory = any(r["group"] == "compulsory" for r in records)
        if priced and not has_text_commercial and not has_text_compulsory:
            dearest = max(priced, key=lambda r: r["premium_cents"])
            dearest["group"], dearest["basis"] = "commercial", "price"
        for r in rest:
            if r["group"] is None:
                r["group"], r["basis"] = "compulsory", "price"
    for r in records:
        if r["group"] is None:
            r["group"] = "unknown"
    return records


def _insurance_policies(conn, vehicle_id: str, today: date) -> list[dict]:
    """全部保单（历史+当前），用于展示与审计。"""
    rows = conn.execute(
        "SELECT id, coverage, company, start_date, end_date, premium_cents "
        "FROM insurance_records WHERE vehicle_id = ? ORDER BY end_date DESC",
        (vehicle_id,),
    ).fetchall()
    records = [dict(r) for r in rows]
    _classify_insurance(records)
    for r in records:
        r["days"] = _days_between(today, r["end_date"])
    return records


def _current_policies(policies: list[dict]) -> list[dict]:
    """当前保单：每个险种内 end_date 最新的一张（续保场景：旧保单过期、
    新保单有效时，状态由新保单决定，历史保单不污染当前状态）。"""
    current: dict[str, dict] = {}
    for p in policies:  # 已按 end_date DESC 排序
        g = p["group"]
        if g not in current:
            current[g] = p
    return list(current.values())


def _group_state(policies: list[dict]) -> str:
    """policies 须为当前保单集合（每险种最新一张）。"""
    if not policies:
        return "none"
    tier = max((_tier_from_days(p["days"]) for p in policies), default=TIER_OK)
    return TIER_LABEL[tier]


def _insurance_summary(policies: list[dict]) -> dict:
    """状态/最早到期/异常分级只由当前保单（每险种最新一张）决定，
    历史保单保留在记录中但不得污染当前状态（审计 P1-01）。"""
    counts = {"compulsory": 0, "commercial": 0, "unknown": 0}
    nearest = None
    earliest: dict[str, dict | None] = {
        "compulsory": None, "commercial": None, "unknown": None}
    upcoming = []
    current = _current_policies(policies)
    for p in current:
        counts[p["group"]] += 1
        e = earliest[p["group"]]
        if e is None or (p["days"] is not None and
                         (e["days"] is None or p["days"] < e["days"])):
            earliest[p["group"]] = p
        if nearest is None or (p["days"] is not None and
                               (nearest["days"] is None or
                                p["days"] < nearest["days"])):
            nearest = p
        # 险种独立：每张过期或 90 天内到期的当前保单都是异常项（spec 2.2/3.2）
        if p["days"] is not None and p["days"] <= 90:
            upcoming.append({"coverage": p["coverage"], "group": p["group"],
                             "end_date": p["end_date"], "days": p["days"]})
    if not current:
        state = "none"
    else:
        state = _group_state(current)
    return {"state": state, "counts": counts,
            "nearest": nearest, "upcoming": upcoming,
            "earliest": earliest}


def _inspection_state(conn, vehicle_id: str, today: date) -> dict:
    row = conn.execute(
        "SELECT id, inspect_date, result, next_date "
        "FROM inspection_records WHERE vehicle_id = ? "
        "ORDER BY inspect_date DESC, created_at DESC LIMIT 1",
        (vehicle_id,),
    ).fetchone()
    if row is None:
        return {"state": "none", "latest": None}
    latest = dict(row)
    days = _days_between(today, latest["next_date"])
    if latest["next_date"] is None:
        state = "unknown"
    else:
        state = TIER_LABEL[_tier_from_days(days)]
    return {"state": state, "latest": latest, "remaining_days": days}


def _overall(insurance: dict, maintenance: dict, inspection: dict,
             open_faults: int) -> str:
    """粗粒度总状态：attention > due_soon > due_later > incomplete > ok。
    未知/未录入不算确认正常——信息不完整如实体现（审计 P1-03）。"""
    if (insurance["state"] == "overdue" or inspection["state"] == "overdue"
            or maintenance["state"] == "overdue" or open_faults > 0):
        return "attention"
    tiers = []
    for s in (insurance["state"], maintenance["state"], inspection["state"]):
        tiers.append({"overdue": 3, "due_30": 2, "due_90": 1}.get(s, 0))
    m = max(tiers) if tiers else 0
    if m == 2:
        return "due_soon"
    if m == 1:
        return "due_later"
    # 无到期压力时，任一关键项未录入/未知 → 信息不完整，不得显示"正常"
    unknown_states = {"none", "unknown", "not_set", "no_anchor", "no_data"}
    if (insurance["state"] in unknown_states
            or inspection["state"] in unknown_states
            or maintenance["state"] in unknown_states):
        return "incomplete"
    return "ok"


def _vehicle_card(conn, v: dict, today: date, odo_map, fault_counts,
                  last_maint) -> dict:
    vid = v["id"]
    odo = odo_map.get(vid)
    maintenance = _maintenance_state(conn, vid, today,
                                     odo["odometer"] if odo else None)
    policies = _insurance_policies(conn, vid, today)
    insurance = _insurance_summary(policies)
    inspection = _inspection_state(conn, vid, today)
    open_n = fault_counts.get(vid, 0)
    return {
        "id": vid,
        "display_name": _display_name(v),
        "brand": v["brand"], "model": v["model"],
        "plate_no": v["plate_no"], "status": v["status"],
        "odometer": {"value": odo["odometer"], "updated_at": odo["record_date"]}
                     if odo else None,
        "open_fault_count": open_n,
        "last_maintenance": last_maint.get(vid),
        "maintenance": maintenance,
        "insurance": insurance,
        "inspection": inspection,
        "overall": _overall(insurance, maintenance, inspection, open_n),
    }


def _alerts_for_card(card: dict) -> list[dict]:
    """active 车辆的全局异常项（spec 2.2 优先级：过期>逾期/故障>30天>90天）。"""
    if card["status"] != "active":
        return []
    alerts = []
    name = card["display_name"]

    def _add(kind, priority, label, due_date, days, route):
        alerts.append({"vehicle_id": card["id"], "vehicle_name": name,
                       "kind": kind, "priority": priority, "label": label,
                       "due_date": due_date, "days": days, "route": route})

    for it in card["insurance"]["upcoming"]:
        days = it["days"]
        if days < 0:
            _add("insurance_expired", 1, it["coverage"], it["end_date"],
                 days, "/insurance")
        elif days <= 30:
            _add("insurance_due", 3, it["coverage"], it["end_date"],
                 days, "/insurance")
        else:
            _add("insurance_due", 4, it["coverage"], it["end_date"],
                 days, "/insurance")
    m = card["maintenance"]
    if m["state"] in ("overdue", "due_30", "due_90"):
        nxt = m.get("next") or {}
        prio = {"overdue": 2, "due_30": 3, "due_90": 4}[m["state"]]
        _add("maintenance_" + m["state"], prio, nxt.get("item") or "maintenance",
             nxt.get("due_date"), nxt.get("remaining_days"), "/maintenance")
    if card["open_fault_count"] > 0:
        _add("fault_open", 2, f"faults×{card['open_fault_count']}",
             None, None, "/faults")
        alerts[-1]["count"] = card["open_fault_count"]
    ins = card["inspection"]
    if ins["state"] == "overdue":
        _add("inspection_overdue", 1, "inspection",
             ins["latest"].get("next_date"), ins.get("remaining_days"),
             "/inspection")
    elif ins["state"] in ("due_30", "due_90"):
        prio = {"due_30": 3, "due_90": 4}[ins["state"]]
        _add("inspection_" + ins["state"], prio, "inspection",
             ins["latest"].get("next_date"), ins.get("remaining_days"),
             "/inspection")
    return alerts


@router.get("")
def overview(conn: sqlite3.Connection = Depends(get_db)):
    """全局首页：全部车辆状态卡片 + 全局异常分级（只读）。"""
    today = _today()
    vehicles = _vehicle_map(conn)
    odo_map = _latest_odometers(conn)
    fault_counts = _open_fault_counts(conn)
    last_maint = _last_maintenance(conn)
    cards = [_vehicle_card(conn, v, today, odo_map, fault_counts, last_maint)
             for v in vehicles]
    alerts: list[dict] = []
    for c in cards:
        alerts.extend(_alerts_for_card(c))
    alerts.sort(key=lambda a: (a["priority"],
                               a["days"] if a["days"] is not None else 10**9))
    return {"vehicles": cards, "alerts": alerts, "today": str(today)}


def _open_faults_detail(conn, vehicle_id: str) -> list[dict]:
    rows = conn.execute(
        f"SELECT id, symptom, found_date, severity, status, notes "
        f"FROM fault_records WHERE vehicle_id = ? AND status IN "
        f"({','.join('?' * len(FAULT_OPEN))}) "
        "ORDER BY CASE severity WHEN 'critical' THEN 0 WHEN 'high' THEN 1 "
        "WHEN 'medium' THEN 2 ELSE 3 END, found_date DESC",
        (vehicle_id, *FAULT_OPEN),
    ).fetchall()
    out = []
    for r in rows:
        d = dict(r)
        if d.get("notes"):
            d["notes"] = d["notes"][:80]
        out.append(d)
    return out


def _rules_detail(conn, vehicle_id: str, today: date, odometer) -> list[dict]:
    rules = conn.execute(
        "SELECT id, item, interval_days, interval_km FROM maintenance_rules "
        "WHERE vehicle_id = ? ORDER BY item",
        (vehicle_id,),
    ).fetchall()
    out = []
    for r in rules:
        anchor = conn.execute(
            "SELECT record_date, odometer FROM maintenance_records "
            "WHERE vehicle_id = ? AND odometer IS NOT NULL "
            "ORDER BY record_date DESC, created_at DESC LIMIT 1",
            (vehicle_id,),
        ).fetchone()
        entry = {"rule_id": r["id"], "item": r["item"],
                 "interval_days": r["interval_days"],
                 "interval_km": r["interval_km"],
                 "anchor_date": None, "anchor_odometer": None,
                 "due_date": None, "due_odometer": None,
                 "remaining_days": None, "remaining_km": None,
                 "state": "no_anchor"}
        if anchor is None:
            out.append(entry)
            continue
        entry["anchor_date"] = str(anchor["record_date"])
        entry["anchor_odometer"] = anchor["odometer"]
        due_date = None
        if r["interval_days"] is not None:
            due_date = date.fromisoformat(str(anchor["record_date"])) + \
                timedelta(days=r["interval_days"])
            entry["due_date"] = str(due_date)
            entry["remaining_days"] = (due_date - today).days
        if r["interval_km"] is not None and anchor["odometer"] is not None:
            entry["due_odometer"] = anchor["odometer"] + r["interval_km"]
            if odometer is not None:
                entry["remaining_km"] = entry["due_odometer"] - odometer
        rd, rk = entry["remaining_days"], entry["remaining_km"]
        if (rd is None and rk is None) or \
                (rd is None and entry["due_odometer"] is None):
            entry["state"] = "no_data"
        elif (rd is not None and rd <= 0) or (rk is not None and rk <= 0):
            entry["state"] = "overdue"
        elif (rd is not None and rd <= 30) or (rk is not None and rk <= 0):
            entry["state"] = "due_30"
        elif rd is not None and rd <= 90:
            entry["state"] = "due_90"
        else:
            entry["state"] = "ok"
        out.append(entry)
    return out


ACTIVITY_QUERIES = [
    ("maintenance", "record_date", "item",
     "SELECT record_date AS d, item AS t, id FROM maintenance_records "
     "WHERE vehicle_id = ?"),
    ("repair", "repair_date", "item",
     "SELECT repair_date AS d, item AS t, id FROM repair_records "
     "WHERE vehicle_id = ?"),
    ("energy", "energy_time", "energy_type",
     "SELECT energy_time AS d, energy_type || ' ' || COALESCE(quantity, '') "
     "|| COALESCE(unit, '') AS t, id FROM energy_records WHERE vehicle_id = ?"),
    ("odometer", "record_date", "odometer",
     "SELECT record_date AS d, odometer AS t, id "
     "FROM vehicle_odometer_logs WHERE vehicle_id = ?"),
    ("insurance", "start_date", "coverage",
     "SELECT start_date AS d, coverage AS t, id FROM insurance_records "
     "WHERE vehicle_id = ?"),
    ("accident", "accident_date", "description",
     "SELECT accident_date AS d, description AS t, id FROM accident_records "
     "WHERE vehicle_id = ?"),
    ("inspection", "inspect_date", "result",
     "SELECT inspect_date AS d, result AS t, id "
     "FROM inspection_records WHERE vehicle_id = ?"),
    ("misc", "txn_date", "notes",
     "SELECT txn_date AS d, COALESCE(notes, category) AS t, id "
     "FROM transactions WHERE vehicle_id = ? "
     "AND category IN ('misc', 'other', 'other_income')"),
    ("fault", "found_date", "symptom",
     "SELECT found_date AS d, symptom AS t, id FROM fault_records "
     "WHERE vehicle_id = ?"),
]
ACTIVITY_ROUTES = {"maintenance": "/maintenance", "repair": "/repairs",
                   "energy": "/energy", "odometer": "/odometer",
                   "insurance": "/insurance", "accident": "/accidents",
                   "inspection": "/inspection", "misc": "/finance",
                   "fault": "/faults"}


def _recent_activity(conn, vehicle_id: str) -> list[dict]:
    items: list[dict] = []
    for typ, _, _, sql in ACTIVITY_QUERIES:
        for r in conn.execute(sql, (vehicle_id,)).fetchall():
            items.append({"date": str(r["d"]), "type": typ,
                          "title": r["t"] or "", "route": ACTIVITY_ROUTES[typ]})
    items = [i for i in items if i["date"]]
    items.sort(key=lambda i: i["date"], reverse=True)
    return items[:5]


@router.get("/{vehicle_id}")
def vehicle_overview(vehicle_id: str,
                     conn: sqlite3.Connection = Depends(get_db)):
    """单车状态详情（只读）：基本信息/保险分组/保养规则/未解决故障/年检/最近动态。"""
    v = conn.execute(
        "SELECT id, brand, model, plate_no, status FROM vehicles WHERE id = ?",
        (vehicle_id,),
    ).fetchone()
    if v is None:
        raise HTTPException(status_code=404, detail={"code": "vehicle_not_found"})
    today = _today()
    odo = _latest_odometers(conn).get(vehicle_id)
    odometer = odo["odometer"] if odo else None
    fault_counts = _open_fault_counts(conn)
    last_maint = _last_maintenance(conn)
    card = _vehicle_card(conn, dict(v), today,
                         {vehicle_id: odo} if odo else {},
                         fault_counts, last_maint)
    policies = _insurance_policies(conn, vehicle_id, today)
    current = _current_policies(policies)
    groups: dict[str, dict] = {}
    for g in ("compulsory", "commercial", "unknown"):
        gp = [p for p in current if p["group"] == g]
        groups[g] = {"state": _group_state(gp), "policies": gp}
    return {
        "card": card,
        "basic": {"plate_no": v["plate_no"], "status": v["status"],
                  "odometer": card["odometer"]},
        "insurance_groups": groups,
        "maintenance_rules": _rules_detail(conn, vehicle_id, today, odometer),
        "open_faults": _open_faults_detail(conn, vehicle_id),
        "inspection": _inspection_state(conn, vehicle_id, today),
        "activity": _recent_activity(conn, vehicle_id),
        "today": str(today),
    }
