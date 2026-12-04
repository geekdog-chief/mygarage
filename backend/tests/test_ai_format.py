"""AI 识别格式白名单测试（2026-12-04 实机验证：HEIC 致 Ollama 400）。"""
from __future__ import annotations

import base64
import os
import sqlite3
import sys
import tempfile
import unittest
import uuid as u
from pathlib import Path

TMP = tempfile.TemporaryDirectory()
os.environ["MYGARAGE_DATA_DIR"] = TMP.name
os.environ["MYGARAGE_NO_BROWSER"] = "1"
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from fastapi.testclient import TestClient  # noqa: E402

from app import config  # noqa: E402
from app.main import create_app  # noqa: E402


class AiFormatTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.paths = config.ensure_layout(Path(TMP.name))
        cls.client = TestClient(create_app(cls.paths))

    @classmethod
    def tearDownClass(cls):
        TMP.cleanup()

    def setUp(self):
        r = self.client.post("/api/vehicles", json={
            "brand": "别克", "model": "Velite 5", "power_type": "phev"})
        assert r.status_code == 201, r.text
        self.vid = r.json()["id"]

    def tearDown(self):
        db = self.paths["database"] / "mygarage.db"
        conn = sqlite3.connect(str(db))
        conn.execute("PRAGMA foreign_keys=OFF")
        for tbl in ("ai_imports", "attachments", "vehicles"):
            conn.execute(f"DELETE FROM {tbl}")
        conn.commit()
        conn.close()
        for p in self.paths["attachments"].rglob("*"):
            if p.is_file():
                p.unlink()

    def _mk_attachment(self, stored_name, mime="image/heic"):
        r = self.client.post("/api/attachments", json={
            "filename": stored_name, "category": "maintenance", "mime_type": mime,
            "content_base64": base64.b64encode(b"fake").decode()})
        assert r.status_code == 201, r.text
        return r.json()["id"]

    def test_heic_rejected_422(self):
        aid = self._mk_attachment("IMG_9999.HEIC")
        r = self.client.post("/api/ai/recognize",
                             json={"doc_type": "fuel_receipt", "attachment_id": aid})
        self.assertEqual(r.status_code, 422)
        body = r.json()
        self.assertEqual(body["error"]["code"], "unsupported_format")
        self.assertIn("heic", body["error"]["fields"]["attachment_id"])

    def test_heif_rejected_422(self):
        aid = self._mk_attachment("photo.heif")
        r = self.client.post("/api/ai/recognize",
                             json={"doc_type": "fuel_receipt", "attachment_id": aid})
        self.assertEqual(r.status_code, 422)
        self.assertEqual(r.json()["error"]["code"], "unsupported_format")

    def test_jpg_png_accepted(self):
        """JPG/PNG 通过白名单（recognize 继续走向模型层，模型不可用时
        报模型错误而非格式错误，即证明格式关卡放行）。"""
        aid = self._mk_attachment("receipt.jpg", mime="image/jpeg")
        r = self.client.post("/api/ai/recognize",
                             json={"doc_type": "fuel_receipt", "attachment_id": aid})
        self.assertNotEqual(r.status_code, 422)
        if r.status_code != 200:
            self.assertNotEqual(r.json()["error"]["code"], "unsupported_format")


if __name__ == "__main__":
    unittest.main()
