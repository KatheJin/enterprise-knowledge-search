"""Health probes and an opt-in, local-only search boundary."""

import json
import logging
from contextlib import asynccontextmanager
from time import perf_counter
from uuid import uuid4

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from sqlalchemy.exc import SQLAlchemyError

from eks.database import build_engine, check_ready
from eks.settings import Settings
from eks.web import WebProfile, check_request, install

logger = logging.getLogger("eks.requests")


def create_app(settings: Settings | None = None, *, web: WebProfile | None = None) -> FastAPI:
    config = settings or Settings()

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        engine = build_engine(config)
        app.state.engine = engine
        try:
            yield
        finally:
            engine.dispose()

    app = FastAPI(lifespan=lifespan, openapi_url=None, docs_url=None, redoc_url=None)

    @app.middleware("http")
    async def record_request(request: Request, call_next):
        request_id = uuid4().hex
        request.state.request_id = request_id
        start = perf_counter()
        try:
            rejected = (
                check_request(request, config.api_port, web.workspace is not None) if web else None
            )
            response = rejected or await call_next(request)
        except Exception:
            # Never forward an exception message, raw path, headers or query to logs.
            response = JSONResponse({"status": "error"}, status_code=500)
        response.headers["X-Request-ID"] = request_id
        response.headers["Cache-Control"] = "no-store"
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["Referrer-Policy"] = "no-referrer"
        response.headers["Content-Security-Policy"] = (
            "default-src 'none'; script-src 'self'; style-src 'self'; img-src 'self'; connect-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'self'"
        )
        route = request.scope.get("route")
        logger.info(
            json.dumps(
                {
                    "event": "http_request",
                    "request_id": request_id,
                    "route": getattr(route, "path", "unmatched"),
                    "status": response.status_code,
                    "duration_ms": round((perf_counter() - start) * 1000, 2),
                }
            )
        )
        return response

    @app.get("/health/live")
    async def live():
        return {"status": "live"}

    @app.get("/health/ready")
    def ready():
        try:
            check_ready(app.state.engine, config)
        except (SQLAlchemyError, RuntimeError, ValueError):
            return JSONResponse({"status": "not_ready"}, status_code=503)
        return {"status": "ready"}

    if web:
        install(app, config, web)
    return app
