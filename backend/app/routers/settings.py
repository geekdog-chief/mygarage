"""应用设置。裁决 G 项：全局键值，第一版语言设置 + 为后续提醒提前天数预留的键位。"""
from __future__ import annotations

import sqlite3
from datetime import datetime

from fastapi import APIRouter, Depends, Request

from ..auth import require_write
from ..db import db_session
from ..schemas import SettingsIn

router = APIRouter(prefix="/settings", tags=["settings"])

DEFAULTS = {
    "language": "zh",
    "maintenance_reminder_days": "30",
    "insurance_reminder_days": "30",
    "inspection_reminder_days": "30",
    "fault_reminder_days": "30",
    "ai_provider": "ollama",
    "ai_base_url": "http://127.0.0.1:11434",
    "ai_model": "gemma4:latest",
    "depreciation_months": "120",
}


def get_db(request: Request):
    with db_session(request.app.state.paths, for_write=True) as conn:
        yield conn


def _all_settings(conn: sqlite3.Connection) -> dict:
    rows = conn.execute("SELECT key, value FROM app_settings").fetchall()
    return {r["key"]: r["value"] for r in rows}


def seed_defaults(conn: sqlite3.Connection) -> None:
    now = datetime.now().isoformat(timespec="seconds")
    for key, value in DEFAULTS.items():
        conn.execute(
            "INSERT OR IGNORE INTO app_settings (key, value, updated_at) VALUES (?,?,?)",
            (key, value, now),
        )


@router.get("")
def get_settings(conn: sqlite3.Connection = Depends(get_db)):
    return _all_settings(conn)


@router.put("")
def update_settings(body: SettingsIn, _w=Depends(require_write),
                    conn: sqlite3.Connection = Depends(get_db)):
    now = datetime.now().isoformat(timespec="seconds")
    conn.execute(
        "INSERT INTO app_settings (key, value, updated_at) VALUES ('language', ?, ?) "
        "ON CONFLICT(key) DO UPDATE SET value = excluded.value, "
        "updated_at = excluded.updated_at",
        (body.language, now),
    )
    return _all_settings(conn)
