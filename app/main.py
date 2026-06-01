from __future__ import annotations

import time
import uuid
from contextlib import asynccontextmanager
from typing import AsyncGenerator

from fastapi import FastAPI, Request, Response
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from prometheus_client import make_asgi_app

from app.database import init_db
from app.observability.metrics_exporter import setup_logging
from app.api import health, ingest, stores


setup_logging()


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncGenerator[None, None]:
    await init_db()
    yield


app = FastAPI(
    title="Store Intelligence System",
    description="AI-powered retail CCTV analytics — Purplle Tech Challenge 2026",
    version="1.0.0",
    lifespan=lifespan,
    docs_url="/docs",
    redoc_url="/redoc",
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.middleware("http")
async def log_requests(request: Request, call_next) -> Response:
    trace_id = str(uuid.uuid4())[:8]
    start = time.monotonic()
    response = await call_next(request)
    latency_ms = round((time.monotonic() - start) * 1000, 1)
    import logging
    logging.getLogger("store_intelligence.api").info(
        "Request",
        extra={
            "trace_id": trace_id,
            "endpoint": request.url.path,
            "method": request.method,
            "status_code": response.status_code,
            "latency_ms": latency_ms,
        },
    )
    return response


@app.exception_handler(Exception)
async def global_exception_handler(request: Request, exc: Exception) -> JSONResponse:
    import logging
    logging.getLogger("store_intelligence.api").error(
        "Unhandled exception", extra={"path": request.url.path, "error": str(exc)}
    )
    return JSONResponse(
        status_code=503,
        content={"error": "service_unavailable", "detail": "An internal error occurred"},
    )


# Register routers
app.include_router(health.router)
app.include_router(ingest.router)
app.include_router(stores.router)


# Prometheus metrics
app.mount("/metrics/prometheus", make_asgi_app())
