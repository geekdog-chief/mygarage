"""保养记录纠错编辑测试（2026-12-03 用户批准解除保养记录追加锁定）。

审计留痕 / 金额联动镜像流水 / 幂等 / 处置车锁定 / 只读不标脏 / 总览锚点联动。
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
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from fastapi.testclient import TestClient  # noqa: E402

from app import config  # noqa: E402
from app import db as dbmod  # noqa: E402
from app.main import create_app  # noqa: E402


class MaintenanceEditTests(unittest.TestCase):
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
        for tbl in ("edit_audits", "maintenance_records", "transactions",
                    "maintenance_rules", "vehicles"):
            conn.execute(f"DELETE FROM {tbl}")
        conn.commit()
        conn.close()

    def _create(self, odometer=10000, amount=None, days_ago=10, item="机油机滤"):
        body = {"record_date": (date.today() - timedelta(days=days_ago)).isoformat(),
                "item": item}
        if odometer is not None:
            body["odometer"] = odometer
        if amount is not None:
            body["amount_cents"] = amount
        r = self.client.post(f"/api/vehicles/{self.vid}/maintenance", json=body)
        assert r.status_code == 201, r.text
        return r.json()

    def _patch(self, rid, body):
        return self.client.patch(f"/api/vehicles/{self.vid}/maintenance/{rid}",
                                 json=body)

    def _list(self):
        return self.client.get(f"/api/vehicles/{self.vid}/maintenance").json()

    def _expense(self, vid):
        s = self.client.get(
            f"/api/transactions/summary?vehicle_id={vid}").json()
        for row in s["by_vehicle"]:
            if row["vehicle_id"] == vid:
                return row["expense_cents"]
        return 0

    def _audit(self, rid):
        import sqlite3
        db = self.paths["database"] / "mygarage.db"
        conn = sqlite3.connect(str(db))
        conn.row_factory = sqlite3.Row
        rows = conn.execute(
            "SELECT field_name, old_value, new_value FROM edit_audits "
            "WHERE record_id = ? ORDER BY edited_at", (rid,)).fetchall()
        conn.close()
        return [dict(r) for r in rows]

    def test_patch_odometer(self):
        rid = self._create(odometer=780000)["id"]
        r = self._patch(rid, {"odometer": 78000})
        assert r.status_code == 200, r.text
        rec = next(x for x in self._list() if x["id"] == rid)
        self.assertEqual(rec["odometer"], 78000)
        self.assertIsNotNone(rec["edited_at"])

    def test_audit_trail(self):
        rid = self._create(odometer=780000, amount=13900)["id"]
        self._patch(rid, {"odometer": 78000, "item": "机油"})
        audits = self._audit(rid)
        fields = {a["field_name"] for a in audits}
        self.assertEqual(fields, {"odometer", "item"})
        odo = next(a for a in audits if a["field_name"] == "odometer")
        self.assertEqual(odo["old_value"], "780000")
        self.assertEqual(odo["new_value"], "78000")

    def test_patch_amount_adjusts_txn(self):
        rid = self._create(odometer=None, amount=13900)["id"]
        r = self._patch(rid, {"amount_cents": 13989})
        assert r.status_code == 200, r.text
        rec = next(x for x in self._list() if x["id"] == rid)
        self.assertEqual(rec["amount_cents"], 13989)
        self.assertEqual(self._expense(self.vid), 13989)

    def test_patch_amount_to_null_removes_txn(self):
        rid = self._create(odometer=None, amount=13900)["id"]
        r = self._patch(rid, {"amount_cents": None})
        assert r.status_code == 200, r.text
        rec = next(x for x in self._list() if x["id"] == rid)
        self.assertIsNone(rec["transaction_id"])
        self.assertIsNone(rec["amount_cents"])
        self.assertEqual(self._expense(self.vid), 0)

    def test_patch_amount_from_null_creates_txn(self):
        rid = self._create(odometer=None, amount=None)["id"]
        r = self._patch(rid, {"amount_cents": 50000})
        assert r.status_code == 200, r.text
        rec = next(x for x in self._list() if x["id"] == rid)
        self.assertIsNotNone(rec["transaction_id"])
        self.assertEqual(self._expense(self.vid), 50000)

    def test_idempotent_noop(self):
        rid = self._create(odometer=78000)["id"]
        r = self._patch(rid, {"odometer": 78000})
        assert r.status_code == 200, r.text
        self.assertEqual(self._audit(rid), [])

    def test_empty_patch_400(self):
        rid = self._create()["id"]
        r = self._patch(rid, {})
        self.assertEqual(r.status_code, 400)

    def test_unknown_field_422(self):
        rid = self._create()["id"]
        r = self._patch(rid, {"created_at": "x"})
        self.assertEqual(r.status_code, 422)

    def test_future_date_422(self):
        rid = self._create()["id"]
        r = self._patch(rid, {"record_date": (
            date.today() + timedelta(days=1)).isoformat()})
        self.assertEqual(r.status_code, 422)

    def test_not_found_404(self):
        r = self._patch("nope", {"odometer": 1})
        self.assertEqual(r.status_code, 404)

    def test_disposed_vehicle_409(self):
        rid = self._create()["id"]
        r = self.client.post(f"/api/vehicles/{self.vid}/disposal", json={
            "disposal_date": date.today().isoformat(), "method": "sold"})
        assert r.status_code == 201, r.text
        r = self._patch(rid, {"odometer": 78000})
        self.assertEqual(r.status_code, 409)

    def test_get_list_does_not_mark_dirty(self):
        self._create()
        dbmod.clear_dirty()
        self.client.get(f"/api/vehicles/{self.vid}/maintenance")
        self.assertIsNone(dbmod.get_dirty_at())

    def test_patch_marks_dirty(self):
        rid = self._create()["id"]
        dbmod.clear_dirty()
        self._patch(rid, {"odometer": 79000})
        self.assertIsNotNone(dbmod.get_dirty_at())

    def test_overview_anchor_uses_corrected_value(self):
        rid = self._create(odometer=780000)["id"]
        self.client.post(f"/api/vehicles/{self.vid}/rules", json={
            "item": "机油机滤", "interval_days": 365, "interval_km": 7500})
        self._patch(rid, {"odometer": 78000})
        self.client.post(f"/api/vehicles/{self.vid}/odometer", json={
            "record_date": date.today().isoformat(), "odometer": 80000})
        c = next(v for v in
                 self.client.get("/api/overview").json()["vehicles"]
                 if v["id"] == self.vid)
        self.assertEqual(c["maintenance"]["next"]["due_odometer"], 85500)


if __name__ == "__main__":
    unittest.main()
