"""备份与恢复（spec 二十 + 三轮审计整改 + 12-02 热修复）。

热修复要点（db.py 同改）：
- db_session 不再跨 yield 持锁：anyio 把 FastAPI 依赖的 __exit__ 调度到
  不同工作线程，RLock 跨线程 release 必崩（用户实测触发）。并发安全由
  WAL + busy_timeout(5s) 保证。
- 恢复互斥改用 RESTORING 标志：恢复期间新请求 503，避免写入正被换走的
  旧数据库文件。
- 备份一致性：SQLite backup API 在线快照 + 打包后附件数比对，
  不一致重试一次，仍不一致报 attachment_drift 提示——不阻塞任何请求。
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
RETRY_INITIAL = 60
RETRY_MAX = 600

_worker_started = False
_stop_event = threading.Event()
_last_auto_at: float | None = None
_last_error: str | None = None
_fail_count: int = 0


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


def _data_dir(paths: dict) -> Path:
    return Path(paths["database"]).parent


def _counts(conn: sqlite3.Connection) -> dict:
    out = {}
    for tbl in ("vehicles", "attachments", "transactions", "energy_records",
                "maintenance_records"):
        out[tbl] = conn.execute(
            f"SELECT COUNT(*) AS c FROM {tbl}").fetchone()[0]
    return out


def _record_event(paths: dict, kind: str, filename: str,
                  status: str, note: str | None) -> None:
    with dbmod.db_session(paths) as conn:
        conn.execute(
            "INSERT INTO backup_events (id, kind, filename, status, note, "
            "created_at) VALUES (?,?,?,?,?,?)",
            (hashlib.sha256(f"{filename}-{time.time()}".encode()).hexdigest()[:32],
             kind, filename, status, note, _now()))


def do_backup(paths: dict, kind: str = "manual", check_drift: bool = True) -> dict:
    """完整备份：库快照 + 附件 + manifest 打成单个 zip，记录事件。

    一致性：backup API 在线快照；附件打包后比对库附件数，漂移则重试一次。
    """
    if kind not in ("manual", "auto", "protective"):
        raise BackupError(f"unknown_kind: {kind}")
    interval_warnings = _interval_check(paths)
    if interval_warnings:
        global _last_error
        _last_error = f"since last backup: {'; '.join(interval_warnings[:5])}"
    manifest = _do_backup(paths, kind)
    if not check_drift:
        return manifest  # 恢复内的保护性备份：场景本就容忍库/盘不一致
    for _attempt in range(2):
        issues = _content_check(paths, manifest)
        if not issues:
            return manifest
        manifest = _do_backup(paths, kind)
    raise BackupError(f"attachment_drift: {'; '.join(issues[:3])}")


def _content_check(paths: dict, manifest: dict) -> list[str]:
    """全量内容校验（非抽样）：磁盘当前附件逐一重算 sha256，
    与 zip manifest 比对；同时比对库附件行数。返回问题列表（空=一致）。"""
    issues: list[str] = []
    with dbmod.db_session(paths) as conn:
        n_db = conn.execute("SELECT COUNT(*) FROM attachments").fetchone()[0]
    zip_files = {f["path"]: f for f in manifest["files"]
                 if f["path"].startswith("attachments/")}
    disk_files = {}
    attach_dir: Path = paths["attachments"]
    if attach_dir.exists():
        for p in attach_dir.rglob("*"):
            if p.is_file():
                rel = f"attachments/{p.relative_to(attach_dir).as_posix()}"
                disk_files[rel] = p
    if n_db != len(disk_files):
        issues.append(f"count db={n_db} disk={len(disk_files)}")
    for rel, f in zip_files.items():
        p = disk_files.get(rel)
        if p is None:
            issues.append(f"missing: {rel}")
        elif _sha256_file(p) != f["sha256"]:
            issues.append(f"content: {rel}")
    for rel in disk_files:
        if rel not in zip_files:
            issues.append(f"new: {rel}")
    return issues


def _do_backup(paths: dict, kind: str) -> dict:
    data_dir = _data_dir(paths)
    backups_dir = data_dir / "backups"
    backups_dir.mkdir(parents=True, exist_ok=True)
    ts = datetime.now().strftime("%Y%m%d-%H%M%S-%f")  # 微秒防同秒撞名
    suffix = {"manual": "manual", "auto": "auto",
              "protective": "PROTECT"}[kind]
    zip_path = backups_dir / f"mygarage-{suffix}-{ts}.zip"
    db_file: Path = paths["database"] / "mygarage.db"
    attach_dir: Path = paths["attachments"]

    with tempfile.TemporaryDirectory() as tmp:
        tmp = Path(tmp)
        snap = tmp / "mygarage.db"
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

        snap_conn = sqlite3.connect(str(snap))
        try:
            counts = _counts(snap_conn)
        finally:
            snap_conn.close()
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
    manifest["filename"] = zip_path.name
    manifest["size"] = zip_path.stat().st_size
    if kind in ("manual", "auto"):
        try:
            _manifest_path(paths).write_text(
                json.dumps(manifest, ensure_ascii=False), encoding="utf-8")
        except OSError:
            pass
    return manifest



def _manifest_path(paths: dict) -> Path:
    return _data_dir(paths) / "last_backup_manifest.json"


def _interval_check(paths: dict) -> list[str]:
    """备份间隔期检测：磁盘当前附件 vs 上次备份 manifest 全量 sha256 比对。
    发现两次备份之间被修改/新增/删除的附件（信息性警告，不阻断备份）。"""
    mp = _manifest_path(paths)
    if not mp.exists():
        return []
    try:
        last = json.loads(mp.read_text(encoding="utf-8"))
    except Exception:
        return []
    last_files = {f["path"]: f["sha256"] for f in last.get("files", [])
                  if f["path"].startswith("attachments/")}
    attach_dir: Path = paths["attachments"]
    disk_files = {}
    if attach_dir.exists():
        for p in attach_dir.rglob("*"):
            if p.is_file():
                disk_files[f"attachments/{p.relative_to(attach_dir).as_posix()}"] = p
    issues = []
    for rel, h in last_files.items():
        p = disk_files.get(rel)
        if p is None:
            issues.append(f"deleted: {rel}")
        elif _sha256_file(p) != h:
            issues.append(f"modified: {rel}")
    for rel in disk_files:
        if rel not in last_files:
            issues.append(f"added: {rel}")
    return issues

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
        z.extract("database/mygarage.db", extract_to)
        for name in names:
            if name.startswith("attachments/") and not name.endswith("/"):
                z.extract(name, extract_to)
    db_file = extract_to / "database" / "mygarage.db"
    db_manifest = next((f for f in manifest.get("files", [])
                        if f["path"] == "database/mygarage.db"), None)
    if db_manifest is None:
        raise BackupError("missing_db_manifest_entry")
    if _sha256_file(db_file) != db_manifest["sha256"]:
        raise BackupError("db_sha256_mismatch")
    chk = sqlite3.connect(str(db_file))
    try:
        row = chk.execute("PRAGMA integrity_check").fetchone()
        if row is None or row[0] != "ok":
            raise BackupError(f"db_integrity: {row[0] if row else 'null'}")
    finally:
        chk.close()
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
    """五步验证 + 保护性备份 + 整体原子切换。

    进入 connection_drain：置位 RESTORING（与 db_session 入口原子互斥）
    并等待全部在途连接关闭（fd 释放后才 rename，Windows 不被阻塞；
    POSIX 无活连接写旧 inode）。超时 409，状态零改动。
    """
    data_dir = _data_dir(paths)
    zip_path = data_dir / "backups" / Path(filename).name
    with dbmod.connection_drain():
        with dbmod.bypass_restore_gate(), tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            manifest = verify_backup(zip_path, tmp)
            protection = do_backup(paths, "protective", check_drift=False)
            db_file: Path = paths["database"] / "mygarage.db"
            attach_dir: Path = paths["attachments"]
            ts = int(time.time())
            old_db = db_file.parent / f"mygarage.db.old-{ts}"
            old_attach = attach_dir.parent / f"attachments.old-{ts}"
            moved_db = moved_attach = False
            try:
                conn = dbmod.connect(db_file)
                try:
                    conn.execute("PRAGMA wal_checkpoint(TRUNCATE)")
                finally:
                    conn.close()
                for ext in ("-wal", "-shm"):
                    p = db_file.parent / f"mygarage.db{ext}"
                    if p.exists():
                        p.unlink()
                db_file.rename(old_db)
                moved_db = True
                if attach_dir.exists():
                    attach_dir.rename(old_attach)
                    moved_attach = True
                db_file.write_bytes((tmp / "database" / "mygarage.db").read_bytes())
                staged = tmp / "attachments"
                if staged.exists():
                    shutil.copytree(staged, attach_dir)
                else:
                    attach_dir.mkdir(parents=True, exist_ok=True)
                staged_count = len(list(staged.rglob("*"))) if staged.exists() else 0
                actual_count = len(list(attach_dir.rglob("*")))
                if actual_count != staged_count:
                    raise BackupError(
                        f"attachment_count_mismatch: {actual_count}!={staged_count}")
                old_db.unlink(missing_ok=True)
                if moved_attach:
                    shutil.rmtree(old_attach, ignore_errors=True)
            except Exception:
                if db_file.exists():
                    db_file.unlink()
                if attach_dir.exists():
                    shutil.rmtree(attach_dir, ignore_errors=True)
                if moved_db:
                    old_db.rename(db_file)
                if moved_attach:
                    old_attach.rename(attach_dir)
                raise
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
                    kind, created, counts = m.get("kind", "manual"), \
                        m.get("created_at"), m.get("counts")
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
    """变更触发自动备份：幂等单例 + 事件驱动可停 + 失败指数退避重试。"""
    global _worker_started
    if _worker_started:
        return
    _worker_started = True
    _stop_event.clear()

    def loop():
        global _last_auto_at, _last_error, _fail_count
        backoff = RETRY_INITIAL
        while not _stop_event.wait(POLL_SECONDS):
            dirty = dbmod.get_dirty_at()
            if dirty is None:
                backoff = RETRY_INITIAL
                continue
            if time.time() - dirty < AUTO_DEBOUNCE_SECONDS:
                continue
            try:
                do_backup(paths, "auto")
                dbmod.clear_dirty()
                _last_auto_at = time.time()
                _last_error = None
                _fail_count = 0
                backoff = RETRY_INITIAL
                _prune_auto(paths)
            except Exception as e:
                _fail_count += 1
                _last_error = f"attempt#{_fail_count}: {e}"
                _stop_event.wait(min(backoff, RETRY_MAX))
                backoff = min(backoff * 2, RETRY_MAX)

    threading.Thread(target=loop, daemon=True, name="backup-worker").start()


def stop_auto_worker() -> None:
    """请求备份线程退出并允许再次启动（atexit 注册；测试 tearDown 调用）。"""
    global _worker_started
    _stop_event.set()
    _worker_started = False


def worker_running() -> bool:
    return any(t.name == "backup-worker" and t.is_alive()
               for t in threading.enumerate())
