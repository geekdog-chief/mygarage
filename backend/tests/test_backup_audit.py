"""备份恢复专项审计测试（2026-12-03 挂起清单清零）。

审计发现1：db_session connect 失败 → _active_conns 永久 +1 → 之后恢复永远 409。
审计发现2：两个 restore 并发 → 交错切换/回滚。修复：_restore_lock 非阻塞互斥。
"""
from __future__ import annotations

import os
import sys
import tempfile
import threading
import unittest
from pathlib import Path

TMP = tempfile.TemporaryDirectory()
os.environ["MYGARAGE_DATA_DIR"] = TMP.name
os.environ["MYGARAGE_NO_BROWSER"] = "1"
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from fastapi import HTTPException  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from app import config  # noqa: E402
from app import db as dbmod  # noqa: E402
from app.main import create_app  # noqa: E402


class BackupAuditTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.paths = config.ensure_layout(Path(TMP.name))
        cls.client = TestClient(create_app(cls.paths))

    @classmethod
    def tearDownClass(cls):
        TMP.cleanup()

    def test_connect_failure_does_not_leak_count(self):
        """审计发现1：connect 抛异常时 finally 仍执行，计数回补。"""
        db = self.paths["database"] / "mygarage.db"
        saved = dbmod.connect

        def boom(_p):
            raise RuntimeError("simulated connect failure")

        dbmod.connect = boom
        try:
            with self.assertRaises(RuntimeError):
                with dbmod.db_session(self.paths):
                    pass
        finally:
            dbmod.connect = saved
        self.assertEqual(dbmod._active_conns, 0)

    def test_concurrent_restore_rejected(self):
        """审计发现2：第二个 restore 请求直接 409，不排队。"""
        acquired = []

        def hold_lock():
            dbmod._restore_lock.acquire()
            acquired.append(True)

        t = threading.Thread(target=hold_lock)
        t.start()
        t.join(timeout=5)
        self.assertTrue(acquired)
        try:
            with self.assertRaises(HTTPException) as ctx:
                with dbmod.connection_drain(timeout=1):
                    pass
            self.assertEqual(ctx.exception.status_code, 409)
            self.assertEqual(ctx.exception.detail["code"], "restore_in_progress")
        finally:
            dbmod._restore_lock.release()

    def test_drain_after_connect_failure_still_works(self):
        """审计发现1 后果验证：connect 泄漏后 drain 不再永远 409。"""
        self.test_connect_failure_does_not_leak_count()
        with dbmod.connection_drain(timeout=5):
            pass  # 不抛 drain_timeout 即通过


if __name__ == "__main__":
    unittest.main()
