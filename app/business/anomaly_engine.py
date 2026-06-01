from __future__ import annotations

import logging
import time

import aiosqlite

from app.config import settings

logger = logging.getLogger(__name__)

_BUCKET_SECS = 900       # 15-minute buckets for spike detection
_ROLLING_WINDOW_SECS = 7200  # 2-hour rolling baseline


async def detect_anomalies(db: aiosqlite.Connection) -> list[dict]:
    """Run all anomaly detectors. Returns list without DB persistence (computed in real-time)."""
    anomalies: list[dict] = []
    anomalies.extend(await _detect_spikes(db))
    anomalies.extend(await _detect_long_dwell(db))
    anomalies.extend(await _detect_orphan_exits(db))
    logger.info("Anomaly detection complete", extra={"count": len(anomalies)})
    return anomalies


async def _detect_spikes(db: aiosqlite.Connection) -> list[dict]:
    """Entry rate >2x rolling 2-hour mean in a 15-min bucket."""
    async with db.execute(
        """SELECT CAST(timestamp_epoch / ? AS INTEGER) * ? AS bucket, COUNT(*) AS cnt
           FROM events
           WHERE event_type='ENTRY' AND is_staff=0
           GROUP BY bucket
           ORDER BY bucket""",
        (_BUCKET_SECS, _BUCKET_SECS),
    ) as cur:
        buckets = await cur.fetchall()

    if len(buckets) < 3:
        return []

    counts = [row[1] for row in buckets]
    anomalies = []

    for i, (row, cnt) in enumerate(zip(buckets, counts)):
        bucket_ts = row[0]
        window_buckets = [
            c for ts, c in zip([r[0] for r in buckets], counts)
            if bucket_ts - _ROLLING_WINDOW_SECS <= ts < bucket_ts
        ]
        if not window_buckets:
            continue
        baseline = sum(window_buckets) / len(window_buckets)
        if baseline > 0 and cnt >= settings.anomaly_spike_multiplier * baseline:
            ratio = round(cnt / baseline, 1)
            import datetime
            dt = datetime.datetime.utcfromtimestamp(bucket_ts).strftime("%H:%M")
            anomalies.append({
                "type": "spike",
                "description": f"Entry rate {ratio}x baseline at {dt} ({cnt} entries in 15 min)",
                "timestamp": float(bucket_ts),
                "severity": "high" if ratio >= 3 else "medium",
                "camera_id": None,
            })
            logger.warning("Anomaly detected", extra={"type": "spike", "ratio": ratio})

    return anomalies


async def _detect_long_dwell(db: aiosqlite.Connection) -> list[dict]:
    """Visitors dwelling >1 hour (dwell_ms >= 3_600_000)."""
    threshold_ms = settings.anomaly_long_dwell_secs * 1000
    async with db.execute(
        """SELECT visitor_id, camera_id, dwell_ms, timestamp_epoch
           FROM events
           WHERE event_type='EXIT' AND dwell_ms >= ? AND is_staff=0
           ORDER BY dwell_ms DESC""",
        (threshold_ms,),
    ) as cur:
        rows = await cur.fetchall()

    anomalies = []
    for visitor_id, camera_id, dwell_ms, ts in rows:
        mins = round(dwell_ms / 60000)
        anomalies.append({
            "type": "long_dwell",
            "description": f"Visitor {visitor_id} in cam {camera_id} for {mins} min",
            "timestamp": float(ts) if ts else 0.0,
            "severity": "high" if dwell_ms > 7_200_000 else "medium",
            "camera_id": camera_id,
        })
        logger.warning("Anomaly detected", extra={"type": "long_dwell", "visitor_id": visitor_id, "dwell_mins": mins})

    return anomalies


async def _detect_orphan_exits(db: aiosqlite.Connection) -> list[dict]:
    """Exits with no corresponding entry (tracking artifact or tailgating)."""
    async with db.execute(
        """SELECT e.visitor_id, e.camera_id, e.timestamp_epoch
           FROM events e
           WHERE e.event_type='EXIT' AND e.is_staff=0
             AND NOT EXISTS (
               SELECT 1 FROM events en
               WHERE en.event_type='ENTRY'
                 AND en.visitor_id = e.visitor_id
                 AND en.camera_id = e.camera_id
             )
           LIMIT 50""",
    ) as cur:
        rows = await cur.fetchall()

    anomalies = []
    for visitor_id, camera_id, ts in rows:
        anomalies.append({
            "type": "orphan_exit",
            "description": f"Exit without matching entry: {camera_id}/{visitor_id}",
            "timestamp": float(ts) if ts else 0.0,
            "severity": "low",
            "camera_id": camera_id,
        })

    if rows:
        logger.info("Orphan exits detected", extra={"count": len(rows)})

    return anomalies
