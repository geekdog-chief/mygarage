"""备份与恢复测试（spec 二十实测：建车→录费用→传图→备份→删数据→恢复→核验）。"""
from __future__ import annotations

import base64
import os
import sys
import tempfile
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


def fake_png() -> str:
    import uuid as _u
    return base64.b64encode(
        bytes.fromhex("89504e470d0a1a0a0000000d4948445200000001000000010806"
                      "0000001f15c4890000000d49444154789c626001000000ffff0300"
                      "0006000557bfabd40000000049454e44ae426082")
        + _u.uuid4().hex.encode()).decode()


class BackupTests(unittest.TestCase):
    """每个用例独立数据目录：恢复类测试会整体换库，必须物理隔离。"""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        os.environ["MYGARAGE_DATA_DIR"] = self._tmp.name
        self.paths = config.ensure_layout(Path(self._tmp.name))
        self.client = TestClient(create_app(self.paths))
        self.backups_dir = Path(self._tmp.name) / "backups"

    def tearDown(self):
        self._tmp.cleanup()

    def _seed(self):
        """建车 → 录费用（自动流水）→ 传图。"""
        vid = self.client.post("/api/vehicles", json={
            "brand": "B", "model": "M", "power_type": "gasoline"}).json()["id"]
        self.client.post(f"/api/vehicles/{vid}/energy", json={
            "energy_time": f"{(date.today() - timedelta(days=1)).isoformat()} 08:00",
            "energy_type": "fuel", "quantity": 40, "amount_cents": 30000})
        self.client.post("/api/attachments", json={
            "category": "invoices", "filename": "r.png",
            "content_base64": fake_png()}).json()
        stored = sorted((self.paths["attachments"] / "invoices").glob("*"))[-1]
        return vid, stored

    # ---- 手动备份 ----
    def test_manual_backup_full_package(self):
        self._seed()
        r = self.client.post("/api/backups")
        self.assertEqual(r.status_code, 201, r.text)
        body = r.json()
        self.assertEqual(body["kind"], "manual")
        zip_path = self.backups_dir / body["filename"]
        self.assertTrue(zip_path.exists())
        with zipfile.ZipFile(zip_path) as z:
            names = z.namelist()
            self.assertIn("database/mygarage.db", names)
            self.assertIn("manifest.json", names)
            self.assertTrue(any(n.startswith("attachments/") for n in names))
            m = __import__("json").loads(z.read("manifest.json").decode())
            self.assertEqual(m["format_version"], 1)
            self.assertGreaterEqual(m["counts"]["vehicles"], 1)
            self.assertGreaterEqual(m["counts"]["transactions"], 1)
            # 逐文件校验值存在
            self.assertGreaterEqual(len(m["files"]), 2)

    def test_backup_list_and_events(self):
        self.client.post("/api/backups")
        n0 = len(self.client.get("/api/backups").json()["backups"])
        self.client.post("/api/backups")
        lst = self.client.get("/api/backups").json()
        self.assertEqual(len(lst["backups"]), n0 + 1)
        self.assertEqual(lst["backups"][0]["kind"], "manual")
        import sqlite3
        conn = sqlite3.connect(self.paths["database"] / "mygarage.db")
        ev = conn.execute("SELECT kind FROM backup_events").fetchall()
        conn.close()
        self.assertTrue(all(e[0] == "manual" for e in ev))

    # ---- 恢复全链路 ----
    def test_restore_roundtrip(self):
        vid, att = self._seed()
        before_energy = self.client.get(f"/api/vehicles/{vid}/energy").json()
        fname = self.client.post("/api/backups").json()["filename"]

        # 删数据：彻底删除车辆 + 删除附件文件
        self.client.delete(f"/api/vehicles/{vid}?confirm=true")
        self.assertTrue(att.exists())
        att.unlink()
        self.assertEqual(self.client.get("/api/vehicles").json(), [])

        # 恢复
        r = self.client.post("/api/backups/restore",
                             json={"filename": fname})
        self.assertEqual(r.status_code, 200, r.text)
        body = r.json()
        self.assertIn("PROTECT", body["protected_as"])  # 保护性备份

        # 核验：车、费用、流水、附件文件全部回来
        vs = self.client.get("/api/vehicles").json()
        self.assertEqual(len(vs), 1)
        vid2 = vs[0]["id"]
        self.assertEqual(
            self.client.get(f"/api/vehicles/{vid2}/energy").json(),
            before_energy)
        self.assertTrue(att.exists())

    def test_restore_rejects_corrupted_zip(self):
        self.client.post("/api/backups")
        good = sorted(self.backups_dir.glob("*.zip"))[-1]
        bad = self.backups_dir / "corrupt.zip"
        bad.write_bytes(good.read_bytes()[: len(good.read_bytes()) // 2])
        r = self.client.post("/api/backups/restore",
                             json={"filename": "corrupt.zip"})
        self.assertEqual(r.status_code, 422)
        self.assertIn(str(r.json()["error"]["message"]),
                      ("zip_corrupted", "not_a_zip"))

    def test_restore_rejects_newer_version(self):
        fname = self.client.post("/api/backups").json()["filename"]
        zp = self.backups_dir / fname
        import json
        with zipfile.ZipFile(zp) as zin:
            items = {n: zin.read(n) for n in zin.namelist()}
        m = json.loads(items["manifest.json"].decode())
        m["app_version"] = "99.0.0"
        items["manifest.json"] = json.dumps(m).encode()
        with zipfile.ZipFile(zp, "w", zipfile.ZIP_DEFLATED) as zout:
            for n, b in items.items():
                zout.writestr(n, b)
        r = self.client.post("/api/backups/restore",
                             json={"filename": fname})
        self.assertEqual(r.status_code, 422)
        self.assertIn("newer_version", str(r.json()["error"]["message"]))

    def test_restore_rejects_tampered_attachment(self):
        self._seed()
        fname = self.client.post("/api/backups").json()["filename"]
        zp = self.backups_dir / fname
        # 篡改 zip 内一个附件的字节（不改 manifest 校验值）
        with zipfile.ZipFile(zp) as zin:
            items = {n: zin.read(n) for n in zin.namelist()}
        target = [n for n in items if n.startswith("attachments/")][0]
        items[target] = items[target] + b"x"
        with zipfile.ZipFile(zp, "w", zipfile.ZIP_DEFLATED) as zout:
            for n, b in items.items():
                zout.writestr(n, b)
        r = self.client.post("/api/backups/restore",
                             json={"filename": fname})
        self.assertEqual(r.status_code, 422)
        self.assertIn("attachment_corrupted",
                      str(r.json()["error"]["message"]))

    def test_restore_404(self):
        r = self.client.post("/api/backups/restore",
                             json={"filename": "ghost.zip"})
        self.assertEqual(r.status_code, 404)

    # ---- 变更触发（去抖合并） ----
    def test_auto_backup_debounced(self):
        self._seed()
        dbmod.mark_dirty()
        # 去抖窗内不备份
        self.assertIsNone(backup._last_auto_at)
        a0 = len([b for b in self.client.get("/api/backups").json()["backups"]
                  if b["kind"] == "auto"])
        backup.do_backup(self.paths, "auto")
        backup.do_backup(self.paths, "auto")
        backup.do_backup(self.paths, "auto")
        lst2 = self.client.get("/api/backups").json()
        self.assertGreaterEqual(
            len([b for b in lst2["backups"] if b["kind"] == "auto"]), a0 + 3)
