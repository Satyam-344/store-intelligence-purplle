"""
scripts/seed_demo.py — Populate the database with realistic synthetic events.

Follows the exact event schema from the problem statement.
Uses STORE_BLR_002 (Brigade Road) as the primary store.

Usage:
    python scripts/seed_demo.py
"""
from __future__ import annotations

import asyncio
import random
import sys
import os
import time
import uuid
from datetime import datetime, timezone

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app.database import init_db, get_db_ctx

_BASE_EPOCH = time.time() - 8 * 3600
_STORE_ID = "STORE_BLR_002"
_CAMERAS = {
    "entry":   "CAM_ENTRY_01",
    "floor":   "CAM_FLOOR_01",
    "billing": "CAM_BILLING_01",
}
_ZONES = ["SKINCARE", "MAKEUP", "HAIRCARE", "FRAGRANCE", "BILLING"]
_FLOOR_ZONES = ["SKINCARE", "MAKEUP", "HAIRCARE", "FRAGRANCE"]


def _iso(epoch: float) -> str:
    return datetime.utcfromtimestamp(epoch).strftime("%Y-%m-%dT%H:%M:%SZ")


async def seed() -> None:
    await init_db()

    async with get_db_ctx() as db:
        await db.execute("DELETE FROM events")
        await db.execute("DELETE FROM pipeline_runs")
        await db.execute("DELETE FROM kpi_cache")
        await db.execute("DELETE FROM pos_transactions")
        await db.commit()

        # Seed store record
        await db.execute(
            "INSERT OR REPLACE INTO stores (store_id, name, city, zones) VALUES (?,?,?,?)",
            (_STORE_ID, "Brigade Road", "Bangalore", '["SKINCARE","MAKEUP","HAIRCARE","FRAGRANCE","BILLING"]'),
        )
        await db.commit()

        # Seed pipeline runs
        for cam_type, cam_id in _CAMERAS.items():
            await db.execute(
                "INSERT INTO pipeline_runs (store_id, camera_id, started_at, finished_at, frames_proc, status) VALUES (?,?,?,?,?,?)",
                (_STORE_ID, cam_id, _BASE_EPOCH, _BASE_EPOCH + 1200, 18000, "done"),
            )
        await db.commit()

        events = []
        pos_transactions = []
        billing_visitors: list[tuple[str, float]] = []  # (visitor_id, exit_time)

        num_visitors = random.randint(80, 120)
        for i in range(num_visitors):
            visitor_id = f"VIS_{uuid.uuid4().hex[:6]}"
            is_staff = random.random() < 0.05
            entry_epoch = _BASE_EPOCH + random.uniform(0, 7 * 3600)
            conf = round(random.uniform(0.65, 0.99), 3)
            session_seq = 0

            def make_event(etype, cam, ts, zone=None, dwell_ms=0, extra=None):
                nonlocal session_seq
                session_seq += 1
                meta = {"session_seq": session_seq}
                if extra:
                    meta.update(extra)
                return (
                    str(uuid.uuid4()),  # event_id
                    _STORE_ID,
                    cam,
                    visitor_id,
                    etype,
                    _iso(ts),
                    ts,
                    zone,
                    dwell_ms,
                    int(is_staff),
                    conf,
                    meta.get("queue_depth"),
                    meta.get("sku_zone"),
                    meta.get("session_seq"),
                )

            events.append(make_event("ENTRY", _CAMERAS["entry"], entry_epoch))

            if not is_staff:
                # Visit 1-3 floor zones
                zones_to_visit = random.sample(_FLOOR_ZONES, k=random.randint(1, 3))
                t = entry_epoch + random.uniform(30, 120)
                for zone in zones_to_visit:
                    dwell = int(random.expovariate(1/90) * 1000)  # mean ~90s
                    events.append(make_event("ZONE_ENTER", _CAMERAS["floor"], t, zone=zone))
                    t += dwell / 1000
                    events.append(make_event("ZONE_EXIT", _CAMERAS["floor"], t, zone=zone, dwell_ms=dwell))
                    if dwell >= 30000:
                        events.append(make_event("ZONE_DWELL", _CAMERAS["floor"], t, zone=zone, dwell_ms=dwell))
                    t += random.uniform(10, 60)

                # ~60% reach billing
                if random.random() < 0.60:
                    queue_depth = random.randint(0, 8)
                    billing_entry_t = t + random.uniform(30, 120)
                    events.append(make_event(
                        "BILLING_QUEUE_JOIN", _CAMERAS["billing"], billing_entry_t,
                        zone="BILLING",
                        extra={"queue_depth": queue_depth, "sku_zone": "BILLING"},
                    ))
                    billing_dwell = int(random.uniform(30, 300) * 1000)
                    billing_exit_t = billing_entry_t + billing_dwell / 1000

                    # ~70% of billing visitors convert
                    if random.random() < 0.70:
                        billing_visitors.append((visitor_id, billing_exit_t))
                    else:
                        events.append(make_event(
                            "BILLING_QUEUE_ABANDON", _CAMERAS["billing"], billing_exit_t, zone="BILLING"
                        ))
                    t = billing_exit_t

            # Exit
            total_dwell_ms = int((t - entry_epoch) * 1000)
            exit_t = t + random.uniform(10, 60)
            events.append(make_event("EXIT", _CAMERAS["entry"], exit_t, dwell_ms=total_dwell_ms))

            # ~5% re-entry
            if not is_staff and random.random() < 0.05:
                reentry_t = exit_t + random.uniform(300, 1800)
                events.append(make_event("REENTRY", _CAMERAS["entry"], reentry_t))
                events.append(make_event("ENTRY", _CAMERAS["entry"], reentry_t + 5))

        # Generate POS transactions for billing visitors (within 5 min after exit)
        for visitor_id, billing_exit_t in billing_visitors:
            txn_t = billing_exit_t + random.uniform(30, 300)
            basket = round(random.uniform(200, 3000), 2)
            pos_transactions.append((
                _STORE_ID,
                f"TXN_{uuid.uuid4().hex[:8].upper()}",
                _iso(txn_t),
                txn_t,
                basket,
            ))

        # Spike: 12 entries in 10 minutes (camera 1, 3 hours in)
        spike_t = _BASE_EPOCH + 3 * 3600
        for j in range(12):
            visitor_id = f"VIS_{uuid.uuid4().hex[:6]}"
            events.append((
                str(uuid.uuid4()), _STORE_ID, _CAMERAS["entry"], visitor_id,
                "ENTRY", _iso(spike_t + j * 50), spike_t + j * 50,
                None, 0, 0, 0.88, None, None, 1,
            ))

        await db.executemany(
            """INSERT OR IGNORE INTO events
               (event_id, store_id, camera_id, visitor_id, event_type, timestamp, timestamp_epoch,
                zone_id, dwell_ms, is_staff, confidence, queue_depth, sku_zone, session_seq)
               VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
            events,
        )

        if pos_transactions:
            await db.executemany(
                "INSERT OR IGNORE INTO pos_transactions (store_id, transaction_id, timestamp, timestamp_epoch, basket_value_inr) VALUES (?,?,?,?,?)",
                pos_transactions,
            )

        await db.commit()

        print(f"Seeded {len(events)} events and {len(pos_transactions)} POS transactions")
        print(f"Store: {_STORE_ID}")
        print(f"Cameras: {list(_CAMERAS.values())}")
        print("\nReady. Run:")
        print("  uvicorn app.main:app --reload")
        print("  curl http://localhost:8000/stores/STORE_BLR_002/metrics")
        print("  curl http://localhost:8000/health")


if __name__ == "__main__":
    asyncio.run(seed())
