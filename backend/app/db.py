"""SQLite 连接与事务管理。

WAL + busy_timeout + 外键约束，双进程共享数据库。注意 WAL 不解除单写者限制，
所有写入必须短事务。

热修复（12-02）：db_session 不再跨 yield 持 DB_LOCK——FastAPI 依赖的
__exit__ 被 anyio 调度到不同工作线程，RLock 跨线程 release 必崩
（RuntimeError: cannot release un-acquired lock）。并发安全由
WAL + busy_timeout(5s) 保证；备份一致性由 SQLite backup API 在线快照
+ 备份后附件数校验重试保证；恢复期间由 RESTORING 标志拒绝新请求
（避免写入正被换走的旧数据库文件）。
"""
from __future__ import annotations

import sqlite3
import threading

from fastapi import HTTPException
from contextlib import contextmanager

from . import migrations

_dirty_at: float | None = None
_restoring = threading.Event()
_gate_bypass = threading.local()  # 恢复流程内部调用放行（protective 备份/事件记录）
_conn_cond = threading.Condition()
_active_conns = 0


def active_connections() -> int:
    return _active_conns


_restore_lock = threading.Lock()


@contextmanager
def connection_drain(timeout: float = 30.0):
    """恢复流程专用：置位 RESTORING（与 db_session 入口原子互斥），
    等待在途连接排空。超时抛 HTTPException(409)，状态零改动。
    restore 之间互斥（审计修复）：第二个恢复请求直接 409，不排队。"""
    if not _restore_lock.acquire(blocking=False):
        raise HTTPException(status_code=409, detail={
            "code": "restore_in_progress",
            "message": "another restore is running"})
    try:
        with _conn_cond:
            _restoring.set()
            ok = _conn_cond.wait_for(lambda: _active_conns == 0, timeout=timeout)
            if not ok:
                _restoring.clear()
                raise HTTPException(status_code=409, detail={
                    "code": "drain_timeout",
                    "message": f"active connections did not drain in {timeout}s"})
        try:
            yield
        finally:
            with _conn_cond:
                _restoring.clear()
                _conn_cond.notify_all()
    finally:
        _restore_lock.release()


@contextmanager
def bypass_restore_gate():
    _gate_bypass.on = True
    try:
        yield
    finally:
        _gate_bypass.on = False


def mark_dirty() -> None:
    """写事务提交后调用：变更触发备份（spec 二十）。"""
    global _dirty_at
    import time
    _dirty_at = time.time()


def get_dirty_at():
    return _dirty_at


def clear_dirty() -> None:
    global _dirty_at
    _dirty_at = None


def set_restoring(on: bool) -> None:
    _restoring.set() if on else _restoring.clear()


def connect(db_file) -> sqlite3.Connection:
    conn = sqlite3.connect(str(db_file), timeout=5, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA foreign_keys=ON")
    conn.execute("PRAGMA busy_timeout=5000")
    return conn


def init_db(db_file) -> None:
    conn = connect(db_file)
    try:
        migrations.run(conn)
    finally:
        conn.close()


@contextmanager
def db_session(paths: dict, for_write: bool = False):
    """for_write=True 才标记脏（触发自动备份）；只读 GET 默认不脏。

    RESTORING 检查与计数 +1 在 _conn_cond 原子区内完成（竞态消除）；
    连接关闭时 -1 并唤醒恢复的排空等待。
    """
    global _active_conns
    if not getattr(_gate_bypass, "on", False):
        with _conn_cond:
            if _restoring.is_set():
                raise HTTPException(status_code=503, detail={
                    "code": "restoring",
                    "message": "restore in progress; retry in a moment"})
            _active_conns += 1
    conn = None
    try:
        # connect 移入 try（审计修复）：建连失败时 finally 仍执行，计数回补，
        # 否则 _active_conns 永久 +1，之后一切恢复请求永远 409 drain_timeout。
        conn = connect(paths["database"] / "mygarage.db")
        yield conn
        conn.commit()
        if for_write:
            mark_dirty()
    except Exception:
        if conn is not None:
            conn.rollback()
        raise
    finally:
        if conn is not None:
            conn.close()
        if not getattr(_gate_bypass, "on", False):
            with _conn_cond:
                _active_conns -= 1
                _conn_cond.notify_all()


def require_active(conn: sqlite3.Connection, vehicle_id: str) -> None:
    """追加式写入守卫：非 active 车辆拒绝新业务写入（spec 十三章）。"""
    row = conn.execute(
        "SELECT status FROM vehicles WHERE id = ?", (vehicle_id,)).fetchone()
    if row is None:
        raise HTTPException(status_code=404, detail={"code": "vehicle_not_found"})
    if row["status"] != "active":
        raise HTTPException(status_code=409, detail={"code": "vehicle_not_active"})
