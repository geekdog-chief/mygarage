"""车辆状态总览测试（spec 车辆状态总览 V1.0）。

只读汇总层：空数据/未知未录入区分/多车隔离/保险文本+价格归类/保养双条件
先到者优先/故障区分/年检未知/动态排序/处置车辆分组/只读不标脏。
"""
from __future__ import annotations

import os
import sys
import tempfile
import unittest
from datetime import date, timedelta
from pathlib import Path

TMP = tempfile.TemporaryDirectory()
os.environ["MYGARAGE_DATA_DIR"] = TMP.name
os.environ["MYGARAGE_NO_BROWSER"] = "1"
os.environ.pop("MYGARAGE_DIST", None)
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from fastapi.testclient import TestClient  # noqa: E402

from app import config  # noqa: E402
from app import db as dbmod  # noqa: E402
from app.main import create_app  # noqa: E402


class OverviewTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.paths = config.ensure_layout(Path(TMP.name))
        cls.client = TestClient(create_app(cls.paths))

    def tearDown(self):
        # 总览为全局端点：直写清库隔离用例（API 删车对带处置记录的车有 FK 残留）
        import sqlite3
        db = self.paths["database"] / "mygarage.db"
        conn = sqlite3.connect(str(db))
        conn.execute("PRAGMA foreign_keys=OFF")
        for tbl in ("attachments", "vehicle_odometer_logs", "maintenance_records",
                    "fault_records", "repair_records", "repair_fault_links",
                    "component_records", "energy_records", "insurance_records",
                    "inspection_records", "accident_records", "disposal_records",
                    "transactions", "maintenance_rules", "reminders", "ai_imports",
                    "backup_events", "vehicles"):
            conn.execute(f"DELETE FROM {tbl}")
        conn.commit()
        conn.close()

    @classmethod
    def tearDownClass(cls):
        TMP.cleanup()

    # ---- 工具 ----
    def _vehicle(self, brand="别克", model="Velite 5"):
        r = self.client.post("/api/vehicles", json={
            "brand": brand, "model": model, "power_type": "phev"})
        assert r.status_code == 201, r.text
        return r.json()["id"]

    def _overview(self):
        return self.client.get("/api/overview")

    def _card(self, vid, data=None):
        data = data or self._overview().json()
        return next(c for c in data["vehicles"] if c["id"] == vid)

    def _detail(self, vid):
        r = self.client.get(f"/api/overview/{vid}")
        assert r.status_code == 200, r.text
        return r.json()

    def _insurance(self, vid, coverage, days_to_end, premium_cents=None,
                   start_days_ago=None):
        end = date.today() + timedelta(days=days_to_end)
        start = date.today() - timedelta(days=start_days_ago if start_days_ago
                                         is not None else max(days_to_end, 1) + 365)
        body = {"company": "人保", "coverage": coverage,
                "start_date": start.isoformat(), "end_date": end.isoformat()}
        if premium_cents is not None:
            body["premium_cents"] = premium_cents
        r = self.client.post(f"/api/vehicles/{vid}/insurance", json=body)
        assert r.status_code == 201, r.text

    def _maint(self, vid, item="机油机滤", days_ago=0, odometer=None,
               amount_cents=None):
        body = {"record_date": (date.today() - timedelta(days=days_ago)).isoformat(),
                "item": item}
        if odometer is not None:
            body["odometer"] = odometer
        if amount_cents is not None:
            body["amount_cents"] = amount_cents
        r = self.client.post(f"/api/vehicles/{vid}/maintenance", json=body)
        assert r.status_code == 201, r.text

    def _rule(self, vid, item="机油机滤", days=None, km=None):
        body = {"item": item}
        if days is not None:
            body["interval_days"] = days
        if km is not None:
            body["interval_km"] = km
        r = self.client.post(f"/api/vehicles/{vid}/rules", json=body)
        assert r.status_code == 201, r.text

    def _odo(self, vid, odometer, days_ago=0):
        r = self.client.post(f"/api/vehicles/{vid}/odometer", json={
            "record_date": (date.today() - timedelta(days=days_ago)).isoformat(),
            "odometer": odometer})
        assert r.status_code == 201, r.text

    def _fault(self, vid, symptom, status="pending", severity="medium"):
        r = self.client.post(f"/api/vehicles/{vid}/faults", json={
            "found_date": date.today().isoformat(), "symptom": symptom,
            "severity": severity, "status": status})
        assert r.status_code == 201, r.text

    # ---- 空数据与未知状态 ----
    def test_empty_overview(self):
        r = self._overview()
        self.assertEqual(r.status_code, 200, r.text)
        body = r.json()
        self.assertEqual(body["vehicles"], [])
        self.assertEqual(body["alerts"], [])

    def test_bare_vehicle_all_unknown(self):
        vid = self._vehicle()
        c = self._card(vid)
        self.assertEqual(c["display_name"], "别克 Velite 5")
        self.assertIsNone(c["odometer"])
        self.assertEqual(c["open_fault_count"], 0)
        self.assertIsNone(c["last_maintenance"])
        self.assertEqual(c["maintenance"]["state"], "not_set")
        self.assertEqual(c["insurance"]["state"], "none")
        self.assertEqual(c["inspection"]["state"], "none")
        self.assertEqual(c["overall"], "incomplete")  # P1-03：无数据≠正常
        # 未知不得混同为正常：分项 state 明确
        d = self._detail(vid)
        for g in ("compulsory", "commercial", "unknown"):
            self.assertEqual(d["insurance_groups"][g]["state"], "none")
        self.assertEqual(d["open_faults"], [])
        self.assertEqual(d["activity"], [])

    def test_display_name_fallback(self):
        r = self.client.post("/api/vehicles", json={
            "brand": "", "model": "", "power_type": "ev"})
        # 车辆创建对 brand/model 的校验若拒绝空串，则退而只建一个字段的
        if r.status_code == 201:
            c = self._card(r.json()["id"])
            self.assertEqual(c["display_name"], "")

    # ---- 里程 ----
    def test_odometer_card(self):
        vid = self._vehicle()
        self._odo(vid, 15234, days_ago=3)
        c = self._card(vid)
        self.assertEqual(c["odometer"]["value"], 15234)
        self.assertEqual(c["odometer"]["updated_at"],
                         (date.today() - timedelta(days=3)).isoformat())

    # ---- 故障 ----
    def test_open_faults_count_and_detail(self):
        vid = self._vehicle()
        self._fault(vid, "异响", status="pending", severity="high")
        self._fault(vid, "胎压报警", status="repairing", severity="low")
        r = self.client.post(f"/api/vehicles/{vid}/faults", json={
            "found_date": date.today().isoformat(), "symptom": "已修好",
            "status": "resolved"})
        assert r.status_code == 201, r.text
        c = self._card(vid)
        self.assertEqual(c["open_fault_count"], 2)
        self.assertEqual(c["overall"], "attention")
        d = self._detail(vid)
        self.assertEqual(len(d["open_faults"]), 2)
        # 严重度排序：high 在前
        self.assertEqual(d["open_faults"][0]["severity"], "high")
        symptoms = {f["symptom"] for f in d["open_faults"]}
        self.assertNotIn("已修好", symptoms)
        kinds = {a["kind"] for a in self._overview().json()["alerts"]
                 if a["vehicle_id"] == vid}
        self.assertIn("fault_open", kinds)

    # ---- 审计整改用例（2026-12-03 独立审计 P1/P2） ----
    def test_renewal_old_expired_does_not_pollute(self):
        """P1-01：旧交强险过期 100 天，新交强险有效 200 天 → 当前状态正常。"""
        vid = self._vehicle()
        self._insurance(vid, "交强险", days_to_end=-100, premium_cents=95000)
        self._insurance(vid, "交强险", days_to_end=200, premium_cents=98000)
        c = self._card(vid)
        self.assertEqual(c["insurance"]["state"], "ok")
        self.assertEqual(c["insurance"]["earliest"]["compulsory"]["days"], 200)
        alerts = [a for a in self._overview().json()["alerts"]
                  if a["vehicle_id"] == vid and a["kind"].startswith("insurance")]
        self.assertEqual(alerts, [])

    def test_overall_incomplete_when_no_data(self):
        """P1-03：无保险/无规则/无年检/无故障 → 信息不完整，不得显示正常。"""
        vid = self._vehicle()
        c = self._card(vid)
        self.assertEqual(c["overall"], "incomplete")

    def test_overall_incomplete_partial_data(self):
        """P1-03：部分信息正常、部分未知 → incomplete。"""
        vid = self._vehicle()
        self._insurance(vid, "交强险", days_to_end=200, premium_cents=95000)
        self._insurance(vid, "商业险", days_to_end=200, premium_cents=300000)
        c = self._card(vid)
        self.assertEqual(c["overall"], "incomplete")  # 保养/年检未录入

    def test_activity_includes_fault(self):
        """P2-02：最近动态包含故障记录。"""
        vid = self._vehicle()
        self._fault(vid, "异响", status="pending")
        d = self._detail(vid)
        types = {a["type"] for a in d["activity"]}
        self.assertIn("fault", types)

    def test_days_zero_is_due_today_not_overdue(self):
        """P2-03：days==0 今天到期（30 天档），不是已过期。"""
        vid = self._vehicle()
        self._insurance(vid, "交强险", days_to_end=0, premium_cents=95000)
        c = self._card(vid)
        self.assertEqual(c["insurance"]["state"], "due_30")

    # ---- 保险归类 ----
    def test_insurance_text_classification(self):
        vid = self._vehicle()
        self._insurance(vid, "交强险", days_to_end=200, premium_cents=95000)
        self._insurance(vid, "商业三者100万", days_to_end=100,
                        premium_cents=280000)
        d = self._detail(vid)
        comp = d["insurance_groups"]["compulsory"]["policies"]
        comm = d["insurance_groups"]["commercial"]["policies"]
        self.assertEqual(len(comp), 1)
        self.assertEqual(comp[0]["basis"], "text")
        self.assertEqual(len(comm), 1)
        self.assertEqual(comm[0]["basis"], "text")
        self.assertEqual(d["insurance_groups"]["unknown"]["policies"], [])

    def test_insurance_price_inference(self):
        vid = self._vehicle()
        self._insurance(vid, "人保车险A", days_to_end=300, premium_cents=80000)
        self._insurance(vid, "人保车险B", days_to_end=200, premium_cents=300000)
        d = self._detail(vid)
        comp = d["insurance_groups"]["compulsory"]["policies"]
        comm = d["insurance_groups"]["commercial"]["policies"]
        self.assertEqual(len(comp), 1)
        self.assertEqual(comp[0]["premium_cents"], 80000)
        self.assertEqual(comp[0]["basis"], "price")
        self.assertEqual(len(comm), 1)
        self.assertEqual(comm[0]["basis"], "price")

    def test_single_policy_is_compulsory(self):
        """用户铁律：只有一张保单→交强险（不上交强不能上路）。"""
        vid = self._vehicle()
        self._insurance(vid, "驾乘意外险", days_to_end=150, premium_cents=12000)
        d = self._detail(vid)
        comp = d["insurance_groups"]["compulsory"]["policies"]
        self.assertEqual(len(comp), 1)
        self.assertEqual(comp[0]["basis"], "price")

    def test_single_unpriced_policy_is_compulsory(self):
        """单条无文本且无价→交强险（法定险常漏录保费）。"""
        vid = self._vehicle()
        self._insurance(vid, "某保险", days_to_end=150)
        d = self._detail(vid)
        comp = d["insurance_groups"]["compulsory"]["policies"]
        self.assertEqual(len(comp), 1)
        self.assertEqual(comp[0]["basis"], "price")

    def test_commercial_present_others_are_compulsory(self):
        """铁律：有商业险时其余非商业险保单百分之百是交强险。"""
        vid = self._vehicle()
        self._insurance(vid, "商业三者200万", days_to_end=200, premium_cents=320000)
        self._insurance(vid, "某保险", days_to_end=100)  # 无文本无价
        self._insurance(vid, "人保车险", days_to_end=300, premium_cents=90000)
        d = self._detail(vid)
        self.assertEqual(len(d["insurance_groups"]["commercial"]["policies"]), 1)
        comp = d["insurance_groups"]["compulsory"]["policies"]
        self.assertEqual(len(comp), 1)  # 当前保单每险种最新一张（P1-01）
        self.assertEqual(len(d["insurance_groups"]["unknown"]["policies"]), 0)
        # 全部保单仍保留（历史不删）
        allp = self.client.get(f"/api/vehicles/{vid}/insurance").json()
        self.assertEqual(len(allp), 3)

    def test_priced_plus_unpriced_classified(self):
        """一张有价（商业）+一张无价（交强）→ 各自归位，不再 unknown。"""
        vid = self._vehicle()
        self._insurance(vid, "人保车险A", days_to_end=300, premium_cents=300000)
        self._insurance(vid, "人保车险B", days_to_end=200)
        d = self._detail(vid)
        self.assertEqual(len(d["insurance_groups"]["commercial"]["policies"]), 1)
        self.assertEqual(len(d["insurance_groups"]["compulsory"]["policies"]), 1)
        self.assertEqual(len(d["insurance_groups"]["unknown"]["policies"]), 0)

    def test_no_text_dearest_is_commercial(self):
        """两条无文本有价：最贵=商业险，其余=交强险（用户铁律）。"""
        vid = self._vehicle()
        self._insurance(vid, "保单甲", days_to_end=300, premium_cents=90000)
        self._insurance(vid, "保单乙", days_to_end=200, premium_cents=100000)
        d = self._detail(vid)
        self.assertEqual(len(d["insurance_groups"]["commercial"]["policies"]), 1)
        self.assertEqual(len(d["insurance_groups"]["compulsory"]["policies"]), 1)
        self.assertEqual(len(d["insurance_groups"]["unknown"]["policies"]), 0)

    def test_text_compulsory_anchor_others_compulsory(self):
        """有文本交强险 + 更便宜的保单 → 便宜保单也归交强险（用户铁律：
        一个车只有交强/商业两种险，文本已确认交强存在，其余非商业即交强）。"""
        vid = self._vehicle()
        self._insurance(vid, "交强险", days_to_end=300, premium_cents=95000)
        self._insurance(vid, "短期险", days_to_end=30, premium_cents=50000)
        d = self._detail(vid)
        self.assertEqual(len(d["insurance_groups"]["compulsory"]["policies"]), 1)  # 当前保单最新一张
        self.assertEqual(len(d["insurance_groups"]["unknown"]["policies"]), 0)

    def test_null_premium_single_is_compulsory(self):
        """单条无文本且保费未录→交强险（2026-12-03 用户裁决修正）。"""
        vid = self._vehicle()
        self._insurance(vid, "某保险", days_to_end=100)  # premium 未录
        d = self._detail(vid)
        comp = d["insurance_groups"]["compulsory"]["policies"]
        self.assertEqual(len(comp), 1)
        self.assertEqual(comp[0]["basis"], "price")

    def test_insurance_expired_alert_priority_1(self):
        vid = self._vehicle()
        self._insurance(vid, "交强险", days_to_end=-10, premium_cents=95000)
        alerts = [a for a in self._overview().json()["alerts"]
                  if a["vehicle_id"] == vid]
        self.assertEqual(len(alerts), 1)
        self.assertEqual(alerts[0]["kind"], "insurance_expired")
        self.assertEqual(alerts[0]["priority"], 1)
        self.assertEqual(alerts[0]["days"], -10)
        c = self._card(vid)
        self.assertEqual(c["insurance"]["state"], "overdue")
        self.assertEqual(c["overall"], "attention")

    def test_card_earliest_per_group(self):
        """卡片按险种各自显示最早到期保单（用户裁决 2026-12-03）。"""
        vid = self._vehicle()
        self._insurance(vid, "交强险", days_to_end=200, premium_cents=95000)
        self._insurance(vid, "商业三者100万", days_to_end=25,
                        premium_cents=280000)
        c = self._card(vid)
        e = c["insurance"]["earliest"]
        self.assertEqual(e["compulsory"]["days"], 200)
        self.assertEqual(e["commercial"]["days"], 25)
        # 无 unknown 保单
        self.assertIsNone(e["unknown"])

    def test_card_earliest_missing_group_none(self):
        vid = self._vehicle()
        self._insurance(vid, "交强险", days_to_end=100, premium_cents=95000)
        c = self._card(vid)
        self.assertIsNone(c["insurance"]["earliest"]["commercial"])

    def test_insurance_due_tiers(self):
        vid = self._vehicle()
        self._insurance(vid, "交强险", days_to_end=20, premium_cents=95000)
        c = self._card(vid)
        self.assertEqual(c["insurance"]["state"], "due_30")
        self.assertEqual(c["overall"], "due_soon")

    # ---- 保养双条件 ----
    def test_maintenance_overdue_by_days(self):
        vid = self._vehicle()
        self._rule(vid, days=180)
        self._maint(vid, days_ago=200, odometer=10000)
        self._odo(vid, 12000)
        c = self._card(vid)
        self.assertEqual(c["maintenance"]["state"], "overdue")
        self.assertEqual(c["maintenance"]["next"]["remaining_days"], -20)
        alerts = [a for a in self._overview().json()["alerts"]
                  if a["vehicle_id"] == vid]
        self.assertEqual(alerts[0]["kind"], "maintenance_overdue")
        self.assertEqual(alerts[0]["priority"], 2)

    def test_maintenance_km_first_hit(self):
        """日期未到但里程先到 → 逾期（先到者优先）。"""
        vid = self._vehicle()
        self._rule(vid, days=365, km=5000)
        self._maint(vid, days_ago=30, odometer=10000)
        self._odo(vid, 15500)
        c = self._card(vid)
        self.assertEqual(c["maintenance"]["state"], "overdue")
        self.assertGreater(c["maintenance"]["next"]["remaining_days"], 0)
        self.assertLessEqual(c["maintenance"]["next"]["remaining_km"], 0)

    def test_maintenance_time_only(self):
        """只有时间周期 → 按时间，不凭空算里程。"""
        vid = self._vehicle()
        self._rule(vid, days=365)
        self._maint(vid, days_ago=100, odometer=9000)
        c = self._card(vid)
        self.assertEqual(c["maintenance"]["state"], "ok")
        self.assertIsNone(c["maintenance"]["next"]["due_odometer"])

    def test_maintenance_km_only_no_odometer(self):
        """只有里程周期且无当前里程 → no_data，不显示正常。"""
        vid = self._vehicle()
        self._rule(vid, km=5000)
        self._maint(vid, days_ago=30, odometer=10000)
        c = self._card(vid)
        self.assertEqual(c["maintenance"]["state"], "no_data")

    def test_maintenance_no_anchor(self):
        """有规则无锚点记录 → no_anchor，不推算。"""
        vid = self._vehicle()
        self._rule(vid, days=180)
        c = self._card(vid)
        self.assertEqual(c["maintenance"]["state"], "no_anchor")

    def test_maintenance_due_30_and_90(self):
        vid = self._vehicle()
        self._rule(vid, days=365)
        self._maint(vid, days_ago=350, odometer=9000)  # 新锚点语义须 odometer 非空
        c = self._card(vid)
        self.assertEqual(c["maintenance"]["state"], "due_30")
        # 再建一车验证 90 天档
        vid2 = self._vehicle()
        self._rule(vid2, days=365)
        self._maint(vid2, days_ago=300, odometer=9000)
        c2 = self._card(vid2)
        self.assertEqual(c2["maintenance"]["state"], "due_90")
        self.assertEqual(c2["overall"], "due_later")

    def test_anchor_ignores_item_name_uses_latest_odometer(self):
        """用户裁决（2026-12-03）：锚点=最新 odometer 非空的保养记录，不看项目名。"""
        vid = self._vehicle()
        self._rule(vid, days=365, km=7500)
        # 无里程的零件记录（轮胎/电瓶）——不填里程，不得成为锚点
        self._maint(vid, item="优科豪马轮胎 ADVAN dB V552", days_ago=5,
                    odometer=None)
        # 有里程的机油记录，项目名与规则不同
        self._maint(vid, item="胜牌(VALVOLINE)金皇经典款 0w-20", days_ago=30,
                    odometer=78000)
        self._odo(vid, 80000)
        c = self._card(vid)
        self.assertEqual(c["maintenance"]["state"], "ok")
        self.assertEqual(c["maintenance"]["next"]["due_odometer"], 85500)
        self.assertEqual(c["maintenance"]["next"]["remaining_km"], 5500)
        # 详情页规则行锚点应指向 78000 那条（2026-10-23 前后）
        d = self._detail(vid)
        anchors = {r["anchor_odometer"] for r in d["maintenance_rules"]}
        self.assertEqual(anchors, {78000})

    # ---- 年检 ----
    def test_inspection_none_and_unknown(self):
        vid = self._vehicle()
        c = self._card(vid)
        self.assertEqual(c["inspection"]["state"], "none")
        r = self.client.post(f"/api/vehicles/{vid}/inspections", json={
            "inspect_date": date.today().isoformat(), "result": "pass"})
        assert r.status_code == 201, r.text
        c = self._card(vid)
        self.assertEqual(c["inspection"]["state"], "unknown")  # next_date 空

    def test_inspection_overdue_alert(self):
        vid = self._vehicle()
        r = self.client.post(f"/api/vehicles/{vid}/inspections", json={
            "inspect_date": (date.today() - timedelta(days=400)).isoformat(),
            "result": "pass",
            "next_date": (date.today() - timedelta(days=35)).isoformat()})
        assert r.status_code == 201, r.text
        alerts = [a for a in self._overview().json()["alerts"]
                  if a["vehicle_id"] == vid]
        self.assertEqual(alerts[0]["kind"], "inspection_overdue")
        self.assertEqual(alerts[0]["priority"], 1)

    # ---- 多车隔离与处置 ----
    def test_multi_vehicle_isolation(self):
        v1 = self._vehicle("别克", "Velite 5")
        v2 = self._vehicle("大通", "V80")
        self._insurance(v1, "交强险", days_to_end=-5, premium_cents=95000)
        self._fault(v2, "v2故障")
        data = self._overview().json()
        c1, c2 = self._card(v1, data), self._card(v2, data)
        self.assertEqual(c1["insurance"]["state"], "overdue")
        self.assertEqual(c2["insurance"]["state"], "none")
        self.assertEqual(c1["open_fault_count"], 0)
        self.assertEqual(c2["open_fault_count"], 1)
        # 异常按车归属
        alerts = data["alerts"]
        self.assertEqual({a["vehicle_id"] for a in alerts}, {v1, v2})

    def test_disposed_vehicle_listed_no_alerts(self):
        vid = self._vehicle()
        self._insurance(vid, "交强险", days_to_end=-5, premium_cents=95000)
        self._fault(vid, "故障")
        r = self.client.post(f"/api/vehicles/{vid}/disposal", json={
            "disposal_date": date.today().isoformat(), "method": "sold"})
        assert r.status_code == 201, r.text
        data = self._overview().json()
        c = self._card(vid, data)
        self.assertEqual(c["status"], "sold")
        self.assertEqual([a for a in data["alerts"] if a["vehicle_id"] == vid],
                         [])

    # ---- 最近动态 ----
    def test_activity_ordering_and_cap(self):
        vid = self._vehicle()
        today = date.today()
        yesterday = (today - timedelta(days=1)).isoformat()
        r = self.client.post("/api/transactions", json={
            "vehicle_id": vid, "txn_date": (today - timedelta(days=6)).isoformat(),
            "direction": "expense", "category": "misc",
            "amount_cents": 5000, "notes": "停车费"})
        assert r.status_code == 201, r.text
        r = self.client.post(f"/api/vehicles/{vid}/inspections", json={
            "inspect_date": (today - timedelta(days=5)).isoformat(),
            "result": "pass"})
        assert r.status_code == 201, r.text
        self._insurance(vid, "交强险", days_to_end=200, premium_cents=95000,
                        start_days_ago=4)
        r = self.client.post(f"/api/vehicles/{vid}/energy", json={
            "energy_time": f"{yesterday}T08:00:00",
            "energy_type": "fuel", "amount_cents": 30000, "quantity": 40,
            "unit": "L"})
        assert r.status_code == 201, r.text
        self._odo(vid, 15000, days_ago=2)
        self._maint(vid, item="保养A", days_ago=0)
        d = self._detail(vid)
        act = d["activity"]
        self.assertEqual(len(act), 5)  # 6 条动态 cap 5，丢弃最旧 misc
        dates = [a["date"] for a in act]
        self.assertEqual(dates, sorted(dates, reverse=True))
        self.assertEqual(act[0]["type"], "maintenance")  # 最新在前
        types = {a["type"] for a in act}
        self.assertIn("odometer", types)
        self.assertIn("energy", types)
        self.assertIn("insurance", types)
        self.assertIn("inspection", types)
        self.assertNotIn("misc", types)  # 最旧的一条被 cap 丢弃

    def test_activity_cap_five(self):
        vid = self._vehicle()
        for i in range(7):
            self._odo(vid, 10000 + i, days_ago=i)
        act = self._detail(vid)["activity"]
        self.assertEqual(len(act), 5)

    # ---- 只读与 404 ----
    def test_overview_does_not_mark_dirty(self):
        vid = self._vehicle()
        self._odo(vid, 12345)
        dbmod.clear_dirty()
        self._overview()
        self._detail(vid)
        self.assertIsNone(dbmod.get_dirty_at())

    def test_detail_404(self):
        r = self.client.get("/api/overview/nope")
        self.assertEqual(r.status_code, 404)
        self.assertEqual(r.json()["error"]["code"], "vehicle_not_found")

    # ---- 异常优先级排序 ----
    def test_alert_priority_ordering(self):
        vid = self._vehicle()
        self._insurance(vid, "交强险", days_to_end=-3, premium_cents=95000)
        self._rule(vid, days=180)
        self._maint(vid, days_ago=200, odometer=10000)
        self._fault(vid, "故障", severity="critical")
        self._insurance(vid, "商业险", days_to_end=60, premium_cents=300000)
        alerts = [a for a in self._overview().json()["alerts"]
                  if a["vehicle_id"] == vid]
        kinds = [a["kind"] for a in alerts]
        self.assertEqual(kinds[0], "insurance_expired")   # p1
        self.assertEqual(kinds[1], "maintenance_overdue")  # p2
        self.assertEqual(kinds[2], "fault_open")           # p2
        self.assertEqual(kinds[3], "insurance_due")        # p4(60天)
        self.assertTrue(all(a["priority"] <= b["priority"]
                            for a, b in zip(alerts, alerts[1:])))


if __name__ == "__main__":
    unittest.main()
