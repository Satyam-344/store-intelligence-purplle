from __future__ import annotations

import hashlib
import logging
import sqlite3
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path

import cv2

from app.config import (
    BILLING_ZONE_POLYGON,
    CAMERA_ROLES,
    EXCLUSION_ZONES,
    FLOOR_ZONE_POLYGONS,
    STORE_ID,
    TRIPWIRE_CONFIGS,
    settings,
)
from app.pipeline.group_detector import GroupDetector
from app.pipeline.reentry import ReentryDeduplicator
from app.pipeline.staff_filter import StaffFilter
from app.pipeline.tripwire import TripwireDetector
from app.pipeline.zone_tracker import ZoneTracker

logger = logging.getLogger(__name__)

_BATCH_SIZE = 100
_TRACK_DISAPPEAR_FRAMES = 30  # flush zone tracker after N frames of no detection


def _make_visitor_id(camera_id: str, track_id: str) -> str:
    """Generate a stable visitor_id for the session."""
    raw = f"{STORE_ID}_{camera_id}_{track_id}"
    h = hashlib.md5(raw.encode()).hexdigest()[:8]
    return f"VIS_{h}"


def _epoch_to_iso(epoch: float) -> str:
    return datetime.fromtimestamp(epoch, tz=timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def process_camera(
    camera_id: str,
    video_path: str,
    db_path: str,
    reentry_dedup: ReentryDeduplicator,
    clip_start_epoch: float | None = None,
) -> dict:
    """
    Process a single camera's video file synchronously.

    Emits structured events matching the problem statement's event schema:
    - Entry cameras: ENTRY, EXIT, REENTRY
    - Floor cameras: ZONE_ENTER, ZONE_EXIT, ZONE_DWELL
    - Billing cameras: BILLING_QUEUE_JOIN, ZONE_EXIT, ZONE_DWELL

    Uses the video file's modification time as the base timestamp if not provided.
    """
    role = CAMERA_ROLES.get(camera_id, "entry")
    exclusion_zones = EXCLUSION_ZONES.get(camera_id, [])
    staff_filter = StaffFilter(exclusion_zones=exclusion_zones)
    group_detector = GroupDetector()

    # Tripwire for entry cameras
    tripwire: TripwireDetector | None = None
    if role == "entry":
        tw_cfg = TRIPWIRE_CONFIGS.get(camera_id, [[0.0, 0.5], [1.0, 0.5]])
        tripwire = TripwireDetector(tw_cfg[0], tw_cfg[1])

    # Zone tracker for floor and billing cameras
    zone_tracker: ZoneTracker | None = None
    if role == "floor":
        zone_tracker = ZoneTracker(FLOOR_ZONE_POLYGONS, settings.zone_dwell_interval_secs, is_billing=False)
    elif role == "billing":
        zone_tracker = ZoneTracker({"BILLING": BILLING_ZONE_POLYGON}, settings.zone_dwell_interval_secs, is_billing=True)

    cap = cv2.VideoCapture(video_path)
    if not cap.isOpened():
        raise RuntimeError(f"Cannot open video: {video_path}")

    fps = cap.get(cv2.CAP_PROP_FPS) or 25.0
    total_frames = int(cap.get(cv2.CAP_PROP_FRAME_COUNT))
    frame_w = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH))
    frame_h = int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT))

    # Use video file mtime as clip start epoch for realistic timestamps
    if clip_start_epoch is None:
        try:
            clip_start_epoch = Path(video_path).stat().st_mtime
        except Exception:
            clip_start_epoch = time.time() - total_frames / fps

    logger.info(
        "Processing camera",
        extra={
            "camera_id": camera_id,
            "role": role,
            "video_path": video_path,
            "total_frames": total_frames,
            "fps": fps,
            "resolution": f"{frame_w}x{frame_h}",
        },
    )

    try:
        from ultralytics import YOLO
        model = YOLO(settings.yolo_model)
    except Exception as exc:
        logger.error("Failed to load YOLO model", extra={"error": str(exc)})
        cap.release()
        raise

    events_batch: list[tuple] = []
    frame_idx = 0
    entry_count = 0
    zone_event_count = 0
    start_time = time.time()

    # Track entry times for entry cameras (visitor_id → entry_epoch)
    entry_times: dict[str, float] = {}
    # Track session sequences per visitor_id
    session_seqs: dict[str, int] = {}
    # Tracks seen in this video (for disappearance detection)
    active_tracks: dict[str, int] = {}  # track_id → last_seen_frame

    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row

    try:
        cur = conn.execute(
            "INSERT INTO pipeline_runs (store_id, camera_id, started_at, status) VALUES (?,?,?,'running')",
            (STORE_ID, camera_id, start_time),
        )
        run_id = cur.lastrowid
        conn.commit()

        while True:
            ret, frame = cap.read()
            if not ret:
                break

            frame_idx += 1
            timestamp_epoch = clip_start_epoch + frame_idx / fps

            results = model.track(
                frame,
                persist=True,
                classes=[0],
                conf=settings.yolo_conf,
                iou=settings.yolo_iou,
                verbose=False,
            )

            current_frame_tracks: set[str] = set()

            if results and results[0].boxes is not None:
                boxes = results[0].boxes

                for box in boxes:
                    if box.id is None:
                        continue

                    track_id = str(int(box.id.item()))
                    x1n, y1n, x2n, y2n = _xyxy_normalized(box, frame_w, frame_h)
                    cx = (x1n + x2n) / 2
                    cy = (y1n + y2n) / 2
                    conf = float(box.conf.item()) if box.conf is not None else 0.0

                    active_tracks[track_id] = frame_idx
                    current_frame_tracks.add(track_id)

                    is_staff = staff_filter.is_staff(frame, x1n, y1n, x2n, y2n, frame_w, frame_h)
                    visitor_id = _make_visitor_id(camera_id, track_id)

                    if role == "entry" and tripwire is not None:
                        crossing = tripwire.update(track_id, cx, cy)
                        if crossing is None:
                            continue

                        if crossing.direction == "entry":
                            is_reentry = not reentry_dedup.should_record_entry(camera_id, track_id, timestamp_epoch)
                            event_type = "REENTRY" if is_reentry else "ENTRY"
                            group_id = group_detector.add_crossing(track_id, "entry", timestamp_epoch)

                            seq = _next_seq(session_seqs, visitor_id)
                            events_batch.append(_row(
                                event_type, visitor_id, camera_id,
                                timestamp_epoch, conf, is_staff,
                                None, 0, None, None, seq,
                            ))
                            if not is_staff:
                                entry_times[visitor_id] = timestamp_epoch
                                entry_count += 1

                        else:  # exit
                            dwell_ms = 0
                            if visitor_id in entry_times:
                                dwell_ms = max(0, int((timestamp_epoch - entry_times.pop(visitor_id)) * 1000))
                            group_detector.add_crossing(track_id, "exit", timestamp_epoch)

                            seq = _next_seq(session_seqs, visitor_id)
                            events_batch.append(_row(
                                "EXIT", visitor_id, camera_id,
                                timestamp_epoch, conf, is_staff,
                                None, dwell_ms, None, None, seq,
                            ))

                    elif role in ("floor", "billing") and zone_tracker is not None:
                        zone_events = zone_tracker.update(track_id, cx, cy, timestamp_epoch)
                        for ze in zone_events:
                            seq = _next_seq(session_seqs, visitor_id)
                            queue_depth = ze.queue_depth
                            sku_zone = ze.zone_id if role == "floor" else None
                            events_batch.append(_row(
                                ze.event_type, visitor_id, camera_id,
                                timestamp_epoch, conf, is_staff,
                                ze.zone_id, ze.dwell_ms, queue_depth, sku_zone, seq,
                            ))
                            zone_event_count += 1

            # Flush zone events for tracks that disappeared
            if zone_tracker is not None:
                stale_tracks = [
                    tid for tid, last_frame in list(active_tracks.items())
                    if frame_idx - last_frame > _TRACK_DISAPPEAR_FRAMES
                ]
                for stale_tid in stale_tracks:
                    flush_visitor_id = _make_visitor_id(camera_id, stale_tid)
                    flush_events = zone_tracker.flush_track(stale_tid, timestamp_epoch)
                    for ze in flush_events:
                        seq = _next_seq(session_seqs, flush_visitor_id)
                        events_batch.append(_row(
                            ze.event_type, flush_visitor_id, camera_id,
                            timestamp_epoch, 0.5, False,
                            ze.zone_id, ze.dwell_ms, None, None, seq,
                        ))
                    del active_tracks[stale_tid]

            if frame_idx % _BATCH_SIZE == 0 and events_batch:
                _flush_events(conn, events_batch)
                events_batch.clear()

            if frame_idx % 1000 == 0:
                elapsed = time.time() - start_time
                logger.info(
                    "Progress",
                    extra={
                        "camera_id": camera_id,
                        "frame": frame_idx,
                        "of": total_frames,
                        "fps_actual": round(frame_idx / elapsed, 1),
                        "entries": entry_count,
                        "zone_events": zone_event_count,
                    },
                )

        # Flush remaining
        if events_batch:
            _flush_events(conn, events_batch)

        duration = time.time() - start_time
        conn.execute(
            "UPDATE pipeline_runs SET finished_at=?, frames_proc=?, status='done' WHERE id=?",
            (time.time(), frame_idx, run_id),
        )
        conn.commit()

        logger.info(
            "Camera complete",
            extra={
                "camera_id": camera_id,
                "role": role,
                "frames_processed": frame_idx,
                "entries": entry_count,
                "zone_events": zone_event_count,
                "duration_seconds": round(duration, 1),
            },
        )
        return {
            "camera_id": camera_id,
            "role": role,
            "entries": entry_count,
            "zone_events": zone_event_count,
            "frames": frame_idx,
        }

    except Exception as exc:
        if 'run_id' in dir():
            conn.execute(
                "UPDATE pipeline_runs SET status='failed' WHERE id=?", (run_id,)
            )
            conn.commit()
        logger.error("Camera processing failed", extra={"camera_id": camera_id, "error": str(exc)})
        raise
    finally:
        cap.release()
        conn.close()


def _next_seq(session_seqs: dict[str, int], visitor_id: str) -> int:
    n = session_seqs.get(visitor_id, 0) + 1
    session_seqs[visitor_id] = n
    return n


def _row(
    event_type: str,
    visitor_id: str,
    camera_id: str,
    timestamp_epoch: float,
    confidence: float,
    is_staff: bool,
    zone_id: str | None,
    dwell_ms: int,
    queue_depth: int | None,
    sku_zone: str | None,
    session_seq: int,
) -> tuple:
    return (
        str(uuid.uuid4()),           # event_id
        STORE_ID,                    # store_id
        camera_id,                   # camera_id
        visitor_id,                  # visitor_id
        event_type,                  # event_type
        _epoch_to_iso(timestamp_epoch),  # timestamp ISO-8601
        timestamp_epoch,             # timestamp_epoch
        zone_id,                     # zone_id
        dwell_ms,                    # dwell_ms
        int(is_staff),               # is_staff
        round(confidence, 4),        # confidence
        queue_depth,                 # queue_depth (metadata)
        sku_zone,                    # sku_zone (metadata)
        session_seq,                 # session_seq (metadata)
    )


def _xyxy_normalized(box: object, frame_w: int, frame_h: int) -> tuple[float, float, float, float]:
    xyxy = box.xyxy[0].tolist()  # type: ignore[attr-defined]
    x1, y1, x2, y2 = xyxy
    return x1 / frame_w, y1 / frame_h, x2 / frame_w, y2 / frame_h


def _flush_events(conn: sqlite3.Connection, events: list[tuple]) -> None:
    conn.executemany(
        """INSERT OR IGNORE INTO events
           (event_id, store_id, camera_id, visitor_id, event_type,
            timestamp, timestamp_epoch, zone_id, dwell_ms, is_staff,
            confidence, queue_depth, sku_zone, session_seq)
           VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
        events,
    )
    conn.commit()
