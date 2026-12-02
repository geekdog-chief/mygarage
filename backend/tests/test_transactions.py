"""Phase 3 财务账本测试：自动流水、防重复记账、汇总口径、手工杂费、收入流水。"""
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


class TransactionTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.paths = config.ensure_layout(Path(TMP.name))
        cls.client = TestClient(create_app(cls.paths))

    def setUp(self):
        self.vid = self.client.post("/api/vehicles", json={
            "brand": "B", "model": "M", "power_type": "phev"}).json()["id"]

    @classmethod
    def tearDownClass(cls):
        TMP.cleanup()

    def _txns(self, **params):
        q = "&".join(f"{k}={v}" for k, v in params.items())
        return self.client.get(f"/api/transactions?{q}" if q else "/api/transactions")

    # --- 自动生成 ---
    def test_energy_auto_txn(self):
        t = f"{(date.today() - timedelta(days=1)).isoformat()}T08:00:00"
        r = self.client.post(f"/api/vehicles/{self.vid}/energy", json={
            "energy_time": t, "energy_type": "fuel",
            "amount_cents": 30000, "quantity": 42.0})
        self.assertEqual(r.status_code, 201)
        rec = r.json()
        self.assertIsNotNone(rec["transaction_id"])
        txns = self._txns(vehicle_id=self.vid).json()
        self.assertEqual(len(txns), 1)
        self.assertEqual(txns[0]["direction"], "expense")
        self.assertEqual(txns[0]["category"], "energy")
        self.assertEqual(txns[0]["amount_cents"], 30000)
        self.assertEqual(txns[0]["ref_table"], "energy_records")
        self.assertEqual(txns[0]["ref_id"], rec["id"])

    def test_no_txn_when_amount_null(self):
        t = f"{(date.today() - timedelta(days=1)).isoformat()}T08:00:00"
        r = self.client.post(f"/api/vehicles/{self.vid}/energy", json={
            "energy_time": t, "energy_type": "charging"})
        self.assertIsNone(r.json()["transaction_id"])
        self.assertEqual(len(self._txns(vehicle_id=self.vid).json()), 0)

    def test_maintenance_and_insurance_auto_txn(self):
        d = date.today().isoformat()
        m = self.client.post(f"/api/vehicles/{self.vid}/maintenance", json={
            "record_date": d, "item": "保养X", "amount_cents": 50000})
        i = self.client.post(f"/api/vehicles/{self.vid}/insurance", json={
            "company": "P", "coverage": "C", "start_date": d,
            "end_date": d, "premium_cents": 95000})
        self.assertIsNotNone(m.json()["transaction_id"])
        self.assertIsNotNone(i.json()["transaction_id"])
        cats = sorted(x["category"] for x in self._txns(vehicle_id=self.vid).json())
        self.assertEqual(cats, ["insurance", "maintenance"])

    # --- 防重复记账 ---
    def test_same_ref_not_duplicated(self):
        """同 ref 不会生成第二条流水（唯一索引 + 应用层复用）。"""
        d = date.today().isoformat()
        rid = self.client.post(f"/api/vehicles/{self.vid}/repairs", json={
            "repair_date": d, "item": "X", "amount_cents": 1000}).json()["id"]
        # 手工再插同 ref——直接打库层验证唯一索引
        import sqlite3
        from app.db import db_session
        with db_session(self.paths) as conn:
            with self.assertRaises(sqlite3.IntegrityError):
                conn.execute(
                    "INSERT INTO transactions (id, vehicle_id, txn_date, direction,"
                    " category, amount_cents, ref_table, ref_id, created_at) "
                    "VALUES ('dup', ?, ?, 'expense', 'repair', 1000,"
                    " 'repair_records', ?, 'x')",
                    (self.vid, d, rid))
        self.assertEqual(len(self._txns(vehicle_id=self.vid).json()), 1)

    def test_component_shares_parent_txn(self):
        """spec 十五：零部件与业务记录关联同一 transaction_id。"""
        d = date.today().isoformat()
        rid = self.client.post(f"/api/vehicles/{self.vid}/repairs", json={
            "repair_date": d, "item": "换件", "amount_cents": 20000}).json()
        comp = self.client.post(f"/api/vehicles/{self.vid}/components", json={
            "name": "零件", "repair_id": rid["id"],
            "unit_price_cents": 8000}).json()
        self.assertEqual(comp["transaction_id"], rid["transaction_id"])
        # 全库仍只有一条流水（维修那条）
        self.assertEqual(len(self._txns(vehicle_id=self.vid).json()), 1)

    # --- 收入流水 ---
    def test_disposal_income_txn(self):
        d = date.today().isoformat()
        self.client.post(f"/api/vehicles/{self.vid}/disposal", json={
            "disposal_date": d, "method": "sold", "price_cents": 5000000})
        txns = self._txns(vehicle_id=self.vid).json()
        self.assertEqual(len(txns), 1)
        self.assertEqual(txns[0]["direction"], "income")
        self.assertEqual(txns[0]["category"], "sale")

    # --- 手工杂费 ---
    def test_manual_misc_txn(self):
        d = date.today().isoformat()
        r = self.client.post("/api/transactions", json={
            "vehicle_id": self.vid, "txn_date": d, "direction": "expense",
            "category": "misc", "amount_cents": 1500, "notes": "洗车"})
        self.assertEqual(r.status_code, 201, r.text)
        # 方向与类别不匹配 → 422
        bad = self.client.post("/api/transactions", json={
            "vehicle_id": self.vid, "txn_date": d, "direction": "income",
            "category": "misc", "amount_cents": 1500})
        self.assertEqual(bad.status_code, 422)
        # 零金额拒绝（金额必须 > 0）
        zero = self.client.post("/api/transactions", json={
            "vehicle_id": self.vid, "txn_date": d, "direction": "expense",
            "category": "misc", "amount_cents": 0})
        self.assertEqual(zero.status_code, 422)
        # 车辆不存在 → 404
        nope = self.client.post("/api/transactions", json={
            "vehicle_id": "nope", "txn_date": d, "direction": "expense",
            "category": "misc", "amount_cents": 1})
        self.assertEqual(nope.status_code, 404)

    # --- 汇总 ---
    def test_summary_four_scopes(self):
        d = date.today().isoformat()
        last_year = (date.today() - timedelta(days=400)).isoformat()
        self.client.post(f"/api/vehicles/{self.vid}/energy", json={
            "energy_time": f"{(date.today() - timedelta(days=1)).isoformat()}T08:00:00", "energy_type": "fuel",
            "amount_cents": 30000})
        self.client.post("/api/transactions", json={
            "vehicle_id": self.vid, "txn_date": last_year,
            "direction": "expense", "category": "misc", "amount_cents": 5000})
        other = self.client.post("/api/vehicles", json={
            "brand": "O", "model": "M", "power_type": "ev"}).json()["id"]
        self.client.post("/api/transactions", json={
            "vehicle_id": other, "txn_date": d,
            "direction": "income", "category": "other_income",
            "amount_cents": 20000})
        s = self.client.get("/api/transactions/summary").json()
        # 隔离口径：只校验本用例数据在汇总中正确出现（库内可能有其他用例流水）
        by_cat = {c["category"]: c for c in s["by_category"]}
        self.assertGreaterEqual(by_cat["energy"]["expense_cents"], 30000)
        self.assertGreaterEqual(by_cat["other_income"]["income_cents"], 20000)
        yr_this = {y["year"]: y for y in s["by_year"]}[str(date.today().year)]
        self.assertGreaterEqual(yr_this["expense_cents"], 30000)
        veh_map = {v["vehicle_id"]: v for v in s["by_vehicle"]}
        self.assertEqual(veh_map[self.vid]["expense_cents"], 35000)
        self.assertEqual(veh_map[other]["income_cents"], 20000)
        self.assertEqual(s["lifecycle"]["net_cents"],
                         s["lifecycle"]["income_cents"] - s["lifecycle"]["expense_cents"])
        self.assertGreaterEqual(s["coverage"]["txn_count"], 3)

    def test_year_filter(self):
        d = date.today().isoformat()
        old = (date.today() - timedelta(days=400)).isoformat()
        for dt_ in (d, old):
            self.client.post("/api/transactions", json={
                "vehicle_id": self.vid, "txn_date": dt_,
                "direction": "expense", "category": "misc", "amount_cents": 100})
        year = date.today().year
        self.assertEqual(len(self._txns(year=year, vehicle_id=self.vid).json()), 1)
        self.assertEqual(len(self._txns(vehicle_id=self.vid).json()), 2)
