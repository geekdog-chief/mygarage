"""AI 导入的业务写入层（审计整改 P1-2/P2-5）。

- 与 /api/ai/imports/{id}/commit 在同一事务中调用：先翻 import 状态闸门，
  再写业务表，全部成功才提交；任何一步失败整体回滚，import 回到 pending 可重试。
- 复用业务模块的 pydantic 校验模型与 INSERT 逻辑（能量含自动流水），
  不绕过业务规则（active 守卫、未来日期拒绝、零部件来源归属校验等）。
- 购车成本只填充 vehicles 中仍为 NULL 的字段，绝不覆盖已录入值；
  空（NULL）与明确的 0 严格区分。
"""
from __future__ import annotations

import sqlite3
import uuid
from datetime import date, datetime

from fastapi import HTTPException

from .db import require_active
from .routers.transactions import create_txn
from .schemas import (ComponentRecordIn, EnergyRecordIn, InsuranceRecordIn,
                      InspectionRecordIn, MaintenanceRecordIn, MaintenanceRuleIn,
                      OdometerLogIn, RepairRecordIn)

TODAY = date.today


def _require_active_vehicle(conn, vehicle_id: str) -> None:
    row = conn.execute("SELECT id FROM vehicles WHERE id = ?",
                       (vehicle_id,)).fetchone()
    if row is None:
        raise HTTPException(status_code=404, detail={"code": "vehicle_not_found"})
    require_active(conn, vehicle_id)


def _no_future(d) -> None:
    if d is not None and date.fromisoformat(str(d)[:10]) > TODAY():
        raise HTTPException(status_code=422, detail={
            "code": "validation_error",
            "fields": {"date": "future_date_not_allowed"}})


def write_energy(conn, vehicle_id: str, body: EnergyRecordIn):
    # 与 routers/energy.py 同一校验：ev 不能加油，油车不能充电，其余放行
    power = conn.execute("SELECT power_type FROM vehicles WHERE id = ?",
                         (vehicle_id,)).fetchone()["power_type"]
    if power == "ev" and body.energy_type == "fuel":
        raise HTTPException(status_code=422, detail={
            "code": "validation_error",
            "fields": {"energy_type": "ev_cannot_use_fuel"}})
    if power in ("gasoline", "diesel") and body.energy_type == "charging":
        raise HTTPException(status_code=422, detail={
            "code": "validation_error",
            "fields": {"energy_type": "ice_cannot_use_charging"}})
    _no_future(str(body.energy_time)[:10])
    unit_price = body.unit_price
    if (unit_price is None and body.amount_cents is not None
            and body.quantity is not None and body.quantity > 0):
        unit_price = round(body.amount_cents / 100 / body.quantity, 2)
    eid = str(uuid.uuid4())
    COLUMNS = ("id, vehicle_id, energy_time, energy_type, amount_cents, "
               "quantity, unit, unit_price, is_full, transaction_id, notes, created_at")
    conn.execute(
        f"INSERT INTO energy_records ({COLUMNS}) VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
        (eid, vehicle_id, body.energy_time.isoformat(timespec="seconds"),
         body.energy_type, body.amount_cents, body.quantity, body.unit,
         unit_price, int(body.is_full), None, body.notes,
         datetime.now().isoformat(timespec="seconds")))
    if body.amount_cents is not None and body.amount_cents > 0:
        tid = create_txn(conn, vehicle_id, str(body.energy_time)[:10],
                         "expense", "energy", body.amount_cents,
                         "energy_records", eid, None)
        conn.execute("UPDATE energy_records SET transaction_id = ? WHERE id = ?",
                     (tid, eid))
    return "energy_records", eid


def write_maintenance(conn, vehicle_id: str, body: MaintenanceRecordIn):
    _require_active_vehicle(conn, vehicle_id)
    _no_future(body.record_date)
    mid = str(uuid.uuid4())
    COLUMNS = ("id, vehicle_id, record_date, odometer, item, amount_cents, "
               "transaction_id, notes, created_at")
    conn.execute(
        f"INSERT INTO maintenance_records ({COLUMNS}) VALUES (?,?,?,?,?,?,?,?,?)",
        (mid, vehicle_id, body.record_date.isoformat(), body.odometer,
         body.item, body.amount_cents, None, body.notes,
         datetime.now().isoformat(timespec="seconds")))
    if body.amount_cents is not None and body.amount_cents > 0:
        tid = create_txn(conn, vehicle_id, body.record_date.isoformat(),
                         "expense", "maintenance", body.amount_cents,
                         "maintenance_records", mid, None)
        conn.execute(
            "UPDATE maintenance_records SET transaction_id = ? WHERE id = ?",
            (tid, mid))
    return "maintenance_records", mid


def write_odometer(conn, vehicle_id: str, body: OdometerLogIn):
    _require_active_vehicle(conn, vehicle_id)
    _no_future(body.record_date)
    last = conn.execute(
        "SELECT odometer FROM vehicle_odometer_logs WHERE vehicle_id = ? "
        "ORDER BY record_date DESC, created_at DESC LIMIT 1",
        (vehicle_id,)).fetchone()
    if last is not None and body.odometer < last["odometer"]:
        raise HTTPException(status_code=422, detail={
            "code": "validation_error",
            "fields": {"odometer": "less_than_previous"}})
    oid = str(uuid.uuid4())
    COLUMNS = ("id, vehicle_id, record_date, odometer, source, "
               "attachment_id, is_confirmed, notes, created_at")
    conn.execute(
        f"INSERT INTO vehicle_odometer_logs ({COLUMNS}) VALUES (?,?,?,?,?,?,?,?,?)",
        (oid, vehicle_id, body.record_date.isoformat(), body.odometer,
         "import", None, 0, body.notes,
         datetime.now().isoformat(timespec="seconds")))
    return "vehicle_odometer_logs", oid


def write_insurance(conn, vehicle_id: str, body: InsuranceRecordIn):
    _require_active_vehicle(conn, vehicle_id)
    # 与 routers/insurance.py 对齐：允许预先购买未来生效的保单，不拒未来起保日
    if body.end_date < body.start_date:
        raise HTTPException(status_code=422, detail={
            "code": "validation_error",
            "fields": {"end_date": "end_before_start"}})
    iid = str(uuid.uuid4())
    COLUMNS = ("id, vehicle_id, start_date, end_date, company, coverage, "
               "policy_no, premium_cents, transaction_id, notes, created_at")
    conn.execute(
        f"INSERT INTO insurance_records ({COLUMNS}) VALUES (?,?,?,?,?,?,?,?,?,?,?)",
        (iid, vehicle_id, body.start_date.isoformat(), body.end_date.isoformat(),
         body.company, body.coverage, body.policy_no, body.premium_cents,
         None, body.notes, datetime.now().isoformat(timespec="seconds")))
    if body.premium_cents is not None and body.premium_cents > 0:
        tid = create_txn(conn, vehicle_id, body.start_date.isoformat(),
                         "expense", "insurance", body.premium_cents,
                         "insurance_records", iid, None)
        conn.execute(
            "UPDATE insurance_records SET transaction_id = ? WHERE id = ?",
            (tid, iid))
    return "insurance_records", iid


def write_inspection(conn, vehicle_id: str, body: InspectionRecordIn):
    _require_active_vehicle(conn, vehicle_id)
    _no_future(body.inspect_date)
    if body.next_date is not None and body.next_date <= body.inspect_date:
        raise HTTPException(status_code=422, detail={
            "code": "validation_error",
            "fields": {"next_date": "next_before_inspect"}})
    iid = str(uuid.uuid4())
    COLUMNS = ("id, vehicle_id, inspect_date, result, next_date, "
               "attachment_id, notes, created_at")
    conn.execute(
        f"INSERT INTO inspection_records ({COLUMNS}) VALUES (?,?,?,?,?,?,?,?)",
        (iid, vehicle_id, body.inspect_date.isoformat(), body.result,
         body.next_date.isoformat() if body.next_date else None, None,
         body.notes, datetime.now().isoformat(timespec="seconds")))
    return "inspection_records", iid


def write_repair(conn, vehicle_id: str, body: RepairRecordIn):
    _require_active_vehicle(conn, vehicle_id)
    _no_future(body.repair_date)
    rid = str(uuid.uuid4())
    COLUMNS = ("id, vehicle_id, repair_date, odometer, item, amount_cents, "
               "result, notes, created_at")
    conn.execute(
        f"INSERT INTO repair_records ({COLUMNS}) VALUES (?,?,?,?,?,?,?,?,?)",
        (rid, vehicle_id, body.repair_date.isoformat(), body.odometer,
         body.item, body.amount_cents, body.result, body.notes,
         datetime.now().isoformat(timespec="seconds")))
    if body.fault_ids:
        for fid in body.fault_ids:
            conn.execute(
                "INSERT OR IGNORE INTO repair_fault_links (repair_id, fault_id) "
                "VALUES (?, ?)", (rid, fid))
    if body.amount_cents is not None and body.amount_cents > 0:
        tid = create_txn(conn, vehicle_id, body.repair_date.isoformat(),
                         "expense", "repair", body.amount_cents,
                         "repair_records", rid, None)
        conn.execute(
            "UPDATE repair_records SET transaction_id = ? WHERE id = ?", (tid, rid))
    return "repair_records", rid


def write_component(conn, vehicle_id: str, body: ComponentRecordIn):
    """零部件必须挂在该车真实存在的维修/保养记录下（禁游离）。"""
    _require_active_vehicle(conn, vehicle_id)
    if body.maintenance_id:
        src = conn.execute(
            "SELECT id FROM maintenance_records WHERE id = ? AND vehicle_id = ?",
            (body.maintenance_id, vehicle_id)).fetchone()
        if src is None:
            raise HTTPException(status_code=422, detail={
                "code": "validation_error",
                "fields": {"maintenance_id": "source_not_found"}})
    if body.repair_id:
        src = conn.execute(
            "SELECT id FROM repair_records WHERE id = ? AND vehicle_id = ?",
            (body.repair_id, vehicle_id)).fetchone()
        if src is None:
            raise HTTPException(status_code=422, detail={
                "code": "validation_error",
                "fields": {"repair_id": "source_not_found"}})
    cid = str(uuid.uuid4())
    # 与 routers/components.py 同一列集；不独立生成流水，与来源记录共享 transaction_id
    COLUMNS = ("id, vehicle_id, name, brand, model, part_position, "
               "unit_price_cents, purchase_channel, warranty, notes, "
               "repair_id, maintenance_id, transaction_id, created_at")
    src_txn = None
    if body.repair_id is not None:
        r = conn.execute(
            "SELECT transaction_id FROM repair_records WHERE id = ?",
            (body.repair_id,)).fetchone()
        src_txn = r["transaction_id"] if r else None
    if src_txn is None and body.maintenance_id is not None:
        r = conn.execute(
            "SELECT transaction_id FROM maintenance_records WHERE id = ?",
            (body.maintenance_id,)).fetchone()
        src_txn = r["transaction_id"] if r else None
    conn.execute(
        f"INSERT INTO component_records ({COLUMNS}) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
        (cid, vehicle_id, body.name, body.brand, body.model, body.part_position,
         body.unit_price_cents, body.purchase_channel, body.warranty, body.notes,
         body.repair_id, body.maintenance_id, src_txn,
         datetime.now().isoformat(timespec="seconds")))
    return "component_records", cid


def write_rule(conn, vehicle_id: str, body: MaintenanceRuleIn):
    _require_active_vehicle(conn, vehicle_id)
    rid = str(uuid.uuid4())
    COLUMNS = ("id, vehicle_id, item, interval_days, interval_km, "
               "lead_days, source, notes, created_at")
    conn.execute(
        f"INSERT INTO maintenance_rules ({COLUMNS}) VALUES (?,?,?,?,?,?,?,?,?)",
        (rid, vehicle_id, body.item, body.interval_days, body.interval_km,
         body.lead_days, "reference", body.notes,
         datetime.now().isoformat(timespec="seconds")))
    return "maintenance_rules", rid


def write_purchase_cost(conn, vehicle_id: str,
                        fields: dict) -> tuple[str, str, dict]:
    """购车发票：只填充仍为 NULL 的购车成本字段（空≠0，绝不覆盖）。"""
    _require_active_vehicle(conn, vehicle_id)
    written: dict = {}
    skipped: dict = {}
    fields = {**fields, "base_price_cents": fields.get("amount_cents")}
    for key in ("purchase_date", "base_price_cents"):
        if key not in fields or fields[key] is None:
            continue
        if key == "purchase_date":
            _no_future(fields[key])
        cur = conn.execute(
            f"UPDATE vehicles SET {key} = ? WHERE id = ? AND {key} IS NULL",
            (fields[key], vehicle_id))
        if cur.rowcount == 1:
            written[key] = fields[key]
        else:
            skipped[key] = fields[key]
    return "vehicles", vehicle_id, {"written": written, "skipped": skipped}


def write_business_record(conn: sqlite3.Connection, vehicle_id: str,
                          doc_type: str, fields: dict):
    """按 doc_type 校验并写入业务表，返回 (table, row_id, extra)。

    校验失败抛 HTTPException，由 commit 事务整体回滚。
    """
    _require_active_vehicle(conn, vehicle_id)
    if doc_type in ("fuel_receipt", "charging_order"):
        # EnergyRecordIn 不含 odometer（能源记录不挂里程）
        body = EnergyRecordIn(
            energy_time=fields.get("energy_time") or fields.get("record_date"),
            energy_type="charging" if doc_type == "charging_order" else "fuel",
            amount_cents=fields.get("amount_cents"),
            quantity=fields.get("quantity"), unit=fields.get("unit"),
            notes=fields.get("notes"))
        return (*write_energy(conn, vehicle_id, body), None)
    if doc_type == "maintenance_order":
        body = MaintenanceRecordIn(
            record_date=fields.get("record_date"),
            odometer=fields.get("odometer"), item=fields.get("item") or "",
            amount_cents=fields.get("amount_cents"),
            notes=fields.get("notes"))
        return (*write_maintenance(conn, vehicle_id, body), None)
    if doc_type == "odometer_photo":
        body = OdometerLogIn(
            record_date=fields.get("record_date"),
            odometer=fields.get("odometer"), source="import")
        return (*write_odometer(conn, vehicle_id, body), None)
    if doc_type == "insurance_policy":
        body = InsuranceRecordIn(
            company=fields.get("company") or "",
            coverage=fields.get("coverage") or "",
            policy_no=fields.get("policy_no"),
            start_date=fields.get("start_date"), end_date=fields.get("end_date"),
            premium_cents=fields.get("amount_cents"), notes=fields.get("notes"))
        return (*write_insurance(conn, vehicle_id, body), None)
    if doc_type == "inspection_cert":
        # P1-1：result 必须显式为 pass/fail（Literal 校验），未知值 422，
        # 绝不允许缺省转 pass
        body = InspectionRecordIn(
            inspect_date=fields.get("inspect_date"),
            result=fields.get("result"), next_date=fields.get("next_date"),
            notes=fields.get("notes"))
        return (*write_inspection(conn, vehicle_id, body), None)
    if doc_type == "repair_order":
        body = RepairRecordIn(
            repair_date=fields.get("repair_date") or fields.get("record_date"),
            odometer=fields.get("odometer"), item=fields.get("item") or "",
            amount_cents=fields.get("amount_cents"),
            result=fields.get("result"), fault_ids=[],
            notes=fields.get("notes"))
        return (*write_repair(conn, vehicle_id, body), None)
    if doc_type == "component_package":
        body = ComponentRecordIn(
            name=fields.get("name") or "", brand=fields.get("brand"),
            model=fields.get("model"),
            unit_price_cents=fields.get("amount_cents"),
            maintenance_id=fields.get("maintenance_id"),
            repair_id=fields.get("repair_id"),
            notes=fields.get("notes"))
        return (*write_component(conn, vehicle_id, body), None)
    if doc_type == "maintenance_manual":
        body = MaintenanceRuleIn(
            item=fields.get("item") or "",
            interval_days=fields.get("interval_days"),
            interval_km=fields.get("interval_km"),
            source="reference", notes=fields.get("notes"))
        return (*write_rule(conn, vehicle_id, body), None)
    if doc_type == "purchase_invoice":
        table, vid, extra = write_purchase_cost(conn, vehicle_id, fields)
        return table, vid, extra
    raise HTTPException(status_code=422, detail={
        "code": "validation_error",
        "fields": {"doc_type": "not_committable"}})
