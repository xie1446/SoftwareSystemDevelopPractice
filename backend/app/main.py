# -*- coding: utf-8 -*-
"""FastAPI 入口。所有路由挂在 /api 下，统一错误体 {code,message,detail}。"""
from __future__ import annotations

import json
import sqlite3
import time

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from starlette.exceptions import HTTPException as StarletteHTTPException

from .api.routers import (catalog, data, experiments, exports, health, imports, meta,
                          results, runs, stats)
from .core.config import CORS_ORIGINS, ROOT
from .core.errors import AppError
from .core.logging import log

app = FastAPI(title="简化广州中考公办高中录取模拟系统", version="3.0.0",
              docs_url="/api/docs", openapi_url="/api/openapi.json")

app.add_middleware(CORSMiddleware, allow_origins=CORS_ORIGINS, allow_credentials=True,
                   allow_methods=["*"], allow_headers=["*"])


@app.middleware("http")
async def timing(request: Request, call_next):
    t0 = time.perf_counter()
    resp = await call_next(request)
    ms = (time.perf_counter() - t0) * 1000
    resp.headers["X-Elapsed-Ms"] = f"{ms:.1f}"
    log("http", f"{request.method} {request.url.path} {resp.status_code} {ms:.0f}ms")
    return resp


@app.exception_handler(AppError)
async def app_error(_: Request, exc: AppError):
    return JSONResponse(status_code=exc.status,
                        content={"code": exc.code, "message": exc.message, "detail": exc.detail})


@app.exception_handler(RequestValidationError)
async def validation_error(_: Request, exc: RequestValidationError):
    # Pydantic v2 的 ctx.error 可能是 ValueError，不能直接交给 JSONResponse；
    # 统一转成可序列化结构，否则 422 会二次抛 TypeError 变成 500。
    detail = json.loads(json.dumps(exc.errors(), default=str, ensure_ascii=False))
    return JSONResponse(status_code=422, content={
        "code": "E-VAL-001", "message": "请求参数校验失败", "detail": detail})


@app.exception_handler(StarletteHTTPException)
async def http_error(_: Request, exc: StarletteHTTPException):
    """框架层 404/405 等同样输出统一错误体 {code,message,detail}，并保留 Allow 等响应头。"""
    status = exc.status_code
    if status == 404:
        code, message = "E-NOT-FOUND", "接口不存在"
    elif status == 405:
        code, message = "E-VAL-001", "请求方法不允许"
    else:
        code, message = ("E-VAL-001" if 400 <= status < 500 else "E-INTERNAL"), str(exc.detail)
    return JSONResponse(status_code=status,
                        content={"code": code, "message": message, "detail": None},
                        headers=getattr(exc, "headers", None))


@app.exception_handler(sqlite3.Error)
async def sqlite_error(_: Request, exc: sqlite3.Error):
    """数据库异常统一脱敏：锁冲突 409、约束冲突 409，其余记录日志后返回 500。"""
    text = str(exc).lower()
    if isinstance(exc, sqlite3.OperationalError) and ("locked" in text or "busy" in text):
        log("error", f"SQLite busy: {exc}")
        return JSONResponse(status_code=409, content={
            "code": "E-DB-LOCKED", "message": "数据库忙，请稍后重试", "detail": None})
    if isinstance(exc, sqlite3.IntegrityError):
        log("error", f"SQLite integrity: {exc}")
        return JSONResponse(status_code=409, content={
            "code": "E-CONFLICT", "message": "数据写入冲突或违反约束", "detail": None})
    log("error", f"{type(exc).__name__}: {exc}")
    return JSONResponse(status_code=500, content={
        "code": "E-INTERNAL", "message": "服务内部错误，请查看服务端日志", "detail": None})


@app.exception_handler(Exception)
async def unhandled(_: Request, exc: Exception):
    log("error", f"{type(exc).__name__}: {exc}")
    return JSONResponse(status_code=500,
                        content={"code": "E-INTERNAL",
                                 "message": "服务内部错误，请查看服务端日志", "detail": None})


for r in (health.router, meta.router, catalog.router, imports.router, runs.router,
          results.router, stats.router, exports.router, experiments.router, data.router):
    app.include_router(r, prefix="/api")


_API_METHODS = ["GET", "POST", "PUT", "DELETE", "PATCH", "OPTIONS", "HEAD"]


@app.api_route("/api", methods=_API_METHODS, include_in_schema=False)
async def api_root_not_found():
    """无尾斜杠的 /api 同样按未匹配接口处理，避免落入 SPA 首页。"""
    return JSONResponse(status_code=404, content={
        "code": "E-NOT-FOUND", "message": "接口不存在", "detail": None})


@app.api_route("/api/{full_path:path}", methods=_API_METHODS, include_in_schema=False)
async def api_not_found(full_path: str):
    """未匹配的 /api 路由统一返回业务错误体；不依赖前端 dist 是否存在。"""
    return JSONResponse(status_code=404, content={
        "code": "E-NOT-FOUND", "message": "接口不存在", "detail": None})


# 一键启动：frontend/dist 存在时由后端同源托管，避免依赖本机 npm/PATH。
# 开发模式仍可用 Vite（/api 代理到 8000）；这里只挂静态产物，不改 API 路由。
_DIST = ROOT / "frontend" / "dist"
if (_DIST / "index.html").is_file():
    if (_DIST / "assets").is_dir():
        app.mount("/assets", StaticFiles(directory=str(_DIST / "assets")), name="assets")

    @app.get("/{full_path:path}", include_in_schema=False)
    async def spa(full_path: str):
        if full_path == "api" or full_path.startswith("api/"):
            return JSONResponse(status_code=404, content={
                "code": "E-NOT-FOUND", "message": "接口不存在", "detail": None})
        target = (_DIST / full_path).resolve()
        if full_path and target.is_file() and target.is_relative_to(_DIST.resolve()):
            return FileResponse(target)
        return FileResponse(_DIST / "index.html")