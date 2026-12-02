"""保养周期规则管理测试：创建/读取/修改/删除 + 写连接标脏 + 处置车锁定。"""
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
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from fastapi.testclient import TestClient  # noqa: E402

from app import config  # noqa: E402
from app import db as dbmod  # noqa: E402
from app.main import create_app  # noqa: E402


class RuleTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.paths = config.ensure_layout(Path(TMP.name))
        cls.client = TestClient(create_app(cls.paths))

    @classmethod
    def tearDownClass(cls):
        TMP.cleanup()

    def setUp(self):
        r = self.client.post("/api/vehicles", json={
            "brand": "别克", "model": "Velite 5", "power_type": "phev"})
        assert r.status_code == 201, r.text
        self.vid = r.json()["id"]

    def tearDown(self):
        import sqlite3
        db = self.paths["database"] / "mygarage.db"
        conn = sqlite3.connect(str(db))
        conn.execute("PRAGMA foreign_keys=OFF")
        for tbl in ("maintenance_rules", "reminders", "vehicles"):
            conn.execute(f"DELETE FROM {tbl}")
        conn.commit()
        conn.close()

    def _create(self, item="机油机滤", days=180, km=None, lead=30):
        body = {"item": item, "lead_days": lead}
        if days is not None:
            body["interval_days"] = days
        if km is not None:
            body["interval_km"] = km
        r = self.client.post(f"/api/vehicles/{self.vid}/rules", json=body)
        return r

    def test_create_and_list(self):
        r = self._create(km=7500)
        assert r.status_code == 201, r.text
        rule = r.json()
        self.assertEqual(rule["item"], "机油机滤")
        self.assertEqual(rule["interval_days"], 180)
        self.assertEqual(rule["interval_km"], 7500)
        lst = self.client.get(f"/api/vehicles/{self.vid}/rules").json()
        self.assertEqual(len(lst), 1)

    def test_create_marks_dirty(self):
        dbmod.clear_dirty()
        r = self._create()
        assert r.status_code == 201, r.text
        self.assertIsNotNone(dbmod.get_dirty_at())

    def test_read_does_not_mark_dirty(self):
        self._create()
        dbmod.clear_dirty()
        self.client.get(f"/api/vehicles/{self.vid}/rules")
        self.assertIsNone(dbmod.get_dirty_at())

    def test_patch_days(self):
        rid = self._create().json()["id"]
        r = self.client.patch(
            f"/api/vehicles/{self.vid}/rules/{rid}",
            json={"interval_days": 365, "lead_days": 45})
        assert r.status_code == 200, r.text
        body = r.json()
        self.assertEqual(body["interval_days"], 365)
        self.assertEqual(body["lead_days"], 45)
        self.assertEqual(body["interval_km"], None)

    def test_patch_item(self):
        rid = self._create().json()["id"]
        r = self.client.patch(
            f"/api/vehicles/{self.vid}/rules/{rid}", json={"item": "刹车油"})
        assert r.status_code == 200, r.text
        self.assertEqual(r.json()["item"], "刹车油")

    def test_patch_cannot_remove_last_condition(self):
        rid = self._create(days=180).json()["id"]
        r = self.client.patch(
            f"/api/vehicles/{self.vid}/rules/{rid}", json={"interval_days": None})
        self.assertEqual(r.status_code, 422)

    def test_patch_switch_to_km_only(self):
        rid = self._create(days=180).json()["id"]
        r = self.client.patch(
            f"/api/vehicles/{self.vid}/rules/{rid}",
            json={"interval_days": None, "interval_km": 5000})
        assert r.status_code == 200, r.text
        body = r.json()
        self.assertIsNone(body["interval_days"])
        self.assertEqual(body["interval_km"], 5000)

    def test_patch_404(self):
        r = self.client.patch(
            f"/api/vehicles/{self.vid}/rules/nope", json={"interval_days": 100})
        self.assertEqual(r.status_code, 404)

    def test_patch_empty_body_400(self):
        rid = self._create().json()["id"]
        r = self.client.patch(f"/api/vehicles/{self.vid}/rules/{rid}", json={})
        self.assertEqual(r.status_code, 400)

    def test_patch_unknown_field_422(self):
        rid = self._create().json()["id"]
        r = self.client.patch(
            f"/api/vehicles/{self.vid}/rules/{rid}", json={"hacked": 1})
        self.assertEqual(r.status_code, 422)

    def test_delete(self):
        rid = self._create().json()["id"]
        r = self.client.delete(f"/api/vehicles/{self.vid}/rules/{rid}")
        self.assertEqual(r.status_code, 204)
        lst = self.client.get(f"/api/vehicles/{self.vid}/rules").json()
        self.assertEqual(lst, [])

    def test_delete_marks_dirty(self):
        rid = self._create().json()["id"]
        dbmod.clear_dirty()
        self.client.delete(f"/api/vehicles/{self.vid}/rules/{rid}")
        self.assertIsNotNone(dbmod.get_dirty_at())

    def test_delete_404(self):
        r = self.client.delete(f"/api/vehicles/{self.vid}/rules/nope")
        self.assertEqual(r.status_code, 404)

    def test_disposed_vehicle_locked(self):
        rid = self._create().json()["id"]
        r = self.client.post(f"/api/vehicles/{self.vid}/disposal", json={
            "disposal_date": date.today().isoformat(), "method": "sold"})
        assert r.status_code == 201, r.text
        r = self.client.patch(
            f"/api/vehicles/{self.vid}/rules/{rid}", json={"interval_days": 90})
        self.assertEqual(r.status_code, 409)
        r = self.client.delete(f"/api/vehicles/{self.vid}/rules/{rid}")
        self.assertEqual(r.status_code, 409)

    def test_overview_reflects_rule(self):
        """总览联动：有规则+锚点 → 正常计算；删规则 → 退回未设置。"""
        self._create()
        self.client.post(f"/api/vehicles/{self.vid}/maintenance", json={
            "record_date": date.today().isoformat(), "item": "机油机滤",
            "odometer": 10000})
        c = next(v for v in
                 self.client.get("/api/overview").json()["vehicles"]
                 if v["id"] == self.vid)
        self.assertEqual(c["maintenance"]["state"], "ok")
        rid = self.client.get(
            f"/api/vehicles/{self.vid}/rules").json()[0]["id"]
        self.client.delete(f"/api/vehicles/{self.vid}/rules/{rid}")
        c = next(v for v in
                 self.client.get("/api/overview").json()["vehicles"]
                 if v["id"] == self.vid)
        self.assertEqual(c["maintenance"]["state"], "not_set")


if __name__ == "__main__":
    unittest.main()
