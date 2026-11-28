"""编辑授权。裁决式最小方案：

- 编辑密码以 PBKDF2 哈希存储在数据目录 config/edit_auth.json（不入库、不进 Git）。
- 未设置密码时：写操作放行（部署默认仅 127.0.0.1，公开暴露前必须先设密码）。
- 设置密码后：所有写 API 必须携带有效会话 Cookie（HttpOnly，HMAC 签名，7 天）。
- 安全边界在后端强制，前端隐藏按钮不构成安全隔离。
"""
from __future__ import annotations

import base64
import hashlib
import hmac
import json
import os
import secrets
import time
from pathlib import Path

from fastapi import HTTPException, Request

ITERATIONS = 120_000
TOKEN_TTL_SECONDS = 7 * 24 * 3600
COOKIE_NAME = "mg_session"


def _auth_file(paths: dict) -> Path:
    return paths["config"] / "edit_auth.json"


def _secret_file(paths: dict) -> Path:
    return paths["config"] / "secret.key"


def get_secret(paths: dict) -> bytes:
    f = _secret_file(paths)
    if f.exists():
        return f.read_bytes().strip()
    secret = os.urandom(32)
    f.write_bytes(secret.hex().encode())
    try:
        os.chmod(f, 0o600)
    except OSError:
        pass
    return secret.hex().encode()


def password_status(paths: dict) -> bool:
    return _auth_file(paths).exists()


def set_password(paths: dict, password: str) -> None:
    salt = secrets.token_hex(16)
    dk = hashlib.pbkdf2_hmac("sha256", password.encode(), salt.encode(), ITERATIONS)
    f = _auth_file(paths)
    f.write_text(json.dumps({"salt": salt, "hash": dk.hex(), "iterations": ITERATIONS}))
    try:
        os.chmod(f, 0o600)
    except OSError:
        pass


def verify_password(paths: dict, password: str) -> bool:
    f = _auth_file(paths)
    if not f.exists():
        return False
    data = json.loads(f.read_text())
    dk = hashlib.pbkdf2_hmac(
        "sha256", password.encode(), data["salt"].encode(), int(data["iterations"])
    )
    return hmac.compare_digest(dk.hex(), data["hash"])


def issue_token(paths: dict) -> str:
    payload = json.dumps({"exp": int(time.time()) + TOKEN_TTL_SECONDS}).encode()
    body = base64.urlsafe_b64encode(payload).decode().rstrip("=")
    sig = hmac.new(get_secret(paths), body.encode(), hashlib.sha256).hexdigest()
    return f"{body}.{sig}"


def verify_token(paths: dict, token: str | None) -> bool:
    if not token or "." not in token:
        return False
    body, sig = token.rsplit(".", 1)
    expect = hmac.new(get_secret(paths), body.encode(), hashlib.sha256).hexdigest()
    if not hmac.compare_digest(sig, expect):
        return False
    try:
        payload = json.loads(base64.urlsafe_b64decode(body + "=" * (-len(body) % 4)))
    except (ValueError, json.JSONDecodeError):
        return False
    return int(payload.get("exp", 0)) > int(time.time())


def require_write(request: Request) -> None:
    """FastAPI 依赖：写操作授权检查。未设密码时放行（默认仅本机部署）；
    已设密码则必须携带有效会话。安全边界在此，不由前端按钮承担。"""
    paths = request.app.state.paths
    if not password_status(paths):
        return
    if not verify_token(paths, request.cookies.get(COOKIE_NAME)):
        raise HTTPException(status_code=401, detail={"code": "unauthorized"})


def assert_binding_safe(paths, host: str) -> None:
    """启动前安全检查：非回环监听必须已设置编辑密码，否则拒绝启动。"""
    if host not in ("127.0.0.1", "::1", "localhost") and not password_status(paths):
        raise RuntimeError(
            "refusing to bind to non-loopback address without an edit password; "
            "run once on localhost and set a password via /api/auth/setup first"
        )
