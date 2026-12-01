"""事故记录模块测试（Phase 2-9）。spec 六章末段：描述必填、损失非负、附件守卫。"""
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


class AccidentTests(unittest.TestCase):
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

    def _add(self, desc="追尾，对方全责", **kw):
        d = (date.today() - timedelta(days=kw.pop("days_ago", 0))).isoformat()
        return self.client.post(f"/api/vehicles/{self.vid}/accidents",
                                json={"accident_date": d, "description": desc, **kw})

    def test_create_and_list(self):
        r = self._add(location="XX路口", liability="对方全责", loss_cents=580000,
                      counterparty="张某 京A-12345 平安财险", progress="已报案，定损中")
        self.assertEqual(r.status_code, 201, r.text)
        rec = r.json()
        self.assertEqual(rec["loss_cents"], 580000)
        self.assertEqual(rec["liability"], "对方全责")
        self.assertEqual(len(self.client.get(
            f"/api/vehicles/{self.vid}/accidents").json()), 1)

    def test_optional_fields_null(self):
        r = self._add()
        rec = r.json()
        for k in ("location", "liability", "loss_cents", "counterparty",
                  "progress", "attachment_id"):
            self.assertIsNone(rec[k])

    def test_null_vs_zero_loss(self):
        self._add()
        self._add(days_ago=10, loss_cents=0)
        recs = self.client.get(f"/api/vehicles/{self.vid}/accidents").json()
        losses = sorted((r["loss_cents"] for r in recs), key=lambda x: (x is None, x))
        self.assertEqual(losses, [0, None])

    # --- 校验 ---
    def test_future_date_rejected(self):
        future = (date.today() + timedelta(days=1)).isoformat()
        r = self.client.post(f"/api/vehicles/{self.vid}/accidents",
                             json={"accident_date": future, "description": "X"})
        self.assertEqual(r.status_code, 422)

    def test_blank_description_rejected(self):
        r = self._add(desc="   ")
        self.assertEqual(r.status_code, 422)

    def test_description_stripped(self):
        r = self._add(desc="  剐蹭  ")
        self.assertEqual(r.json()["description"], "剐蹭")

    def test_negative_loss_rejected(self):
        r = self._add(loss_cents=-1)
        self.assertEqual(r.status_code, 422)

    def test_extra_field_rejected(self):
        r = self._add(bogus=1)
        self.assertEqual(r.status_code, 422)

    def test_attachment_not_found(self):
        r = self._add(attachment_id="nope")
        self.assertEqual(r.status_code, 422)

    def test_accident_attachment_blocks_attachment_delete(self):
        att = self.client.post("/api/attachments", json={
            "filename": "a.png", "category": "accidents",
            "content_base64": "aGVsbG8="}).json()
        self._add(attachment_id=att["id"])
        self.assertEqual(
            self.client.delete(f"/api/attachments/{att['id']}").status_code, 409)

    def test_vehicle_not_found(self):
        d = date.today().isoformat()
        r = self.client.post("/api/vehicles/nope/accidents",
                             json={"accident_date": d, "description": "X"})
        self.assertEqual(r.status_code, 404)
        self.assertEqual(self.client.get("/api/vehicles/nope/accidents").status_code, 404)

    def test_append_only(self):
        aid = self._add().json()["id"]
        for method, path in (
            ("put", f"/api/vehicles/{self.vid}/accidents/{aid}"),
            ("delete", f"/api/vehicles/{self.vid}/accidents/{aid}"),
            ("delete", f"/api/vehicles/{self.vid}/accidents"),
        ):
            r = getattr(self.client, method)(path) if method == "delete" \
                else self.client.put(path, json={"description": "Y"})
            self.assertIn(r.status_code, (404, 405), f"{method} {path}")

    def test_vehicle_delete_removes_accidents(self):
        self._add()
        r = self.client.delete(f"/api/vehicles/{self.vid}?confirm=true")
        self.assertEqual(r.status_code, 204, r.text)
        self.assertEqual(self.client.get(f"/api/vehicles/{self.vid}").status_code, 404)
