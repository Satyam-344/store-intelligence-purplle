from __future__ import annotations

import logging
import time
import uuid

import aiosqlite
from fastapi import APIRouter, Depends, Request

from app.database import get_db
from app.models import HealthResponse, StoreHealthStatus

router = APIRouter()
logger = logging.getLogger(__name__)

_STALE_THRESHOLD_SECS = 600  # 10 minutes


@router.get("/health", response_model=HealthResponse, tags=["system"])
async def health(
    request: Request,
    db: aiosqlite.Connection = Depends(get_db),
) -> HealthResponse:
    """
    Service health: DB connectivity, per-store last event timestamp,
    STALE_FEED warning if last event > 10 minutes ago.
    """
    trace_id = str(uuid.uuid4())[:8]
    start = time.monotonic()

    try:
        async with db.execute("SELECT 1") as cur:
            await cur.fetchone()
        db_status = "connected"
    except Exception:
        db_status = "error"

    # Per-store health
    store_statuses: list[StoreHealthStatus] = []
    try:
        async with db.execute(
            """SELECT store_id, MAX(timestamp_epoch) AS last_ts
               FROM events GROUP BY store_id"""
        ) as cur:
            rows = await cur.fetchall()

        now = time.time()
        for store_id, last_ts in rows:
            if last_ts is None:
                status = "NO_DATA"
                lag = None
            else:
                lag = now - float(last_ts)
                status = "STALE_FEED" if lag > _STALE_THRESHOLD_SECS else "OK"

            async with db.execute(
                "SELECT DISTINCT camera_id FROM events WHERE store_id=? ORDER BY camera_id",
                (store_id,),
            ) as cur2:
                cams = [r[0] for r in await cur2.fetchall()]

            from datetime import datetime
            last_event_ts = (
                datetime.utcfromtimestamp(float(last_ts)).strftime("%Y-%m-%dT%H:%M:%SZ")
                if last_ts else None
            )

            store_statuses.append(StoreHealthStatus(
                store_id=store_id,
                status=status,
                last_event_timestamp=last_event_ts,
                lag_seconds=round(lag, 1) if lag is not None else None,
                cameras_active=cams,
            ))
    except Exception as exc:
        logger.warning("Could not compute per-store health", extra={"error": str(exc)})

    # Overall pipeline status
    try:
        async with db.execute(
            "SELECT status FROM pipeline_runs ORDER BY id DESC LIMIT 1"
        ) as cur:
            row = await cur.fetchone()
        pipeline_status = row[0] if row else "pending"
    except Exception:
        pipeline_status = "unknown"

    overall = "ok" if db_status == "connected" else "degraded"

    latency_ms = round((time.monotonic() - start) * 1000, 1)
    logger.info(
        "Health check",
        extra={
            "trace_id": trace_id,
            "endpoint": "/health",
            "status_code": 200,
            "latency_ms": latency_ms,
            "overall": overall,
        },
    )
    return HealthResponse(status=overall, db=db_status, stores=store_statuses, pipeline=pipeline_status)
