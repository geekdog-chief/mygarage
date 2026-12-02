"""SQLite 连接与事务管理。

裁决书 C 项：WAL + busy_timeout + 外键约束，双进程（未来提醒服务）共享数据库。
注意 WAL 不解除单写者限制，所有写入必须短事务。
"""
from __future__ import annotations

import sqlite3
import threading

from fastapi import HTTPException
from contextlib import contextmanager

from . import migrations

# 全局序列化锁：正常请求零争用；恢复流程持锁换库期间阻断一切读写
DB_LOCK = threading.RLock()
_dirty_at: float | None = None


def mark_dirty() -> None:
    """写事务提交后由 db_session 调用：变更触发备份（spec 二十）。"""
    global _dirty_at
    import time
    _dirty_at = time.time()


def get_dirty_at():
    return _dirty_at


def clear_dirty() -> None:
    global _dirty_at
    _dirty_at = None


def connect(db_file) -> sqlite3.Connection:
    # check_same_thread=False：FastAPI 可能在线程池的不同工作线程中创建与关闭连接；
    # 连接为请求级私有，不存在跨线程并发共用，文件级并发由 WAL + busy_timeout 保障。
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
    """for_write=True 才标记脏（触发自动备份）；只读 GET 默认不脏（审计 P2-5）。"""
    with DB_LOCK:
        conn = connect(paths["database"] / "mygarage.db")
        try:
            yield conn
            conn.commit()
            if for_write:
                mark_dirty()
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()


def require_active(conn: sqlite3.Connection, vehicle_id: str) -> None:
    """追加式写入守卫：非 active 车辆拒绝新业务写入（spec 十三章）。"""
    row = conn.execute(
        "SELECT status FROM vehicles WHERE id = ?", (vehicle_id,)).fetchone()
    if row is None:
        raise HTTPException(status_code=404, detail={"code": "vehicle_not_found"})
    if row["status"] != "active":
        raise HTTPException(status_code=409, detail={"code": "vehicle_not_active"})
