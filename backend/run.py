"""My Garage 本地服务入口。仅监听 127.0.0.1。

用法：
    python run.py                 # 启动服务并自动打开浏览器
    set MYGARAGE_NO_BROWSER=1     # 不自动打开浏览器（Windows）
"""
from __future__ import annotations

import os
import sys

if getattr(sys, "frozen", False):
    # PyInstaller 无控制台模式下 stdout/stderr/stdin 为 None，
    # uvicorn 日志初始化会调用 isatty()，需以假流补齐（必须在 import uvicorn 之前）。
    class _NullStream:
        def isatty(self) -> bool:
            return False

        def write(self, *args) -> None:
            pass

        def flush(self) -> None:
            pass

    if sys.stdout is None:
        sys.stdout = _NullStream()  # type: ignore[assignment]
    if sys.stderr is None:
        sys.stderr = _NullStream()  # type: ignore[assignment]
    if sys.stdin is None:
        sys.stdin = _NullStream()  # type: ignore[assignment]

import threading
import webbrowser

import uvicorn

from app import auth, config
import atexit

from app import backup
from app.main import create_app


def main() -> None:
    paths = config.ensure_layout()
    try:
        auth.assert_binding_safe(paths, config.host())
    except RuntimeError as e:
        print(f"ERROR: {e}", file=sys.stderr)
        sys.exit(2)
    app = create_app(paths)
    backup.start_auto_worker(paths)
    atexit.register(backup.stop_auto_worker)
    url = f"http://127.0.0.1:{config.port()}"
    print(f"MyGarage {config.APP_VERSION}")
    print(f"data dir : {paths['root']}")
    print(f"database : {config.db_file(paths)}")
    print(f"listening: {url}")
    if config.host() != "127.0.0.1":
        print("WARNING: bound to non-loopback address; make sure an edit password is set.")
    print("press Ctrl+C to stop")
    if not os.environ.get("MYGARAGE_NO_BROWSER"):
        threading.Timer(1.0, lambda: webbrowser.open(url)).start()
    uvicorn.run(app, host=config.host(), port=config.port(), log_level="warning")


if __name__ == "__main__":
    main()
