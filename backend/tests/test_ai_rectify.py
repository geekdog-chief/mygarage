"""AI 模块审计整改测试（P1/P2）。验证真实业务结果，不只查 200。"""
from __future__ import annotations

import base64
import os
import sys
import tempfile
import threading
import unittest
from datetime import date, timedelta
from pathlib import Path
from unittest import mock

TMP = tempfile.TemporaryDirectory()
os.environ["MYGARAGE_DATA_DIR"] = TMP.name
os.environ["MYGARAGE_NO_BROWSER"] = "1"
os.environ.pop("MYGARAGE_DIST", None)
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from fastapi.testclient import TestClient  # noqa: E402

from app import ai, config  # noqa: E402
from app.main import create_app  # noqa: E402

CAND = {"raw": {}, "candidates": {}}


def fake_png() -> str:
    import uuid as _u
    return base64.b64encode(
        bytes.fromhex("89504e470d0a1a0a0000000d4948445200000001000000010806"
                      "0000001f15c4890000000d49444154789c626001000000ffff0300"
                      "0006000557bfabd40000000049454e44ae426082")
        + _u.uuid4().hex.encode()).decode()


class AiRectifyTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.paths = config.ensure_layout(Path(TMP.name))
        cls.client = TestClient(create_app(cls.paths))

    def setUp(self):
        self.vid = self.client.post("/api/vehicles", json={
            "brand": "B", "model": "M", "power_type": "gasoline"}).json()["id"]

    def tearDown(self):
        self.client.delete(f"/api/vehicles/{self.vid}?confirm=true")

    @classmethod
    def tearDownClass(cls):
        TMP.cleanup()

    # ---- 工具 ----
    def _upload(self, name="r.png", content=None):
        r = self.client.post("/api/attachments", json={
            "category": "invoices", "filename": name,
            "content_base64": content or fake_png()})
        assert r.status_code == 201, r.text
        return r.json()["id"]

    def _import(self, doc_type, candidates=None, content=None):
        aid = self._upload(content=content)
        cands = candidates if candidates is not None else {"amount": 500}
        with mock.patch.object(
                ai, "recognize",
                return_value={"raw": dict(cands), "candidates": dict(cands)}):
            r = self.client.post("/api/ai/recognize", json={
                "attachment_id": aid, "doc_type": doc_type})
        assert r.status_code == 200, r.text
        return r.json()

    def _commit(self, iid, fields, force=False):
        return self.client.post(f"/api/ai/imports/{iid}/commit", json={
            "vehicle_id": self.vid, "fields": fields, "force": force})

    def _energy(self):
        return self.client.get(f"/api/vehicles/{self.vid}/energy").json()

    # ---- P1-1 年检结果不自动转 pass ----
    def test_inspection_result_null_rejected(self):
        iid = self._import("inspection_cert",
                           {"inspect_date": date.today().isoformat()})["import_id"]
        r = self._commit(iid, {"inspect_date": date.today().isoformat(),
                               "result": None})
        self.assertEqual(r.status_code, 422)
        lst = self.client.get(f"/api/vehicles/{self.vid}/inspections").json()
        self.assertEqual(lst, [])

    def test_inspection_result_illegal_rejected(self):
        iid = self._import("inspection_cert",
                           {"inspect_date": date.today().isoformat()})["import_id"]
        r = self._commit(iid, {"inspect_date": date.today().isoformat(),
                               "result": "未知"})
        self.assertEqual(r.status_code, 422)
        self.assertEqual(
            self.client.get(f"/api/vehicles/{self.vid}/inspections").json(), [])

    def test_inspection_result_empty_rejected(self):
        iid = self._import("inspection_cert",
                           {"inspect_date": date.today().isoformat()})["import_id"]
        r = self._commit(iid, {"inspect_date": date.today().isoformat(),
                               "result": ""})
        self.assertEqual(r.status_code, 422)
        self.assertEqual(
            self.client.get(f"/api/vehicles/{self.vid}/inspections").json(), [])

    def test_inspection_pass_and_fail_committable(self):
        for res in ("pass", "fail"):
            iid = self._import("inspection_cert", {
                "inspect_date": date.today().isoformat()})["import_id"]
            r = self._commit(iid, {"inspect_date": date.today().isoformat(),
                                   "result": res})
            self.assertEqual(r.status_code, 200, r.text)
        lst = self.client.get(f"/api/vehicles/{self.vid}/inspections").json()
        self.assertEqual({x["result"] for x in lst}, {"pass", "fail"})

    # ---- P1-2 幂等 ----
    def test_commit_twice_single_record(self):
        iid = self._import("fuel_receipt", {
            "energy_time": "2026-11-20 18:30"})["import_id"]
        fields = {"energy_time": "2026-11-20 18:30", "amount_cents": 35050,
                  "quantity": 42.5}
        r1 = self._commit(iid, fields)
        self.assertEqual(r1.status_code, 200, r1.text)
        r2 = self._commit(iid, fields)
        self.assertEqual(r2.status_code, 409)
        self.assertEqual(len(self._energy()), 1)
        self.assertEqual(self._energy()[0]["amount_cents"], 35050)

    def test_retry_after_transport_loss_no_duplicate(self):
        """模拟业务写入成功但前端未收到响应：重试撞 409，仍只有一条。"""
        iid = self._import("fuel_receipt", {
            "energy_time": "2026-11-20 18:30"})["import_id"]
        fields = {"energy_time": "2026-11-20 18:30", "amount_cents": 35050}
        self._commit(iid, fields)
        # 网络断后用户重试
        r = self._commit(iid, fields)
        self.assertEqual(r.status_code, 409)
        self.assertEqual(r.json()["error"]["code"], "already_resolved")
        self.assertEqual(len(self._energy()), 1)

    def test_concurrent_commit_single_record(self):
        iid = self._import("fuel_receipt", {
            "energy_time": "2026-11-20 18:30"})["import_id"]
        fields = {"energy_time": "2026-11-20 18:30", "amount_cents": 35050}
        codes: list[int] = []

        def worker():
            # httpx TestClient 非线程安全：每线程独立客户端，共用同一数据库
            c = TestClient(create_app(self.paths), raise_server_exceptions=False)
            codes.append(c.post(f"/api/ai/imports/{iid}/commit", json={
                "vehicle_id": self.vid, "fields": fields}).status_code)

        ts = [threading.Thread(target=worker) for _ in range(4)]
        for t in ts: t.start()
        for t in ts: t.join()
        self.assertEqual(sorted(codes), [200, 409, 409, 409])
        self.assertEqual(len(self._energy()), 1)

    def test_commit_business_validation_failure_rolls_back(self):
        """业务校验失败：事务回滚，import 回 pending，不产生半成品。"""
        iid = self._import("inspection_cert", {
            "inspect_date": date.today().isoformat()})["import_id"]
        r = self._commit(iid, {"inspect_date": date.today().isoformat(),
                               "result": None})
        self.assertEqual(r.status_code, 422)
        lst = self.client.get("/api/ai/imports").json()
        row = [x for x in lst if x["id"] == iid][0]
        self.assertEqual(row["status"], "pending")  # 可重试
        # 修正后可成功
        r2 = self._commit(iid, {"inspect_date": date.today().isoformat(),
                                "result": "pass"})
        self.assertEqual(r2.status_code, 200, r2.text)

    # ---- 金额单位 ----
    def test_amount_350_50_becomes_35050_once(self):
        """350.50 元 -> 35050 分，只换算一次（后端收整数分，不再乘 100）。"""
        iid = self._import("fuel_receipt", {
            "energy_time": "2026-11-20 18:30", "amount": 35050})["import_id"]
        r = self._commit(iid, {"energy_time": "2026-11-20 18:30",
                               "amount_cents": 35050})
        self.assertEqual(r.status_code, 200, r.text)
        self.assertEqual(self._energy()[0]["amount_cents"], 35050)

    def test_null_amount_distinct_from_zero(self):
        iid = self._import("fuel_receipt", {
            "energy_time": "2026-11-20 18:30"})["import_id"]
        self._commit(iid, {"energy_time": "2026-11-20 18:30",
                           "amount_cents": None})
        iid2 = self._import("fuel_receipt", {
            "energy_time": "2026-11-20 19:00"})["import_id"]
        self._commit(iid2, {"energy_time": "2026-11-20 19:00",
                            "amount_cents": 0})
        by_time = {x["energy_time"][:16].replace("T", " "): x
                   for x in self._energy()}
        null_rec = by_time["2026-11-20 18:30"]
        zero_rec = by_time["2026-11-20 19:00"]
        self.assertIsNone(null_rec["amount_cents"])  # 空保持未知
        self.assertEqual(null_rec["transaction_id"], None)
        self.assertEqual(zero_rec["amount_cents"], 0)  # 明确的 0
        self.assertEqual(zero_rec["transaction_id"], None)

    # ---- P2-3 编辑后的值生效 + 原始保留 ----
    def test_edited_values_used_raw_preserved(self):
        iid = self._import("odometer_photo", {"odometer": 77991})["import_id"]
        r = self._commit(iid, {"record_date": date.today().isoformat(),
                               "odometer": 77911})
        self.assertEqual(r.status_code, 200, r.text)
        logs = self.client.get(f"/api/vehicles/{self.vid}/odometer").json()
        self.assertEqual(logs[0]["odometer"], 77911)  # 用户改后的值
        import sqlite3
        from app.db import db_session
        with db_session(self.client.app.state.paths) as conn:
            row = conn.execute(
                "SELECT raw_json FROM ai_imports WHERE id = ?", (iid,)).fetchone()
        self.assertIn("77991", row["raw_json"])  # 原始识别可追溯

    # ---- P2-4 重复图片硬阻断 + force 覆盖 ----
    def test_duplicate_content_blocked_then_forced(self):
        content = fake_png()
        i1 = self._import("fuel_receipt",
                          {"energy_time": "2026-11-20 18:30"}, content=content)
        self._commit(i1["import_id"],
                     {"energy_time": "2026-11-20 18:30", "amount_cents": 100})
        i2 = self._import("fuel_receipt",
                          {"energy_time": "2026-11-20 18:30"}, content=content)
        r = self._commit(i2["import_id"],
                         {"energy_time": "2026-11-20 18:30", "amount_cents": 100})
        self.assertEqual(r.status_code, 409)
        self.assertEqual(r.json()["error"]["code"], "duplicate_content")
        self.assertEqual(len(self._energy()), 1)
        # 显式 force 允许覆盖（人工二次确认通道）
        r2 = self._commit(i2["import_id"],
                          {"energy_time": "2026-11-20 18:30",
                           "amount_cents": 100}, force=True)
        self.assertEqual(r2.status_code, 200, r2.text)
        self.assertEqual(len(self._energy()), 2)

    # ---- P2-5 四类新录入流程 ----
    def test_repair_order_commit(self):
        iid = self._import("repair_order", {"item": "刹车片"})["import_id"]
        r = self._commit(iid, {"repair_date": date.today().isoformat(),
                               "item": "刹车片", "amount_cents": 80000,
                               "result": "resolved"})
        self.assertEqual(r.status_code, 200, r.text)
        lst = self.client.get(f"/api/vehicles/{self.vid}/repairs").json()
        self.assertEqual(lst[0]["item"], "刹车片")
        self.assertEqual(lst[0]["amount_cents"], 80000)

    def test_component_package_commit_with_source(self):
        m = self.client.post(f"/api/vehicles/{self.vid}/maintenance", json={
            "record_date": date.today().isoformat(), "item": "小保养"}).json()
        iid = self._import("component_package", {"name": "机滤"})["import_id"]
        r = self._commit(iid, {"name": "机滤", "amount_cents": 4500,
                               "maintenance_id": m["id"]})
        self.assertEqual(r.status_code, 200, r.text)
        lst = self.client.get(f"/api/vehicles/{self.vid}/components").json()
        self.assertEqual(lst[0]["name"], "机滤")
        # 来源不属于本车 -> 422
        iid2 = self._import("component_package", {"name": "空滤"})["import_id"]
        r2 = self._commit(iid2, {"name": "空滤",
                                 "maintenance_id": "ghost"})
        self.assertEqual(r2.status_code, 422)
        self.assertEqual(len(
            self.client.get(f"/api/vehicles/{self.vid}/components").json()), 1)

    def test_maintenance_manual_commit_creates_reference_rule(self):
        iid = self._import("maintenance_manual",
                           {"item": "变速箱油"})["import_id"]
        r = self._commit(iid, {"item": "变速箱油", "interval_km": 60000})
        self.assertEqual(r.status_code, 200, r.text)
        rules = self.client.get(f"/api/vehicles/{self.vid}/rules").json()
        self.assertEqual(rules[0]["source"], "reference")
        self.assertEqual(rules[0]["interval_km"], 60000)

    def test_purchase_invoice_fills_null_only(self):
        """购车发票：只填 NULL，不覆盖；空与 0 区分。"""
        iid = self._import("purchase_invoice",
                           {"amount": 15000000})["import_id"]
        r = self._commit(iid, {"purchase_date": "2020-05-01",
                               "amount_cents": 15000000})
        self.assertEqual(r.status_code, 200, r.text)
        v = self.client.get(f"/api/vehicles/{self.vid}").json()
        self.assertEqual(v["base_price_cents"], 15000000)
        # 再导入一张不同图的发票，金额不同 -> 不覆盖，进 skipped
        iid2 = self._import("purchase_invoice", {"amount": 1})["import_id"]
        r2 = self._commit(iid2, {"amount_cents": 999})
        self.assertEqual(r2.status_code, 200, r2.text)
        self.assertIn("base_price_cents", r2.json()["extra"]["skipped"])
        v2 = self.client.get(f"/api/vehicles/{self.vid}").json()
        self.assertEqual(v2["base_price_cents"], 15000000)  # 原值不动

    # ---- P2-6 PDF 诚实拒绝 ----
    def test_pdf_recognize_rejected(self):
        pdf_b64 = base64.b64encode(b"%PDF-1.4 fake").decode()
        r = self.client.post("/api/attachments", json={
            "category": "invoices", "filename": "doc.pdf",
            "content_base64": pdf_b64,
            "mime_type": "application/pdf"})
        assert r.status_code == 201, r.text
        aid = r.json()["id"]
        with mock.patch.object(ai, "recognize", return_value=CAND):
            r2 = self.client.post("/api/ai/recognize", json={
                "attachment_id": aid, "doc_type": "fuel_receipt"})
        self.assertEqual(r2.status_code, 422)
        self.assertIn("unsupported_file_type",
                      str(r2.json()["error"]["fields"]["attachment_id"]))
