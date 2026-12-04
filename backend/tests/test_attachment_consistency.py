"""附件一致性专项测试（2026-12-03 审计整改）。

软删除顺序 / 引用守卫 / 孤儿检测清理 / 幂等 / 车辆删除附件联动。
"""
from __future__ import annotations

import base64
import os
import sys
import tempfile
import unittest
from pathlib import Path

TMP = tempfile.TemporaryDirectory()
os.environ["MYGARAGE_DATA_DIR"] = TMP.name
os.environ["MYGARAGE_NO_BROWSER"] = "1"
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from fastapi.testclient import TestClient  # noqa: E402

from app import config  # noqa: E402
from app.main import create_app  # noqa: E402


def _b64():
    return base64.b64encode(b"fake-att-content").decode()


class AttachmentConsistencyTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.paths = config.ensure_layout(Path(TMP.name))
        cls.client = TestClient(create_app(cls.paths))

    @classmethod
    def tearDownClass(cls):
        TMP.cleanup()

    def tearDown(self):
        import sqlite3
        db = self.paths["database"] / "mygarage.db"
        conn = sqlite3.connect(str(db))
        conn.execute("PRAGMA foreign_keys=OFF")
        for tbl in ("attachments", "maintenance_records", "vehicles"):
            conn.execute(f"DELETE FROM {tbl}")
        conn.commit()
        conn.close()
        for p in self.paths["attachments"].rglob("*"):
            if p.is_file():
                p.unlink()

    def _upload(self, name="a.png", category="maintenance"):
        r = self.client.post("/api/attachments", json={
            "filename": name, "category": category,
            "mime_type": "image/png", "content_base64": _b64()})
        assert r.status_code == 201, r.text
        return r.json()["id"]

    def _vehicle(self):
        r = self.client.post("/api/vehicles", json={
            "brand": "别克", "model": "Velite 5", "power_type": "phev"})
        assert r.status_code == 201, r.text
        return r.json()["id"]

    def test_delete_unlinks_file_and_record(self):
        aid = self._upload()
        r = self.client.delete(f"/api/attachments/{aid}")
        self.assertEqual(r.status_code, 204)
        lst = self.client.get("/api/attachments").json()
        self.assertEqual([a["id"] for a in lst], [])
        files = list(self.paths["attachments"].rglob("*"))
        self.assertFalse(any(p.is_file() for p in files))

    def test_delete_in_use_attachment_rejected(self):
        vid = self._vehicle()
        aid = self._upload()
        r = self.client.post(f"/api/vehicles/{vid}/maintenance", json={
            "record_date": "2026-01-01", "item": "机油",
            "attachment_id": aid})
        assert r.status_code == 201, r.text
        r = self.client.delete(f"/api/attachments/{aid}")
        self.assertEqual(r.status_code, 409)
        self.assertEqual(r.json()["error"]["code"], "attachment_in_use")

    def test_soft_delete_marks_orphaned_before_unlink(self):
        """软删除：文件删除失败时记录标记 orphaned 可重试，不丢用户文件。"""
        aid = self._upload()
        # 模拟文件锁定：改为目录（unlink 会 OSError）
        import sqlite3
        conn = sqlite3.connect(str(self.paths["database"] / "mygarage.db"))
        conn.row_factory = sqlite3.Row
        row = conn.execute("SELECT stored_name, category FROM attachments WHERE id = ?",
                           (aid,)).fetchone()
        conn.close()
        fpath = self.paths["attachments"] / row["category"] / row["stored_name"]
        fpath.unlink()
        fpath.mkdir()  # 同名目录 → unlink 失败
        r = self.client.delete(f"/api/attachments/{aid}")
        self.assertEqual(r.status_code, 409)
        self.assertEqual(r.json()["error"]["code"], "file_locked")
        # 记录标记 orphaned：不在默认列表，但仍在库中
        lst = self.client.get("/api/attachments").json()
        self.assertEqual([a["id"] for a in lst], [])
        import sqlite3
        conn = sqlite3.connect(str(self.paths["database"] / "mygarage.db"))
        conn.row_factory = sqlite3.Row
        row = conn.execute("SELECT orphaned FROM attachments WHERE id = ?",
                           (aid,)).fetchone()
        conn.close()
        self.assertEqual(row["orphaned"], 1)

    def test_orphans_detect_and_cleanup(self):
        # 孤儿文件：磁盘有文件无记录
        orphan = self.paths["attachments"] / "ghost.bin"
        orphan.write_bytes(b"ghost")
        # 孤儿记录：库有记录无文件
        aid = self._upload()
        import sqlite3
        conn = sqlite3.connect(str(self.paths["database"] / "mygarage.db"))
        conn.row_factory = sqlite3.Row
        stored = conn.execute("SELECT stored_name FROM attachments WHERE id = ?",
                              (aid,)).fetchone()["stored_name"]
        conn.close()
        (self.paths["attachments"] / "maintenance" / stored).unlink()
        rep = self.client.get("/api/attachments/orphans").json()
        self.assertIn("ghost.bin", rep["orphan_files"])
        self.assertEqual(len(rep["orphan_records"]), 1)
        r = self.client.post("/api/attachments/orphans/cleanup")
        self.assertEqual(r.status_code, 200)
        body = r.json()
        self.assertEqual(body["removed_files"], 1)
        self.assertEqual(body["removed_records"], 1)
        self.assertFalse(orphan.exists())

    def test_orphans_cleanup_keeps_referenced_record(self):
        vid = self._vehicle()
        aid = self._upload()
        self.client.post(f"/api/vehicles/{vid}/maintenance", json={
            "record_date": "2026-01-01", "item": "机油",
            "attachment_id": aid})
        import sqlite3
        conn = sqlite3.connect(str(self.paths["database"] / "mygarage.db"))
        conn.row_factory = sqlite3.Row
        stored = conn.execute("SELECT stored_name FROM attachments WHERE id = ?",
                              (aid,)).fetchone()["stored_name"]
        conn.close()
        (self.paths["attachments"] / "maintenance" / stored).unlink()
        r = self.client.post("/api/attachments/orphans/cleanup")
        self.assertEqual(r.json()["kept_records"], 1)
        # 记录仍在（文件丢失待用户处理）
        import sqlite3
        conn = sqlite3.connect(str(self.paths["database"] / "mygarage.db"))
        n = conn.execute("SELECT COUNT(*) FROM attachments WHERE id = ?",
                         (aid,)).fetchone()[0]
        conn.close()
        self.assertEqual(n, 1)

    def test_vehicle_delete_removes_attachment_files(self):
        vid = self._vehicle()
        aid = self._upload()
        self.client.post(f"/api/vehicles/{vid}/maintenance", json={
            "record_date": "2026-01-01", "item": "机油",
            "attachment_id": aid})
        r = self.client.delete(f"/api/vehicles/{vid}?confirm=true")
        self.assertEqual(r.status_code, 204)
        files = [p for p in self.paths["attachments"].rglob("*") if p.is_file()]
        self.assertEqual(files, [])


if __name__ == "__main__":
    unittest.main()
