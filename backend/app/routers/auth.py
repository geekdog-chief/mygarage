"""授权 API。公开读取，写入需会话。"""
from __future__ import annotations

from fastapi import APIRouter, HTTPException, Request, Response
from pydantic import BaseModel, ConfigDict, Field

from .. import auth

router = APIRouter(prefix="/auth", tags=["auth"])


class PasswordIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    password: str = Field(min_length=6, max_length=128)


def _is_local(request: Request) -> bool:
    client = request.client
    if client is None:
        return True  # 测试环境
    return client.host in ("127.0.0.1", "::1", "localhost", "testclient")


def _issue(request: Request, response: Response) -> dict:
    token = auth.issue_token(request.app.state.paths)
    response.set_cookie(
        auth.COOKIE_NAME, token, max_age=auth.TOKEN_TTL_SECONDS,
        httponly=True, samesite="lax", path="/",
    )
    return {"ok": True}


@router.get("/status")
def status(request: Request):
    return {
        "password_set": auth.password_status(request.app.state.paths),
        "authenticated": auth.verify_token(
            request.app.state.paths, request.cookies.get(auth.COOKIE_NAME)
        ),
    }


@router.post("/setup")
def setup(body: PasswordIn, request: Request, response: Response):
    # 仅允许本机设置密码；公开暴露后此端点自动不可用
    if not _is_local(request):
        raise HTTPException(status_code=403, detail={"code": "local_only"})
    if auth.password_status(request.app.state.paths):
        raise HTTPException(status_code=409, detail={"code": "password_already_set"})
    auth.set_password(request.app.state.paths, body.password)
    return _issue(request, response)


@router.post("/login")
def login(body: PasswordIn, request: Request, response: Response):
    if not auth.verify_password(request.app.state.paths, body.password):
        raise HTTPException(status_code=401, detail={"code": "wrong_password"})
    return _issue(request, response)


@router.post("/logout")
def logout(response: Response):
    response.delete_cookie(auth.COOKIE_NAME, path="/")
    return {"ok": True}
