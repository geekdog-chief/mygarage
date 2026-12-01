"""保养记录模块测试（第二阶段模块 2）。规格书 5、19.1、20 节。"""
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


class MaintenanceTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.paths = config.ensure_layout(Path(TMP.name))
        cls.client = TestClient(create_app(cls.paths))

    def setUp(self):
        self.vid = self.client.post("/api/vehicles", json={
            "brand": "B", "model": "M", "power_type": "gasoline",
        }).json()["id"]

    @classmethod
    def tearDownClass(cls):
        TMP.cleanup()

    def _add(self, item="机油机滤", days_ago=0, **kw):
        d = (date.today() - timedelta(days=days_ago)).isoformat()
        return self.client.post(f"/api/vehicles/{self.vid}/maintenance",
                                json={"record_date": d, "item": item, **kw})

    def test_create_and_list(self):
        r = self._add(amount_cents=29900, odometer=12000)
        self.assertEqual(r.status_code, 201, r.text)
        r2 = self._add(item="轮胎换位", days_ago=90, amount_cents=0)
        self.assertEqual(r2.status_code, 201)
        recs = self.client.get(f"/api/vehicles/{self.vid}/maintenance").json()
        self.assertEqual(len(recs), 2)
        self.assertEqual(recs[0]["item"], "机油机滤")  # 最新在前
        # NULL 与 0 区分：第一条费用 29900，第二条确认零
        self.assertEqual(recs[0]["amount_cents"], 29900)
        self.assertEqual(recs[1]["amount_cents"], 0)

    def test_optional_fields_null(self):
        r = self._add()  # 无里程无费用
        self.assertEqual(r.status_code, 201)
        rec = r.json()
        self.assertIsNone(rec["odometer"])
        self.assertIsNone(rec["amount_cents"])

    def test_null_vs_zero_distinct(self):
        self._add()                      # NULL
        self._add(days_ago=30, amount_cents=0)  # 确认零
        recs = self.client.get(f"/api/vehicles/{self.vid}/maintenance").json()
        amounts = sorted((r["amount_cents"] for r in recs), key=lambda x: (x is None, x))
        self.assertEqual(amounts, [0, None])  # 0 与 NULL 并存且不等价

    def test_future_date_rejected(self):
        future = (date.today() + timedelta(days=1)).isoformat()
        r = self.client.post(f"/api/vehicles/{self.vid}/maintenance",
                             json={"record_date": future, "item": "X"})
        self.assertEqual(r.status_code, 422)
        self.assertEqual(r.json()["error"]["code"], "validation_error")

    def test_vehicle_not_found(self):
        r = self.client.post("/api/vehicles/nope/maintenance",
                             json={"record_date": date.today().isoformat(),
                                   "item": "X"})
        self.assertEqual(r.status_code, 404)
        r = self.client.get("/api/vehicles/nope/maintenance")
        self.assertEqual(r.status_code, 404)

    def test_append_only_no_modify_delete(self):
        r = self._add()
        rid = r.json()["id"]
        # 无修改/删除端点：dist 存在时因 catch-all GET 路由返回 405，
        # 不存在时返回 404；两者均证明端点不存在（环境无关断言）。
        for method, path in (
            ("put", f"/api/vehicles/{self.vid}/maintenance/{rid}"),
            ("delete", f"/api/vehicles/{self.vid}/maintenance/{rid}"),
            ("delete", f"/api/vehicles/{self.vid}/maintenance"),
        ):
            r = getattr(self.client, method)(path) if method == "delete"                 else self.client.put(path, json={"item": "Y"})
            self.assertIn(r.status_code, (404, 405), f"{method} {path}")

    def test_extra_field_rejected(self):
        r = self._add(bogus=1)
        self.assertEqual(r.status_code, 422)

    def test_missing_item_rejected(self):
        d = date.today().isoformat()
        r = self.client.post(f"/api/vehicles/{self.vid}/maintenance",
                             json={"record_date": d})
        self.assertEqual(r.status_code, 422)

class AuditFixTests(unittest.TestCase):
    """ChatGPT 审计整改回归（2026-12-01，commit 39b53bd 审计书）。"""

    @classmethod
    def setUpClass(cls):
        cls.paths = config.ensure_layout(Path(TMP.name))
        cls.client = TestClient(create_app(cls.paths))

    def setUp(self):
        self.vid = self.client.post("/api/vehicles", json={
            "brand": "B", "model": "M", "power_type": "ev"}).json()["id"]

    def _upload(self, name="r.png", category="maintenance"):
        r = self.client.post("/api/attachments", json={
            "filename": name, "category": category,
            "content_base64": "aGVsbG8="})
        assert r.status_code == 201, r.text
        return r.json()

    # --- P2: item 去空白后非空 ---
    def test_item_blank_rejected(self):
        d = date.today().isoformat()
        r = self.client.post(f"/api/vehicles/{self.vid}/maintenance",
                             json={"record_date": d, "item": "   "})
        self.assertEqual(r.status_code, 422)

    def test_item_stripped_on_save(self):
        d = date.today().isoformat()
        r = self.client.post(f"/api/vehicles/{self.vid}/maintenance",
                             json={"record_date": d, "item": "  机油机滤  "})
        self.assertEqual(r.status_code, 201)
        self.assertEqual(r.json()["item"], "机油机滤")

    # --- P1: 附件删除保护 ---
    def test_attachment_used_by_maintenance_not_deletable(self):
        att = self._upload()
        d = date.today().isoformat()
        r = self.client.post(f"/api/vehicles/{self.vid}/maintenance",
                             json={"record_date": d, "item": "X",
                                   "attachment_id": att["id"]})
        self.assertEqual(r.status_code, 201)
        del_r = self.client.delete(f"/api/attachments/{att['id']}")
        self.assertEqual(del_r.status_code, 409)
        self.assertEqual(del_r.json()["error"]["code"], "attachment_in_use")
        # 库记录与物理文件都必须保留
        still = self.client.get(f"/api/attachments/{att['id']}")
        self.assertEqual(still.status_code, 200)
        file_r = self.client.get(f"/api/attachments/{att['id']}/file")
        self.assertEqual(file_r.status_code, 200)

    def test_attachment_used_by_odometer_not_deletable(self):
        att = self._upload(category="miscellaneous")
        d = date.today().isoformat()
        r = self.client.post(f"/api/vehicles/{self.vid}/odometer",
                             json={"record_date": d, "odometer": 100,
                                   "attachment_id": att["id"]})
        self.assertEqual(r.status_code, 201)
        del_r = self.client.delete(f"/api/attachments/{att['id']}")
        self.assertEqual(del_r.status_code, 409)
        file_r = self.client.get(f"/api/attachments/{att['id']}/file")
        self.assertEqual(file_r.status_code, 200)

    def test_unreferenced_attachment_deletable(self):
        att = self._upload()
        r = self.client.delete(f"/api/attachments/{att['id']}")
        self.assertEqual(r.status_code, 204)
        self.assertEqual(self.client.get(f"/api/attachments/{att['id']}").status_code, 404)
        self.assertEqual(
            self.client.get(f"/api/attachments/{att['id']}/file").status_code, 404)

    # --- P1: 车辆彻底删除 ---
    def _mk_vehicle_full(self, brand):
        vid = self.client.post("/api/vehicles", json={
            "brand": brand, "model": "M", "power_type": "ev"}).json()["id"]
        photo = self._upload("p.png", "vehicles")
        self.client.patch(f"/api/vehicles/{vid}",
                          json={"photo_attachment_id": photo["id"]})
        att = self._upload("r.png", "maintenance")
        d = date.today().isoformat()
        self.client.post(f"/api/vehicles/{vid}/odometer",
                         json={"record_date": d, "odometer": 100})
        self.client.post(f"/api/vehicles/{vid}/maintenance",
                         json={"record_date": d, "item": "X",
                               "attachment_id": att["id"]})
        return vid, photo["id"], att["id"]

    def test_vehicle_delete_cascades_owned_data(self):
        vid, photo_id, att_id = self._mk_vehicle_full("Full")
        r = self.client.delete(f"/api/vehicles/{vid}?confirm=true")
        self.assertEqual(r.status_code, 204, r.text)
        self.assertEqual(self.client.get(f"/api/vehicles/{vid}").status_code, 404)
        self.assertEqual(self.client.get(f"/api/vehicles/{vid}/maintenance").status_code, 404)
        # 专属附件（照片 + 保养单据）记录与文件均被清理
        for aid in (photo_id, att_id):
            self.assertEqual(self.client.get(f"/api/attachments/{aid}").status_code, 404)
            self.assertEqual(
                self.client.get(f"/api/attachments/{aid}/file").status_code, 404)

    def test_vehicle_delete_keeps_shared_attachment(self):
        vid, _, att_id = self._mk_vehicle_full("ShareA")
        other = self.client.post("/api/vehicles", json={
            "brand": "ShareB", "model": "M", "power_type": "ev"}).json()["id"]
        d = date.today().isoformat()
        self.client.post(f"/api/vehicles/{other}/maintenance",
                         json={"record_date": d, "item": "Y",
                               "attachment_id": att_id})
        r = self.client.delete(f"/api/vehicles/{vid}?confirm=true")
        self.assertEqual(r.status_code, 204, r.text)
        # 共享附件必须保留
        self.assertEqual(self.client.get(f"/api/attachments/{att_id}").status_code, 200)
        self.assertEqual(
            self.client.get(f"/api/attachments/{att_id}/file").status_code, 200)

    def test_vehicle_delete_requires_confirm(self):
        r = self.client.delete(f"/api/vehicles/{self.vid}")
        self.assertEqual(r.status_code, 409)
        self.assertEqual(self.client.get(f"/api/vehicles/{self.vid}").status_code, 200)
