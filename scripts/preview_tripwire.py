"""
scripts/preview_tripwire.py — Visualise tripwire lines AND zone polygons on first frames.

CRITICAL: Run this before executing ingest.py.
Open the saved PNG files in ./data/ and verify:
  - Red line crosses the store ENTRANCE (entry cameras)
  - Coloured polygons cover the correct floor zones (floor cameras)
  - Blue rectangle covers the billing area (billing camera)

If wrong, edit TRIPWIRE_CONFIGS and FLOOR_ZONE_POLYGONS in app/config.py.

Usage:
    python scripts/preview_tripwire.py
    python scripts/preview_tripwire.py --camera CAM_ENTRY_01
"""
from __future__ import annotations

import argparse
import sys
import os
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import cv2
import numpy as np

from app.config import (
    BILLING_ZONE_POLYGON,
    CAMERA_FILES,
    CAMERA_ROLES,
    EXCLUSION_ZONES,
    FLOOR_ZONE_POLYGONS,
    TRIPWIRE_CONFIGS,
    settings,
)

_ZONE_COLORS = {
    "SKINCARE":  (0, 255, 0),      # green
    "MAKEUP":    (255, 0, 0),      # blue
    "HAIRCARE":  (0, 165, 255),    # orange
    "FRAGRANCE": (147, 20, 255),   # purple
    "BILLING":   (0, 255, 255),    # yellow
}


def preview_camera(camera_id: str, save_dir: Path) -> None:
    filename = CAMERA_FILES.get(camera_id)
    if not filename:
        print(f"  No file configured for camera {camera_id}")
        return

    video_path = Path(settings.video_dir) / filename
    if not video_path.exists():
        print(f"  Video not found: {video_path}")
        return

    cap = cv2.VideoCapture(str(video_path))
    ret, frame = cap.read()
    cap.release()

    if not ret or frame is None:
        print(f"  Could not read frame from {video_path}")
        return

    h, w = frame.shape[:2]
    role = CAMERA_ROLES.get(camera_id, "entry")

    # Draw tripwire for entry cameras
    if role == "entry" and camera_id in TRIPWIRE_CONFIGS:
        p1_norm, p2_norm = TRIPWIRE_CONFIGS[camera_id]
        p1 = (int(p1_norm[0] * w), int(p1_norm[1] * h))
        p2 = (int(p2_norm[0] * w), int(p2_norm[1] * h))
        cv2.line(frame, p1, p2, (0, 0, 255), 3)
        cv2.putText(frame, f"ENTRY TRIPWIRE: {p1_norm} → {p2_norm}",
                    (10, 30), cv2.FONT_HERSHEY_SIMPLEX, 0.7, (0, 0, 255), 2)

    # Draw zone polygons for floor cameras
    if role == "floor":
        for zone_id, polygon in FLOOR_ZONE_POLYGONS.items():
            pts = np.array([[int(x * w), int(y * h)] for x, y in polygon], dtype=np.int32)
            color = _ZONE_COLORS.get(zone_id, (255, 255, 255))
            cv2.polylines(frame, [pts], isClosed=True, color=color, thickness=2)
            cx = int(np.mean([x * w for x, _ in polygon]))
            cy = int(np.mean([y * h for _, y in polygon]))
            cv2.putText(frame, zone_id, (cx - 30, cy), cv2.FONT_HERSHEY_SIMPLEX, 0.7, color, 2)

    # Draw billing zone for billing cameras
    if role == "billing":
        pts = np.array([[int(x * w), int(y * h)] for x, y in BILLING_ZONE_POLYGON], dtype=np.int32)
        cv2.polylines(frame, [pts], isClosed=True, color=(0, 255, 255), thickness=2)
        cv2.putText(frame, "BILLING ZONE", (10, 50), cv2.FONT_HERSHEY_SIMPLEX, 1.0, (0, 255, 255), 2)

    # Draw exclusion zones
    for zone in EXCLUSION_ZONES.get(camera_id, []):
        pts = np.array([[int(x * w), int(y * h)] for x, y in zone], dtype=np.int32)
        cv2.polylines(frame, [pts], isClosed=True, color=(0, 165, 255), thickness=2)

    # Header overlay
    cv2.putText(frame, f"CAM: {camera_id} | Role: {role} | {w}x{h}",
                (10, h - 15), cv2.FONT_HERSHEY_SIMPLEX, 0.6, (255, 255, 255), 2)

    save_path = save_dir / f"preview_{camera_id}.png"
    save_dir.mkdir(parents=True, exist_ok=True)
    cv2.imwrite(str(save_path), frame)
    print(f"  Saved: {save_path}")


def main() -> None:
    parser = argparse.ArgumentParser(description="Preview tripwire/zone overlays")
    parser.add_argument("--camera", type=str, default=None,
                        help="Camera ID (e.g. CAM_ENTRY_01). Default: all configured cameras")
    args = parser.parse_args()

    save_dir = Path("./data")
    print("=" * 65)
    print("CALIBRATION REQUIRED — Check each PNG before running pipeline")
    print("  Entry cameras: RED line must cross the store entrance door")
    print("  Floor cameras: Coloured polygons must match actual floor zones")
    print("  Billing camera: Yellow box must cover the billing counter area")
    print("=" * 65)

    cameras = [args.camera] if args.camera else list(CAMERA_FILES.keys())
    for cam_id in cameras:
        filename = CAMERA_FILES.get(cam_id, "")
        role = CAMERA_ROLES.get(cam_id, "entry")
        print(f"\n[{cam_id}] role={role}, file={filename}")
        preview_camera(cam_id, save_dir)

    print(f"\nOpen ./data/ to inspect preview PNGs.")
    print("Edit TRIPWIRE_CONFIGS or FLOOR_ZONE_POLYGONS in app/config.py if needed.")


if __name__ == "__main__":
    main()
