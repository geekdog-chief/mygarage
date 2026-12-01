"""Phase 1.1 整改测试。运行：cd backend && python -m unittest discover -s tests -v"""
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
os.environ.pop("MYGARAGE_DIST", None)
os.environ.pop("MYGARAGE_HOST", None)
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from fastapi.testclient import TestClient  # noqa: E402

from app import config
from app.migrations import MIGRATIONS  # noqa: E402
from app.main import create_app  # noqa: E402
from app.db import connect  # noqa: E402
from app import migrations  # noqa: E402


class Base(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.paths = config.ensure_layout(Path(TMP.name))
        cls.client = TestClient(create_app(cls.paths))

    @classmethod
    def tearDownClass(cls):
        TMP.cleanup()

    def _upload(self, name="p.jpg", category="vehicles", content=b"xx"):
        return self.client.post("/api/attachments", json={
            "filename": name, "category": category, "mime_type": "image/jpeg",
            "content_base64": base64.b64encode(content).decode(),
        })


class AttachmentRefGuardTests(Base):
    def test_referenced_attachment_cannot_be_deleted(self):
        att = self._upload().json()
        v = self.client.post("/api/vehicles", json={
            "brand": "B", "model": "M", "power_type": "ev",
            "photo_attachment_id": att["id"],
        }).json()

        r = self.client.delete(f"/api/attachments/{att['id']}")
        self.assertEqual(r.status_code, 409, r.text)
        self.assertEqual(r.json()["error"]["code"], "attachment_in_use")

        # 库记录与文件均保持完整
        self.assertEqual(self.client.get(f"/api/attachments/{att['id']}").status_code, 200)
        stored = list((self.paths["attachments"] / "vehicles").glob(att["id"] + ".*"))
        self.assertTrue(stored)

        # 先解除关联，再删除成功
        r = self.client.patch(f"/api/vehicles/{v['id']}", json={"photo_attachment_id": None})
        self.assertIsNone(r.json()["photo_attachment_id"])
        self.assertEqual(self.client.delete(f"/api/attachments/{att['id']}").status_code, 204)
        self.assertFalse(stored[0].exists())


class AttachmentPreviewTests(Base):
    def test_image_preview_inline(self):
        att = self._upload(name="pic.png", category="vehicles",
                           content=b"png-bytes").json()
        r = self.client.get(f"/api/attachments/{att['id']}/file")
        self.assertEqual(r.headers["content-disposition"].lower().find("attachment"), 0)
        r2 = self.client.get(f"/api/attachments/{att['id']}/file", params={"inline": "true"})
        self.assertIn("inline", r2.headers["content-disposition"].lower())
        # 非图片类型即使带 inline 也仍下载
        fake_pdf = base64.b64encode(b"%PDF").decode()
        pdf = self.client.post("/api/attachments", json={
            "filename": "d.pdf", "category": "invoices",
            "mime_type": "application/pdf", "content_base64": fake_pdf,
        }).json()
        r3 = self.client.get(f"/api/attachments/{pdf['id']}/file", params={"inline": "true"})
        self.assertEqual(r3.headers["content-disposition"].lower().find("attachment"), 0)
        # SVG 属于可执行内容，带 inline 参数也必须下载
        svg = self.client.post("/api/attachments", json={
            "filename": "x.svg", "category": "miscellaneous",
            "mime_type": "image/svg+xml",
            "content_base64": base64.b64encode(b"<svg/>").decode(),
        }).json()
        r4 = self.client.get(f"/api/attachments/{svg['id']}/file", params={"inline": "true"})
        self.assertEqual(r4.headers["content-disposition"].lower().find("attachment"), 0)


class PurchaseCostTests(Base):
    def test_all_six_fields_roundtrip(self):
        body = {
            "brand": "B", "model": "M", "power_type": "gasoline",
            "base_price_cents": 20000000, "purchase_tax_cents": 1500000,
            "registration_fee_cents": 0,
            "first_year_insurance_cents": None, "options_accessories_cents": 80000,
            "loan_interest_cents": 320000,
        }
        v = self.client.post("/api/vehicles", json=body).json()
        self.assertEqual(v["base_price_cents"], 20000000)
        self.assertEqual(v["purchase_tax_cents"], 1500000)
        self.assertEqual(v["registration_fee_cents"], 0)      # 显式 0 保持 0
        self.assertIsNone(v["first_year_insurance_cents"])    # 留空保持 NULL
        self.assertEqual(v["options_accessories_cents"], 80000)
        self.assertEqual(v["loan_interest_cents"], 320000)

    def test_patch_single_field_no_clobber(self):
        v = self.client.post("/api/vehicles", json={
            "brand": "B", "model": "M", "power_type": "ev",
            "base_price_cents": 1000000, "purchase_tax_cents": 50000,
        }).json()
        r = self.client.patch(f"/api/vehicles/{v['id']}", json={"loan_interest_cents": 1})
        data = r.json()
        self.assertEqual(data["loan_interest_cents"], 1)
        self.assertEqual(data["purchase_tax_cents"], 50000)   # 未被覆盖

    def test_upgrade_from_v1_database(self):
        """用 V1 结构建库 -> 跑迁移 -> 旧数据不丢、新字段为 NULL。"""
        upgrade_dir = Path(tempfile.mkdtemp())
        up_paths = config.ensure_layout(upgrade_dir)
        conn = connect(config.db_file(up_paths))
        conn.executescript(migrations.MIGRATIONS[0][1])  # 仅 V1
        conn.execute(
            "INSERT INTO vehicles (id, brand, model, power_type, base_price_cents, "
            "status, created_at, updated_at) VALUES ('v1-old','旧品牌','旧车型','ev',"
            "1234500,'active','2026-01-01','2026-01-01')")
        conn.commit(); conn.close()

        client2 = TestClient(create_app(up_paths))  # 应用启动时跑迁移 002
        r = client2.get("/api/vehicles/v1-old")
        self.assertEqual(r.status_code, 200)
        data = r.json()
        self.assertEqual(data["brand"], "旧品牌")
        self.assertEqual(data["base_price_cents"], 1234500)
        for f in ("purchase_tax_cents", "registration_fee_cents",
                  "first_year_insurance_cents", "options_accessories_cents",
                  "loan_interest_cents"):
            self.assertIsNone(data[f])
        versions = [row[0] for row in connect(config.db_file(up_paths)).execute(
            "SELECT version FROM schema_migrations")]
        self.assertEqual(sorted(versions), sorted(v for v, _ in MIGRATIONS))


class AuthTests(Base):
    def test_full_flow(self):
        c = self.client
        # 初始：未设密码，本机可写
        self.assertFalse(c.get("/api/auth/status").json()["password_set"])
        # 本机设置密码
        r = c.post("/api/auth/setup", json={"password": "secret123"})
        self.assertEqual(r.status_code, 200, r.text)
        # 重复设置被拒
        self.assertEqual(c.post("/api/auth/setup", json={"password": "x12345"}).status_code, 409)
        # 未授权写被拒
        c2 = TestClient(c.app)  # 无 Cookie
        r = c2.post("/api/vehicles", json={"brand": "X", "model": "Y", "power_type": "ev"})
        self.assertEqual(r.status_code, 401)
        self.assertEqual(r.json()["error"]["code"], "unauthorized")
        # 公开读仍可用
        self.assertEqual(c2.get("/api/vehicles").status_code, 200)
        # 错误密码
        self.assertEqual(c2.post("/api/auth/login", json={"password": "wrongpw"}).status_code, 401)
        # 正确密码 -> Cookie 可写
        r = c2.post("/api/auth/login", json={"password": "secret123"})
        self.assertEqual(r.status_code, 200)
        self.assertIn("mg_session", r.cookies)
        r = c2.post("/api/vehicles", json={"brand": "X", "model": "Y", "power_type": "ev"})
        self.assertEqual(r.status_code, 201)
        # 登出后写被拒
        c2.post("/api/auth/logout")
        self.assertEqual(c2.post("/api/vehicles", json={
            "brand": "X", "model": "Y", "power_type": "ev"}).status_code, 401)

    def test_unauthorized_write_variants(self):
        c = self.client
        c.post("/api/auth/setup", json={"password": "secret123"})
        v = c.post("/api/vehicles", json={"brand": "A", "model": "B", "power_type": "ev"}).json()
        att = self._upload().json()
        c2 = TestClient(c.app)
        b64 = base64.b64encode(b"x").decode()
        cases = [
            ("PATCH", f"/api/vehicles/{v['id']}", {"notes": "x"}),
            ("POST", f"/api/vehicles/{v['id']}/status", {"status": "removed"}),
            ("DELETE", f"/api/vehicles/{v['id']}?confirm=true", None),
            ("POST", "/api/attachments", {"filename": "a.jpg", "category": "invoices", "content_base64": b64}),
            ("DELETE", f"/api/attachments/{att['id']}", None),
            ("PUT", "/api/settings", {"language": "en"}),
        ]
        for method, url, body in cases:
            r = c2.request(method, url, json=body) if body is not None else c2.request(method, url)
            self.assertEqual(r.status_code, 401, f"{method} {url} -> {r.status_code}")
            self.assertEqual(r.json()["error"]["code"], "unauthorized")

    def test_binding_requires_password(self):
        from app.auth import assert_binding_safe
        fresh = Path(tempfile.mkdtemp())
        p2 = config.ensure_layout(fresh)
        try:
            with self.assertRaises(RuntimeError):
                assert_binding_safe(p2, "0.0.0.0")
            from app import auth as auth_mod
            auth_mod.set_password(p2, "secret123")
            assert_binding_safe(p2, "0.0.0.0")  # 有密码则放行
            assert_binding_safe(p2, "127.0.0.1")  # 回环始终放行
        finally:
            pass

    def test_password_hash_not_plaintext(self):
        self.client.post("/api/auth/setup", json={"password": "secret123"})
        raw = (self.paths["config"] / "edit_auth.json").read_text()
        self.assertNotIn("secret123", raw)


if __name__ == "__main__":
    unittest.main()
