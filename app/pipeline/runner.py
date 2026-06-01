from __future__ import annotations

import logging
import os
import time
from pathlib import Path

from app.config import CAMERA_FILES, STORE_ID, settings
from app.database import get_db_path
from app.pipeline.camera_processor import process_camera
from app.pipeline.reentry import ReentryDeduplicator

logger = logging.getLogger(__name__)


def run_pipeline() -> dict:
    """
    Run the full video processing pipeline across all configured cameras.

    Camera assignment:
    - CAM_ENTRY_01 / CAM_ENTRY_02 → tripwire entry/exit detection
    - CAM_FLOOR_01 / CAM_FLOOR_02 → zone tracking (ZONE_ENTER/EXIT/DWELL)
    - CAM_BILLING_01               → billing queue tracking

    Returns a summary of results per camera.
    """
    video_dir = Path(settings.video_dir)
    db_path = get_db_path()

    if settings.skip_pipeline:
        logger.info("SKIP_PIPELINE=true — skipping video processing")
        return {"skipped": True}

    camera_jobs: list[tuple[str, str]] = []
    for camera_id, filename in CAMERA_FILES.items():
        video_path = video_dir / filename
        if video_path.exists():
            camera_jobs.append((camera_id, str(video_path)))
        else:
            logger.warning(
                "Video file not found, skipping camera",
                extra={"camera_id": camera_id, "path": str(video_path)},
            )

    if not camera_jobs:
        logger.warning("No video files found in VIDEO_DIR", extra={"video_dir": str(video_dir)})
        return {"cameras": [], "total_entries": 0}

    logger.info(
        "Starting pipeline",
        extra={
            "store_id": STORE_ID,
            "cameras": [j[0] for j in camera_jobs],
            "video_dir": str(video_dir),
        },
    )

    start_time = time.time()
    reentry_dedup = ReentryDeduplicator()
    results: list[dict] = []

    if settings.pipeline_parallel:
        results = _run_parallel(camera_jobs, db_path, reentry_dedup)
    else:
        results = _run_sequential(camera_jobs, db_path, reentry_dedup)

    total_entries = sum(r.get("entries", 0) for r in results)
    total_zone_events = sum(r.get("zone_events", 0) for r in results)
    duration = time.time() - start_time

    logger.info(
        "Pipeline complete",
        extra={
            "cameras_processed": len(results),
            "total_entries": total_entries,
            "total_zone_events": total_zone_events,
            "duration_seconds": round(duration, 1),
        },
    )
    return {
        "cameras": results,
        "total_entries": total_entries,
        "total_zone_events": total_zone_events,
    }


def _run_sequential(
    jobs: list[tuple[str, str]],
    db_path: str,
    reentry_dedup: ReentryDeduplicator,
) -> list[dict]:
    results = []
    for cam_id, video_path in jobs:
        try:
            result = process_camera(cam_id, video_path, db_path, reentry_dedup)
            results.append(result)
        except Exception as exc:
            logger.error(
                "Camera failed, continuing",
                extra={"camera_id": cam_id, "error": str(exc)},
            )
            results.append({"camera_id": cam_id, "error": str(exc)})
    return results


def _run_parallel(
    jobs: list[tuple[str, str]],
    db_path: str,
    reentry_dedup: ReentryDeduplicator,
) -> list[dict]:
    from concurrent.futures import ProcessPoolExecutor, as_completed

    results = []
    with ProcessPoolExecutor(max_workers=min(len(jobs), os.cpu_count() or 2)) as executor:
        futures = {
            executor.submit(process_camera, cam_id, vp, db_path, ReentryDeduplicator()): cam_id
            for cam_id, vp in jobs
        }
        for future in as_completed(futures):
            cam_id = futures[future]
            try:
                results.append(future.result())
            except Exception as exc:
                logger.error(
                    "Camera failed (parallel)",
                    extra={"camera_id": cam_id, "error": str(exc)},
                )
                results.append({"camera_id": cam_id, "error": str(exc)})
    return results
