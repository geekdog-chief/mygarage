"""本地多模态 AI 适配层（spec 十六章）。

裁决与约束：
- Model Adapter 配置位在 app_settings（ai_provider / ai_base_url / ai_model），不硬编码。
- 仅本机（Ollama 默认 127.0.0.1:11434），不连云；urllib 标准库实现，零新依赖。
- 提示词固定简体中文 + 结构化 JSON（实机教训：经第三方界面会问出日语）。
- 质量控制：识别不出留空、不猜金额日期里程；金额归一为整数分，日期归一 ISO；
  无法解析的字段直接丢弃（置空），绝不编造。
- AI 不直写业务表：本层只产出候选 JSON，确认后由用户经现有业务端点写入。
"""
from __future__ import annotations

import base64
import json
import sqlite3
import urllib.error
import urllib.request
from typing import Any

SETTINGS_KEYS = ("ai_provider", "ai_base_url", "ai_model")
DEFAULTS = {
    "ai_provider": "ollama",
    "ai_base_url": "http://127.0.0.1:11434",
    "ai_model": "gemma4:latest",
}
TIMEOUT_SECONDS = 60

# 各文档类型的目标字段（提示词用；校验白名单）。金额字段统一 *_cents 整数分。
DOC_TYPES: dict[str, dict[str, Any]] = {
    "fuel_receipt": {
        "label": "加油小票",
        "fields": {"record_date": "date", "energy_time": "datetime",
                   "quantity": "number", "unit": "string", "amount": "money",
                   "odometer": "integer", "station": "string"},
        "hint": "能源类型固定为 fuel；数量单位为升",
    },
    "charging_order": {
        "label": "充电订单",
        "fields": {"energy_time": "datetime", "quantity": "number",
                   "unit": "string", "amount": "money", "odometer": "integer",
                   "station": "string"},
        "hint": "数量单位为 kWh",
    },
    "maintenance_order": {
        "label": "保养单",
        "fields": {"record_date": "date", "odometer": "integer", "item": "string",
                   "amount": "money", "shop": "string"},
        "hint": "item 为保养项目文字",
    },
    "repair_order": {
        "label": "维修单",
        "fields": {"repair_date": "date", "odometer": "integer", "item": "string",
                   "amount": "money", "shop": "string", "parts": "string"},
        "hint": "parts 为更换零部件文字描述，可空",
    },
    "insurance_policy": {
        "label": "保险单",
        "fields": {"company": "string", "coverage": "string", "policy_no": "string",
                   "start_date": "date", "end_date": "date", "amount": "money"},
        "hint": "coverage 为险种文字",
    },
    "inspection_cert": {
        "label": "年检凭证",
        "fields": {"inspect_date": "date", "result": "string", "next_date": "date"},
        "hint": "result 取 pass 或 fail",
    },
    "odometer_photo": {
        "label": "仪表盘/里程照片",
        "fields": {"record_date": "date", "odometer": "integer"},
        "hint": "odometer 为表显总里程整数",
    },
    "purchase_invoice": {
        "label": "购车发票/合同",
        "fields": {"purchase_date": "date", "amount": "money", "brand": "string",
                   "model": "string", "vin": "string"},
        "hint": "车辆品牌/车型/VIN 可空",
    },
    "component_package": {
        "label": "零部件包装",
        "fields": {"name": "string", "brand": "string", "model": "string"},
        "hint": "零部件名称/品牌/型号",
    },
    "maintenance_manual": {
        "label": "保养说明书",
        "fields": {"item": "string", "interval_days": "integer",
                   "interval_km": "integer"},
        "hint": "保养项目与厂家周期；周期识别不出留空",
    },
}

MONEY_FIELDS = {"amount"}
INT_FIELDS = {"odometer", "interval_days", "interval_km"}


def get_settings(conn: sqlite3.Connection) -> dict[str, str]:
    rows = conn.execute(
        "SELECT key, value FROM app_settings WHERE key IN (?, ?, ?)", SETTINGS_KEYS
    ).fetchall()
    cfg = dict(DEFAULTS)
    cfg.update({r["key"]: r["value"] for r in rows if r["value"]})
    return cfg


def build_prompt(doc_type: str) -> str:
    spec = DOC_TYPES[doc_type]
    field_lines = "\n".join(
        f'- "{k}" ({v})' for k, v in spec["fields"].items())
    return (
        "你是车辆单据信息提取器。从图片中提取信息，输出严格 JSON，不要输出任何其他文字。\n"
        f"单据类型：{spec['label']}。{spec['hint']}。\n"
        "规则：\n"
        "1. 只输出一个 JSON 对象，字段如下（识别不出的字段填 null，禁止编造）：\n"
        f"{field_lines}\n"
        '2. amount 为人民币金额，输出数值（如 350.50），不要带货币符号；\n'
        '3. 日期输出 YYYY-MM-DD，时间输出 YYYY-MM-DD HH:MM；\n'
        "4. 看不清或不确定的一律 null。"
    )


class AiError(Exception):
    """模型调用失败（连接/超时/解析）。批量识别中单图失败互不影响。"""


def recognize(image_path, doc_type: str, cfg: dict[str, str]) -> dict[str, Any]:
    """调用本地模型识别单张图片，返回规范化候选字段 dict。失败抛 AiError。"""
    if doc_type not in DOC_TYPES:
        raise AiError(f"unknown_doc_type: {doc_type}")
    if cfg.get("ai_provider", "ollama") != "ollama":
        raise AiError(f"unsupported_provider: {cfg.get('ai_provider')}")
    data = image_path.read_bytes()
    payload = {
        "model": cfg.get("ai_model", DEFAULTS["ai_model"]),
        "prompt": build_prompt(doc_type),
        "images": [base64.b64encode(data).decode("ascii")],
        "stream": False,
        "format": "json",
    }
    req = urllib.request.Request(
        cfg.get("ai_base_url", DEFAULTS["ai_base_url"]).rstrip("/") + "/api/generate",
        data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json"},
    )
    try:
        with urllib.request.urlopen(req, timeout=TIMEOUT_SECONDS) as resp:
            body = json.loads(resp.read().decode("utf-8"))
    except (urllib.error.URLError, TimeoutError, OSError) as e:
        raise AiError(f"connection: {e}") from e
    except json.JSONDecodeError as e:
        raise AiError(f"bad_response: {e}") from e
    raw = (body.get("response") or "").strip()
    try:
        parsed = json.loads(raw) if raw else {}
        if not isinstance(parsed, dict):
            raise ValueError("not_a_dict")
    except (json.JSONDecodeError, ValueError) as e:
        raise AiError(f"bad_json: {e}; raw={raw[:200]}") from e
    # raw 保留模型原始输出（可追溯），candidates 为规范化后的可编辑候选
    return {"raw": parsed, "candidates": normalize_candidates(doc_type, parsed)}


def _parse_money(v: Any):
    """金额归一整数分；无法解析返回 None（不猜）。"""
    if v is None or isinstance(v, bool):
        return None
    if isinstance(v, (int, float)):
        cents = round(v * 100)
        return cents if cents >= 0 else None
    s = str(v).strip().replace(",", "").replace("¥", "").replace("￥", "").replace("元", "")
    try:
        cents = round(float(s) * 100)
    except ValueError:
        return None
    return cents if cents >= 0 else None


def _parse_int(v: Any):
    if v is None or isinstance(v, bool):
        return None
    try:
        n = int(str(v).strip().replace(",", ""))
    except (ValueError, TypeError):
        return None
    return n if n >= 0 else None


def _parse_date(v: Any):
    from datetime import datetime as _dt
    if v is None:
        return None
    s = str(v).strip()[:19].replace("年", "-").replace("月", "-").replace("日", "")
    s = s.replace("/", "-").replace(".", "-")
    for fmt in ("%Y-%m-%d", "%Y-%m-%d %H:%M", "%Y-%m-%d %H:%M:%S", "%Y%m%d"):
        try:
            return _dt.strptime(s, fmt).strftime(
                "%Y-%m-%d %H:%M" if "H" in fmt else "%Y-%m-%d")
        except ValueError:
            continue
    return None


def normalize_candidates(doc_type: str, parsed: dict[str, Any]) -> dict[str, Any]:
    """白名单 + 类型归一：识别不出留空，无法解析丢弃。"""
    spec = DOC_TYPES[doc_type]
    out: dict[str, Any] = {}
    for field, kind in spec["fields"].items():
        v = parsed.get(field)
        if v is None:
            out[field] = None
            continue
        if field in MONEY_FIELDS or kind == "money":
            out[field] = _parse_money(v)
        elif field in INT_FIELDS or kind == "integer":
            out[field] = _parse_int(v)
        elif kind in ("date", "datetime"):
            out[field] = _parse_date(v)
        else:
            s = str(v).strip()
            out[field] = s if s else None
    return out
