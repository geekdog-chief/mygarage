"""数据安全专项整改测试（审计二轮）。验证真实业务结果。"""
from __future__ import annotations

import base64
import os
import sys
import tempfile
import threading
import time
import unittest
import zipfile
from datetime import date, timedelta
from pathlib import Path

TMP = tempfile.TemporaryDirectory()
os.environ["MYGARAGE_DATA_DIR"] = TMP.name
os.environ["MYGARAGE_NO_BROWSER"] = "1"
os.environ.pop("MYGARAGE_DIST", None)
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from fastapi.testclient import TestClient  # noqa: E402

from app import backup, config, db as dbmod  # noqa: E402
from app.main import create_app  # noqa: E402


class SecurityRectifyTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        os.environ["MYGARAGE_DATA_DIR"] = self._tmp.name
        self.paths = config.ensure_layout(Path(self._tmp.name))
        self.client = TestClient(create_app(self.paths))
        self.backups_dir = Path(self._tmp.name) / "backups"
        dbmod.clear_dirty()  # 模块级脏标记跨用例隔离
        backup._last_error = None

    def tearDown(self):
        backup.stop_auto_worker()
        time.sleep(0.2)
        self._tmp.cleanup()

    def _vehicle(self, **kw):
        body = {"brand": "B", "model": "M", "power_type": "gasoline"}
        body.update(kw)
        return self.client.post("/api/vehicles", json=body)

    # ---- 财务 1：购车成本进账本 ----
    def test_purchase_cost_creates_txn(self):
        r = self._vehicle(base_price_cents=15000000,
                          purchase_tax_cents=1300000)
        self.assertEqual(r.status_code, 201, r.text)
        vid = r.json()["id"]
        txns = self.client.get("/api/transactions").json()
        purchase = [t for t in txns if t["category"] == "purchase"]
        self.assertEqual(len(purchase), 1)
        self.assertEqual(purchase[0]["amount_cents"], 16300000)
        self.assertEqual(purchase[0]["direction"], "expense")
        self.assertEqual(purchase[0]["ref_table"], "vehicles")

    def test_purchase_cost_zero_no_txn(self):
        r = self._vehicle(base_price_cents=0)
        self.assertEqual(r.status_code, 201, r.text)
        txns = self.client.get("/api/transactions").json()
        self.assertEqual([t for t in txns if t["category"] == "purchase"], [])

    def test_purchase_cost_update_diff_booked(self):
        vid = self._vehicle(base_price_cents=1000000).json()["id"]
        r = self.client.patch(f"/api/vehicles/{vid}", json={
            "base_price_cents": 1500000})
        self.assertEqual(r.status_code, 200, r.text)
        txns = [t for t in self.client.get("/api/transactions").json()
                if t["category"] == "purchase"]
        self.assertEqual(len(txns), 2)
        self.assertEqual(txns[0]["amount_cents"], 1000000)
        self.assertEqual(txns[1]["amount_cents"], 500000)

    # ---- 财务 2：summary 识别未知 ----
    def test_summary_flags_missing_purchase(self):
        vid = self._vehicle().json()["id"]
        self.client.post(f"/api/vehicles/{vid}/energy", json={
            "energy_time": f"{(date.today() - timedelta(days=1)).isoformat()} 08:00",
            "energy_type": "fuel", "quantity": 40, "amount_cents": 30000})
        s = self.client.get("/api/transactions/summary").json()
        self.assertTrue(s["coverage"]["incomplete"])
        self.assertIn(vid, s["coverage"]["missing_purchase_vehicle_ids"])

    # ---- 财务 3：手工流水白名单 ----
    def test_manual_auto_category_rejected(self):
        for cat in ("energy", "maintenance", "repair", "insurance",
                    "inspection", "purchase"):
            r = self.client.post("/api/transactions", json={
                "txn_date": date.today().isoformat(), "direction": "expense",
                "category": cat, "amount_cents": 100})
            self.assertEqual(r.status_code, 422, cat)
        vid = self._vehicle().json()["id"]
        r = self.client.post("/api/transactions", json={
            "vehicle_id": vid, "txn_date": date.today().isoformat(),
            "direction": "expense", "category": "misc", "amount_cents": 100})
        self.assertEqual(r.status_code, 201, r.text)

    # ---- 财务 4：处置绕路封锁 ----
    def test_status_sold_scrapped_rejected(self):
        vid = self._vehicle().json()["id"]
        for st in ("sold", "scrapped"):
            r = self.client.post(f"/api/vehicles/{vid}/status",
                                 json={"status": st})
            self.assertEqual(r.status_code, 409, st)
        # 正式处置流程可通
        r = self.client.post(f"/api/vehicles/{vid}/disposal", json={
            "disposal_date": date.today().isoformat(), "method": "sold",
            "price_cents": 50000, "party": "x"})
        self.assertEqual(r.status_code, 201, r.text)
        # 处置后车辆 sold 且售车流水生成
        v = self.client.get(f"/api/vehicles/{vid}").json()
        self.assertEqual(v["status"], "sold")
        txns = self.client.get("/api/transactions").json()
        self.assertTrue(any(t["category"] == "sale" for t in txns))

    # ---- 备份 P1-3：库 sha256 拒绝 ----
    def test_restore_rejects_db_hash_mismatch(self):
        vid = self._vehicle().json()["id"]
        self.client.post(f"/api/vehicles/{vid}/energy", json={
            "energy_time": f"{(date.today() - timedelta(days=1)).isoformat()} 08:00",
            "energy_type": "fuel", "quantity": 40, "amount_cents": 30000})
        fname = self.client.post("/api/backups").json()["filename"]
        zp = self.backups_dir / fname
        import json
        with zipfile.ZipFile(zp) as zin:
            items = {n: zin.read(n) for n in zin.namelist()}
        m = json.loads(items["manifest.json"].decode())
        m["files"][0]["sha256"] = "0" * 64  # 篡改库哈希
        items["manifest.json"] = json.dumps(m).encode()
        with zipfile.ZipFile(zp, "w", zipfile.ZIP_DEFLATED) as zout:
            for n, b in items.items():
                zout.writestr(n, b)
        r = self.client.post("/api/backups/restore",
                             json={"filename": fname})
        self.assertEqual(r.status_code, 422)
        self.assertIn("db_sha256_mismatch",
                      str(r.json()["error"]["message"]))

    # ---- 备份 P2-5：只读不脏 ----
    def test_readonly_does_not_mark_dirty(self):
        dbmod.clear_dirty()
        self.client.get("/api/vehicles")
        self.assertIsNone(dbmod.get_dirty_at())
        self._vehicle()
        self.assertIsNotNone(dbmod.get_dirty_at())

    # ---- 备份 P2-7：线程行为 ----
    def test_auto_worker_lifecycle(self):
        self.assertFalse(backup.worker_running())
        backup.start_auto_worker(self.paths)
        self.assertTrue(backup.worker_running())
        backup.start_auto_worker(self.paths)  # 幂等
        self.assertEqual(
            sum(1 for t in threading.enumerate()
                if t.name == "backup-worker"), 1)
        backup.stop_auto_worker()
        # 等旧线程退出（wait 被 set 立即唤醒，join 上限 5s）
        for t in threading.enumerate():
            if t.name == "backup-worker":
                t.join(timeout=5)
        self.assertFalse(backup.worker_running())

    def test_auto_backup_retry_keeps_dirty_on_failure(self):
        """失败不清脏标记 -> 线程退避重试（不清 dirty 即待备份状态保留）。"""
        calls = []

        def boom(paths, kind):
            calls.append(kind)
            raise backup.BackupError("disk full")

        orig = backup.do_backup
        backup.do_backup = boom
        try:
            dbmod.mark_dirty()
            dbmod._dirty_at = time.time() - backup.AUTO_DEBOUNCE_SECONDS - 1
            backup.start_auto_worker(self.paths)
            time.sleep(backup.POLL_SECONDS + 0.5)
            self.assertIsNotNone(dbmod.get_dirty_at())  # 脏标记保留
            self.assertTrue(calls)  # 确实尝试过
            self.assertIsNotNone(backup._last_error)
        finally:
            backup.do_backup = orig
            backup.stop_auto_worker()
