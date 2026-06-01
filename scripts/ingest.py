"""
scripts/ingest.py — Run the full video processing pipeline.

Processes all camera feeds (entry, floor, billing) and populates the database
with structured events matching the required event schema.

Usage:
    python -m scripts.ingest
    python scripts/ingest.py

Environment variables:
    SKIP_PIPELINE=true   Skip video processing (use existing DB data)
    VIDEO_DIR=./videos   Directory containing MP4 files
"""
from __future__ import annotations

import asyncio
import logging
import sys
import os
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app.database import init_db, get_db_ctx
from app.pipeline.runner import run_pipeline
from app.business.anomaly_engine import detect_anomalies

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s | %(name)s | %(levelname)s | %(message)s",
)
logger = logging.getLogger("scripts.ingest")


async def _run_post_pipeline() -> None:
    """After pipeline finishes, run anomaly detection and warm the KPI cache."""
    async with get_db_ctx() as db:
        anomalies = await detect_anomalies(db)
        logger.info("Post-pipeline anomaly detection complete", extra={"anomalies": len(anomalies)})

        from app.business.kpi import compute_metrics
        metrics = await compute_metrics(db)
        logger.info(
            "KPI cache warmed",
            extra={
                "unique_visitors": metrics.get("unique_visitors", 0),
                "conversion_rate": metrics.get("conversion_rate", 0),
            },
        )


def main() -> None:
    start = time.time()
    logger.info("Ingest started")

    asyncio.run(init_db())
    results = run_pipeline()

    if results.get("skipped"):
        logger.info("Pipeline skipped (SKIP_PIPELINE=true)")
    else:
        cameras = results.get("cameras", [])
        logger.info(
            "Pipeline finished",
            extra={
                "cameras_processed": len(cameras),
                "total_entries": results.get("total_entries", 0),
                "total_zone_events": results.get("total_zone_events", 0),
                "duration_seconds": round(time.time() - start, 1),
            },
        )
        asyncio.run(_run_post_pipeline())

    logger.info("Ingest complete", extra={"total_duration_seconds": round(time.time() - start, 1)})


if __name__ == "__main__":
    main()
