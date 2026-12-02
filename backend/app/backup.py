"""备份与恢复（spec 二十）。

- 变更触发（自动备份）：db_session 提交后标记脏，后台线程 60s 去抖合并、
  15s 巡检；不阻塞请求路径，失败记录 last_error 供前端提示。
- 手动完整备份：SQLite backup API 快照（禁直拷写入中文件）+ 全部附件 +
  manifest（版本/兼容信息/逐文件 sha256/行数统计）打成一个 zip。
- 恢复五步验证：zip 完整性 -> manifest 版本兼容 -> 库 PRAGMA integrity_check
  -> 附件逐文件 sha256 -> 恢复前先做保护性备份；全程持 DB_LOCK 换库。
- 多版本保留：自动备份只保留最近 10 份，手动与保护性不清理。
"""
from __future__ import annotations

import hashlib
import json
import shutil
import sqlite3
import tempfile
import threading
import time
import zipfile
from datetime import datetime
from pathlib import Path

from fastapi import HTTPException

from . import db as dbmod
from .config import APP_VERSION

FORMAT_VERSION = 1
AUTO_DEBOUNCE_SECONDS = 60
AUTO_KEEP = 10
POLL_SECONDS = 15

_worker_started = False
_last_auto_at: float | None = None
_last_error: str | None = None


class BackupError(Exception):
    pass


def _now() -> str:
    return datetime.now().isoformat(timespec="seconds")


def _sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def _counts(conn: sqlite3.Connection) -> dict:
    out = {}
    for tbl in ("vehicles", "attachments", "transactions", "energy_records",
                "maintenance_records"):
        out[tbl] = conn.execute(
            f"SELECT COUNT(*) AS c FROM {tbl}").fetchone()[0]
    return out


def do_backup(paths: dict, kind: str = "manual") -> dict:
    """完整备份：库快照 + 附件 + manifest 打成单个 zip，记录事件。"""
    if kind not in ("manual", "auto", "protective"):
        raise BackupError(f"unknown_kind: {kind}")
    data_dir: Path = paths["data_dir"] if "data_dir" in paths else _data_dir(paths)
    backups_dir = data_dir / "backups"
    backups_dir.mkdir(parents=True, exist_ok=True)
    ts = datetime.now().strftime("%Y%m%d-%H%M%S-%f")  # 微秒防同秒撞名覆盖
    suffix = {"manual": "manual", "auto": "auto",
              "protective": "PROTECT"}[kind]
    zip_path = backups_dir / f"mygarage-{suffix}-{ts}.zip"

    db_file: Path = paths["database"] / "mygarage.db"
    attach_dir: Path = paths["attachments"]

    with tempfile.TemporaryDirectory() as tmp:
        tmp = Path(tmp)
        snap = tmp / "mygarage.db"
        # SQLite 安全备份 API：在线快照，不直拷写入中的文件
        src = sqlite3.connect(str(db_file))
        dst = sqlite3.connect(str(snap))
        try:
            src.backup(dst)
        finally:
            dst.close()
            src.close()

        files = [{"path": "database/mygarage.db",
                  "sha256": _sha256_file(snap),
                  "size": snap.stat().st_size}]
        attach_files = []
        if attach_dir.exists():
            for p in sorted(attach_dir.rglob("*")):
                if p.is_file():
                    rel = p.relative_to(attach_dir)
                    attach_files.append((p, f"attachments/{rel.as_posix()}"))
                    files.append({
                        "path": f"attachments/{rel.as_posix()}",
                        "sha256": _sha256_file(p),
                        "size": p.stat().st_size,
                    })

        counts = _counts(sqlite3.connect(str(snap)))
        manifest = {
            "format_version": FORMAT_VERSION,
            "app_version": APP_VERSION,
            "kind": kind,
            "created_at": _now(),
            "counts": counts,
            "files": files,
        }
        (tmp / "manifest.json").write_text(
            json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
        with zipfile.ZipFile(zip_path, "w", zipfile.ZIP_DEFLATED) as z:
            z.write(snap, "database/mygarage.db")
            for p, arc in attach_files:
                z.write(p, arc)
            z.write(tmp / "manifest.json", "manifest.json")

    _record_event(paths, kind, zip_path.name, "ok", None)
    return {"filename": zip_path.name, "created_at": manifest["created_at"],
            "kind": kind, "size": zip_path.stat().st_size, "counts": counts}


def _data_dir(paths: dict) -> Path:
    return Path(paths["database"]).parent


def _record_event(paths: dict, kind: str, filename: str,
                  status: str, note: str | None) -> None:
    with dbmod.db_session(paths) as conn:
        conn.execute(
            "INSERT INTO backup_events (id, kind, filename, status, note, "
            "created_at) VALUES (?,?,?,?,?,?)",
            (hashlib.sha256(f"{filename}-{time.time()}".encode()).hexdigest()[:32],
             kind, filename, status, note, _now()))


def _version_tuple(v: str) -> tuple:
    try:
        return tuple(int(x) for x in str(v).split("."))
    except ValueError:
        return (0,)


def verify_backup(zip_path: Path, extract_to: Path) -> dict:
    """恢复前五步验证，返回 manifest。任何一步失败抛 BackupError。"""
    if not zip_path.exists():
        raise BackupError("backup_not_found")
    if not zipfile.is_zipfile(zip_path):
        raise BackupError("not_a_zip")
    with zipfile.ZipFile(zip_path) as z:
        if z.testzip() is not None:
            raise BackupError("zip_corrupted")
        names = set(z.namelist())
        if "manifest.json" not in names or "database/mygarage.db" not in names:
            raise BackupError("missing_manifest_or_db")
        manifest = json.loads(z.read("manifest.json").decode("utf-8"))
        if manifest.get("format_version") != FORMAT_VERSION:
            raise BackupError("format_incompatible")
        if _version_tuple(manifest.get("app_version", "0")) > _version_tuple(APP_VERSION):
            raise BackupError("backup_from_newer_version")
        # 库完整性：解到暂存目录后跑 integrity_check
        z.extract("database/mygarage.db", extract_to)
        for name in names:
            if name.startswith("attachments/") and not name.endswith("/"):
                z.extract(name, extract_to)
    chk = sqlite3.connect(str(extract_to / "database" / "mygarage.db"))
    try:
        row = chk.execute("PRAGMA integrity_check").fetchone()
        if row is None or row[0] != "ok":
            raise BackupError(f"db_integrity: {row[0] if row else 'null'}")
    finally:
        chk.close()
    # 附件逐文件校验值（缺失或损坏即拒绝）
    for f in manifest.get("files", []):
        if not f["path"].startswith("attachments/"):
            continue
        p = extract_to / f["path"]
        if not p.exists():
            raise BackupError(f"attachment_missing: {f['path']}")
        if _sha256_file(p) != f["sha256"]:
            raise BackupError(f"attachment_corrupted: {f['path']}")
    return manifest


def restore_backup(paths: dict, filename: str) -> dict:
    """五步验证 + 保护性备份 + 持锁换库换附件目录。"""
    global _last_error
    data_dir = _data_dir(paths)
    zip_path = data_dir / "backups" / Path(filename).name
    with tempfile.TemporaryDirectory() as tmp, dbmod.DB_LOCK:
        tmp = Path(tmp)
        manifest = verify_backup(zip_path, tmp)  # 失败抛错，未动任何数据
        # 保护性备份当前数据（恢复前的安全网）
        protection = do_backup(paths, "protective")
        # 换库：checkpoint 截断 WAL 后整体替换
        conn = dbmod.connect(paths["database"] / "mygarage.db")
        try:
            conn.execute("PRAGMA wal_checkpoint(TRUNCATE)")
        finally:
            conn.close()
        for ext in ("-wal", "-shm"):
            p = paths["database"] / f"mygarage.db{ext}"
            if p.exists():
                p.unlink()
        shutil.copy2(tmp / "database" / "mygarage.db",
                     paths["database"] / "mygarage.db")
        # 换附件目录：整体替换
        attach_dir: Path = paths["attachments"]
        if attach_dir.exists():
            shutil.rmtree(attach_dir)
        staged = tmp / "attachments"
        if staged.exists():
            shutil.copytree(staged, attach_dir)
        else:
            attach_dir.mkdir(parents=True, exist_ok=True)
        _record_event(paths, "restore", zip_path.name, "ok",
                      f"protected_as={protection['filename']}")
        dbmod.clear_dirty()
        return {"restored_from": zip_path.name,
                "protected_as": protection["filename"],
                "counts": manifest.get("counts", {})}


def list_backups(paths: dict) -> dict:
    data_dir = _data_dir(paths)
    backups_dir = data_dir / "backups"
    items = []
    if backups_dir.exists():
        for p in sorted(backups_dir.glob("*.zip"), reverse=True):
            kind, created, counts, size = "manual", None, None, p.stat().st_size
            try:
                with zipfile.ZipFile(p) as z:
                    m = json.loads(z.read("manifest.json").decode("utf-8"))
                    kind, created, counts = m.get("kind", "manual"),                         m.get("created_at"), m.get("counts")
            except Exception:
                kind = "unknown"
            items.append({"filename": p.name, "kind": kind,
                          "created_at": created, "size": size, "counts": counts})
    return {"backups": items, "last_error": _last_error,
            "auto": {"last_run": _last_auto_at, "debounce": AUTO_DEBOUNCE_SECONDS}}


def _prune_auto(paths: dict) -> None:
    data_dir = _data_dir(paths)
    backups_dir = data_dir / "backups"
    if not backups_dir.exists():
        return
    autos = []
    for p in backups_dir.glob("mygarage-auto-*.zip"):
        try:
            with zipfile.ZipFile(p) as z:
                m = json.loads(z.read("manifest.json").decode("utf-8"))
            if m.get("kind") == "auto":
                autos.append((m.get("created_at", ""), p))
        except Exception:
            continue
    autos.sort(reverse=True)
    for _, p in autos[AUTO_KEEP:]:
        try:
            p.unlink()
        except OSError:
            pass


def start_auto_worker(paths: dict) -> None:
    """变更触发自动备份：15s 巡检，脏标记超过去抖窗即备份。仅 run.py 调用一次。"""
    global _worker_started
    if _worker_started:
        return
    _worker_started = True

    def loop():
        global _last_auto_at, _last_error
        while True:
            time.sleep(POLL_SECONDS)
            dirty = dbmod.get_dirty_at()
            if dirty is None:
                continue
            if time.time() - dirty < AUTO_DEBOUNCE_SECONDS:
                continue
            try:
                do_backup(paths, "auto")
                dbmod.clear_dirty()
                _last_auto_at = time.time()
                _last_error = None
                _prune_auto(paths)
            except Exception as e:  # 失败不中断服务，记录供前端提示
                _last_error = str(e)
                dbmod.clear_dirty()

    threading.Thread(target=loop, daemon=True, name="backup-worker").start()
