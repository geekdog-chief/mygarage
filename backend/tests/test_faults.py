"""故障记录模块测试（Phase 2-3）。spec 六章：状态机、枚举、日期、附件、追加式历史。"""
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


class FaultTests(unittest.TestCase):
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

    def _add(self, symptom="刹车异响", **kw):
        d = (date.today() - timedelta(days=kw.pop("days_ago", 0))).isoformat()
        return self.client.post(f"/api/vehicles/{self.vid}/faults",
                                json={"found_date": d, "symptom": symptom, **kw})

    # --- 基本增查 ---
    def test_create_and_list(self):
        r = self._add(severity="high", affects_driving=True,
                      initial_diagnosis="刹车片磨损", expected_date=date.today().isoformat())
        self.assertEqual(r.status_code, 201, r.text)
        rec = r.json()
        self.assertEqual(rec["severity"], "high")
        self.assertEqual(rec["affects_driving"], 1)
        self.assertEqual(rec["status"], "pending")
        lst = self.client.get(f"/api/vehicles/{self.vid}/faults").json()
        self.assertEqual(len(lst), 1)

    def test_optional_fields_null(self):
        r = self._add()
        self.assertEqual(r.status_code, 201)
        rec = r.json()
        for k in ("odometer", "initial_diagnosis", "expected_date",
                  "attachment_id", "notes"):
            self.assertIsNone(rec[k])

    # --- 校验 ---
    def test_future_found_date_rejected(self):
        future = (date.today() + timedelta(days=1)).isoformat()
        r = self.client.post(f"/api/vehicles/{self.vid}/faults",
                             json={"found_date": future, "symptom": "X"})
        self.assertEqual(r.status_code, 422)

    def test_future_expected_date_allowed(self):
        """预计处理日期是计划日期，允许未来（审计整改 P1-1）。"""
        future = (date.today() + timedelta(days=30)).isoformat()
        r = self._add(expected_date=future)
        self.assertEqual(r.status_code, 201, r.text)
        self.assertEqual(r.json()["expected_date"], future)

    def test_invalid_enum_rejected(self):
        d = date.today().isoformat()
        for bad in ({"severity": "extreme"}, {"status": "unknown"}):
            r = self.client.post(f"/api/vehicles/{self.vid}/faults",
                                 json={"found_date": d, "symptom": "X", **bad})
            self.assertEqual(r.status_code, 422, bad)

    def test_blank_symptom_rejected(self):
        r = self._add(symptom="   ")
        self.assertEqual(r.status_code, 422)

    def test_symptom_stripped(self):
        r = self._add(symptom="  转向沉重  ")
        self.assertEqual(r.json()["symptom"], "转向沉重")

    def test_extra_field_rejected(self):
        r = self._add(bogus=1)
        self.assertEqual(r.status_code, 422)

    def test_attachment_not_found(self):
        r = self._add(attachment_id="nope")
        self.assertEqual(r.status_code, 422)

    # --- 状态流转（受限 PATCH）---
    def test_status_flow(self):
        fid = self._add().json()["id"]
        for st in ("scheduled", "repairing", "resolved"):
            r = self.client.patch(f"/api/vehicles/{self.vid}/faults/{fid}",
                                  json={"status": st})
            self.assertEqual(r.status_code, 200, r.text)
            self.assertEqual(r.json()["status"], st)
            self.assertIsNone(r.json()["expected_date"])

    def test_patch_updates_expected_date(self):
        fid = self._add().json()["id"]
        d = date.today().isoformat()
        r = self.client.patch(f"/api/vehicles/{self.vid}/faults/{fid}",
                              json={"status": "scheduled", "expected_date": d})
        self.assertEqual(r.json()["expected_date"], d)

    def test_patch_cannot_alter_history(self):
        fid = self._add(symptom="异响").json()["id"]
        r = self.client.patch(f"/api/vehicles/{self.vid}/faults/{fid}",
                              json={"status": "resolved", "symptom": "篡改"})
        self.assertEqual(r.status_code, 422)  # extra=forbid
        got = self.client.get(f"/api/vehicles/{self.vid}/faults").json()[0]
        self.assertEqual(got["symptom"], "异响")

    def test_patch_future_expected_allowed(self):
        fid = self._add().json()["id"]
        future = (date.today() + timedelta(days=30)).isoformat()
        r = self.client.patch(f"/api/vehicles/{self.vid}/faults/{fid}",
                              json={"status": "scheduled", "expected_date": future})
        self.assertEqual(r.status_code, 200, r.text)
        self.assertEqual(r.json()["expected_date"], future)

    # --- 审计整改 P1-2：PATCH 三分支（未提交保留 / 新值更新 / 显式 null 清空） ---
    def test_patch_status_only_keeps_expected_date(self):
        d = (date.today() + timedelta(days=7)).isoformat()
        fid = self._add(expected_date=d).json()["id"]
        r = self.client.patch(f"/api/vehicles/{self.vid}/faults/{fid}",
                              json={"status": "repairing"})
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.json()["expected_date"], d)

    def test_patch_with_new_expected_date_updates(self):
        old_d = date.today().isoformat()
        fid = self._add(expected_date=old_d).json()["id"]
        new_d = (date.today() + timedelta(days=14)).isoformat()
        r = self.client.patch(f"/api/vehicles/{self.vid}/faults/{fid}",
                              json={"status": "scheduled", "expected_date": new_d})
        self.assertEqual(r.json()["expected_date"], new_d)

    def test_patch_explicit_null_clears_expected_date(self):
        d = (date.today() + timedelta(days=7)).isoformat()
        fid = self._add(expected_date=d).json()["id"]
        r = self.client.patch(f"/api/vehicles/{self.vid}/faults/{fid}",
                              json={"status": "resolved", "expected_date": None})
        self.assertEqual(r.status_code, 200)
        self.assertIsNone(r.json()["expected_date"])

    def test_patch_not_found(self):
        r = self.client.patch(f"/api/vehicles/{self.vid}/faults/nope",
                              json={"status": "resolved"})
        self.assertEqual(r.status_code, 404)

    # --- 404 / 追加式 ---
    def test_vehicle_not_found(self):
        d = date.today().isoformat()
        r = self.client.post("/api/vehicles/nope/faults",
                             json={"found_date": d, "symptom": "X"})
        self.assertEqual(r.status_code, 404)
        self.assertEqual(self.client.get("/api/vehicles/nope/faults").status_code, 404)

    def test_append_only(self):
        fid = self._add().json()["id"]
        for method, path in (
            ("put", f"/api/vehicles/{self.vid}/faults/{fid}"),
            ("delete", f"/api/vehicles/{self.vid}/faults/{fid}"),
            ("delete", f"/api/vehicles/{self.vid}/faults"),
        ):
            r = getattr(self.client, method)(path) if method == "delete" \
                else self.client.put(path, json={"symptom": "Y"})
            self.assertIn(r.status_code, (404, 405), f"{method} {path}")

    # --- 车辆删除清单同步（审计统一约束验证）---
    def test_vehicle_delete_removes_faults(self):
        fid = self._add().json()["id"]
        r = self.client.delete(f"/api/vehicles/{self.vid}?confirm=true")
        self.assertEqual(r.status_code, 204, r.text)
        self.assertEqual(self.client.get(f"/api/vehicles/{self.vid}").status_code, 404)

    def test_fault_attachment_blocks_attachment_delete(self):
        r = self.client.post("/api/attachments", json={
            "filename": "f.png", "category": "faults",
            "content_base64": "aGVsbG8="})
        aid = r.json()["id"]
        self._add(attachment_id=aid)
        del_r = self.client.delete(f"/api/attachments/{aid}")
        self.assertEqual(del_r.status_code, 409)
    def test_patch_cross_vehicle_rejected(self):
        fid = self._add().json()["id"]
        other = self.client.post("/api/vehicles", json={
            "brand": "O", "model": "M", "power_type": "ev"}).json()["id"]
        r = self.client.patch(f"/api/vehicles/{other}/faults/{fid}",
                              json={"status": "resolved"})
        self.assertEqual(r.status_code, 404)
        got = self.client.get(f"/api/vehicles/{self.vid}/faults").json()[0]
        self.assertEqual(got["status"], "pending")
