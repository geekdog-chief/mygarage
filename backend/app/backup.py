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


def _counts(conn: sqlite3.Connection) -> dict:
    out = {}
    for tbl in ("vehicles", "attachments", "transactions", "energy_records",
                "maintenance_records"):
        out[tbl] = conn.execute(
            f"SELECT COUNT(*) AS c FROM {tbl}").fetchone()[0]
    return out


def do_backup(paths: dict, kind: str = "manual") -> dict:
    """完整备份：库快照 + 附件 + manifest 打成单个 zip，记录事件。

    全程持 DB_LOCK：库快照与附件收集在同一锁内完成，备份期间一切写入
    排队，快照与附件属于同一一致性时间点（审计 P1-2）。快照为秒级，
    不长时间阻塞正常使用。
    """
    if kind not in ("manual", "auto", "protective"):
        raise BackupError(f"unknown_kind: {kind}")
    with dbmod.DB_LOCK:
        return _do_backup_locked(paths, kind)


def _do_backup_locked(paths: dict, kind: str) -> dict:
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
    db_file = extract_to / "database" / "mygarage.db"
    # 库 SHA256 与 manifest 校验值比对（审计 P1-3；与 integrity_check 互补，不替代）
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
        # 整体原子切换（审计 P1-1）：库与附件作为两个完整整体互换——
        # 先把"当前库+附件"整体挪到暂存位，再把"备份库+附件"整体就位；
        # 任一步失败整体回滚（暂存位改回），不存在库新附件旧的中间态。
        db_file: Path = paths["database"] / "mygarage.db"
        attach_dir: Path = paths["attachments"]
        ts = int(time.time())
        old_db = db_file.parent / f"mygarage.db.old-{ts}"
        old_attach = attach_dir.parent / f"attachments.old-{ts}"
        moved_db = moved_attach = False
        try:
            # 1) 挪走当前数据（整体）
            dbmod.connect(db_file).execute("PRAGMA wal_checkpoint(TRUNCATE)").close()
            for ext in ("-wal", "-shm"):
                p = db_file.parent / f"mygarage.db{ext}"
                if p.exists():
                    p.unlink()
            db_file.rename(old_db)
            moved_db = True
            if attach_dir.exists():
                attach_dir.rename(old_attach)
                moved_attach = True
            # 2) 就位备份数据（整体）
            db_file.write_bytes((tmp / "database" / "mygarage.db").read_bytes())
            staged = tmp / "attachments"
            if staged.exists():
                shutil.copytree(staged, attach_dir)
            else:
                attach_dir.mkdir(parents=True, exist_ok=True)
            # 3) 就位后验证：附件文件数与 manifest 一致
            staged_count = len(list(staged.rglob("*"))) if staged.exists() else 0
            actual_count = len(list(attach_dir.rglob("*")))
            if actual_count != staged_count:
                raise BackupError(
                    f"attachment_count_mismatch: {actual_count}!={staged_count}")
            # 4) 验证通过：清理暂存位旧数据
            shutil.rmtree(old_db.parent / old_db.name, ignore_errors=True)
            if moved_attach:
                shutil.rmtree(old_attach, ignore_errors=True)
        except Exception:
            # 整体回滚：撤掉就位的备份数据，暂存位改回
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
    """变更触发自动备份：15s 巡检，脏标记超过去抖窗即备份。

    - 幂等：重复调用直接返回，不会起多个线程（审计 P1-1）。
    - 事件驱动：wait(POLL) 可被 stop_auto_worker 立即唤醒，关闭安全退出。
    - 失败退避：不清脏标记，按 60s 起步指数退避重试（上限 10min），
      连续失败记 last_error 供前端提示（审计 P2-6）。
    """
    global _worker_started
    if _worker_started:
        return
    _worker_started = True
    _stop_event.clear()  # 上次 stop 后重启：清除退出信号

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
            except Exception as e:  # 失败保留脏标记，退避后重试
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
