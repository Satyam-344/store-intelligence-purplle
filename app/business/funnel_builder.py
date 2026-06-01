from __future__ import annotations

import logging

import aiosqlite

from app.config import settings

logger = logging.getLogger(__name__)


async def build_funnel(db: aiosqlite.Connection) -> list[dict]:
    """
    Build the customer journey funnel from event data.

    Stages:
    - entered:  unique non-staff entries
    - browsed:  dwell >= FUNNEL_BROWSED_SECS (default 30s)
    - engaged:  dwell >= FUNNEL_ENGAGED_SECS (default 120s)
    - exited:   unique non-staff exits

    Session-based: one row per (visitor_id, camera_id) pair. No double counting.
    Percentages are relative to the "entered" count.
    """
    browsed_ms = settings.funnel_browsed_secs * 1000
    engaged_ms = settings.funnel_engaged_secs * 1000

    entered = await _count_distinct_entries(db)
    browsed = await _count_dwell_above(db, browsed_ms)
    engaged = await _count_dwell_above(db, engaged_ms)
    exited = await _count_distinct_exits(db)

    base = entered if entered > 0 else 1  # avoid division by zero

    stages = [
        {"name": "entered",  "count": entered, "pct": 1.0},
        {"name": "browsed",  "count": browsed,  "pct": round(browsed / base, 4)},
        {"name": "engaged",  "count": engaged,  "pct": round(engaged / base, 4)},
        {"name": "exited",   "count": exited,   "pct": round(exited / base, 4)},
    ]

    logger.info(
        "Funnel built",
        extra={s["name"]: s["count"] for s in stages},
    )
    return stages


async def _count_distinct_entries(db: aiosqlite.Connection) -> int:
    async with db.execute(
        "SELECT COUNT(DISTINCT visitor_id || '_' || camera_id) FROM events WHERE event_type='ENTRY' AND is_staff=0"
    ) as cur:
        row = await cur.fetchone()
        return int(row[0]) if row else 0


async def _count_dwell_above(db: aiosqlite.Connection, min_secs: float) -> int:
    async with db.execute(
        """SELECT COUNT(DISTINCT visitor_id || '_' || camera_id)
           FROM events
           WHERE event_type='EXIT' AND dwell_ms >= ? AND is_staff=0""",
        (min_secs,),
    ) as cur:
        row = await cur.fetchone()
        return int(row[0]) if row else 0


async def _count_distinct_exits(db: aiosqlite.Connection) -> int:
    async with db.execute(
        "SELECT COUNT(DISTINCT visitor_id || '_' || camera_id) FROM events WHERE event_type='EXIT' AND is_staff=0"
    ) as cur:
        row = await cur.fetchone()
        return int(row[0]) if row else 0
