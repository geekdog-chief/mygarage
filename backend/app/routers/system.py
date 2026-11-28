"""系统信息。"""
from __future__ import annotations

from fastapi import APIRouter, Request

from ..db import connect
from ..config import db_file as db_path

from .. import config

router = APIRouter(prefix="/system", tags=["system"])


@router.get("/info")
def info(request: Request):
    dist = config.frontend_dist()
    paths = request.app.state.paths
    return {
        "app": config.APP_NAME,
        "version": config.APP_VERSION,
        "port": config.port(),
        "host": config.host(),
        "data_dir": str(paths["root"]),
        "db_file": str(paths["database"] / "mygarage.db"),
        "frontend": "bundled" if dist else "dev",
        "attachment_categories": list(config.ATTACHMENT_CATEGORIES),
        "power_types": list(config.POWER_TYPES),
        "vehicle_statuses": list(config.VEHICLE_STATUSES),
    }

@router.get("/check")
def db_check(request: Request):
    """SQLite 完整性检查（规格书 19 节）。返回 quick_check 结果。"""
    conn = connect(db_path(request.app.state.paths))
    try:
        result = conn.execute("PRAGMA quick_check").fetchone()[0]
        return {"ok": result == "ok", "result": result}
    finally:
        conn.close()
