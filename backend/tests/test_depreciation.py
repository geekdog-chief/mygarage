"""折旧估算测试（spec 二十章）。"""
from __future__ import annotations

import os
import sys
import tempfile
import unittest
from datetime import date
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from fastapi.testclient import TestClient  # noqa: E402

from app import config  # noqa: E402
from app.main import create_app  # noqa: E402


class DepreciationTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        os.environ["MYGARAGE_DATA_DIR"] = self._tmp.name
        self.client = TestClient(create_app(
            config.ensure_layout(Path(self._tmp.name))))

    def tearDown(self):
        self._tmp.cleanup()

    def _vehicle(self, **kw):
        body = {"brand": "B", "model": "M", "power_type": "gasoline"}
        body.update(kw)
        return self.client.post("/api/vehicles", json=body)

    def test_straight_line_basic(self):
        """持有 30 个月 / 120 个月 = 25% 折旧。"""
        r = self._vehicle(purchase_date="2024-06-15",
                          base_price_cents=1200000)
        vid = r.json()["id"]
        d = self.client.get(f"/api/vehicles/{vid}/depreciation").json()
        self.assertEqual(d["purchase_cost_cents"], 1200000)
        self.assertEqual(d["useful_months"], 120)
        self.assertGreaterEqual(d["held_months"], 29)
        self.assertEqual(d["monthly_depreciation_cents"], 10000)
        # 折旧额在 25% 上下一个月容差
        self.assertTrue(
            abs(d["depreciated_cents"] - 300000) <= 10000,
            d["depreciated_cents"])
        self.assertEqual(d["estimated_value_cents"],
                         1200000 - d["depreciated_cents"])

    def test_cost_sum_includes_all_known_fields(self):
        r = self._vehicle(purchase_date="2024-01-01",
                          base_price_cents=1000000,
                          purchase_tax_cents=100000,
                          registration_fee_cents=500)
        vid = r.json()["id"]
        d = self.client.get(f"/api/vehicles/{vid}/depreciation").json()
        self.assertEqual(d["purchase_cost_cents"], 1100500)
        self.assertEqual(d["known_fields"], 3)
        self.assertEqual(d["unknown_fields"], 3)

    def test_insufficient_data_all_null(self):
        vid = self._vehicle(purchase_date="2024-01-01").json()["id"]
        r = self.client.get(f"/api/vehicles/{vid}/depreciation")
        self.assertEqual(r.status_code, 422)
        self.assertEqual(r.json()["error"]["code"], "insufficient_data")

    def test_insufficient_data_no_purchase_date(self):
        vid = self._vehicle(base_price_cents=1000000).json()["id"]
        r = self.client.get(f"/api/vehicles/{vid}/depreciation")
        self.assertEqual(r.status_code, 422)

    def test_depreciation_not_in_ledger(self):
        """折旧是估算值，不得进账本。"""
        vid = self._vehicle(purchase_date="2024-01-01",
                            base_price_cents=1000000).json()["id"]
        self.client.get(f"/api/vehicles/{vid}/depreciation")
        txns = self.client.get("/api/transactions").json()
        # 账本只有购车成本自动流水，无折旧类流水
        self.assertTrue(all(t["category"] == "purchase" for t in txns))
        self.assertEqual(len(txns), 1)

    def test_404(self):
        r = self.client.get("/api/vehicles/nope/depreciation")
        self.assertEqual(r.status_code, 404)
