"""保险记录模块测试（Phase 2-7）。spec 六章：起止校验、保费非负、附件守卫、级联删除。"""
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
