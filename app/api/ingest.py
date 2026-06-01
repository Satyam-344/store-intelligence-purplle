from __future__ import annotations

import logging
import time
import uuid
from datetime import datetime, timezone

import aiosqlite
from fastapi import APIRouter, Depends, Request, Response

from app.database import get_db
from app.models import IngestRequest, IngestResult, StoreEvent

router = APIRouter()
logger = logging.getLogger(__name__)

_VALID_EVENT_TYPES = {
    "ENTRY", "EXIT", "ZONE_ENTER", "ZONE_EXIT", "ZONE_DWELL",
    "BILLING_QUEUE_JOIN", "BILLING_QUEUE_ABANDON", "REENTRY",
}


@router.post("/events/ingest", response_model=IngestResult, tags=["ingest"])
async def ingest_events(
    request: Request,
    payload: IngestRequest,
    response: Response,
    db: aiosqlite.Connection = Depends(get_db),
) -> IngestResult:
    """
    Ingest a batch of structured detection events.

    - Idempotent: duplicate event_ids are silently skipped (not re-counted)
    - Partial success: malformed events are rejected with structured errors
    - Up to 500 events per call
    """
    trace_id = str(uuid.uuid4())[:8]
    start = time.monotonic()

    accepted = 0
    rejected = 0
    duplicate = 0
    errors: list[dict] = []

    rows: list[tuple] = []
    for evt in payload.events:
        err = _validate(evt)
        if err:
            rejected += 1
            errors.append({"event_id": evt.event_id, "error": err})
            continue
        try:
            ts_epoch = _iso_to_epoch(evt.timestamp)
        except ValueError:
            rejected += 1
            errors.append({"event_id": evt.event_id, "error": "invalid timestamp format"})
            continue

        rows.append((
            evt.event_id,
            evt.store_id,
            evt.camera_id,
            evt.visitor_id,
            evt.event_type,
            evt.timestamp,
            ts_epoch,
            evt.zone_id,
            evt.dwell_ms,
            int(evt.is_staff),
            evt.confidence,
            evt.metadata.queue_depth,
            evt.metadata.sku_zone,
            evt.metadata.session_seq,
        ))

    if rows:
        for row in rows:
            try:
                prev_changes = db.total_changes
                await db.execute(
                    """INSERT OR IGNORE INTO events
                       (event_id, store_id, camera_id, visitor_id, event_type,
                        timestamp, timestamp_epoch, zone_id, dwell_ms, is_staff,
                        confidence, queue_depth, sku_zone, session_seq)
                       VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                    row,
                )
                if db.total_changes > prev_changes:
                    accepted += 1
                else:
                    duplicate += 1
            except Exception as exc:
                rejected += 1
                errors.append({"event_id": row[0], "error": str(exc)})
        await db.commit()

    latency_ms = round((time.monotonic() - start) * 1000, 1)
    logger.info(
        "Ingest complete",
        extra={
            "trace_id": trace_id,
            "accepted": accepted,
            "rejected": rejected,
            "duplicate": duplicate,
            "latency_ms": latency_ms,
            "event_count": len(payload.events),
        },
    )

    if rejected > 0 and accepted == 0:
        response.status_code = 422
    return IngestResult(accepted=accepted, rejected=rejected, duplicate=duplicate, errors=errors)


def _validate(evt: StoreEvent) -> str | None:
    if not evt.event_id:
        return "event_id is required"
    if evt.event_type not in _VALID_EVENT_TYPES:
        return f"invalid event_type: {evt.event_type}"
    if not evt.store_id:
        return "store_id is required"
    if not evt.visitor_id:
        return "visitor_id is required"
    return None


def _iso_to_epoch(ts: str) -> float:
    try:
        dt = datetime.fromisoformat(ts.replace("Z", "+00:00"))
        return dt.timestamp()
    except Exception:
        raise ValueError(f"Cannot parse timestamp: {ts}")
