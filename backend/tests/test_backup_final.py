"""备份恢复最后一轮审计回归测试（2026-12-03）。

覆盖：_counts 正常/异常后连接均关闭；connect 失败计数回补；并发互斥；
恢复异常后锁释放、后续恢复可执行、RESTORING 状态不残留。
"""
from __future__ import annotations

import os
import sqlite3
import sys
import tempfile
import threading
import unittest
from pathlib import Path

TMP = tempfile.TemporaryDirectory()
os.environ["MYGARAGE_DATA_DIR"] = TMP.name
os.environ["MYGARAGE_NO_BROWSER"] = "1"
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from fastapi.testclient import TestClient  # noqa: E402

from app import backup as backup_mod  # noqa: E402
from app import config  # noqa: E402
from app import db as dbmod  # noqa: E402
from app.main import create_app  # noqa: E402


class BackupFinalTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.paths = config.ensure_layout(Path(TMP.name))
        cls.client = TestClient(create_app(cls.paths))

    @classmethod
    def tearDownClass(cls):
        TMP.cleanup()

    def test_counts_connection_closed_after_normal(self):
        """_counts() 正常执行后，快照连接已关闭（审计 P0 回归锚定）。"""
        opened = []
        orig = sqlite3.connect

        def spy(p, *a, **kw):
            c = orig(p, *a, **kw)
            opened.append(c)
            return c

        backup_mod.sqlite3.connect = spy
        try:
            r = self.client.post("/api/backups")
            assert r.status_code == 201, r.text
        finally:
            backup_mod.sqlite3.connect = orig
        self.assertGreaterEqual(len(opened), 1)
        for c in opened:
            try:
                c.execute("SELECT 1")
                closed = False
            except sqlite3.ProgrammingError:
                closed = True
            self.assertTrue(closed, "备份流程结束后仍有未关闭的 SQLite 连接")

    def test_counts_connection_closed_after_exception(self):
        """_counts() 抛异常后，快照连接仍然关闭（同进程直调 _do_backup，
        避免后台线程导致 spy 不同步）。"""
        opened = []
        orig = sqlite3.connect

        def spy(p, *a, **kw):
            c = orig(p, *a, **kw)
            opened.append(c)
            return c

        orig_counts = backup_mod._counts

        def boom(_conn):
            raise RuntimeError("simulated _counts failure")

        backup_mod.sqlite3.connect = spy
        backup_mod._counts = boom
        try:
            with self.assertRaises(RuntimeError):
                backup_mod._do_backup(self.paths, 'manual')
        finally:
            backup_mod.sqlite3.connect = orig
            backup_mod._counts = orig_counts
        self.assertGreaterEqual(len(opened), 1)
        for c in opened:
            try:
                c.execute("SELECT 1")
                closed = False
            except sqlite3.ProgrammingError:
                closed = True
            self.assertTrue(closed, "_counts 异常后仍有未关闭的 SQLite 连接")

    def test_connect_failure_count_rollback(self):
        """connect() 抛异常后，在途连接计数恢复正常（此前修复无回归）。"""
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

    def test_concurrent_restore_mutex(self):
        """两个恢复请求不能同时进入实际恢复操作（此前修复无回归）。"""
        from fastapi import HTTPException
        dbmod._restore_lock.acquire()
        try:
            with self.assertRaises(HTTPException) as ctx:
                with dbmod.connection_drain(timeout=1):
                    pass
            self.assertEqual(ctx.exception.status_code, 409)
        finally:
            dbmod._restore_lock.release()

    def test_restore_exception_releases_lock_and_state(self):
        """恢复异常后，锁和 RESTORING 状态都释放，后续恢复可正常执行。"""
        with self.assertRaises(RuntimeError):
            with dbmod.connection_drain(timeout=5):
                raise RuntimeError("simulated restore failure")
        self.assertFalse(dbmod._restore_lock.locked())
        self.assertFalse(dbmod._restoring.is_set())
        with dbmod.connection_drain(timeout=5):
            pass  # 后续恢复可正常执行


if __name__ == "__main__":
    unittest.main()
