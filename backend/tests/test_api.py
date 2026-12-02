"""第一阶段 API 测试。运行：cd backend && python -m unittest discover -s tests -v

覆盖规格书 25 节中与第一阶段相关的验收点：
- 新增/编辑/查看/删除车辆，多车辆
- NULL 与 0 区分（第 9 条费用为空、第 8 条费用为 0 的前置保障）
- 附件上传/下载/删除、同名文件不覆盖、非法类别拒绝
- 数据库完整性：WAL、外键、迁移幂等
"""
from __future__ import annotations

import base64
import os
import sqlite3
import sys
import tempfile
import unittest
from pathlib import Path

TMP = tempfile.TemporaryDirectory()
os.environ["MYGARAGE_DATA_DIR"] = TMP.name
os.environ["MYGARAGE_NO_BROWSER"] = "1"
os.environ.pop("MYGARAGE_DIST", None)  # 测试与前端构建状态隔离
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from fastapi.testclient import TestClient  # noqa: E402

from app import config
from app.migrations import MIGRATIONS  # noqa: E402
from app.main import create_app  # noqa: E402


class ApiTestBase(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.paths = config.ensure_layout(Path(TMP.name))
        cls.client = TestClient(create_app(cls.paths))

    @classmethod
    def tearDownClass(cls):
        TMP.cleanup()


class SystemTests(ApiTestBase):
    def test_info(self):
        r = self.client.get("/api/system/info")
        self.assertEqual(r.status_code, 200)
        data = r.json()
        self.assertEqual(data["app"], "MyGarage")
        self.assertIn(data["frontend"], ("dev", "bundled"))  # 取决于是否已构建 dist

    def test_pragmas(self):
        from app.db import connect
        conn = connect(config.db_file(self.paths))  # 应用自己的连接工厂
        try:
            self.assertEqual(conn.execute("PRAGMA journal_mode").fetchone()[0], "wal")
            self.assertEqual(conn.execute("PRAGMA foreign_keys").fetchone()[0], 1)
            self.assertEqual(conn.execute("PRAGMA busy_timeout").fetchone()[0], 5000)
        finally:
            conn.close()

    def test_migration_idempotent(self):
        conn = sqlite3.connect(str(config.db_file(self.paths)))
        try:
            versions = [r[0] for r in conn.execute("SELECT version FROM schema_migrations")]
            self.assertEqual(versions, [v for v, _ in MIGRATIONS])
        finally:
            conn.close()

    def test_db_integrity_check(self):
        r = self.client.get("/api/system/check")
        self.assertEqual(r.status_code, 200)
        self.assertTrue(r.json()["ok"])

    def test_api_404_shape(self):
        r = self.client.get("/api/nonexistent")
        self.assertEqual(r.status_code, 404)
        self.assertIn("error", r.json())


class VehicleTests(ApiTestBase):
    def _create(self, **kw):
        payload = {"brand": "别克", "model": "Velite 5", "power_type": "phev"}
        payload.update(kw)
        return self.client.post("/api/vehicles", json=payload)

    def test_crud(self):
        r = self._create(year=2017)
        self.assertEqual(r.status_code, 201, r.text)
        vid = r.json()["id"]
        self.assertEqual(r.json()["status"], "active")
        self.assertIsNone(r.json()["base_price_cents"])  # 未填写 = NULL

        r = self.client.get(f"/api/vehicles/{vid}")
        self.assertEqual(r.status_code, 200)

        r = self.client.patch(f"/api/vehicles/{vid}", json={"notes": "增程式混动"})
        self.assertEqual(r.json()["notes"], "增程式混动")

        r = self.client.get("/api/vehicles")
        self.assertEqual(len(r.json()), 1)

    def test_null_vs_zero(self):
        r1 = self._create(brand="A", model="M1")
        r2 = self._create(brand="B", model="M2", base_price_cents=0)
        self.assertIsNone(r1.json()["base_price_cents"])
        self.assertEqual(r2.json()["base_price_cents"], 0)
        # PATCH 显式置 0 再置回 null
        vid = r1.json()["id"]
        self.assertEqual(self.client.patch(
            f"/api/vehicles/{vid}", json={"base_price_cents": 0}
        ).json()["base_price_cents"], 0)
        self.assertIsNone(self.client.patch(
            f"/api/vehicles/{vid}", json={"base_price_cents": None}
        ).json()["base_price_cents"])

    def test_validation(self):
        r = self.client.post("/api/vehicles", json={"brand": "", "model": "X", "power_type": "phev"})
        self.assertEqual(r.status_code, 422)
        self.assertIn("brand", r.json()["error"]["fields"])
        r = self.client.post("/api/vehicles", json={"brand": "A", "model": "X", "power_type": "water"})
        self.assertEqual(r.status_code, 422)

    def test_status_flow(self):
        vid = self._create(brand="C", model="M3").json()["id"]
        # 审计整改：sold 只能经处置模块（/status 已 409）
        r = self.client.post(f"/api/vehicles/{vid}/status", json={"status": "sold"})
        self.assertEqual(r.status_code, 409)
        r = self.client.post(f"/api/vehicles/{vid}/disposal", json={"disposal_date": "2026-11-01", "method": "sold", "price_cents": 50000, "party": "x"})
        self.assertEqual(r.status_code, 201, r.text)
        self.assertIsNotNone(self.client.get(f"/api/vehicles/{vid}").json()["disposed_at"])
        r = self.client.post(f"/api/vehicles/{vid}/status", json={"status": "active"})
        self.assertIsNone(r.json()["disposed_at"])
        r = self.client.post(f"/api/vehicles/{vid}/status", json={"status": "removed"})
        listed = [v["id"] for v in self.client.get("/api/vehicles").json()]
        self.assertNotIn(vid, listed)
        listed_all = [v["id"] for v in self.client.get(
            "/api/vehicles", params={"include_archived": "true"}).json()]
        self.assertIn(vid, listed_all)

    def test_many_vehicles(self):
        for i in range(10):
            r = self._create(brand=f"B{i}", model=f"M{i}")
            self.assertEqual(r.status_code, 201)
        self.assertGreaterEqual(len(self.client.get("/api/vehicles").json()), 10)

    def test_delete_requires_confirm(self):
        vid = self._create(brand="D", model="M4").json()["id"]
        r = self.client.delete(f"/api/vehicles/{vid}")
        self.assertEqual(r.status_code, 409)
        r = self.client.delete(f"/api/vehicles/{vid}", params={"confirm": "true"})
        self.assertEqual(r.status_code, 204)
        self.assertEqual(self.client.get(f"/api/vehicles/{vid}").status_code, 404)


class AttachmentTests(ApiTestBase):
    def _upload(self, name="发票.jpg", category="invoices", content=b"fake-pdf-bytes"):
        return self.client.post("/api/attachments", json={
            "filename": name, "category": category,
            "mime_type": "image/jpeg",
            "content_base64": base64.b64encode(content).decode(),
        })

    def test_upload_download_delete(self):
        r = self._upload()
        self.assertEqual(r.status_code, 201, r.text)
        att = r.json()
        self.assertEqual(att["original_name"], "发票.jpg")
        self.assertNotIn("stored_name", att)  # 内部字段不对外
        stored = (self.paths["attachments"] / "invoices").glob(att["id"] + ".*")
        self.assertTrue(any(stored), "物理文件应以 attachment_id 命名落盘")

        r = self.client.get(f"/api/attachments/{att['id']}/file")
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.content, b"fake-pdf-bytes")

        r = self.client.delete(f"/api/attachments/{att['id']}")
        self.assertEqual(r.status_code, 204)
        self.assertEqual(self.client.get(f"/api/attachments/{att['id']}").status_code, 404)

    def test_same_filename_no_overwrite(self):
        a = self._upload(name="doc.jpg", content=b"AAA").json()
        b = self._upload(name="doc.jpg", content=b"BBB").json()
        self.assertNotEqual(a["id"], b["id"])
        self.assertEqual(self.client.get(f"/api/attachments/{a['id']}/file").content, b"AAA")
        self.assertEqual(self.client.get(f"/api/attachments/{b['id']}/file").content, b"BBB")

    def test_bad_category_and_bad_base64(self):
        r = self._upload(category="unknown_cat")
        self.assertEqual(r.status_code, 422)
        r = self.client.post("/api/attachments", json={
            "filename": "x.jpg", "category": "invoices", "content_base64": "!!!not-base64"})
        self.assertEqual(r.status_code, 422)

    def test_oversize_rejected(self):
        big = base64.b64encode(b"x" * (config.MAX_ATTACHMENT_BYTES + 1)).decode()
        r = self.client.post("/api/attachments", json={
            "filename": "big.jpg", "category": "invoices", "content_base64": big})
        self.assertEqual(r.status_code, 422)


class SettingsTests(ApiTestBase):
    def test_defaults_and_update(self):
        r = self.client.get("/api/settings")
        self.assertEqual(r.json()["language"], "zh")
        self.assertIn("insurance_reminder_days", r.json())
        r = self.client.put("/api/settings", json={"language": "en"})
        self.assertEqual(r.json()["language"], "en")
        r = self.client.put("/api/settings", json={"language": "fr"})
        self.assertEqual(r.status_code, 422)


if __name__ == "__main__":
    unittest.main()
