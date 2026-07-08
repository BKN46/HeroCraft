from __future__ import annotations

import logging
import time
import uuid
from contextlib import asynccontextmanager

from fastapi import FastAPI, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from sqlalchemy.exc import TimeoutError as SQLAlchemyTimeoutError

from .config import settings
from .db import Base, engine, session_scope
from .routers import admin, auth, battles, craft, daily_contest, loadouts, objects, plaza, redemption, social, wallet, wishing_lamp
from .services.bootstrap import bootstrap_database
from .services.craft import load_recipe_cache
from .services.metrics import increment, observe
from .services.runtime_logging import configure_logging, log_event, log_exception_event, sanitize_for_log
from .services.llm_usage import reset_current_request_id, set_current_request_id
from .services.seasons import ensure_current_season, refresh_leaderboard
from .services.tasks import create_task_manager
from .services.battle import RANKED_BACKGROUNDS


def create_app() -> FastAPI:
    configure_logging()

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        task_manager = create_task_manager() if settings.background_tasks_enabled else None
        Base.metadata.create_all(bind=engine)
        with session_scope() as db:
            bootstrap_database(db)
            ensure_current_season(db)
            for mode in ("solo", "team"):
                for background_pool in RANKED_BACKGROUNDS:
                    refresh_leaderboard(db, mode, background_pool)
            load_recipe_cache(db)
        if task_manager is not None:
            task_manager.start()
            app.state.task_manager = task_manager
        try:
            yield
        finally:
            if task_manager is not None:
                await task_manager.stop()

    app = FastAPI(title=settings.app_name, version="0.1.0", lifespan=lifespan)
    app.add_middleware(
        CORSMiddleware,
        allow_origins=list(settings.cors_origins),
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    @app.middleware("http")
    async def metrics_middleware(request: Request, call_next):
        start = time.perf_counter()
        request_id = request.headers.get("x-request-id") or uuid.uuid4().hex
        request.state.request_id = request_id
        request_token = set_current_request_id(request_id)
        increment("http.requests")
        try:
            response = await call_next(request)
        except Exception as exc:
            increment("http.exceptions")
            duration_ms = int((time.perf_counter() - start) * 1000)
            observe("http.request_ms", duration_ms)
            request.state.exception_logged = True
            log_exception_event(
                "api.request_failed",
                exc,
                request_id=request_id,
                method=request.method,
                path=request.url.path,
                query_params=dict(request.query_params),
                duration_ms=duration_ms,
                client_host=request.client.host if request.client else None,
            )
            raise
        finally:
            reset_current_request_id(request_token)
        increment(f"http.status.{response.status_code // 100}xx")
        if response.status_code >= 500:
            increment("http.errors")
        duration_ms = int((time.perf_counter() - start) * 1000)
        observe("http.request_ms", duration_ms)
        log_event(
            logging.INFO,
            "api.request",
            request_id=request_id,
            method=request.method,
            path=request.url.path,
            status_code=response.status_code,
            duration_ms=duration_ms,
            client_host=request.client.host if request.client else None,
        )
        response.headers["x-request-id"] = request_id
        return response

    @app.exception_handler(HTTPException)
    async def http_exception_handler(request: Request, exc: HTTPException) -> JSONResponse:
        request_id = getattr(request.state, "request_id", None)
        if exc.status_code >= 500:
            log_event(
                logging.ERROR,
                "api.http_error",
                request_id=request_id,
                method=request.method,
                path=request.url.path,
                status_code=exc.status_code,
                detail=exc.detail,
                client_host=request.client.host if request.client else None,
            )
        return JSONResponse(
            status_code=exc.status_code,
            content={
                "error": f"http_{exc.status_code}",
                "detail": sanitize_for_log(exc.detail),
            },
            headers=exc.headers,
        )

    @app.exception_handler(RequestValidationError)
    async def validation_exception_handler(request: Request, exc: RequestValidationError) -> JSONResponse:
        field_errors = []
        for error in exc.errors():
            clean_error = {key: value for key, value in error.items() if key != "input"}
            field_errors.append(sanitize_for_log(clean_error))
        log_event(
            logging.WARNING,
            "api.validation_error",
            request_id=getattr(request.state, "request_id", None),
            method=request.method,
            path=request.url.path,
            fields=field_errors,
            client_host=request.client.host if request.client else None,
        )
        return JSONResponse(
            status_code=422,
            content={
                "error": "validation_error",
                "detail": "请求参数无效",
                "fields": field_errors,
            },
        )

    @app.exception_handler(Exception)
    async def unhandled_exception_handler(request: Request, exc: Exception) -> JSONResponse:
        if not getattr(request.state, "exception_logged", False):
            log_exception_event(
                "api.unhandled_exception",
                exc,
                request_id=getattr(request.state, "request_id", None),
                method=request.method,
                path=request.url.path,
                query_params=dict(request.query_params),
                client_host=request.client.host if request.client else None,
            )
        if isinstance(exc, SQLAlchemyTimeoutError):
            return JSONResponse(status_code=503, content={"error": "db_pool_timeout", "detail": "服务繁忙，请稍后重试"})
        return JSONResponse(status_code=500, content={"error": "internal_error", "detail": "服务器内部错误"})

    @app.get("/health")
    def health() -> dict[str, str | bool]:
        return {"status": "ok", "llm_mock": settings.llm_mock}

    app.include_router(auth.router, prefix="/api")
    app.include_router(objects.router, prefix="/api")
    app.include_router(craft.router, prefix="/api")
    app.include_router(loadouts.router, prefix="/api")
    app.include_router(battles.router, prefix="/api")
    app.include_router(daily_contest.router, prefix="/api")
    app.include_router(plaza.router, prefix="/api")
    app.include_router(social.router, prefix="/api")
    app.include_router(redemption.router, prefix="/api")
    app.include_router(wallet.router, prefix="/api")
    app.include_router(wishing_lamp.router, prefix="/api")
    app.include_router(admin.router, prefix="/api")
    return app


app = create_app()
