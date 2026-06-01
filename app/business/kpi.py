from __future__ import annotations

import json
import logging
import time

import aiosqlite

from app.config import CAMERA_FILES, settings

logger = logging.getLogger(__name__)


async def compute_metrics(db: aiosqlite.Connection) -> dict:
    """Compute all store KPIs from the events table."""

    footfall = await _footfall(db)
    unique_visitors = await _unique_visitors(db)
    avg_dwell = await _avg_dwell(db)
    conversion_rate = await _conversion_rate(db, unique_visitors)
    peak_hour = await _peak_hour(db)
    cameras_active = await _cameras_active(db)
    pipeline_status = await _pipeline_status(db)

    result = {
        "footfall": footfall,
        "unique_visitors": unique_visitors,
        "avg_dwell_time_seconds": round(avg_dwell, 1),
        "conversion_rate": round(conversion_rate, 4),
        "peak_hour": peak_hour,
        "cameras_active": cameras_active,
        "pipeline_status": pipeline_status,
    }

    # Update KPI cache
    await db.execute(
        "INSERT OR REPLACE INTO kpi_cache (key, value, updated_at) VALUES ('metrics', ?, ?)",
        (json.dumps(result), time.time()),
    )
    await db.commit()

    logger.info(
        "Metrics computed",
        extra={
            "unique_visitors": unique_visitors,
            "conversion_rate": result["conversion_rate"],
        },
    )
    return result


async def _footfall(db: aiosqlite.Connection) -> int:
    """Total entry events (including re-entries, excluding staff)."""
    async with db.execute(
        "SELECT COUNT(*) FROM events WHERE event_type='ENTRY' AND is_staff=0"
    ) as cur:
        row = await cur.fetchone()
        return int(row[0]) if row else 0


async def _unique_visitors(db: aiosqlite.Connection) -> int:
    """Count of distinct visitor sessions (unique visitor_id per camera)."""
    async with db.execute(
        "SELECT COUNT(DISTINCT visitor_id || '_' || camera_id) FROM events WHERE event_type='ENTRY' AND is_staff=0"
    ) as cur:
        row = await cur.fetchone()
        return int(row[0]) if row else 0


async def _avg_dwell(db: aiosqlite.Connection) -> float:
    """Average dwell time in seconds for visitors who have an exit event."""
    async with db.execute(
        "SELECT AVG(dwell_ms) FROM events WHERE event_type='EXIT' AND dwell_ms IS NOT NULL AND dwell_ms > 0 AND is_staff=0"
    ) as cur:
        row = await cur.fetchone()
        val = row[0] if row else None
        return float(val) if val is not None else 0.0


async def _conversion_rate(db: aiosqlite.Connection, unique_visitors: int) -> float:
    """Fraction of visitors who dwelt >= FUNNEL_ENGAGED_SECS."""
    if unique_visitors == 0:
        return 0.0
    threshold = settings.funnel_engaged_secs
    async with db.execute(
        """SELECT COUNT(DISTINCT visitor_id || '_' || camera_id)
           FROM events
           WHERE event_type='EXIT' AND dwell_ms >= ? AND is_staff=0""",
        (threshold,),
    ) as cur:
        row = await cur.fetchone()
        engaged = int(row[0]) if row else 0
    return engaged / unique_visitors


async def _peak_hour(db: aiosqlite.Connection) -> str:
    """Returns the 1-hour slot with the highest number of entries."""
    async with db.execute(
        """SELECT strftime('%H', datetime(timestamp_epoch, 'unixepoch')) AS hour, COUNT(*) AS cnt
           FROM events
           WHERE event_type='ENTRY' AND is_staff=0
           GROUP BY hour
           ORDER BY cnt DESC
           LIMIT 1"""
    ) as cur:
        row = await cur.fetchone()
    if not row or row[0] is None:
        return "N/A"
    h = int(row[0])
    return f"{h:02d}:00-{h+1:02d}:00"


async def _cameras_active(db: aiosqlite.Connection) -> int:
    """Number of cameras that completed processing successfully."""
    async with db.execute(
        "SELECT COUNT(DISTINCT camera_id) FROM pipeline_runs WHERE status='done'"
    ) as cur:
        row = await cur.fetchone()
        return int(row[0]) if row else 0


async def _pipeline_status(db: aiosqlite.Connection) -> str:
    """Overall pipeline status derived from pipeline_runs table."""
    async with db.execute("SELECT status FROM pipeline_runs ORDER BY id DESC LIMIT 1") as cur:
        row = await cur.fetchone()
    if not row:
        return "pending"
    statuses = set()
    async with db.execute("SELECT DISTINCT status FROM pipeline_runs") as cur:
        async for r in cur:
            statuses.add(r[0])
    if "running" in statuses:
        return "running"
    if "failed" in statuses and "done" not in statuses:
        return "failed"
    if "done" in statuses:
        return "done"
    return "pending"
