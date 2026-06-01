from __future__ import annotations

import logging
import time
import uuid
from datetime import datetime, timezone

import aiosqlite
from fastapi import APIRouter, Depends, HTTPException, Query, Request

from app.database import get_db
from app.models import (
    AnomaliesResponse, AnomalyItem, FunnelResponse, FunnelStage,
    HeatmapResponse, HeatmapZone, StoreMetricsResponse, ZoneDwellMetric,
)

router = APIRouter(prefix="/stores/{store_id}", tags=["stores"])
logger = logging.getLogger(__name__)


@router.get("/metrics", response_model=StoreMetricsResponse)
async def store_metrics(
    request: Request,
    store_id: str,
    window_hours: int = Query(default=24, ge=1, le=168),
    db: aiosqlite.Connection = Depends(get_db),
) -> StoreMetricsResponse:
    """
    Real-time store KPIs for today's window.
    Excludes is_staff=true events from all customer metrics.
    POS-correlated conversion rate: billing zone sessions that preceded a transaction.
    """
    trace_id = str(uuid.uuid4())[:8]
    start_t = time.monotonic()
    since_epoch = time.time() - window_hours * 3600

    # Unique visitor sessions (non-staff ENTRY events)
    async with db.execute(
        "SELECT COUNT(DISTINCT visitor_id) FROM events WHERE store_id=? AND event_type='ENTRY' AND is_staff=0 AND timestamp_epoch>=?",
        (store_id, since_epoch),
    ) as cur:
        row = await cur.fetchone()
        unique_visitors = int(row[0]) if row else 0

    # Average total dwell per session (sum of all dwell_ms per visitor)
    async with db.execute(
        """SELECT AVG(total_dwell) FROM (
             SELECT visitor_id, SUM(dwell_ms) AS total_dwell
             FROM events
             WHERE store_id=? AND is_staff=0 AND dwell_ms>0 AND timestamp_epoch>=?
             GROUP BY visitor_id
           )""",
        (store_id, since_epoch),
    ) as cur:
        row = await cur.fetchone()
        avg_dwell_ms = float(row[0]) if row and row[0] else 0.0

    # Per-zone dwell metrics
    async with db.execute(
        """SELECT zone_id, AVG(dwell_ms) AS avg_dwell, COUNT(*) AS visits
           FROM events
           WHERE store_id=? AND is_staff=0 AND zone_id IS NOT NULL AND dwell_ms>0 AND timestamp_epoch>=?
           GROUP BY zone_id
           ORDER BY visits DESC""",
        (store_id, since_epoch),
    ) as cur:
        zone_rows = await cur.fetchall()
    zone_dwell = [
        ZoneDwellMetric(zone_id=r[0], avg_dwell_ms=float(r[1]), visit_count=int(r[2]))
        for r in zone_rows
    ]

    # Current (latest) queue depth
    async with db.execute(
        """SELECT queue_depth FROM events
           WHERE store_id=? AND event_type='BILLING_QUEUE_JOIN' AND queue_depth IS NOT NULL
           ORDER BY timestamp_epoch DESC LIMIT 1""",
        (store_id,),
    ) as cur:
        row = await cur.fetchone()
        queue_depth_current = int(row[0]) if row and row[0] is not None else 0

    # Abandonment rate
    async with db.execute(
        "SELECT COUNT(DISTINCT visitor_id) FROM events WHERE store_id=? AND event_type='BILLING_QUEUE_JOIN' AND is_staff=0 AND timestamp_epoch>=?",
        (store_id, since_epoch),
    ) as cur:
        row = await cur.fetchone()
        billing_joiners = int(row[0]) if row else 0

    async with db.execute(
        "SELECT COUNT(DISTINCT visitor_id) FROM events WHERE store_id=? AND event_type='BILLING_QUEUE_ABANDON' AND is_staff=0 AND timestamp_epoch>=?",
        (store_id, since_epoch),
    ) as cur:
        row = await cur.fetchone()
        billing_abandonments = int(row[0]) if row else 0

    abandonment_rate = billing_abandonments / billing_joiners if billing_joiners > 0 else 0.0

    # POS-based conversion rate
    conversion_rate, total_transactions = await _compute_conversion_rate(db, store_id, since_epoch)

    latency_ms = round((time.monotonic() - start_t) * 1000, 1)
    logger.info(
        "Metrics requested",
        extra={
            "trace_id": trace_id,
            "store_id": store_id,
            "endpoint": "/stores/{id}/metrics",
            "unique_visitors": unique_visitors,
            "conversion_rate": conversion_rate,
            "latency_ms": latency_ms,
            "status_code": 200,
        },
    )

    window_start = datetime.utcfromtimestamp(since_epoch).strftime("%Y-%m-%dT%H:%M:%SZ")
    window_end = datetime.utcnow().strftime("%Y-%m-%dT%H:%M:%SZ")

    return StoreMetricsResponse(
        store_id=store_id,
        unique_visitors=unique_visitors,
        conversion_rate=round(conversion_rate, 4),
        avg_dwell_ms=round(avg_dwell_ms, 1),
        zone_dwell=zone_dwell,
        queue_depth_current=queue_depth_current,
        abandonment_rate=round(abandonment_rate, 4),
        total_transactions=total_transactions,
        window_start=window_start,
        window_end=window_end,
    )


@router.get("/funnel", response_model=FunnelResponse)
async def store_funnel(
    request: Request,
    store_id: str,
    window_hours: int = Query(default=24, ge=1, le=168),
    db: aiosqlite.Connection = Depends(get_db),
) -> FunnelResponse:
    """
    Customer journey funnel: Entry → Zone Visit → Billing Queue → Purchase.
    Session-based: re-entries do NOT double-count a visitor.
    """
    trace_id = str(uuid.uuid4())[:8]
    since_epoch = time.time() - window_hours * 3600

    # Unique sessions (entered)
    async with db.execute(
        "SELECT COUNT(DISTINCT visitor_id) FROM events WHERE store_id=? AND event_type='ENTRY' AND is_staff=0 AND timestamp_epoch>=?",
        (store_id, since_epoch),
    ) as cur:
        row = await cur.fetchone()
        entered = int(row[0]) if row else 0

    # Zone visitors (visited at least one named zone)
    async with db.execute(
        """SELECT COUNT(DISTINCT visitor_id) FROM events
           WHERE store_id=? AND event_type IN ('ZONE_ENTER','ZONE_DWELL') AND is_staff=0 AND zone_id IS NOT NULL AND timestamp_epoch>=?""",
        (store_id, since_epoch),
    ) as cur:
        row = await cur.fetchone()
        zone_visited = int(row[0]) if row else 0

    # Reached billing queue
    async with db.execute(
        "SELECT COUNT(DISTINCT visitor_id) FROM events WHERE store_id=? AND event_type='BILLING_QUEUE_JOIN' AND is_staff=0 AND timestamp_epoch>=?",
        (store_id, since_epoch),
    ) as cur:
        row = await cur.fetchone()
        billing_reached = int(row[0]) if row else 0

    # Converted (POS)
    _, total_transactions = await _compute_conversion_rate(db, store_id, since_epoch)
    # Converted visitors = min(transactions, billing_reached) as proxy
    converted = min(total_transactions, billing_reached)

    base = max(entered, 1)
    stages = [
        FunnelStage(name="entered",       count=entered,       pct=1.0),
        FunnelStage(name="zone_visited",  count=zone_visited,  pct=round(zone_visited / base, 4)),
        FunnelStage(name="billing_queue", count=billing_reached, pct=round(billing_reached / base, 4)),
        FunnelStage(name="purchased",     count=converted,     pct=round(converted / base, 4)),
    ]

    logger.info(
        "Funnel requested",
        extra={"trace_id": trace_id, "store_id": store_id, "endpoint": "/stores/{id}/funnel", "latency_ms": 0, "status_code": 200},
    )
    return FunnelResponse(store_id=store_id, stages=stages, session_count=entered)


@router.get("/heatmap", response_model=HeatmapResponse)
async def store_heatmap(
    request: Request,
    store_id: str,
    window_hours: int = Query(default=24, ge=1, le=168),
    db: aiosqlite.Connection = Depends(get_db),
) -> HeatmapResponse:
    """
    Zone visit frequency + avg dwell, normalised 0-100.
    data_confidence=False if fewer than 20 sessions in window.
    """
    trace_id = str(uuid.uuid4())[:8]
    since_epoch = time.time() - window_hours * 3600

    async with db.execute(
        "SELECT COUNT(DISTINCT visitor_id) FROM events WHERE store_id=? AND is_staff=0 AND timestamp_epoch>=?",
        (store_id, since_epoch),
    ) as cur:
        row = await cur.fetchone()
        total_sessions = int(row[0]) if row else 0

    async with db.execute(
        """SELECT zone_id, COUNT(*) AS visits, AVG(dwell_ms) AS avg_dwell
           FROM events
           WHERE store_id=? AND is_staff=0 AND zone_id IS NOT NULL AND timestamp_epoch>=?
           GROUP BY zone_id
           ORDER BY visits DESC""",
        (store_id, since_epoch),
    ) as cur:
        rows = await cur.fetchall()

    max_visits = max((r[1] for r in rows), default=1) or 1
    zones = [
        HeatmapZone(
            zone_id=r[0],
            visit_frequency=int(r[1]),
            avg_dwell_ms=float(r[2]) if r[2] else 0.0,
            score=round((r[1] / max_visits) * 100, 1),
            data_confidence=(total_sessions >= 20),
        )
        for r in rows
    ]

    logger.info("Heatmap requested", extra={"trace_id": trace_id, "store_id": store_id, "endpoint": "/stores/{id}/heatmap", "latency_ms": 0, "status_code": 200})
    return HeatmapResponse(store_id=store_id, zones=zones, total_sessions=total_sessions)


@router.get("/anomalies", response_model=AnomaliesResponse)
async def store_anomalies(
    request: Request,
    store_id: str,
    window_hours: int = Query(default=24, ge=1, le=168),
    db: aiosqlite.Connection = Depends(get_db),
) -> AnomaliesResponse:
    """
    Active operational anomalies with severity (INFO/WARN/CRITICAL) and suggested_action.
    """
    trace_id = str(uuid.uuid4())[:8]
    since_epoch = time.time() - window_hours * 3600
    anomalies: list[AnomalyItem] = []
    now_str = datetime.utcnow().strftime("%Y-%m-%dT%H:%M:%SZ")

    # Queue spike: latest queue_depth > 5
    async with db.execute(
        """SELECT queue_depth, timestamp FROM events
           WHERE store_id=? AND event_type='BILLING_QUEUE_JOIN' AND queue_depth IS NOT NULL
           ORDER BY timestamp_epoch DESC LIMIT 1""",
        (store_id,),
    ) as cur:
        row = await cur.fetchone()
    if row and row[0] and int(row[0]) > 5:
        depth = int(row[0])
        anomalies.append(AnomalyItem(
            anomaly_id=str(uuid.uuid4()),
            type="QUEUE_SPIKE",
            severity="CRITICAL" if depth > 10 else "WARN",
            description=f"Billing queue depth {depth} detected at {row[1]}",
            suggested_action="Deploy additional cashier or open express lane",
            timestamp=row[1] or now_str,
            zone_id="BILLING",
        ))

    # Dead zone: no zone visits in last 30 min per zone
    dead_since = time.time() - 1800
    async with db.execute(
        """SELECT DISTINCT zone_id FROM events
           WHERE store_id=? AND zone_id IS NOT NULL AND timestamp_epoch < ? AND timestamp_epoch >= ?
           AND zone_id NOT IN (
               SELECT DISTINCT zone_id FROM events
               WHERE store_id=? AND zone_id IS NOT NULL AND timestamp_epoch >= ?
           )""",
        (store_id, dead_since, since_epoch, store_id, dead_since),
    ) as cur:
        dead_zones = await cur.fetchall()
    for dz in dead_zones:
        anomalies.append(AnomalyItem(
            anomaly_id=str(uuid.uuid4()),
            type="DEAD_ZONE",
            severity="INFO",
            description=f"Zone '{dz[0]}' has had no visits in the last 30 minutes",
            suggested_action="Check zone display/stock or redirect floor staff to promote the area",
            timestamp=now_str,
            zone_id=dz[0],
        ))

    # Long dwell: any visitor in a zone for >60 minutes
    async with db.execute(
        """SELECT visitor_id, zone_id, dwell_ms, timestamp FROM events
           WHERE store_id=? AND is_staff=0 AND dwell_ms >= 3600000 AND timestamp_epoch>=?
           ORDER BY dwell_ms DESC LIMIT 5""",
        (store_id, since_epoch),
    ) as cur:
        long_rows = await cur.fetchall()
    for r in long_rows:
        mins = round(r[2] / 60000)
        anomalies.append(AnomalyItem(
            anomaly_id=str(uuid.uuid4()),
            type="LONG_DWELL",
            severity="WARN",
            description=f"Visitor {r[0]} in zone {r[1]} for {mins} minutes",
            suggested_action="Staff check-in may be needed; possible confused customer or unauthorized lingering",
            timestamp=r[3] or now_str,
            zone_id=r[1],
        ))

    # Conversion drop: if conversion rate < 5% and we have > 20 visitors
    async with db.execute(
        "SELECT COUNT(DISTINCT visitor_id) FROM events WHERE store_id=? AND event_type='ENTRY' AND is_staff=0 AND timestamp_epoch>=?",
        (store_id, since_epoch),
    ) as cur:
        row = await cur.fetchone()
        uv = int(row[0]) if row else 0

    if uv >= 20:
        conv_rate, _ = await _compute_conversion_rate(db, store_id, since_epoch)
        if conv_rate < 0.05:
            anomalies.append(AnomalyItem(
                anomaly_id=str(uuid.uuid4()),
                type="CONVERSION_DROP",
                severity="CRITICAL",
                description=f"Conversion rate {conv_rate:.1%} is critically low with {uv} visitors",
                suggested_action="Investigate pricing, promotions, and staff engagement quality",
                timestamp=now_str,
            ))

    logger.info("Anomalies requested", extra={"trace_id": trace_id, "store_id": store_id, "endpoint": "/stores/{id}/anomalies", "latency_ms": 0, "status_code": 200, "count": len(anomalies)})
    return AnomaliesResponse(store_id=store_id, anomalies=anomalies, total=len(anomalies))


async def _compute_conversion_rate(
    db: aiosqlite.Connection, store_id: str, since_epoch: float
) -> tuple[float, int]:
    """
    POS-based conversion rate.
    A visitor counts as converted if they were in the BILLING zone
    within 5 minutes before any POS transaction.
    """
    # Get all POS transactions in window
    async with db.execute(
        "SELECT timestamp_epoch FROM pos_transactions WHERE store_id=? AND timestamp_epoch>=? ORDER BY timestamp_epoch",
        (store_id, since_epoch),
    ) as cur:
        txns = await cur.fetchall()

    total_transactions = len(txns)
    if not txns:
        # Fallback: use BILLING_QUEUE_JOIN count as proxy if no POS data
        async with db.execute(
            "SELECT COUNT(DISTINCT visitor_id) FROM events WHERE store_id=? AND event_type='BILLING_QUEUE_JOIN' AND is_staff=0 AND timestamp_epoch>=?",
            (store_id, since_epoch),
        ) as cur:
            row = await cur.fetchone()
            billing_visitors = int(row[0]) if row else 0
        async with db.execute(
            "SELECT COUNT(DISTINCT visitor_id) FROM events WHERE store_id=? AND event_type='ENTRY' AND is_staff=0 AND timestamp_epoch>=?",
            (store_id, since_epoch),
        ) as cur:
            row = await cur.fetchone()
            uv = int(row[0]) if row else 0
        rate = billing_visitors / uv if uv > 0 else 0.0
        return rate, 0

    # Find visitors in billing zone within 5 min before each transaction
    converted_visitors: set[str] = set()
    for (txn_epoch,) in txns:
        window_start = txn_epoch - 300  # 5 minutes
        async with db.execute(
            """SELECT DISTINCT visitor_id FROM events
               WHERE store_id=? AND is_staff=0
               AND event_type IN ('BILLING_QUEUE_JOIN','ZONE_ENTER','ZONE_DWELL')
               AND (zone_id='BILLING' OR zone_id LIKE '%BILLING%' OR zone_id LIKE '%billing%')
               AND timestamp_epoch BETWEEN ? AND ?""",
            (store_id, window_start, txn_epoch),
        ) as cur:
            rows = await cur.fetchall()
        converted_visitors.update(r[0] for r in rows)

    # Unique visitors overall
    async with db.execute(
        "SELECT COUNT(DISTINCT visitor_id) FROM events WHERE store_id=? AND event_type='ENTRY' AND is_staff=0 AND timestamp_epoch>=?",
        (store_id, since_epoch),
    ) as cur:
        row = await cur.fetchone()
        uv = int(row[0]) if row else 0

    rate = len(converted_visitors) / uv if uv > 0 else 0.0
    return rate, total_transactions
