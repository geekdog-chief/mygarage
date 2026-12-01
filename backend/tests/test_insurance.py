"""保险记录模块测试（Phase 2-7）。spec 六章：起止校验、保费非负、附件守卫、级联删除。"""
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


class InsuranceTests(unittest.TestCase):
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

    def _add(self, company="平安", coverage="交强险", **kw):
        start = kw.pop("start", date.today() - timedelta(days=30))
        end = kw.pop("end", date.today() + timedelta(days=335))
        return self.client.post(f"/api/vehicles/{self.vid}/insurance", json={
            "company": company, "coverage": coverage,
            "start_date": start.isoformat(), "end_date": end.isoformat(), **kw})

    def test_create_and_list(self):
        r = self._add(policy_no="POL-123", premium_cents=95000)
        self.assertEqual(r.status_code, 201, r.text)
        rec = r.json()
        self.assertEqual(rec["company"], "平安")
        self.assertEqual(rec["premium_cents"], 95000)
        lst = self.client.get(f"/api/vehicles/{self.vid}/insurance").json()
        self.assertEqual(len(lst), 1)

    def test_future_dates_allowed(self):
        """起止允许未来（可预购续保）。"""
        start = date.today() + timedelta(days=30)
        end = start + timedelta(days=365)
        r = self._add(start=start, end=end)
        self.assertEqual(r.status_code, 201)

    def test_end_before_start_rejected(self):
        start = date.today()
        r = self._add(start=start, end=start - timedelta(days=1))
        self.assertEqual(r.status_code, 422)

    def test_negative_premium_rejected(self):
        r = self._add(premium_cents=-1)
        self.assertEqual(r.status_code, 422)

    def test_null_vs_zero_premium(self):
        self._add()
        self._add(company="人保", premium_cents=0)
        recs = self.client.get(f"/api/vehicles/{self.vid}/insurance").json()
        amounts = sorted((r["premium_cents"] for r in recs), key=lambda x: (x is None, x))
        self.assertEqual(amounts, [0, None])

    def test_blank_company_rejected(self):
        r = self._add(company="   ")
        self.assertEqual(r.status_code, 422)

    def test_company_stripped(self):
        r = self._add(company="  平安财险  ")
        self.assertEqual(r.json()["company"], "平安财险")

    def test_extra_field_rejected(self):
        r = self._add(bogus=1)
        self.assertEqual(r.status_code, 422)

    def test_attachment_not_found(self):
        r = self._add(attachment_id="nope")
        self.assertEqual(r.status_code, 422)

    def test_vehicle_not_found(self):
        today = date.today().isoformat()
        r = self.client.post("/api/vehicles/nope/insurance", json={
            "company": "X", "coverage": "Y",
            "start_date": today, "end_date": today})
        self.assertEqual(r.status_code, 404)
        self.assertEqual(self.client.get("/api/vehicles/nope/insurance").status_code, 404)

    def test_append_only(self):
        iid = self._add().json()["id"]
        for method, path in (
            ("put", f"/api/vehicles/{self.vid}/insurance/{iid}"),
            ("delete", f"/api/vehicles/{self.vid}/insurance/{iid}"),
            ("delete", f"/api/vehicles/{self.vid}/insurance"),
        ):
            r = getattr(self.client, method)(path) if method == "delete" \
                else self.client.put(path, json={"company": "Z"})
            self.assertIn(r.status_code, (404, 405), f"{method} {path}")

    def test_insurance_attachment_blocks_attachment_delete(self):
        r = self.client.post("/api/attachments", json={
            "filename": "i.png", "category": "insurance",
            "content_base64": "aGVsbG8="})
        aid = r.json()["id"]
        self._add(attachment_id=aid)
        del_r = self.client.delete(f"/api/attachments/{aid}")
        self.assertEqual(del_r.status_code, 409)

    def test_vehicle_delete_removes_insurance_and_its_attachment(self):
        att = self.client.post("/api/attachments", json={
            "filename": "i.png", "category": "insurance",
            "content_base64": "aGVsbG8="}).json()
        self._add(attachment_id=att["id"])
        r = self.client.delete(f"/api/vehicles/{self.vid}?confirm=true")
        self.assertEqual(r.status_code, 204, r.text)
        self.assertEqual(
            self.client.get(f"/api/attachments/{att['id']}").status_code, 404)
        self.assertEqual(
            self.client.get(f"/api/attachments/{att['id']}/file").status_code, 404)

class ConsolidatedFixTests(unittest.TestCase):
    """2026-12-01 阶段性集中整改回归测试。"""

    @classmethod
    def setUpClass(cls):
        cls.paths = config.ensure_layout(Path(TMP.name))
        cls.client = TestClient(create_app(cls.paths))

    def setUp(self):
        self.vid = self.client.post("/api/vehicles", json={
            "brand": "B", "model": "M", "power_type": "phev"}).json()["id"]

    @classmethod
    def tearDownClass(cls):
        TMP.cleanup()

    def _upload(self, name, category):
        r = self.client.post("/api/attachments", json={
            "filename": name, "category": category, "content_base64": "aGVsbG8="})
        return r.json()

    # 1. 删 A 车不得删 B 车共享附件（insurance 表入 ATTACHMENT_REFS 的验证）
    def test_delete_vehicle_keeps_insurance_shared_attachment(self):
        att = self._upload("s.png", "insurance")
        today = date.today().isoformat()
        end = (date.today() + timedelta(days=365)).isoformat()
        # A 车保险引用
        self.client.post(f"/api/vehicles/{self.vid}/insurance", json={
            "company": "P", "coverage": "C",
            "start_date": today, "end_date": end, "attachment_id": att["id"]})
        # B 车保险引用同一附件
        other = self.client.post("/api/vehicles", json={
            "brand": "O", "model": "M", "power_type": "ev"}).json()["id"]
        self.client.post(f"/api/vehicles/{other}/insurance", json={
            "company": "Q", "coverage": "D",
            "start_date": today, "end_date": end, "attachment_id": att["id"]})
        r = self.client.delete(f"/api/vehicles/{self.vid}?confirm=true")
        self.assertEqual(r.status_code, 204, r.text)
        self.assertEqual(
            self.client.get(f"/api/attachments/{att['id']}").status_code, 200)
        self.assertEqual(
            self.client.get(f"/api/attachments/{att['id']}/file").status_code, 200)

    # 2. 删 A 车后无其他引用的附件正常清理（inspection 侧）
    def test_delete_vehicle_cleans_unshared_inspection_attachment(self):
        att = self._upload("u.png", "inspection")
        today = date.today().isoformat()
        self.client.post(f"/api/vehicles/{self.vid}/inspections", json={
            "inspect_date": today, "result": "pass", "attachment_id": att["id"]})
        r = self.client.delete(f"/api/vehicles/{self.vid}?confirm=true")
        self.assertEqual(r.status_code, 204, r.text)
        self.assertEqual(
            self.client.get(f"/api/attachments/{att['id']}").status_code, 404)
        self.assertEqual(
            self.client.get(f"/api/attachments/{att['id']}/file").status_code, 404)

    # 4/5. 类别校验
    def test_insurance_rejects_non_insurance_category(self):
        att = self._upload("w.png", "maintenance")
        today = date.today().isoformat()
        r = self.client.post(f"/api/vehicles/{self.vid}/insurance", json={
            "company": "P", "coverage": "C", "start_date": today,
            "end_date": today, "attachment_id": att["id"]})
        self.assertEqual(r.status_code, 422)

    def test_inspection_rejects_non_inspection_category(self):
        att = self._upload("w.png", "insurance")
        today = date.today().isoformat()
        r = self.client.post(f"/api/vehicles/{self.vid}/inspections", json={
            "inspect_date": today, "result": "pass", "attachment_id": att["id"]})
        self.assertEqual(r.status_code, 422)

    # 8. 能源类型与动力类型校验
    def test_ev_cannot_use_fuel(self):
        ev = self.client.post("/api/vehicles", json={
            "brand": "E", "model": "V", "power_type": "ev"}).json()["id"]
        t = datetime.now().isoformat(timespec="seconds")
        r = self.client.post(f"/api/vehicles/{ev}/energy", json={
            "energy_time": t, "energy_type": "fuel"})
        self.assertEqual(r.status_code, 422)

    def test_ice_cannot_use_charging(self):
        ice = self.client.post("/api/vehicles", json={
            "brand": "G", "model": "S", "power_type": "gasoline"}).json()["id"]
        t = datetime.now().isoformat(timespec="seconds")
        r = self.client.post(f"/api/vehicles/{ice}/energy", json={
            "energy_time": t, "energy_type": "charging"})
        self.assertEqual(r.status_code, 422)

    def test_phev_allows_both(self):
        t = datetime.now().isoformat(timespec="seconds")
        r1 = self.client.post(f"/api/vehicles/{self.vid}/energy", json={
            "energy_time": t, "energy_type": "fuel", "amount_cents": 30000})
        r2 = self.client.post(f"/api/vehicles/{self.vid}/energy", json={
            "energy_time": t, "energy_type": "charging", "amount_cents": 2000})
        self.assertEqual(r1.status_code, 201)
        self.assertEqual(r2.status_code, 201)

    # 3. 附件删除失败不留 DB 引用文件消失的窗口（删除后双消失的回归）
    def test_attachment_delete_removes_record_and_file(self):
        att = self._upload("d.png", "miscellaneous")
        r = self.client.delete(f"/api/attachments/{att['id']}")
        self.assertEqual(r.status_code, 204)
        self.assertEqual(
            self.client.get(f"/api/attachments/{att['id']}").status_code, 404)
        self.assertEqual(
            self.client.get(f"/api/attachments/{att['id']}/file").status_code, 404)
