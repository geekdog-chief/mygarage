"""AI 录入测试（Phase 5）。spec 十六章：批量独立、失败互不影响、留空不编造、
金额整数分、重复检测、确认/取消、AI 不直写业务表。"""
from __future__ import annotations

import base64
import os
import sys
import tempfile
import unittest
from datetime import date, timedelta
from pathlib import Path
from unittest import mock

TMP = tempfile.TemporaryDirectory()
os.environ["MYGARAGE_DATA_DIR"] = TMP.name
os.environ["MYGARAGE_NO_BROWSER"] = "1"
os.environ.pop("MYGARAGE_DIST", None)
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from fastapi.testclient import TestClient  # noqa: E402

from app import ai, config  # noqa: E402
from app.main import create_app  # noqa: E402


def fake_png() -> str:
    # 1x1 PNG
    return base64.b64encode(
        bytes.fromhex(
            "89504e470d0a1a0a0000000d494844520000000100000001080600000"
            "01f15c4890000000d49444154789c626001000000ffff030000060005"
            "57bfabd40000000049454e44ae426082")).decode()


class AiTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.paths = config.ensure_layout(Path(TMP.name))
        cls.client = TestClient(create_app(cls.paths))

    def setUp(self):
        self.vid = self.client.post("/api/vehicles", json={
            "brand": "B", "model": "M", "power_type": "gasoline"}).json()["id"]

    def tearDown(self):
        self.client.delete(f"/api/vehicles/{self.vid}?confirm=true")

    @classmethod
    def tearDownClass(cls):
        TMP.cleanup()

    # ---- 工具 ----
    def _upload(self, name="receipt.png", content: str | None = None):
        # 每次唯一内容：sha256 不同，隔离重复检测用例
        if content is None:
            import uuid as _u
            content = base64.b64encode(
                fake_png().encode() + _u.uuid4().hex.encode()).decode()
        r = self.client.post("/api/attachments", json={
            "category": "invoices", "filename": name,
            "content_base64": content})
        assert r.status_code == 201, r.text
        return r.json()["id"]

    def _recognize(self, aid, doc_type="fuel_receipt"):
        return self.client.post("/api/ai/recognize", json={
            "attachment_id": aid, "doc_type": doc_type})

    # ---- 规范化（纯函数，不依赖模型） ----
    def test_normalize_money_to_cents(self):
        out = ai.normalize_candidates("fuel_receipt", {
            "record_date": "2026-11-01", "amount": "¥350.50",
            "quantity": 42.5, "odometer": "12,345", "station": " 中石化 "})
        self.assertEqual(out["amount"], 35050)
        self.assertEqual(out["record_date"], "2026-11-01")
        self.assertEqual(out["odometer"], 12345)
        self.assertEqual(out["station"], "中石化")

    def test_normalize_bad_values_become_null(self):
        """识别不出/无法解析留空，不编造。"""
        out = ai.normalize_candidates("fuel_receipt", {
            "record_date": "看不清", "amount": "abc", "odometer": -5,
            "quantity": None, "unit": ""})
        self.assertIsNone(out["record_date"])
        self.assertIsNone(out["amount"])
        self.assertIsNone(out["odometer"])
        self.assertIsNone(out["unit"])

    def test_normalize_extra_fields_dropped(self):
        out = ai.normalize_candidates("odometer_photo", {
            "odometer": 88000, "foo": "bar", "hack": {"x": 1}})
        self.assertEqual(out["odometer"], 88000)
        self.assertNotIn("foo", out)
        self.assertNotIn("hack", out)

    def test_normalize_datetime(self):
        out = ai.normalize_candidates("charging_order", {
            "energy_time": "2026/11/30 18:05", "quantity": 32.7,
            "amount": 87.3})
        self.assertEqual(out["energy_time"], "2026-11-30 18:05")
        self.assertEqual(out["amount"], 8730)

    def test_date_variants(self):
        self.assertEqual(ai._parse_date("2026年11月30日"), "2026-11-30")
        self.assertIsNone(ai._parse_date("昨天"))

    # ---- 路由（mock 模型边界；沙箱无 Ollama） ----
    def test_recognize_success(self):
        aid = self._upload()
        with mock.patch.object(ai, "recognize", return_value={"raw": {
                "record_date": "2026-11-20", "amount": 35050,
                "quantity": 42.5, "odometer": None}, "candidates": {
                "record_date": "2026-11-20", "amount": 35050,
                "quantity": 42.5, "odometer": None}}) as m:
            r = self._recognize(aid)
        self.assertEqual(r.status_code, 200, r.text)
        body = r.json()
        self.assertEqual(body["status"], "pending")
        self.assertEqual(body["candidates"]["amount"], 35050)
        self.assertFalse(body["duplicate"])
        m.assert_called_once()

    def test_recognize_failure_recorded_not_raised(self):
        aid = self._upload()
        with mock.patch.object(ai, "recognize",
                               side_effect=ai.AiError("connection: refused")):
            r = self._recognize(aid)
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.json()["status"], "failed")
        self.assertIn("connection", r.json()["error"])

    def test_unknown_doc_type_422(self):
        aid = self._upload()
        self.assertEqual(self._recognize(aid, "magic").status_code, 422)

    def test_attachment_not_found_422(self):
        r = self._recognize("00000000-0000-0000-0000-000000000000")
        self.assertEqual(r.status_code, 422)

    def test_batch_isolated(self):
        """批量：一张失败不影响其他。"""
        a1 = self._upload("a.png")
        a2 = self._upload("b.png")
        ok = {"record_date": "2026-11-20", "amount": 10000}

        with mock.patch.object(ai, "recognize", side_effect=[
                {"raw": ok, "candidates": ok}, ai.AiError("timeout")]):
            r = self.client.post("/api/ai/recognize/batch", json={
                "attachment_ids": [a1, a2], "doc_type": "fuel_receipt"})
        self.assertEqual(r.status_code, 200, r.text)
        results = r.json()["results"]
        self.assertEqual(len(results), 2)
        self.assertEqual(results[0]["status"], "pending")
        self.assertEqual(results[1]["status"], "failed")

    def test_batch_duplicate_ids_422(self):
        a1 = self._upload()
        r = self.client.post("/api/ai/recognize/batch", json={
            "attachment_ids": [a1, a1], "doc_type": "fuel_receipt"})
        self.assertEqual(r.status_code, 422)

    def test_batch_missing_attachment_recorded(self):
        a1 = self._upload()
        ghost = "00000000-0000-0000-0000-000000000000"
        with mock.patch.object(ai, "recognize", return_value={"raw": {"amount": 1}, "candidates": {"amount": 1}}):
            r = self.client.post("/api/ai/recognize/batch", json={
                "attachment_ids": [a1, ghost], "doc_type": "fuel_receipt"})
        results = r.json()["results"]
        self.assertEqual(results[0]["status"], "pending")
        self.assertEqual(results[1]["status"], "failed")

    def test_duplicate_detection(self):
        """同内容（sha256）已确认导入 -> duplicate=True。"""
        content = fake_png()
        a1 = self._upload("r1.png", content)
        with mock.patch.object(ai, "recognize", return_value={"raw": {"amount": 500}, "candidates": {"amount": 500}}):
            body = self._recognize(a1).json()
        self.client.post(f"/api/ai/imports/{body['import_id']}/commit", json={
            "vehicle_id": self.vid,
            "fields": {"energy_time": "2026-11-20 18:30", "amount_cents": 500}})
        a2 = self._upload("r2.png", content)
        with mock.patch.object(ai, "recognize", return_value={"raw": {"amount": 500}, "candidates": {"amount": 500}}):
            body2 = self._recognize(a2).json()
        self.assertTrue(body2["duplicate"])

    def test_resolve_confirmed_rejected_audit(self):
        """审计整改：resolve 不再接受 confirmed（唯一入口 /commit），堵绕过漏洞。"""
        aid = self._upload()
        with mock.patch.object(ai, "recognize", return_value={"raw": {"amount": 500}, "candidates": {"amount": 500}}):
            iid = self._recognize(aid).json()["import_id"]
        r = self.client.post(f"/api/ai/imports/{iid}/resolve",
                             json={"action": "confirmed"})
        self.assertEqual(r.status_code, 422)
        # 取消仍然可用，取消后 commit 也封锁
        self.assertEqual(self.client.post(
            f"/api/ai/imports/{iid}/resolve",
            json={"action": "cancelled"}).status_code, 200)
        r2 = self.client.post(f"/api/ai/imports/{iid}/commit", json={
            "vehicle_id": self.vid, "fields": {"energy_time": "2026-11-20 18:30"}})
        self.assertEqual(r2.status_code, 409)

    def test_resolve_cancel(self):
        aid = self._upload()
        with mock.patch.object(ai, "recognize", return_value={"raw": {"amount": 500}, "candidates": {"amount": 500}}):
            iid = self._recognize(aid).json()["import_id"]
        r = self.client.post(f"/api/ai/imports/{iid}/resolve",
                             json={"action": "cancelled"})
        self.assertEqual(r.json()["status"], "cancelled")

    def test_resolve_404(self):
        self.assertEqual(self.client.post(
            "/api/ai/imports/nope/resolve",
            json={"action": "cancelled"}).status_code, 404)

    def test_imports_list(self):
        aid = self._upload()
        with mock.patch.object(ai, "recognize", return_value={"raw": {"amount": 500}, "candidates": {"amount": 500}}):
            self._recognize(aid)
        lst = [x for x in self.client.get("/api/ai/imports").json()
               if x["attachment_id"] == aid]
        self.assertEqual(len(lst), 1)
        self.assertEqual(lst[0]["doc_type"], "fuel_receipt")
        self.assertEqual(lst[0]["status"], "pending")
        self.assertEqual(lst[0]["candidates"]["amount"], 500)
        self.assertIn("original_name", lst[0])

    def test_config_endpoint(self):
        cfg = self.client.get("/api/ai/config").json()
        self.assertEqual(cfg["ai_provider"], "ollama")
        self.assertIn("11434", cfg["ai_base_url"])

    def test_ai_does_not_write_business_tables(self):
        """铁律：识别全程不碰业务表。"""
        aid = self._upload()
        with mock.patch.object(ai, "recognize", return_value={"raw": {
                "record_date": "2026-11-20", "amount": 35050, "quantity": 42}, "candidates": {
                "record_date": "2026-11-20", "amount": 35050, "quantity": 42}}):
            self._recognize(aid)
        self.assertEqual(
            self.client.get(f"/api/vehicles/{self.vid}/energy").json(), [])
        self.assertEqual(
            self.client.get(f"/api/vehicles/{self.vid}/maintenance").json(), [])
        # 取消路径不写业务表（确认路径经 /commit 写业务表，由整改测试覆盖）
        lst = self.client.get("/api/ai/imports").json()
        self.client.post(f"/api/ai/imports/{lst[0]['id']}/resolve",
                         json={"action": "cancelled"})
        self.assertEqual(
            self.client.get(f"/api/vehicles/{self.vid}/energy").json(), [])
