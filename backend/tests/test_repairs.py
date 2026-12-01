"""维修记录模块测试（Phase 2-4）。spec 六章后半：多对多故障关联、追加式、级联删除。"""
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


class RepairTests(unittest.TestCase):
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

    def _fault(self, symptom="异响"):
        d = date.today().isoformat()
        r = self.client.post(f"/api/vehicles/{self.vid}/faults",
                             json={"found_date": d, "symptom": symptom})
        return r.json()["id"]

    def _add(self, item="更换刹车片", **kw):
        d = (date.today() - timedelta(days=kw.pop("days_ago", 0))).isoformat()
        return self.client.post(f"/api/vehicles/{self.vid}/repairs",
                                json={"repair_date": d, "item": item, **kw})

    # --- 基本增查 ---
    def test_create_and_list(self):
        fid = self._fault()
        r = self._add(odometer=25000, amount_cents=45000,
                      result="更换完成", resolved=True, recurred=False,
                      fault_ids=[fid])
        self.assertEqual(r.status_code, 201, r.text)
        rec = r.json()
        self.assertEqual(rec["amount_cents"], 45000)
        self.assertEqual(rec["resolved"], 1)
        self.assertEqual(rec["fault_ids"], [fid])
        lst = self.client.get(f"/api/vehicles/{self.vid}/repairs").json()
        self.assertEqual(len(lst), 1)

    def test_optional_defaults(self):
        r = self._add()
        rec = r.json()
        self.assertIsNone(rec["odometer"])
        self.assertIsNone(rec["amount_cents"])
        self.assertIsNone(rec["result"])
        self.assertEqual(rec["resolved"], 1)
        self.assertEqual(rec["recurred"], 0)
        self.assertEqual(rec["fault_ids"], [])

    def test_null_vs_zero_amount(self):
        self._add()
        self._add(days_ago=10, amount_cents=0)
        recs = self.client.get(f"/api/vehicles/{self.vid}/repairs").json()
        amounts = sorted((r["amount_cents"] for r in recs), key=lambda x: (x is None, x))
        self.assertEqual(amounts, [0, None])

    # --- 多对多 ---
    def test_one_repair_multi_faults(self):
        f1, f2 = self._fault("刹车异响"), self._fault("转向沉重")
        r = self._add(fault_ids=[f1, f2])
        self.assertEqual(r.status_code, 201)
        self.assertEqual(sorted(r.json()["fault_ids"]), sorted([f1, f2]))

    def test_one_fault_multi_repairs(self):
        fid = self._fault()
        self._add(days_ago=30, fault_ids=[fid])
        self._add(days_ago=5, fault_ids=[fid])
        recs = self.client.get(f"/api/vehicles/{self.vid}/repairs").json()
        for r in recs:
            self.assertEqual(r["fault_ids"], [fid])
        self.assertEqual(len(recs), 2)

    def test_fault_from_other_vehicle_rejected(self):
        other = self.client.post("/api/vehicles", json={
            "brand": "O", "model": "M", "power_type": "ev"}).json()["id"]
        d = date.today().isoformat()
        fid = self.client.post(f"/api/vehicles/{other}/faults",
                               json={"found_date": d, "symptom": "X"}).json()["id"]
        r = self._add(fault_ids=[fid])
        self.assertEqual(r.status_code, 422)

    def test_nonexistent_fault_rejected(self):
        r = self._add(fault_ids=["nope"])
        self.assertEqual(r.status_code, 422)

    # --- 校验 ---
    def test_future_date_rejected(self):
        future = (date.today() + timedelta(days=1)).isoformat()
        r = self.client.post(f"/api/vehicles/{self.vid}/repairs",
                             json={"repair_date": future, "item": "X"})
        self.assertEqual(r.status_code, 422)

    def test_blank_item_rejected(self):
        r = self._add(item="   ")
        self.assertEqual(r.status_code, 422)

    def test_item_stripped(self):
        r = self._add(item="  更换轮胎  ")
        self.assertEqual(r.json()["item"], "更换轮胎")

    def test_extra_field_rejected(self):
        r = self._add(bogus=1)
        self.assertEqual(r.status_code, 422)

    def test_attachment_not_found(self):
        r = self._add(attachment_id="nope")
        self.assertEqual(r.status_code, 422)

    def test_vehicle_not_found(self):
        d = date.today().isoformat()
        r = self.client.post("/api/vehicles/nope/repairs",
                             json={"repair_date": d, "item": "X"})
        self.assertEqual(r.status_code, 404)
        self.assertEqual(self.client.get("/api/vehicles/nope/repairs").status_code, 404)

    # --- 追加式 ---
    def test_append_only(self):
        rid = self._add().json()["id"]
        for method, path in (
            ("put", f"/api/vehicles/{self.vid}/repairs/{rid}"),
            ("delete", f"/api/vehicles/{self.vid}/repairs/{rid}"),
            ("delete", f"/api/vehicles/{self.vid}/repairs"),
        ):
            r = getattr(self.client, method)(path) if method == "delete" \
                else self.client.put(path, json={"item": "Y"})
            self.assertIn(r.status_code, (404, 405), f"{method} {path}")

    # --- 关联保护 ---
    def test_repair_attachment_blocks_attachment_delete(self):
        r = self.client.post("/api/attachments", json={
            "filename": "r.png", "category": "repairs",
            "content_base64": "aGVsbG8="})
        aid = r.json()["id"]
        self._add(attachment_id=aid)
        del_r = self.client.delete(f"/api/attachments/{aid}")
        self.assertEqual(del_r.status_code, 409)

    def test_vehicle_delete_removes_repairs_and_links(self):
        fid = self._fault()
        self._add(fault_ids=[fid])
        r = self.client.delete(f"/api/vehicles/{self.vid}?confirm=true")
        self.assertEqual(r.status_code, 204, r.text)
        self.assertEqual(self.client.get(f"/api/vehicles/{self.vid}").status_code, 404)
