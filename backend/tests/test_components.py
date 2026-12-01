"""零部件模块测试（Phase 2-5）。spec 六章前段：禁止游离、来源必须本车、更换历史。"""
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


class ComponentTests(unittest.TestCase):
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

    def _repair(self, item="更换刹车片"):
        d = date.today().isoformat()
        return self.client.post(f"/api/vehicles/{self.vid}/repairs",
                                json={"repair_date": d, "item": item}).json()["id"]

    def _maint(self, item="机油机滤"):
        d = date.today().isoformat()
        return self.client.post(f"/api/vehicles/{self.vid}/maintenance",
                                json={"record_date": d, "item": item}).json()["id"]

    def _add(self, name="刹车片", **kw):
        return self.client.post(f"/api/vehicles/{self.vid}/components",
                                json={"name": name, **kw})

    # --- 禁止游离 ---
    def test_orphan_rejected(self):
        r = self._add()
        self.assertEqual(r.status_code, 422)
        self.assertEqual(r.json()["error"]["fields"]["source"],
                         "repair_id_or_maintenance_id_required")

    def test_via_repair(self):
        rid = self._repair()
        r = self._add(brand="Bosch", part_position="前刹车",
                      unit_price_cents=29900, purchase_channel="京东自营",
                      warranty="一年", repair_id=rid)
        self.assertEqual(r.status_code, 201, r.text)
        rec = r.json()
        self.assertEqual(rec["unit_price_cents"], 29900)
        self.assertEqual(rec["sources"],
                         [{"kind": "repair", "date": date.today().isoformat(),
                           "item": "更换刹车片", "odometer": None}])

    def test_via_maintenance(self):
        mid = self._maint()
        r = self._add(name="机油", maintenance_id=mid)
        self.assertEqual(r.status_code, 201)
        self.assertEqual(r.json()["sources"][0]["kind"], "maintenance")

    def test_source_from_other_vehicle_rejected(self):
        other = self.client.post("/api/vehicles", json={
            "brand": "O", "model": "M", "power_type": "ev"}).json()["id"]
        d = date.today().isoformat()
        rid = self.client.post(f"/api/vehicles/{other}/repairs",
                               json={"repair_date": d, "item": "X"}).json()["id"]
        r = self._add(repair_id=rid)
        self.assertEqual(r.status_code, 422)

    def test_nonexistent_source_rejected(self):
        r = self._add(repair_id="nope")
        self.assertEqual(r.status_code, 422)

    # --- 更换历史（一维修多零件 / 一零件双来源） ---
    def test_one_repair_multi_components(self):
        rid = self._repair()
        self._add(name="刹车片", repair_id=rid)
        self._add(name="刹车盘", repair_id=rid)
        lst = self.client.get(f"/api/vehicles/{self.vid}/components").json()
        self.assertEqual(len(lst), 2)
        for c in lst:
            self.assertEqual(c["sources"][0]["item"], "更换刹车片")

    def test_dual_source(self):
        rid, mid = self._repair(), self._maint()
        r = self._add(name="轮胎", repair_id=rid, maintenance_id=mid)
        self.assertEqual(r.status_code, 201)
        kinds = sorted(s["kind"] for s in r.json()["sources"])
        self.assertEqual(kinds, ["maintenance", "repair"])

    # --- 校验 ---
    def test_blank_name_rejected(self):
        r = self._add(name="   ", repair_id=self._repair())
        self.assertEqual(r.status_code, 422)

    def test_name_stripped(self):
        r = self._add(name="  刹车片  ", repair_id=self._repair())
        self.assertEqual(r.json()["name"], "刹车片")

    def test_extra_field_rejected(self):
        r = self._add(bogus=1, repair_id=self._repair())
        self.assertEqual(r.status_code, 422)

    def test_vehicle_not_found(self):
        r = self.client.post("/api/vehicles/nope/components",
                             json={"name": "X", "repair_id": "y"})
        self.assertEqual(r.status_code, 404)
        self.assertEqual(self.client.get("/api/vehicles/nope/components").status_code, 404)

    # --- 追加式 / 级联 ---
    def test_append_only(self):
        cid = self._add(repair_id=self._repair()).json()["id"]
        for method, path in (
            ("put", f"/api/vehicles/{self.vid}/components/{cid}"),
            ("delete", f"/api/vehicles/{self.vid}/components/{cid}"),
            ("delete", f"/api/vehicles/{self.vid}/components"),
        ):
            r = getattr(self.client, method)(path) if method == "delete" \
                else self.client.put(path, json={"name": "Y"})
            self.assertIn(r.status_code, (404, 405), f"{method} {path}")

    def test_vehicle_delete_removes_components(self):
        self._add(repair_id=self._repair())
        r = self.client.delete(f"/api/vehicles/{self.vid}?confirm=true")
        self.assertEqual(r.status_code, 204, r.text)
        self.assertEqual(self.client.get(f"/api/vehicles/{self.vid}").status_code, 404)
