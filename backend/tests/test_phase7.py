"""Phase 7 数据安全整改测试（任务书实测）。"""
from __future__ import annotations

import base64
import os
import sys
import tempfile
import unittest
import zipfile
from datetime import date, timedelta
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from fastapi.testclient import TestClient  # noqa: E402

from app import backup, config, db as dbmod  # noqa: E402
from app.main import create_app  # noqa: E402


def fake_png() -> str:
    import uuid as _u
    return base64.b64encode(
        bytes.fromhex("89504e470d0a1a0a0000000d4948445200000001000000010806"
                      "0000001f15c4890000000d49444154789c626001000000ffff0300"
                      "0006000557bfabd40000000049454e44ae426082")
        + _u.uuid4().hex.encode()).decode()


class Phase7Tests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        os.environ["MYGARAGE_DATA_DIR"] = self._tmp.name
        self.paths = config.ensure_layout(Path(self._tmp.name))
        self.client = TestClient(create_app(self.paths))
        self.backups_dir = Path(self._tmp.name) / "backups"
        dbmod.clear_dirty()

    def tearDown(self):
        backup.stop_auto_worker()
        self._tmp.cleanup()

    def _vehicle(self, **kw):
        body = {"brand": "B", "model": "M", "power_type": "gasoline"}
        body.update(kw)
        return self.client.post("/api/vehicles", json=body)

    def _seed_and_backup(self):
        vid = self._vehicle(base_price_cents=1000000).json()["id"]
        self.client.post(f"/api/vehicles/{vid}/energy", json={
            "energy_time": f"{(date.today() - timedelta(days=1)).isoformat()} 08:00",
            "energy_type": "fuel", "quantity": 40, "amount_cents": 30000})
        self.client.post("/api/attachments", json={
            "category": "invoices", "filename": "r.png",
            "content_base64": fake_png()})
        fname = self.client.post("/api/backups").json()["filename"]
        return vid, fname

    # ---- P1-1 恢复失败场景 ----
    def test_restore_rollback_on_attachment_switch_failure(self):
        """附件切换失败：库与附件必须整体回滚到原状态，无混合状态。"""
        vid, fname = self._seed_and_backup()
        zp = self.backups_dir / fname
        # 制造附件就位失败：备份 zip 里附件条目解压后是个文件而非目录结构
        import json
        with zipfile.ZipFile(zp) as zin:
            items = {n: zin.read(n) for n in zin.namelist()}
        m = json.loads(items["manifest.json"].decode())
        m["files"] = [f for f in m["files"]
                      if not f["path"].startswith("attachments/")]
        items["manifest.json"] = json.dumps(m).encode()
        items = {n: b for n, b in items.items()
                 if not n.startswith("attachments/")}
        # 塞一个假附件路径（manifest 说有、zip 里没有 -> count 不一致）
        m2 = json.loads(items["manifest.json"].decode())
        m2["files"].append({"path": "attachments/invoices/ghost.png",
                            "sha256": "0" * 64, "size": 1})
        items["manifest.json"] = json.dumps(m2).encode()
        with zipfile.ZipFile(zp, "w", zipfile.ZIP_DEFLATED) as zout:
            for n, b in items.items():
                zout.writestr(n, b)
        # 改当前数据以便验证回滚
        self.client.post("/api/vehicles", json={
            "brand": "NEW", "model": "X", "power_type": "ev"})
        before = self.client.get("/api/vehicles").json()
        r = self.client.post("/api/backups/restore",
                             json={"filename": fname})
        self.assertEqual(r.status_code, 422)
        after = self.client.get("/api/vehicles").json()
        self.assertEqual(after, before)  # 原数据完整保留

    def test_restore_survives_process_crash_between_phases(self):
        """模拟切换中途异常：暂存位数据可完整回滚（整体互换的暂存位即回滚源）。"""
        vid, fname = self._seed_and_backup()
        before = self.client.get("/api/vehicles").json()
        # 直接模拟 restore_backup 内部在就位后抛异常
        orig = backup.shutil.copytree
        def boom(*a, **kw):
            raise OSError("simulated crash")
        backup.shutil.copytree = boom
        try:
            with self.assertRaises(Exception):
                self.client.post("/api/backups/restore",
                                 json={"filename": fname})
        finally:
            backup.shutil.copytree = orig
        self.assertEqual(self.client.get("/api/vehicles").json(), before)
        # 附件目录也回滚
        self.assertTrue((self.paths["attachments"] / "invoices").exists())

    def test_restore_rejects_attachment_count_mismatch(self):
        vid, fname = self._seed_and_backup()
        zp = self.backups_dir / fname
        import json
        with zipfile.ZipFile(zp) as zin:
            items = {n: zin.read(n) for n in zin.namelist()}
        # 删掉 zip 里一个附件文件但 manifest 保留 -> 就位后 count 不一致
        drop = next(n for n in items if n.startswith("attachments/"))
        del items[drop]
        with zipfile.ZipFile(zp, "w", zipfile.ZIP_DEFLATED) as zout:
            for n, b in items.items():
                zout.writestr(n, b)
        before = self.client.get("/api/vehicles").json()
        r = self.client.post("/api/backups/restore",
                             json={"filename": fname})
        self.assertEqual(r.status_code, 422)
        self.assertEqual(self.client.get("/api/vehicles").json(), before)

    # ---- P1-2 dirty 审计 ----
    def test_dirty_write_vs_read(self):
        dbmod.clear_dirty()
        self.client.get("/api/vehicles")
        self.client.get("/api/transactions/summary")
        self.client.get("/api/ai/imports")
        self.assertIsNone(dbmod.get_dirty_at(), "GET 不得标脏")
        self._vehicle()
        self.assertIsNotNone(dbmod.get_dirty_at(), "POST 车辆须标脏")
        dbmod.clear_dirty()
        self.client.post("/api/attachments", json={
            "category": "invoices", "filename": "a.png",
            "content_base64": fake_png()})
        self.assertIsNotNone(dbmod.get_dirty_at(), "附件上传须标脏")
        dbmod.clear_dirty()
        aid = self.client.get("/api/attachments").json()[0]["id"]
        self.client.delete(f"/api/attachments/{aid}")
        self.assertIsNotNone(dbmod.get_dirty_at(), "附件删除须标脏")
        dbmod.clear_dirty()
        # AI 写端点（用活附件；已删除附件会 422 提前返回，无写入）
        aid2 = self.client.post("/api/attachments", json={
            "category": "invoices", "filename": "b.png",
            "content_base64": fake_png()}).json()["id"]
        dbmod.clear_dirty()
        from app import ai
        with mock.patch.object(ai, "recognize",
                               return_value={"raw": {}, "candidates": {}}):
            r = self.client.post("/api/ai/recognize", json={
                "attachment_id": aid2, "doc_type": "fuel_receipt"})
        self.assertEqual(r.status_code, 200, r.text)
        self.assertIsNotNone(dbmod.get_dirty_at(), "AI recognize 须标脏")

    # ---- P2-1 财务完整性 ----
    def test_integrity_all_null_incomplete(self):
        self._vehicle()  # 六项全 NULL
        s = self.client.get("/api/transactions/summary").json()
        self.assertTrue(s["coverage"]["incomplete"])
        self.assertEqual(s["coverage"]["vehicles_with_unknown_cost_fields"], 6)

    def test_integrity_all_zero_complete(self):
        """全填 0 = 明确为零成本车，必须完整，不误报缺购车记录。"""
        self._vehicle(base_price_cents=0, purchase_tax_cents=0,
                      registration_fee_cents=0, first_year_insurance_cents=0,
                      options_accessories_cents=0, loan_interest_cents=0)
        s = self.client.get("/api/transactions/summary").json()
        self.assertFalse(s["coverage"]["incomplete"])
        self.assertEqual(s["coverage"]["missing_purchase_vehicle_ids"], [])

    def test_integrity_partial_null_incomplete(self):
        self._vehicle(base_price_cents=1000000)  # 其余 5 项 NULL
        s = self.client.get("/api/transactions/summary").json()
        self.assertTrue(s["coverage"]["incomplete"])
        self.assertEqual(s["coverage"]["vehicles_with_unknown_cost_fields"], 5)

    def test_integrity_all_filled_complete(self):
        self._vehicle(base_price_cents=1000000, purchase_tax_cents=80000,
                      registration_fee_cents=500, first_year_insurance_cents=400000,
                      options_accessories_cents=0, loan_interest_cents=0)
        s = self.client.get("/api/transactions/summary").json()
        self.assertFalse(s["coverage"]["incomplete"])
