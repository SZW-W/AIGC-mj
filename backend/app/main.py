from contextlib import asynccontextmanager

from fastapi import FastAPI, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles

from .config import settings
from .init_db import init_db
from .routers import (
    assets,
    audit,
    auth,
    canvas,
    export,
    generation,
    model_providers,
    media_generation,
    projects,
    scripts,
    storyboard,
    sync,
    timeline,
    usage,
    ws,
)
from .services import generation_service


@asynccontextmanager
async def lifespan(app: FastAPI):
    init_db()
    generation_service.start_workers()
    yield
    await generation_service.stop_workers()


app = FastAPI(
    title="AIGC 漫剧创作平台 API",
    version="1.0.0",
    description="流水线 + 智能画布双模式漫剧创作平台 MVP（P0）",
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=False,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.exception_handler(HTTPException)
async def http_exception_handler(request: Request, exc: HTTPException):
    detail = exc.detail
    if isinstance(detail, dict):
        payload = {
            "code": detail.get("code", "ERR_HTTP"),
            "message": detail.get("message", ""),
            "details": detail.get("details", {}),
        }
    else:
        payload = {"code": "ERR_HTTP", "message": str(detail), "details": {}}
    return JSONResponse(status_code=exc.status_code, content=payload)


@app.exception_handler(RequestValidationError)
async def validation_exception_handler(request: Request, exc: RequestValidationError):
    return JSONResponse(
        status_code=422,
        content={
            "code": "ERR_VALIDATION_FAILED",
            "message": "参数校验失败",
            "details": exc.errors(),
        },
    )


@app.exception_handler(Exception)
async def unhandled_exception_handler(request: Request, exc: Exception):
    return JSONResponse(
        status_code=500,
        content={"code": "ERR_INTERNAL", "message": f"服务器内部错误：{exc}", "details": {}},
    )


PREFIX = "/api/v1"
for router in (
    auth.router,
    projects.router,
    scripts.router,
    assets.router,
    storyboard.router,
    generation.router,
    canvas.router,
    timeline.router,
    sync.router,
    export.router,
    model_providers.router,
    media_generation.router,
    usage.router,
    audit.router,
):
    app.include_router(router, prefix=PREFIX)

app.include_router(ws.router)

app.mount("/files", StaticFiles(directory=str(settings.STORAGE_DIR)), name="files")


@app.get("/api/v1/health")
def health():
    return {"status": "ok", "service": "aigc-comic-drama", "version": "1.0.0"}


@app.get("/health")
def health_root():
    return {"status": "ok"}
