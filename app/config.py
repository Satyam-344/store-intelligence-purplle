from __future__ import annotations

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    # Paths
    video_dir: str = "./videos"
    database_url: str = "sqlite+aiosqlite:///./data/store.db"
    store_layout_path: str = "./store_layout.json"

    # YOLO
    yolo_model: str = "yolov11n.pt"
    yolo_conf: float = 0.4
    yolo_iou: float = 0.5

    # Re-entry deduplication cooldown in seconds (30 minutes default)
    reentry_cooldown_secs: int = 1800

    # Staff detection
    staff_yellow_ratio_threshold: float = 0.15

    # Anomaly detection thresholds
    anomaly_spike_multiplier: float = 2.0
    anomaly_long_dwell_secs: int = 3600

    # Funnel dwell thresholds (seconds)
    funnel_browsed_secs: int = 30
    funnel_engaged_secs: int = 120

    # Zone dwell emit interval (seconds)
    zone_dwell_interval_secs: int = 30

    # Logging
    log_level: str = "INFO"

    # Pipeline control
    skip_pipeline: bool = False
    pipeline_parallel: bool = False


settings = Settings()

# ─── Store and Camera Configuration ────────────────────────────────────────────
# Each store has 3 camera types: entry, floor, billing
# Coordinates are normalized 0-1 (relative to frame width/height)
# Run scripts/preview_tripwire.py to visually calibrate these values

STORE_ID = "STORE_BLR_002"

# Camera type to ID mapping (matches store_layout.json)
CAMERA_TYPES = {
    "entry":   "CAM_ENTRY_01",
    "floor":   "CAM_FLOOR_01",
    "billing": "CAM_BILLING_01",
}

# Camera video file names (relative to VIDEO_DIR)
# Based on visual inspection of first frames:
#   CAM 1 → Inside store, customers browsing product shelves (floor camera)
#   CAM 2 → Entrance from inside, door visible on LEFT side (entry camera)
#   CAM 3 → Entrance from OUTSIDE, glass facade + Purplle sign (entry camera)
#   CAM 4 → Back room / stockroom — NOT a customer area, SKIPPED
#   CAM 5 → Billing counter with checkout terminals (billing camera)
CAMERA_FILES = {
    "CAM_FLOOR_01":   "CAM 1.mp4",   # inside floor, browsing customers
    "CAM_ENTRY_01":   "CAM 2.mp4",   # entrance from inside (door on left, x≈0.12)
    "CAM_ENTRY_02":   "CAM 3.mp4",   # entrance from outside (glass door, x≈0.50)
    # CAM 4 omitted: back room, no customer traffic
    "CAM_BILLING_01": "CAM 5.mp4",   # billing counter
}

# Camera processing roles
# "entry"   → TripwireDetector for ENTRY/EXIT events
# "floor"   → ZoneTracker for ZONE_ENTER/EXIT/DWELL events
# "billing" → ZoneTracker + queue depth for BILLING_QUEUE_JOIN/ABANDON
CAMERA_ROLES = {
    "CAM_ENTRY_01":   "entry",
    "CAM_ENTRY_02":   "entry",
    "CAM_FLOOR_01":   "floor",
    "CAM_BILLING_01": "billing",
}

# Tripwire coordinates: [[x1,y1], [x2,y2]] in normalized 0-1 coords
# Calibrated from visual inspection of first frames:
#   CAM_ENTRY_01 (CAM 2): door is on the LEFT side at x≈0.12 — vertical line
#   CAM_ENTRY_02 (CAM 3): glass facade door threshold at x≈0.50 — vertical line
TRIPWIRE_CONFIGS = {
    "CAM_ENTRY_01": [[0.12, 0.0], [0.12, 1.0]],   # vertical at x=0.12 (inside-view entrance)
    "CAM_ENTRY_02": [[0.40, 0.0], [0.40, 1.0]],   # vertical at x=0.40 (glass facade threshold)
}

# Zone polygon definitions for CAM_FLOOR_01 (CAM 1: inside store browsing)
# Camera shows product shelves at TOP/BACK, open floor in MIDDLE/BOTTOM.
# Left side products: SKINCARE/HAIRCARE  |  Right side: MAKEUP/FRAGRANCE
# Calibrated from visual inspection of first frame.
FLOOR_ZONE_POLYGONS = {
    "SKINCARE":  [[0.0, 0.0], [0.5, 0.0], [0.5, 0.55], [0.0, 0.55]],   # top-left
    "MAKEUP":    [[0.5, 0.0], [1.0, 0.0], [1.0, 0.55], [0.5, 0.55]],   # top-right
    "HAIRCARE":  [[0.0, 0.55], [0.5, 0.55], [0.5, 1.0], [0.0, 1.0]],   # bottom-left
    "FRAGRANCE": [[0.5, 0.55], [1.0, 0.55], [1.0, 1.0], [0.5, 1.0]],   # bottom-right
}

# Billing zone polygon — covers the counter area in CAM_BILLING_01 (CAM 5)
# Counter is on the LEFT half of frame; right half is product display screen.
BILLING_ZONE_POLYGON = [[0.0, 0.0], [0.55, 0.0], [0.55, 1.0], [0.0, 1.0]]

# Staff exclusion zones per camera (polygons in normalized 0-1)
# Billing camera: staff operate exclusively behind the counter on the left side
EXCLUSION_ZONES: dict[str, list[list[list[float]]]] = {
    "CAM_ENTRY_01":   [],
    "CAM_ENTRY_02":   [],
    "CAM_FLOOR_01":   [],
    "CAM_BILLING_01": [[[0.0, 0.0], [0.20, 0.0], [0.20, 1.0], [0.0, 1.0]]],  # counter staff zone
}
