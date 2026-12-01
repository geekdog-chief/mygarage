"""保养记录模块测试（第二阶段模块 2）。规格书 5、19.1、20 节。"""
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


class MaintenanceTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.paths = config.ensure_layout(Path(TMP.name))
        cls.client = TestClient(create_app(cls.paths))

    def setUp(self):
        self.vid = self.client.post("/api/vehicles", json={
            "brand": "B", "model": "M", "power_type": "gasoline",
        }).json()["id"]

    @classmethod
    def tearDownClass(cls):
        TMP.cleanup()

    def _add(self, item="机油机滤", days_ago=0, **kw):
        d = (date.today() - timedelta(days=days_ago)).isoformat()
        return self.client.post(f"/api/vehicles/{self.vid}/maintenance",
                                json={"record_date": d, "item": item, **kw})

    def test_create_and_list(self):
        r = self._add(amount_cents=29900, odometer=12000)
        self.assertEqual(r.status_code, 201, r.text)
        r2 = self._add(item="轮胎换位", days_ago=90, amount_cents=0)
        self.assertEqual(r2.status_code, 201)
        recs = self.client.get(f"/api/vehicles/{self.vid}/maintenance").json()
        self.assertEqual(len(recs), 2)
        self.assertEqual(recs[0]["item"], "机油机滤")  # 最新在前
        # NULL 与 0 区分：第一条费用 29900，第二条确认零
        self.assertEqual(recs[0]["amount_cents"], 29900)
        self.assertEqual(recs[1]["amount_cents"], 0)

    def test_optional_fields_null(self):
        r = self._add()  # 无里程无费用
        self.assertEqual(r.status_code, 201)
        rec = r.json()
        self.assertIsNone(rec["odometer"])
        self.assertIsNone(rec["amount_cents"])

    def test_null_vs_zero_distinct(self):
        self._add()                      # NULL
        self._add(days_ago=30, amount_cents=0)  # 确认零
        recs = self.client.get(f"/api/vehicles/{self.vid}/maintenance").json()
        amounts = sorted((r["amount_cents"] for r in recs), key=lambda x: (x is None, x))
        self.assertEqual(amounts, [0, None])  # 0 与 NULL 并存且不等价

    def test_future_date_rejected(self):
        future = (date.today() + timedelta(days=1)).isoformat()
        r = self.client.post(f"/api/vehicles/{self.vid}/maintenance",
                             json={"record_date": future, "item": "X"})
        self.assertEqual(r.status_code, 422)
        self.assertEqual(r.json()["error"]["code"], "validation_error")

    def test_vehicle_not_found(self):
        r = self.client.post("/api/vehicles/nope/maintenance",
                             json={"record_date": date.today().isoformat(),
                                   "item": "X"})
        self.assertEqual(r.status_code, 404)
        r = self.client.get("/api/vehicles/nope/maintenance")
        self.assertEqual(r.status_code, 404)

    def test_append_only_no_modify_delete(self):
        r = self._add()
        rid = r.json()["id"]
        self.assertEqual(
            self.client.put(f"/api/vehicles/{self.vid}/maintenance/{rid}",
                            json={"item": "Y"}).status_code, 405)
        self.assertEqual(
            self.client.delete(f"/api/vehicles/{self.vid}/maintenance/{rid}"
                               ).status_code, 405)
        self.assertEqual(
            self.client.delete(f"/api/vehicles/{self.vid}/maintenance"
                               ).status_code, 405)

    def test_extra_field_rejected(self):
        r = self._add(bogus=1)
        self.assertEqual(r.status_code, 422)

    def test_missing_item_rejected(self):
        d = date.today().isoformat()
        r = self.client.post(f"/api/vehicles/{self.vid}/maintenance",
                             json={"record_date": d})
        self.assertEqual(r.status_code, 422)
