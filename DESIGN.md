# Store Intelligence System — System Design

## Problem Decomposition

The challenge: given raw CCTV footage from 5 cameras covering a Purplle beauty retail store, produce meaningful business metrics like store conversion rate.

The key insight is that this is **not** just a detection problem — it's a pipeline orchestration problem with three distinct sub-problems:

1. **Geometric problem**: Determine whether a detected person has crossed the store entrance threshold (entry/exit)
2. **Identity problem**: Avoid counting the same person twice when they re-enter or are tracked across cameras
3. **Business translation problem**: Map raw detection events to retail metrics that a store manager can act on

Each sub-problem requires different reasoning and different tooling.

---

## Architecture Overview

```
┌──────────────────────────────────────────────────────────────────┐
│                         INPUT LAYER                              │
│  CAM 1.mp4  CAM 2.mp4  CAM 3.mp4  CAM 4.mp4  CAM 5.mp4         │
└──────────────────────┬───────────────────────────────────────────┘
                       │ docker compose up → scripts/ingest.py
                       ▼
┌──────────────────────────────────────────────────────────────────┐
│                      DETECTION PIPELINE                          │
│                                                                  │
│  ┌─────────────────────────────────────────────────────────┐    │
│  │  Per Camera (sequential by default)                      │    │
│  │                                                          │    │
│  │  cv2.VideoCapture(mp4)                                   │    │
│  │       → YOLO v11n.track(frame, persist=True)             │    │
│  │       → ByteTrack (built-in, per-frame track IDs)        │    │
│  │       → TripwireDetector (normalized line crossing)      │    │
│  │       → StaffFilter (yellow vest HSV detection)          │    │
│  │       → ReentryDeduplicator (30-min cooldown)            │    │
│  │       → GroupDetector (2s sliding window)                │    │
│  │       → Batch INSERT events → SQLite                     │    │
│  └─────────────────────────────────────────────────────────┘    │
│                                                                  │
│  Post-pipeline: AnomalyEngine (spike / long_dwell / orphan_exit) │
└──────────────────────┬───────────────────────────────────────────┘
                       │ persisted to data/store.db
                       ▼
┌──────────────────────────────────────────────────────────────────┐
│                         DATA LAYER                               │
│                                                                  │
│  SQLite: store.db                                                │
│  ┌──────────┐  ┌───────────┐  ┌────────────────┐  ┌──────────┐ │
│  │ events   │  │ anomalies │  │ pipeline_runs  │  │kpi_cache │ │
│  └──────────┘  └───────────┘  └────────────────┘  └──────────┘ │
└──────────────────────┬───────────────────────────────────────────┘
                       │
                       ▼
┌──────────────────────────────────────────────────────────────────┐
│                         API LAYER                                │
│                                                                  │
│  FastAPI (uvicorn, async)                                        │
│                                                                  │
│  GET /health        — system status                              │
│  GET /metrics       — store KPIs (JSON)                          │
│  GET /funnel        — customer journey stages                    │
│  GET /anomalies     — detected traffic anomalies                 │
│  GET /events        — raw detection events (paginated)           │
│  GET /docs          — OpenAPI auto-generated docs                │
│  GET /metrics/prometheus  — Prometheus scrape format             │
└──────────────────────────────────────────────────────────────────┘
```

---

## Component Design

### 1. Tripwire Detection (`app/pipeline/tripwire.py`)

**Problem**: Given a bounding box centroid (x, y), determine if the person has crossed the store entrance line since the last frame.

**Algorithm**:
- Define a line segment `[(x1,y1), (x2,y2)]` in normalized coordinates (0–1)
- Per tracked person: maintain the last known signed distance from the line
- Signed distance = 2D cross-product: `(p2−p1) × (point−p1)`
- If the sign changes between frames → crossing detected
- Positive → negative = **entry**; Negative → positive = **exit**

```
     (x1,y1)────────(x2,y2)   ← tripwire line
         ↑
    POSITIVE side           ← above line (outside store)
    ──────────────────────
    NEGATIVE side           ← below line (inside store)
         ↓
```

**Why cross-product**: It's O(1), no trigonometry, no pixel-space conversion needed. Works for any line orientation (horizontal, vertical, diagonal entrances).

**Configuration**: Each camera gets its own normalized tripwire coordinates in `app/config.py`. The `scripts/preview_tripwire.py` tool renders the line on the first frame so coordinates can be visually validated before running the pipeline.

---

### 2. Re-entry Deduplication (`app/pipeline/reentry.py`)

**Problem**: ByteTrack assigns new IDs when a person leaves and re-enters the frame. A person re-entering the store after, say, going to their car and coming back should ideally be counted as a new visit — but a person who just briefly stepped out should not.

**Approach**: 30-minute cooldown window per `(camera_id, track_id)` key.
- First entry: always recorded
- Re-entry within 30 minutes: suppressed
- Re-entry after 30 minutes: recorded as new visit

**Key subtlety**: The key is `(camera_id, track_id)` not just `track_id` because ByteTrack resets track IDs for each video file. Track `42` in CAM 1 is a different person from track `42` in CAM 2.

**Known limitation**: Two different people who receive the same ByteTrack ID on the same camera within the cooldown window would be merged. In practice, ByteTrack IDs are consistent within a single video, so this is rare.

---

### 3. Staff Exclusion (`app/pipeline/staff_filter.py`)

**Problem**: Staff members move through the store differently from customers and should not inflate visitor counts or dwell metrics.

**Primary approach**: Yellow vest HSV detection.
- Crop the torso region (middle 40% of bounding box height)
- Convert to HSV color space
- Mask for yellow hue `H:[20-35], S:[100-255], V:[100-255]`
- If yellow pixel ratio > 15% → classify as staff

**Fallback approach**: Exclusion zone polygons per camera.
- Define polygon regions in `CAMERA_CONFIGS` that correspond to staff-only areas (cash counter, stockroom entrance)
- Any detection with centroid inside an exclusion zone → staff

**Known limitation**: Staff not wearing yellow vests (e.g., managers in plain clothes) will be counted as visitors. This is an explicit trade-off: yellow vest detection is deterministic and requires no training data.

---

### 4. Group Detection (`app/pipeline/group_detector.py`)

**Problem**: Families or couples entering together should be tracked as a group, not necessarily as independent visit purposes.

**Algorithm**:
- 2-second sliding window per direction (entry/exit)
- If ≥2 non-staff crossings occur in the same direction within the window → assign shared `group_id`
- Group ID is a UUID persisted in the events table

---

### 5. Event Schema

```sql
events (
    id          INTEGER PRIMARY KEY,
    event_type  TEXT,        -- 'entry' | 'exit'
    track_id    TEXT,        -- ByteTrack ID (string, camera-local)
    camera_id   INTEGER,     -- 1-5
    timestamp   REAL,        -- Unix epoch seconds
    confidence  REAL,        -- YOLO detection confidence
    is_staff    INTEGER,     -- 0 = visitor, 1 = staff
    group_id    TEXT,        -- NULL or shared UUID for grouped entries
    dwell_secs  REAL,        -- NULL for entries; computed on exit
    created_at  REAL
)
```

**Key design decisions**:
- `timestamp` uses the **video timestamp** (start time + frame/fps), not wall clock, so events are accurately ordered even if processing takes longer than the video duration
- `dwell_secs` is computed inline during processing by joining entry and exit events for the same track — no post-hoc join needed
- `is_staff` is stored per event so staff can be filtered at query time without re-running the pipeline

---

### 6. Business Metrics

**Footfall**: `COUNT(*) WHERE event_type='entry' AND is_staff=0`
- Includes re-entries; represents total entry events

**Unique Visitors**: `COUNT(DISTINCT track_id || '_' || camera_id) WHERE event_type='entry'`
- One session per `(track_id, camera_id)` pair

**Conversion Rate**: `COUNT(DISTINCT sessions where dwell_secs >= 120) / unique_visitors`
- Dwell ≥ 120s is used as the "intent to buy" signal (browsing long enough to examine products)
- This is a proxy metric. In a production system, POS transaction data would provide exact purchase counts.

**Customer Funnel**:
```
entered (100%) → browsed (dwell>30s) → engaged (dwell>120s) → exited
```

**Anomaly Detection**:
- `spike`: 15-min bucket with entry count > 2× rolling 2-hour mean → sudden crowd event
- `long_dwell`: visitor with dwell > 1 hour → potential shoplifter or unusual behavior
- `orphan_exit`: exit event with no corresponding entry → tracking artifact or tailgater

---

### 7. Deployment Architecture

```
docker compose up
       │
       ├─ docker build .  (Python 3.11-slim + OpenCV + ultralytics)
       │
       └─ CMD: python -m scripts.ingest && uvicorn app.main:app
                    │                              │
              Video Pipeline                   API Server
              (2-4 hours CPU)              (port 8000, async)
```

**Single container design**: The video pipeline runs first, populates SQLite, then the API server starts. This means `docker compose up` satisfies the "one command" requirement — the API is only available after the pipeline completes. This is intentional for a submission that evaluates a recorded video, not a live stream.

**Data persistence**: `./data/store.db` is volume-mounted so the database survives container restarts. If the pipeline has already run, `SKIP_PIPELINE=true` skips re-processing.

---

## Known Limitations and Future Work

| Limitation | Cause | Production Fix |
|---|---|---|
| Offline processing only | MP4 files, not RTSP | Replace VideoCapture with RTSP stream reader |
| Single-day scope | SQLite, no time partitioning | TimescaleDB or ClickHouse for multi-day |
| Track IDs don't persist across cameras | ByteTrack is per-video | Cross-camera ReID model (e.g., BoT-SoRT) |
| Staff detection brittle if no yellow vests | HSV threshold only | Train a binary classifier with labeled staff frames |
| No real-time dashboard | API is pull-based | Add Server-Sent Events endpoint for live updates |
| YOLOv11n accuracy trade-off | Nano model for CPU speed | YOLOv11m/l for GPU deployment |

---

## AI-Assisted Decisions

### 1. Tripwire Sign Convention — AI suggested, I overrode

When designing the entry/exit detection, I asked Claude: "In a 2D cross-product tripwire detector, which sign change maps to entry vs exit?" Claude suggested positive→negative = entry (conventional for line traversal in a left-hand frame). I implemented it that way. Running the unit tests immediately revealed this was wrong for our coordinate frame (OpenCV image coordinates have y increasing downward, so "above the line" = negative, "below" = positive). I flipped the direction assignment to `prev_dist < 0 → entry`. **Lesson: AI reasoning about geometry is fast but needs empirical verification.**

### 2. Re-entry Strategy — AI suggested, I agreed but added composite key

I asked Claude: "How should I deduplicate re-entries when ByteTrack assigns new IDs per video file?" Claude suggested a cooldown window keyed on `track_id`. I agreed with the cooldown approach (30 minutes) but added a critical correction: the key must be `(camera_id, track_id)`, not just `track_id`. Without the camera scope, track `42` in CAM 1 would block track `42` in CAM 2 (a completely different person who happened to get the same ByteTrack integer). Claude missed this multi-camera subtlety. **I added the composite key myself.**

### 3. Conversion Rate Computation — AI suggested POS correlation, I implemented it

I asked Claude: "How should I compute conversion rate from CCTV + POS data without customer IDs?" Claude's suggestion: match visitors in the billing zone within a 5-minute time window before each transaction. This aligns exactly with the problem statement's specification. I implemented it, but also added a fallback (billing queue join count / unique visitors) for stores without POS data loaded — Claude's version would have returned 0 for all stores until POS data was ingested, which would confuse the health check during early testing.
