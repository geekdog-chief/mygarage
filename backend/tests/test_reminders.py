"""提醒引擎测试（Phase 4）。spec 十/十七章：双条件触发、不凭空推算、不每日重弹、
开机补查（过期即列表可见）、状态机、处置车辆停提醒、车辆删除联动清理、405 锁定。"""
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
from app.main import create_app  # noqa: E402


class ReminderTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.paths = config.ensure_layout(Path(TMP.name))
        cls.client = TestClient(create_app(cls.paths))

    def setUp(self):
        self.vid = self.client.post("/api/vehicles", json={
            "brand": "B", "model": "M", "power_type": "ev"}).json()["id"]

    def tearDown(self):
        # 提醒为全局端点：删车级联清理 rules/reminders，隔离用例
        self.client.delete(f"/api/vehicles/{self.vid}?confirm=true")

    @classmethod
    def tearDownClass(cls):
        TMP.cleanup()

    # ---- 工具 ----
    def _rule(self, item="机油机滤", days=None, km=None, lead=None):
        body = {"item": item}
        if days is not None:
            body["interval_days"] = days
        if km is not None:
            body["interval_km"] = km
        if lead is not None:
            body["lead_days"] = lead
        return self.client.post(f"/api/vehicles/{self.vid}/rules", json=body)

    def _maint(self, item="机油机滤", days_ago=0, odometer=10000):
        # 新锚点语义：仅 odometer 非空的记录可作锚点（2026-12-03 用户裁决）
        return self.client.post(f"/api/vehicles/{self.vid}/maintenance", json={
            "record_date": (date.today() - timedelta(days=days_ago)).isoformat(),
            "item": item, "odometer": odometer})

    def _reminders(self):
        return self.client.get("/api/reminders").json()

    # ---- 周期规则 CRUD ----
    def test_rule_create_and_list(self):
        r = self._rule(days=180)
        self.assertEqual(r.status_code, 201, r.text)
        lst = self.client.get(f"/api/vehicles/{self.vid}/rules").json()
        self.assertEqual(len(lst), 1)
        self.assertEqual(lst[0]["interval_days"], 180)
        self.assertEqual(lst[0]["source"], "custom")

    def test_rule_requires_one_interval(self):
        r = self._rule(days=None, km=None)
        self.assertEqual(r.status_code, 422)

    def test_rule_blank_item_rejected(self):
        r = self._rule(item="   ", days=180)
        self.assertEqual(r.status_code, 422)

    def test_rule_vehicle_404(self):
        r = self.client.post("/api/vehicles/nope/rules", json={
            "item": "X", "interval_days": 100})
        self.assertEqual(r.status_code, 404)

    def test_rule_unknown_id_404(self):
        """规则可编辑（2026-12-03 用户批准解除追加锁定）；未知 id → 404。"""
        self.assertEqual(self.client.patch(
            f"/api/vehicles/{self.vid}/rules/x",
            json={"item": "X"}).status_code, 404)
        self.assertEqual(self.client.delete(
            f"/api/vehicles/{self.vid}/rules/x").status_code, 404)

    def test_rule_inactive_vehicle_409(self):
        self.client.post(f"/api/vehicles/{self.vid}/disposal",
                         json={"disposal_date": "2026-11-01", "method": "sold",
                               "price_cents": 1, "party": "x"})
        self.assertEqual(self._rule(days=180).status_code, 409)

    # ---- 引擎：时间/里程双条件 ----
    def test_time_due_within_lead(self):
        """默认提前 30 天：150 天间隔 + 130 天前保养 = 差 20 天到期 -> 触发。"""
        self._maint(days_ago=130)
        self.assertEqual(self._rule(days=150).status_code, 201)
        lst = self._reminders()
        self.assertEqual(len(lst), 1)
        self.assertEqual(lst[0]["source_type"], "maintenance")
        self.assertFalse(lst[0]["overdue"])

    def test_time_not_yet_due(self):
        self._maint(days_ago=10)
        self._rule(days=180)
        self.assertEqual(self._reminders(), [])

    def test_time_overdue(self):
        self._maint(days_ago=200)
        self._rule(days=150)
        lst = self._reminders()
        self.assertEqual(len(lst), 1)
        self.assertTrue(lst[0]["overdue"])

    def test_mileage_due(self):
        """里程条件：锚点 odometer + interval_km <= 最新里程即触发，与时间无关。"""
        self._maint(days_ago=5, odometer=10000)
        self._rule(days=None, km=5000)
        self.client.post(f"/api/vehicles/{self.vid}/odometer", json={
            "record_date": date.today().isoformat(), "odometer": 15000})
        lst = self._reminders()
        self.assertEqual(len(lst), 1)
        self.assertEqual(lst[0]["due_odometer"], 15000)

    def test_mileage_not_yet(self):
        self._maint(days_ago=5, odometer=10000)
        self._rule(days=None, km=20000)
        self.client.post(f"/api/vehicles/{self.vid}/odometer", json={
            "record_date": date.today().isoformat(), "odometer": 10500})
        self.assertEqual(self._reminders(), [])

    def test_no_anchor_no_reminder(self):
        """无同项目保养记录 = 无锚点，不凭空推算（铁律：估算≠真实）。"""
        self._rule(days=180)
        self.assertEqual(self._reminders(), [])

    def test_anchor_without_odometer_mileage_rule_skipped(self):
        """锚点无里程：里程规则跳过，不推算。"""
        self._maint(days_ago=200, odometer=None)
        self._rule(days=None, km=5000)
        self.assertEqual(self._reminders(), [])

    def test_no_duplicate_open_reminder(self):
        """同提醒不每日重弹：连续多次 GET 只挂一个未完成的。"""
        self._maint(days_ago=200)
        self._rule(days=150)
        for _ in range(3):
            self._reminders()
        lst = self._reminders()
        self.assertEqual(len(lst), 1)

    def test_done_then_new_cycle_recreates(self):
        """done 抑制：完成后期条件未变不再重弹；新保养记录（新周期）后重建。"""
        self._maint(days_ago=200)
        self._rule(days=150)
        rid = self._reminders()[0]["id"]
        r = self.client.patch(f"/api/reminders/{rid}", json={"status": "done"})
        self.assertEqual(r.status_code, 200, r.text)
        # 到期条件未变：done 抑制，不重建
        self.assertEqual(self._reminders(), [])
        # 新周期：新保养记录把到期值改变且再次进入提前窗 -> 允许重建
        # （间隔 150、提前 30：130 天前的记录 => 20 天后到期，触发）
        self._maint(days_ago=130)
        lst = self._reminders()
        self.assertEqual(len(lst), 1)
        self.assertEqual(lst[0]["status"], "unread")

    # ---- 状态机 ----
    def test_read_snooze_done(self):
        self._maint(days_ago=200)
        self._rule(days=150)
        rid = self._reminders()[0]["id"]
        r = self.client.patch(f"/api/reminders/{rid}", json={"status": "read"})
        self.assertEqual(r.json()["status"], "read")
        until = (date.today() + timedelta(days=7)).isoformat()
        r = self.client.patch(f"/api/reminders/{rid}",
                              json={"status": "snoozed", "snooze_until": until})
        self.assertEqual(r.json()["status"], "snoozed")
        self.assertEqual(r.json()["snooze_until"], until)
        r = self.client.patch(f"/api/reminders/{rid}", json={"status": "done"})
        self.assertEqual(r.json()["status"], "done")

    def test_snooze_requires_date(self):
        self._maint(days_ago=200)
        self._rule(days=150)
        rid = self._reminders()[0]["id"]
        self.assertEqual(self.client.patch(
            f"/api/reminders/{rid}", json={"status": "snoozed"}).status_code, 422)

    def test_snooze_past_rejected(self):
        self._maint(days_ago=200)
        self._rule(days=150)
        rid = self._reminders()[0]["id"]
        r = self.client.patch(f"/api/reminders/{rid}", json={
            "status": "snoozed",
            "snooze_until": (date.today() - timedelta(days=1)).isoformat()})
        self.assertEqual(r.status_code, 422)

    def test_done_is_terminal(self):
        self._maint(days_ago=200)
        self._rule(days=150)
        rid = self._reminders()[0]["id"]
        self.client.patch(f"/api/reminders/{rid}", json={"status": "done"})
        self.assertEqual(self.client.patch(
            f"/api/reminders/{rid}", json={"status": "read"}).status_code, 422)

    def test_patch_404(self):
        self.assertEqual(self.client.patch(
            "/api/reminders/nope", json={"status": "read"}).status_code, 404)

    # ---- 其他三类来源 ----
    def test_fault_expected_date(self):
        found = (date.today() - timedelta(days=10)).isoformat()
        due = (date.today() + timedelta(days=5)).isoformat()
        r = self.client.post(f"/api/vehicles/{self.vid}/faults", json={
            "found_date": found, "symptom": "异响",
            "expected_date": due})
        self.assertEqual(r.status_code, 201, r.text)
        lst = [x for x in self._reminders() if x["source_type"] == "fault"]
        self.assertEqual(len(lst), 1)

    def test_fault_resolved_no_reminder(self):
        due = (date.today() + timedelta(days=5)).isoformat()
        fid = self.client.post(f"/api/vehicles/{self.vid}/faults", json={
            "found_date": date.today().isoformat(), "symptom": "异响",
            "expected_date": due}).json()["id"]
        self.client.patch(f"/api/vehicles/{self.vid}/faults/{fid}",
                          json={"status": "resolved"})
        self.assertEqual(self._reminders(), [])

    def test_insurance_reminder_latest_policy_only(self):
        today = date.today()
        self.client.post(f"/api/vehicles/{self.vid}/insurance", json={
            "company": "A", "coverage": "交强险",
            "start_date": (today - timedelta(days=400)).isoformat(),
            "end_date": (today - timedelta(days=35)).isoformat()})
        self.client.post(f"/api/vehicles/{self.vid}/insurance", json={
            "company": "B", "coverage": "商业险",
            "start_date": (today - timedelta(days=30)).isoformat(),
            "end_date": (today + timedelta(days=20)).isoformat()})
        lst = [x for x in self._reminders() if x["source_type"] == "insurance"]
        self.assertEqual(len(lst), 1)
        self.assertIn("B", lst[0]["item_label"])

    def test_inspection_next_date(self):
        today = date.today()
        self.client.post(f"/api/vehicles/{self.vid}/inspections", json={
            "inspect_date": today.isoformat(), "result": "pass",
            "next_date": (today + timedelta(days=25)).isoformat()})
        lst = [x for x in self._reminders() if x["source_type"] == "inspection"]
        self.assertEqual(len(lst), 1)

    def test_inspection_next_date_null_no_reminder(self):
        self.client.post(f"/api/vehicles/{self.vid}/inspections", json={
            "inspect_date": date.today().isoformat(), "result": "fail"})
        self.assertEqual(self._reminders(), [])

    # ---- 处置车辆停提醒 / 删除联动 ----
    def test_disposed_vehicle_no_reminders(self):
        self._maint(days_ago=200)
        self._rule(days=150)
        self.assertEqual(len(self._reminders()), 1)
        self.client.post(f"/api/vehicles/{self.vid}/disposal",
                         json={"disposal_date": "2026-11-01", "method": "sold",
                               "price_cents": 1, "party": "x"})
        self.assertEqual(self._reminders(), [])

    def test_delete_vehicle_cleans_reminders_and_rules(self):
        self._maint(days_ago=200)
        rule_id = self._rule(days=150).json()["id"]
        self.assertEqual(len(self._reminders()), 1)
        r = self.client.delete(f"/api/vehicles/{self.vid}?confirm=true")
        self.assertEqual(r.status_code, 204, r.text)
        self.assertEqual(self._reminders(), [])
        self.assertEqual(
            self.client.get(f"/api/vehicles/{self.vid}/rules").status_code, 404)

    # ---- 自定义提前天数 ----
    def test_custom_lead_days(self):
        """提前 0 天：差 20 天到期不触发。"""
        self._maint(days_ago=130)
        self._rule(days=150, lead=0)
        lst = [x for x in self._reminders() if x["source_type"] == "maintenance"]
        self.assertEqual(lst, [])
