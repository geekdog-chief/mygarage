"""SQLite 连接与事务管理。

裁决书 C 项：WAL + busy_timeout + 外键约束，双进程（未来提醒服务）共享数据库。
注意 WAL 不解除单写者限制，所有写入必须短事务。
"""
from __future__ import annotations

import sqlite3

from fastapi import HTTPException
from contextlib import contextmanager

from . import migrations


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
def db_session(paths: dict):
    conn = connect(paths["database"] / "mygarage.db")
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def require_active(conn: sqlite3.Connection, vehicle_id: str) -> None:
    """业务记录写端点守卫：非 active 车辆（sold/scrapped/removed）拒绝新增。

    spec 六章：出售或报废不改变历史，但车辆不能继续添加业务记录。
    GET 历史不受限，仅写端点调用本函数。
    """
    row = conn.execute(
        "SELECT status FROM vehicles WHERE id = ?", (vehicle_id,)).fetchone()
    if row is not None and row["status"] != "active":
        raise HTTPException(status_code=409,
                            detail={"code": "vehicle_not_active"})
