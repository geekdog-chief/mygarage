"""附件一致性专项测试（2026-12-03 审计整改）。

软删除顺序 / 引用守卫 / 孤儿检测清理 / 幂等 / 车辆删除附件联动。
"""
from __future__ import annotations

import base64
import json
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
        # 第二轮审计规则：根目录未知文件只报告不删（unmatched_not_deleted）
        self.assertIn("ghost.bin", json.dumps(body.get("unmatched_not_deleted", [])))
        self.assertTrue(orphan.exists())
        self.assertEqual(body["removed_records"], 1)
        orphan.unlink()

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


    # ---- 审计第二轮（2026-12-03）----

    def test_cleanup_write_marks_dirty(self):
        """问题1：cleanup 走写连接，删记录触发 mark_dirty 自动备份。
        （无密码环境 require_write 放行是既有设计，授权拒绝需设密码后另测）"""
        from app import db as dbmod
        dbmod.clear_dirty()
        r = self.client.post("/api/attachments/orphans/cleanup")
        self.assertEqual(r.status_code, 200)
        self.assertIsNotNone(dbmod.get_dirty_at())

    def test_retry_write_marks_dirty(self):
        """问题3：retry 端点同样走写连接标脏。"""
        from app import db as dbmod
        dbmod.clear_dirty()
        self.client.post("/api/attachments/orphans/retry")
        self.assertIsNotNone(dbmod.get_dirty_at())

    def test_orphan_record_detected_despite_substring_file(self):
        """问题2：精确匹配——记录文件已丢失时，即使存在名字含 stored_name
        的无关文件，该记录仍被正确报告为 orphan_record（旧子串匹配会漏报）。"""
        aid = self._upload(name="real.png")
        import sqlite3
        conn = sqlite3.connect(str(self.paths["database"] / "mygarage.db"))
        conn.row_factory = sqlite3.Row
        stored = conn.execute("SELECT stored_name, category FROM attachments WHERE id = ?",
                              (aid,)).fetchone()
        conn.close()
        real_path = self.paths["attachments"] / stored["category"] / stored["stored_name"]
        real_path.unlink()
        # 放一个名字包含 stored_name 的无关文件（旧逻辑会因此漏报记录）
        decoy = real_path.parent / ("prefix-" + stored["stored_name"])
        decoy.write_bytes(b"decoy")
        rep = self.client.get("/api/attachments/orphans").json()
        orphan_ids = [r["id"] for r in rep["orphan_records"]]
        self.assertIn(aid, orphan_ids)
        # cleanup：记录被删，decoy 按孤儿文件清掉
        self.client.post("/api/attachments/orphans/cleanup")
        conn = sqlite3.connect(str(self.paths["database"] / "mygarage.db"))
        n = conn.execute("SELECT COUNT(*) FROM attachments WHERE id = ?",
                         (aid,)).fetchone()[0]
        conn.close()
        self.assertEqual(n, 0)
        self.assertFalse(decoy.exists())

    def test_cleanup_deletes_only_exact_orphans_in_category_dirs(self):
        """问题2：category 子目录内无记录引用的文件=孤儿可清（受管目录语义）；
        根目录未知文件不删。两个断言分属本用例与
        test_cleanup_unmatched_root_file_not_deleted。"""
        aid = self._upload()
        import sqlite3
        conn = sqlite3.connect(str(self.paths["database"] / "mygarage.db"))
        conn.row_factory = sqlite3.Row
        row = conn.execute("SELECT stored_name, category FROM attachments WHERE id = ?",
                           (aid,)).fetchone()
        conn.close()
        cat_dir = self.paths["attachments"] / row["category"]
        leftover = cat_dir / "leftover-no-record.bin"
        leftover.write_bytes(b"leftover")
        r = self.client.post("/api/attachments/orphans/cleanup")
        self.assertEqual(r.status_code, 200)
        # 有记录的真文件保留；无记录的 leftover 清除
        self.assertTrue((cat_dir / row["stored_name"]).exists())
        self.assertFalse(leftover.exists())

    def test_cleanup_unmatched_root_file_not_deleted(self):
        """问题2：attachments 根目录下的未知文件只报告不删。"""
        root_file = self.paths["attachments"] / "stray.bin"
        root_file.write_bytes(b"stray")
        r = self.client.post("/api/attachments/orphans/cleanup")
        body = r.json()
        self.assertTrue(root_file.exists())
        self.assertIn("stray.bin", json.dumps(body.get("unmatched_not_deleted", [])))
        root_file.unlink()

    def test_retry_orphaned_closes_loop(self):
        """问题3：文件锁定 → orphaned 隐藏 → retry 成功 → 记录清除。"""
        aid = self._upload()
        import sqlite3
        conn = sqlite3.connect(str(self.paths["database"] / "mygarage.db"))
        conn.row_factory = sqlite3.Row
        row = conn.execute("SELECT stored_name, category FROM attachments WHERE id = ?",
                           (aid,)).fetchone()
        conn.close()
        fpath = self.paths["attachments"] / row["category"] / row["stored_name"]
        fpath.unlink()
        fpath.mkdir()  # 同名目录 → unlink OSError
        r = self.client.delete(f"/api/attachments/{aid}")
        self.assertEqual(r.status_code, 409)
        self.assertEqual(r.json()["error"]["code"], "file_locked")
        # 默认列表隐藏
        self.assertEqual([x["id"] for x in self.client.get("/api/attachments").json()], [])
        # 移除障碍（模拟文件锁释放），重试成功
        fpath.rmdir()
        (self.paths["attachments"] / row["category"] / row["stored_name"]).write_bytes(b"x")
        r2 = self.client.post("/api/attachments/orphans/retry")
        body = r2.json()
        self.assertEqual(r2.status_code, 200)
        self.assertEqual(body["deleted"], 1)
        import sqlite3 as s3
        conn = s3.connect(str(self.paths["database"] / "mygarage.db"))
        n = conn.execute("SELECT COUNT(*) FROM attachments WHERE id = ?",
                         (aid,)).fetchone()[0]
        conn.close()
        self.assertEqual(n, 0)


if __name__ == "__main__":
    unittest.main()
