"""FastAPI 应用工厂。静态托管前端 dist（若已构建），否则提示开发模式。"""
from __future__ import annotations

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from starlette.exceptions import HTTPException as StarletteHTTPException
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from . import config
from .db import db_session, init_db
from .routers import accidents as accidents_router
from .routers import ai as ai_router
from .routers import backup as backup_router
from .routers import valuation as valuation_router
from .routers import attachments, auth as auth_router
from .routers import energy as energy_router
from .routers import inspection as inspection_router
from .routers import insurance as insurance_router
from .routers import components as components_router
from .routers import disposal as disposal_router
from .routers import faults as faults_router
from .routers import maintenance as maintenance_router
from .routers import odometer as odometer_router
from .routers import overview as overview_router
from .routers import reminders as reminders_router
from .routers import repairs as repairs_router
from .routers import rules as rules_router
from .routers import settings as settings_router
from .routers import system as system_router
from .routers import transactions as transactions_router
from .routers import vehicles


def _error(status: int, code: str, **extra) -> JSONResponse:
    payload = {"error": {"code": code}}
    payload["error"].update(extra)
    return JSONResponse(status_code=status, content=payload)


def create_app(paths: dict | None = None) -> FastAPI:
    paths = paths or config.ensure_layout()
    init_db(config.db_file(paths))
    with db_session(paths) as conn:
        settings_router.seed_defaults(conn)

    dist = config.frontend_dist()
    app = FastAPI(
        title=config.APP_NAME,
        version=config.APP_VERSION,
        docs_url="/api/docs",
        openapi_url="/api/openapi.json",
    )
    app.state.paths = paths
    app.state.dist = dist

    @app.exception_handler(StarletteHTTPException)
    async def http_exc_handler(request: Request, exc: StarletteHTTPException):
        detail = exc.detail if isinstance(exc.detail, dict) else {"message": str(exc.detail)}
        code = detail.get("code", "http_error")
        payload = {"error": {"code": code}}
        for k, v in detail.items():
            if k != "code":
                payload["error"][k] = v
        return JSONResponse(status_code=exc.status_code, content=payload)

    @app.exception_handler(RequestValidationError)
    async def validation_handler(request: Request, exc: RequestValidationError):
        fields: dict[str, str] = {}
        for e in exc.errors():
            loc = [str(x) for x in e.get("loc", [])]
            if loc and loc[0] == "body":
                loc = loc[1:]
            key = ".".join(loc) or "body"
            fields[key] = e.get("msg", "invalid")
        return _error(422, "validation_error", fields=fields)

    app.include_router(auth_router.router, prefix="/api")
    app.include_router(system_router.router, prefix="/api")
    app.include_router(transactions_router.router, prefix="/api")
    app.include_router(vehicles.router, prefix="/api")
    app.include_router(attachments.router, prefix="/api")
    app.include_router(ai_router.router, prefix="/api")
    app.include_router(backup_router.router, prefix="/api")
    app.include_router(valuation_router.router, prefix="/api")
    app.include_router(settings_router.router, prefix="/api")
    app.include_router(odometer_router.router, prefix="/api")
    app.include_router(rules_router.router, prefix="/api")
    app.include_router(reminders_router.router, prefix="/api")
    app.include_router(overview_router.router, prefix="/api")
    app.include_router(maintenance_router.router, prefix="/api")
    app.include_router(faults_router.router, prefix="/api")
    app.include_router(repairs_router.router, prefix="/api")
    app.include_router(components_router.router, prefix="/api")
    app.include_router(energy_router.router, prefix="/api")
    app.include_router(insurance_router.router, prefix="/api")
    app.include_router(inspection_router.router, prefix="/api")
    app.include_router(accidents_router.router, prefix="/api")
    app.include_router(disposal_router.router, prefix="/api")

    if dist is not None:
        assets = dist / "assets"
        if assets.exists():
            app.mount("/assets", StaticFiles(directory=str(assets)), name="assets")

        @app.get("/", include_in_schema=False)
        def index():
            return FileResponse(str(dist / "index.html"))

        @app.get("/{full_path:path}", include_in_schema=False)
        def spa(full_path: str):
            if full_path.startswith("api/"):
                return _error(404, "not_found")
            from fastapi.responses import FileResponse
            return FileResponse(str(dist / "index.html"))
    else:
        @app.get("/", include_in_schema=False)
        def no_dist():
            return _error(
                503, "frontend_not_built",
                message="frontend/dist not found; run 'npm run dev' in frontend/ "
                        "(vite proxies /api to 127.0.0.1:8790) or build it.",
            )

    return app
