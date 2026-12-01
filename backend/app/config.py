"""集中配置。所有路径与端口都可被环境变量覆盖，便于测试与打包。"""
from __future__ import annotations

import os
import sys
from pathlib import Path

APP_NAME = "MyGarage"
APP_VERSION = "0.1.0"
DEFAULT_PORT = 8790
MAX_ATTACHMENT_BYTES = 25 * 1024 * 1024  # 25MB

ATTACHMENT_CATEGORIES = (
    "vehicles", "invoices", "maintenance", "faults", "repairs", "accidents",
    "insurance", "inspection", "miscellaneous",
)

POWER_TYPES = ("gasoline", "diesel", "ev", "phev", "hybrid", "other")
VEHICLE_STATUSES = ("active", "sold", "scrapped", "removed")
DISPOSAL_STATUSES = ("sold", "scrapped")


def port() -> int:
    return int(os.environ.get("MYGARAGE_PORT", str(DEFAULT_PORT)))


def host() -> str:
    """监听地址。默认 127.0.0.1（完全离线）。
    显式设置 MYGARAGE_HOST=0.0.0.0 并设置编辑密码后才允许公开访问。"""
    return os.environ.get("MYGARAGE_HOST", "127.0.0.1")


def data_dir() -> Path:
    override = os.environ.get("MYGARAGE_DATA_DIR")
    if override:
        return Path(override)
    local_app_data = os.environ.get("LOCALAPPDATA")
    if local_app_data:
        base_dir = Path(local_app_data)
    else:
        base_dir = Path.home() / "AppData" / "Local"
    return base_dir / APP_NAME


def ensure_layout(base: Path | None = None) -> dict:
    root = base or data_dir()
    paths = {
        "root": root,
        "database": root / "database",
        "attachments": root / "attachments",
        "backups": root / "backups",
        "logs": root / "logs",
        "config": root / "config",
    }
    for key in ("database", "backups", "logs", "config"):
        paths[key].mkdir(parents=True, exist_ok=True)
    for cat in ATTACHMENT_CATEGORIES:
        (paths["attachments"] / cat).mkdir(parents=True, exist_ok=True)
    return paths


def db_file(paths: dict) -> Path:
    return paths["database"] / "mygarage.db"


def frontend_dist() -> Path | None:
    override = os.environ.get("MYGARAGE_DIST")
    candidates = []
    if override:
        candidates.append(Path(override))
    if getattr(sys, "frozen", False):
        candidates.append(Path(sys.executable).resolve().parent / "frontend" / "dist")
    else:
        candidates.extend(p / "frontend" / "dist" for p in Path(__file__).resolve().parents)
    for cand in candidates:
        if (cand / "index.html").exists():
            return cand
    return None
