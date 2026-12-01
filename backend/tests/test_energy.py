"""能源记录模块测试（Phase 2-6）。spec 六章：类型枚举、金额非负、单价自动计算、满充、时间禁未来。"""
from __future__ import annotations

import os
import sys
import tempfile
import unittest
from datetime import date, datetime, timedelta
from pathlib import Path

TMP = tempfile.TemporaryDirectory()
os.environ["MYGARAGE_DATA_DIR"] = TMP.name
os.environ["MYGARAGE_NO_BROWSER"] = "1"
os.environ.pop("MYGARAGE_DIST", None)
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from fastapi.testclient import TestClient  # noqa: E402

from app import config  # noqa: E402
from app.main import create_app  # noqa: E402


class EnergyTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.paths = config.ensure_layout(Path(TMP.name))
        cls.client = TestClient(create_app(cls.paths))

    def setUp(self):
        # phev：燃油与充电记录均合法（动力匹配校验的双兼容车型）
        self.vid = self.client.post("/api/vehicles", json={
            "brand": "B", "model": "M", "power_type": "phev"}).json()["id"]

    @classmethod
    def tearDownClass(cls):
        TMP.cleanup()

    def _add(self, etype="fuel", **kw):
        t = (datetime.now() - timedelta(hours=kw.pop("hours_ago", 0))
             ).isoformat(timespec="seconds")
        return self.client.post(f"/api/vehicles/{self.vid}/energy",
                                json={"energy_time": t, "energy_type": etype, **kw})

    def test_create_and_list(self):
        r = self._add(amount_cents=40000, quantity=50.0, is_full=True)
        self.assertEqual(r.status_code, 201, r.text)
        rec = r.json()
        self.assertEqual(rec["energy_type"], "fuel")
        self.assertEqual(rec["is_full"], 1)
        self.assertEqual(rec["unit"], "L")  # 类型默认单位
        self.assertEqual(rec["unit_price"], 40000 / 50.0)  # 自动计算
        lst = self.client.get(f"/api/vehicles/{self.vid}/energy").json()
        self.assertEqual(len(lst), 1)

    def test_charging_default_unit(self):
        r = self._add(etype="charging", amount_cents=6000, quantity=20.0)
        self.assertEqual(r.json()["unit"], "kWh")
        self.assertEqual(r.json()["unit_price"], 300.0)

    def test_explicit_unit_price_kept(self):
        r = self._add(amount_cents=40000, quantity=50.0, unit_price=801.0)
        self.assertEqual(r.json()["unit_price"], 801.0)

    def test_no_auto_price_when_incomplete(self):
        r = self._add(amount_cents=40000)  # 无量
        self.assertIsNone(r.json()["unit_price"])
        r2 = self._add(etype="other", quantity=10.0)  # 无金额
        self.assertIsNone(r2.json()["unit_price"])

    def test_zero_quantity_no_division(self):
        r = self._add(amount_cents=40000, quantity=0.0)
        self.assertIsNone(r.json()["unit_price"])

    def test_optional_fields_null(self):
        r = self._add(etype="other")
        rec = r.json()
        self.assertIsNone(rec["amount_cents"])
        self.assertIsNone(rec["quantity"])
        self.assertIsNone(rec["unit_price"])
        self.assertEqual(rec["is_full"], 0)

    # --- 校验 ---
    def test_invalid_type_rejected(self):
        r = self._add(etype="hydrogen")
        self.assertEqual(r.status_code, 422)

    def test_negative_amount_rejected(self):
        r = self._add(amount_cents=-1)
        self.assertEqual(r.status_code, 422)

    def test_negative_quantity_rejected(self):
        r = self._add(quantity=-0.5)
        self.assertEqual(r.status_code, 422)

    def test_future_time_rejected(self):
        future = (datetime.now() + timedelta(minutes=5)).isoformat(timespec="seconds")
        r = self.client.post(f"/api/vehicles/{self.vid}/energy",
                             json={"energy_time": future, "energy_type": "fuel"})
        self.assertEqual(r.status_code, 422)

    def test_extra_field_rejected(self):
        r = self._add(bogus=1)
        self.assertEqual(r.status_code, 422)

    def test_vehicle_not_found(self):
        t = datetime.now().isoformat(timespec="seconds")
        r = self.client.post("/api/vehicles/nope/energy",
                             json={"energy_time": t, "energy_type": "fuel"})
        self.assertEqual(r.status_code, 404)
        self.assertEqual(self.client.get("/api/vehicles/nope/energy").status_code, 404)

    # --- 追加式 / 级联 ---
    def test_append_only(self):
        eid = self._add().json()["id"]
        for method, path in (
            ("put", f"/api/vehicles/{self.vid}/energy/{eid}"),
            ("delete", f"/api/vehicles/{self.vid}/energy/{eid}"),
            ("delete", f"/api/vehicles/{self.vid}/energy"),
        ):
            r = getattr(self.client, method)(path) if method == "delete" \
                else self.client.put(path, json={"energy_type": "fuel"})
            self.assertIn(r.status_code, (404, 405), f"{method} {path}")

    def test_vehicle_delete_removes_energy(self):
        self._add()
        r = self.client.delete(f"/api/vehicles/{self.vid}?confirm=true")
        self.assertEqual(r.status_code, 204, r.text)
        self.assertEqual(self.client.get(f"/api/vehicles/{self.vid}").status_code, 404)
