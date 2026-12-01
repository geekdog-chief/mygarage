"""里程记录模块测试（第二阶段模块 1）。规格书 9、19.1 节。"""
from __future__ import annotations

import os
import sys
import tempfile
import unittest
from datetime import date, timedelta
from pathlib import Path

TMP = tempfile.TemporaryDirectory()
os.environ["MYGARAGE_DATA_DIR"] = TMP.name
os.environ["MYGARAGE_NO_BROWSER"] = "1"
os.environ.pop("MYGARAGE_DIST", None)
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from fastapi.testclient import TestClient  # noqa: E402

from app import config  # noqa: E402
from app.main import create_app  # noqa: E402


class OdometerTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.paths = config.ensure_layout(Path(TMP.name))
        cls.client = TestClient(create_app(cls.paths))

    def setUp(self):
        # 每用例独立车辆，避免日志相互污染
        self.vid = self.client.post("/api/vehicles", json={
            "brand": "B", "model": "M", "power_type": "ev",
        }).json()["id"]

    @classmethod
    def tearDownClass(cls):
        TMP.cleanup()

    def _add(self, odometer, days_ago=0, source="manual", **kw):
        d = (date.today() - timedelta(days=days_ago)).isoformat()
        return self.client.post(f"/api/vehicles/{self.vid}/odometer",
                                json={"record_date": d, "odometer": odometer,
                                      "source": source, **kw})

    def test_create_and_list(self):
        r = self._add(12000)
        self.assertEqual(r.status_code, 201, r.text)
        r2 = self._add(12500, days_ago=30)
        self.assertEqual(r2.status_code, 201)
        logs = self.client.get(f"/api/vehicles/{self.vid}/odometer").json()
        self.assertEqual(len(logs), 2)
        self.assertEqual(logs[0]["odometer"], 12000)  # 最新在前

    def test_current_is_last_confirmed(self):
        self._add(12000, days_ago=60)
        self._add(13000, days_ago=10)
        cur = self.client.get(f"/api/vehicles/{self.vid}/odometer/current").json()
        self.assertEqual(cur["current"]["odometer"], 13000)
        self.assertIsNotNone(cur["stale_days"])

    def test_current_null_when_no_logs(self):
        other = self.client.post("/api/vehicles", json={
            "brand": "X", "model": "Y", "power_type": "ev"}).json()["id"]
        cur = self.client.get(f"/api/vehicles/{other}/odometer/current").json()
        self.assertIsNone(cur["current"])
        self.assertIsNone(cur["stale_days"])  # 数据不足不生成估算

    def test_validation(self):
        future = (date.today() + timedelta(days=1)).isoformat()
        r = self.client.post(f"/api/vehicles/{self.vid}/odometer",
                             json={"record_date": future, "odometer": 1})
        self.assertEqual(r.status_code, 422)
        r = self._add(-5)
        self.assertEqual(r.status_code, 422)
        r = self.client.post(f"/api/vehicles/{self.vid}/odometer",
                             json={"record_date": "2026-01-01", "odometer": 1,
                                   "source": "telepathy"})
        self.assertEqual(r.status_code, 422)

    def test_append_only_no_mutate_endpoints(self):
        log = self._add(100).json()
        log_id = log["id"]
        # 无修改/删除端点：dist 存在时因 catch-all GET 路由返回 405，
        # 不存在时返回 404；两者均证明端点不存在（环境无关断言）。
        for method, path in (
            ("patch", f"/api/vehicles/{self.vid}/odometer/{log_id}"),
            ("delete", f"/api/vehicles/{self.vid}/odometer/{log_id}"),
        ):
            if method == "patch":
                r = self.client.patch(path, json={"odometer": 999})
            else:
                r = self.client.delete(path)
            self.assertIn(r.status_code, (404, 405), f"{method} {path}")
        # 原记录完好
        logs = self.client.get(f"/api/vehicles/{self.vid}/odometer").json()
        self.assertIn(100, [l["odometer"] for l in logs])

    def test_vehicle_fk_enforced(self):
        r = self.client.post("/api/vehicles/nonexistent/odometer",
                             json={"record_date": "2026-01-01", "odometer": 1})
        self.assertEqual(r.status_code, 404)


if __name__ == "__main__":
    unittest.main()
