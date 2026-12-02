"""出售/报废模块测试（Phase 2-10 收官）。spec 六章末：状态流转同事务、inactive 禁写。"""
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


class DisposalTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.paths = config.ensure_layout(Path(TMP.name))
        cls.client = TestClient(create_app(cls.paths))

    def setUp(self):
        self.vid = self.client.post("/api/vehicles", json={
            "brand": "B", "model": "M", "power_type": "ev"}).json()["id"]

    @classmethod
    def tearDownClass(cls):
        TMP.cleanup()

    def _dispose(self, method="sold", **kw):
        d = kw.pop("days_ago", 0)
        dd = (date.today() - timedelta(days=d)).isoformat()
        return self.client.post(f"/api/vehicles/{self.vid}/disposal",
                                json={"disposal_date": dd, "method": method, **kw})

    # --- 状态流转同事务 ---
    def test_sold_flows_status(self):
        r = self._dispose(price_cents=35000000, party="李某 138-0000-0000",
                          notes="过户完成")
        self.assertEqual(r.status_code, 201, r.text)
        self.assertEqual(r.json()["method"], "sold")
        veh = self.client.get(f"/api/vehicles/{self.vid}").json()
        self.assertEqual(veh["status"], "sold")
        self.assertIsNotNone(veh["disposed_at"])
        got = self.client.get(f"/api/vehicles/{self.vid}/disposal")
        self.assertEqual(got.status_code, 200)
        self.assertEqual(got.json()["party"], "李某 138-0000-0000")

    def test_scrapped_flows_status(self):
        r = self._dispose(method="scrapped", price_cents=80000,
                          party="XX报废回收公司")
        self.assertEqual(r.status_code, 201)
        veh = self.client.get(f"/api/vehicles/{self.vid}").json()
        self.assertEqual(veh["status"], "scrapped")

    def test_double_disposal_rejected(self):
        self._dispose()
        r = self._dispose()
        self.assertEqual(r.status_code, 409)

    def test_disposed_vehicle_rejects_all_writes(self):
        """spec：状态改后不能继续添加业务记录——9 类写端点全部 409。"""
        self._dispose()
        today = date.today().isoformat()
        now = "2026-12-01T10:00:00"
        payloads = [
            ("post", f"/api/vehicles/{self.vid}/odometer",
             {"record_date": today, "odometer": 100}),
            ("post", f"/api/vehicles/{self.vid}/maintenance",
             {"record_date": today, "item": "X"}),
            ("post", f"/api/vehicles/{self.vid}/faults",
             {"found_date": today, "symptom": "X"}),
            ("post", f"/api/vehicles/{self.vid}/repairs",
             {"repair_date": today, "item": "X"}),
            ("post", f"/api/vehicles/{self.vid}/components",
             {"name": "X", "repair_id": "y"}),
            ("post", f"/api/vehicles/{self.vid}/energy",
             {"energy_time": now, "energy_type": "charging"}),
            ("post", f"/api/vehicles/{self.vid}/insurance",
             {"company": "P", "coverage": "C",
              "start_date": today, "end_date": today}),
            ("post", f"/api/vehicles/{self.vid}/inspections",
             {"inspect_date": today, "result": "pass"}),
            ("post", f"/api/vehicles/{self.vid}/accidents",
             {"accident_date": today, "description": "X"}),
        ]
        for method, path, body in payloads:
            r = getattr(self.client, method)(path, json=body)
            self.assertEqual(r.status_code, 409, f"{path} -> {r.status_code}")

    def test_disposed_vehicle_history_readable(self):
        """spec：不改变历史——处置前记录仍可查。"""
        today = date.today().isoformat()
        self.client.post(f"/api/vehicles/{self.vid}/odometer",
                         json={"record_date": today, "odometer": 500})
        self._dispose()
        r = self.client.get(f"/api/vehicles/{self.vid}/odometer")
        self.assertEqual(r.status_code, 200)
        self.assertEqual(len(r.json()), 1)

    def test_vehicle_delete_still_works_after_disposal(self):
        self._dispose()
        r = self.client.delete(f"/api/vehicles/{self.vid}?confirm=true")
        self.assertEqual(r.status_code, 204)

    # --- 校验 ---
    def test_future_date_rejected(self):
        future = (date.today() + timedelta(days=1)).isoformat()
        r = self.client.post(f"/api/vehicles/{self.vid}/disposal",
                             json={"disposal_date": future, "method": "sold"})
        self.assertEqual(r.status_code, 422)

    def test_invalid_method_rejected(self):
        r = self._dispose(method="stolen")
        self.assertEqual(r.status_code, 422)

    def test_negative_price_rejected(self):
        r = self._dispose(price_cents=-1)
        self.assertEqual(r.status_code, 422)

    def test_null_vs_zero_price(self):
        """报废残值为 0 与未填（NULL）区分。"""
        r = self._dispose(method="scrapped", price_cents=0)
        self.assertEqual(r.json()["price_cents"], 0)
        other = self.client.post("/api/vehicles", json={
            "brand": "N", "model": "M", "power_type": "ev"}).json()["id"]
        r2 = self.client.post(f"/api/vehicles/{other}/disposal", json={
            "disposal_date": date.today().isoformat(), "method": "sold"})
        self.assertIsNone(r2.json()["price_cents"])

    def test_extra_field_rejected(self):
        r = self._dispose(bogus=1)
        self.assertEqual(r.status_code, 422)

    def test_vehicle_not_found(self):
        d = date.today().isoformat()
        r = self.client.post("/api/vehicles/nope/disposal",
                             json={"disposal_date": d, "method": "sold"})
        self.assertEqual(r.status_code, 404)

    def test_disposal_of_nonactive_rejected(self):
        self.client.post(f"/api/vehicles/{self.vid}/disposal", json={"disposal_date": "2026-11-01", "method": "sold", "price_cents": 50000, "party": "x"})
        r = self._dispose()
        self.assertEqual(r.status_code, 409)
