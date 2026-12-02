"""备份并发修复验证（验证任务 Q1-Q5 的修复）。"""
from __future__ import annotations

import os
import sys
import tempfile
import threading
import time
import unittest
import zipfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from fastapi.testclient import TestClient  # noqa: E402

from app import backup, config, db as dbmod  # noqa: E402
from app.main import create_app  # noqa: E402


class BackupConcurrencyTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        os.environ["MYGARAGE_DATA_DIR"] = self._tmp.name
        self.paths = config.ensure_layout(Path(self._tmp.name))
        self.client = TestClient(create_app(self.paths),
                                 raise_server_exceptions=False)
        dbmod.clear_dirty()

    def tearDown(self):
        backup.stop_auto_worker()
        time.sleep(0.2)
        self._tmp.cleanup()

    # ---- Q1/Q3：在途连接排空后才切换 ----
    def test_restore_waits_for_inflight(self):
        self.client.post("/api/vehicles", json={
            "brand": "B", "model": "M", "power_type": "gasoline"})
        fname = self.client.post("/api/backups").json()["filename"]
        # 造一个在途连接：直接开 db_session 不退出
        entered = threading.Event()
        release = threading.Event()

        def inflight():
            with dbmod.db_session(self.paths) as conn:
                entered.set()
                release.wait(5)
                conn.execute("SELECT 1")
        t = threading.Thread(target=inflight)
        t.start()
        entered.wait(3)
        results = []

        def do_restore():
            results.append(self.client.post(
                "/api/backups/restore", json={"filename": fname}).status_code)
        t_r = threading.Thread(target=do_restore)
        t_r.start()
        time.sleep(0.5)
        # 恢复还没放行（连接未排空）
        self.assertEqual(results, [])
        release.set()   # 在途连接退出
        t.join(5)
        t_r.join(10)
        self.assertEqual(results, [200])

    def test_restore_409_on_drain_timeout(self):
        self.client.post("/api/vehicles", json={
            "brand": "B", "model": "M", "power_type": "gasoline"})
        fname = self.client.post("/api/backups").json()["filename"]
        entered = threading.Event()
        release = threading.Event()

        def inflight():
            with dbmod.db_session(self.paths):
                entered.set()
                release.wait(30)  # 故意不退出
        t = threading.Thread(target=inflight, daemon=True)
        t.start()
        entered.wait(3)
        # 缩短排空超时验证 409 路径
        from fastapi import HTTPException
        with self.assertRaises(HTTPException) as cm:
            with dbmod.connection_drain(timeout=0.5):
                pass
        self.assertEqual(cm.exception.status_code, 409)
        release.set()
        t.join(5)

    def test_new_requests_503_during_restore(self):
        dbmod.set_restoring(True)
        try:
            r = self.client.post("/api/vehicles", json={
                "brand": "X", "model": "Y", "power_type": "ev"})
            self.assertEqual(r.status_code, 503)
        finally:
            dbmod.set_restoring(False)

    # ---- Q4：同尺寸篡改检测 ----
    def test_content_tamper_between_backups_detected(self):
        import base64, uuid as _u
        b64 = base64.b64encode(b"ORIGINAL" + _u.uuid4().hex.encode()).decode()
        self.client.post("/api/attachments", json={
            "category": "invoices", "filename": "r.png",
            "content_base64": b64})
        self.client.post("/api/backups")
        # 同尺寸篡改：找文件改写内容（等长）
        stored = list((self.paths["attachments"] / "invoices").glob("*"))[0]
        original = stored.read_bytes()
        tampered = bytes([b ^ 0xFF for b in original])[:len(original)]
        stored.write_bytes(tampered)
        # 下次备份：间隔期预检应报 modified
        self.client.post("/api/backups")
        status = self.client.get("/api/backups").json()
        self.assertIsNotNone(status["last_error"])
        self.assertIn("modified", status["last_error"])

    # ---- Q5：旧库文件清理 ----
    def test_old_db_cleaned_after_restore(self):
        self.client.post("/api/vehicles", json={
            "brand": "B", "model": "M", "power_type": "gasoline"})
        fname = self.client.post("/api/backups").json()["filename"]
        r = self.client.post("/api/backups/restore", json={"filename": fname})
        self.assertEqual(r.status_code, 200)
        leftovers = list(self.paths["database"].glob("mygarage.db.old-*"))
        self.assertEqual(leftovers, [])
