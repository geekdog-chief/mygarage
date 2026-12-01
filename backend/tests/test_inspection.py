"""年检记录模块测试（Phase 2-8）。spec 六章：结果枚举、日期校验、附件守卫。"""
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


class InspectionTests(unittest.TestCase):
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

    def _add(self, result="pass", **kw):
        d = kw.pop("days_ago", 0)
        inspect = (date.today() - timedelta(days=d)).isoformat()
        return self.client.post(f"/api/vehicles/{self.vid}/inspections",
                                json={"inspect_date": inspect, "result": result, **kw})

    def test_create_and_list(self):
        nxt = (date.today() + timedelta(days=364)).isoformat()
        r = self._add(result="pass", next_date=nxt)
        self.assertEqual(r.status_code, 201, r.text)
        rec = r.json()
        self.assertEqual(rec["result"], "pass")
        self.assertEqual(rec["next_date"], nxt)
        self.assertEqual(len(self.client.get(
            f"/api/vehicles/{self.vid}/inspections").json()), 1)

    def test_fail_without_next_date(self):
        r = self._add(result="fail")
        self.assertEqual(r.status_code, 201)
        self.assertIsNone(r.json()["next_date"])

    def test_next_before_inspect_rejected(self):
        r = self._add(next_date=(date.today() - timedelta(days=10)).isoformat())
        self.assertEqual(r.status_code, 422)

    def test_future_inspect_date_rejected(self):
        future = (date.today() + timedelta(days=1)).isoformat()
        r = self.client.post(f"/api/vehicles/{self.vid}/inspections",
                             json={"inspect_date": future, "result": "pass"})
        self.assertEqual(r.status_code, 422)

    def test_future_next_date_allowed(self):
        """下次到期可以是未来日期（本就是未来）。"""
        nxt = (date.today() + timedelta(days=365)).isoformat()
        r = self._add(next_date=nxt)
        self.assertEqual(r.status_code, 201)

    def test_invalid_result_rejected(self):
        r = self._add(result="pending")
        self.assertEqual(r.status_code, 422)

    def test_extra_field_rejected(self):
        r = self._add(bogus=1)
        self.assertEqual(r.status_code, 422)

    def test_attachment_not_found(self):
        r = self._add(attachment_id="nope")
        self.assertEqual(r.status_code, 422)

    def test_vehicle_not_found(self):
        d = date.today().isoformat()
        r = self.client.post("/api/vehicles/nope/inspections",
                             json={"inspect_date": d, "result": "pass"})
        self.assertEqual(r.status_code, 404)
        self.assertEqual(self.client.get("/api/vehicles/nope/inspections").status_code, 404)

    def test_append_only(self):
        iid = self._add().json()["id"]
        for method, path in (
            ("put", f"/api/vehicles/{self.vid}/inspections/{iid}"),
            ("delete", f"/api/vehicles/{self.vid}/inspections/{iid}"),
            ("delete", f"/api/vehicles/{self.vid}/inspections"),
        ):
            r = getattr(self.client, method)(path) if method == "delete" \
                else self.client.put(path, json={"result": "fail"})
            self.assertIn(r.status_code, (404, 405), f"{method} {path}")

    def test_inspection_attachment_blocks_attachment_delete(self):
        att = self.client.post("/api/attachments", json={
            "filename": "i.png", "category": "inspection",
            "content_base64": "aGVsbG8="}).json()
        self._add(attachment_id=att["id"])
        self.assertEqual(
            self.client.delete(f"/api/attachments/{att['id']}").status_code, 409)

    def test_vehicle_delete_removes_inspections(self):
        att = self.client.post("/api/attachments", json={
            "filename": "i.png", "category": "inspection",
            "content_base64": "aGVsbG8="}).json()
        self._add(attachment_id=att["id"])
        r = self.client.delete(f"/api/vehicles/{self.vid}?confirm=true")
        self.assertEqual(r.status_code, 204, r.text)
        self.assertEqual(
            self.client.get(f"/api/attachments/{att['id']}").status_code, 404)
