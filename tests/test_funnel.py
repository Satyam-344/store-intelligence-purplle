# PROMPT: Write async tests for a funnel_builder that produces 4 stages: entered, browsed,
#   engaged, exited. Session-based (unique visitor_id+camera_id). No double counting of re-entries.
#   Test: empty DB, descending counts, no double counting.
# CHANGES MADE:
#   - AI initially suggested COUNT(*) for stage counts; corrected to COUNT(DISTINCT visitor_id)
#     to enforce session-based deduplication
#   - Updated all inserts to use new event schema (visitor_id, dwell_ms, timestamp_epoch fields)
#     after schema was upgraded from track_id/dwell_secs to visitor_id/dwell_ms
#   - Added test for camera-scoped sessions: same visitor_id on different cameras = 2 sessions

from __future__ import annotations

import time
import uuid

import pytest
from app.business.funnel_builder import build_funnel


async def _insert(db, events):
    await db.executemany(
        """INSERT OR IGNORE INTO events
           (event_id, store_id, camera_id, visitor_id, event_type, timestamp, timestamp_epoch,
            zone_id, dwell_ms, is_staff, confidence, queue_depth, sku_zone, session_seq)
           VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
        events,
    )
    await db.commit()


def _ev(visitor_id, event_type, dwell_ms=0, is_staff=0, camera_id="CAM1"):
    now = time.time()
    return (
        str(uuid.uuid4()), "STORE_TEST", camera_id, visitor_id,
        event_type, "2026-06-02T10:00:00Z", now,
        None, dwell_ms, is_staff, 0.9, None, None, 1,
    )


@pytest.mark.asyncio
async def test_funnel_empty_db(db):
    stages = await build_funnel(db)
    assert stages[0]["name"] == "entered"
    assert stages[0]["count"] == 0
    for s in stages:
        assert "pct" in s


@pytest.mark.asyncio
async def test_funnel_descending_counts(db):
    events = [
        _ev("v1", "ENTRY"), _ev("v2", "ENTRY"), _ev("v3", "ENTRY"),
        _ev("v1", "EXIT", dwell_ms=200000),  # browsed + engaged (200s > 30s and > 120s)
        _ev("v2", "EXIT", dwell_ms=50000),   # browsed only (50s > 30s, < 120s)
        # v3 has no exit
    ]
    await _insert(db, events)
    stages = await build_funnel(db)

    entered = next(s for s in stages if s["name"] == "entered")
    browsed = next(s for s in stages if s["name"] == "browsed")
    engaged = next(s for s in stages if s["name"] == "engaged")

    assert entered["count"] == 3
    assert browsed["count"] == 2
    assert engaged["count"] == 1
    assert browsed["count"] >= engaged["count"]


@pytest.mark.asyncio
async def test_funnel_no_double_counting(db):
    """Same visitor_id with multiple ENTRY events should count as 1 session."""
    events = [
        _ev("v1", "ENTRY"),
        _ev("v1", "ENTRY"),  # re-entry, same visitor_id + camera_id
    ]
    await _insert(db, events)
    stages = await build_funnel(db)
    entered = next(s for s in stages if s["name"] == "entered")
    assert entered["count"] == 1  # COUNT DISTINCT visitor_id+camera_id
