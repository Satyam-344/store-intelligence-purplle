# Store Intelligence System

AI-powered retail CCTV analytics for the Purplle Tech Challenge 2026.

Builds a complete pipeline from raw CCTV footage → structured events → real-time store analytics API.

---

## Quick Start (5 commands)

```bash
# 1. Clone and enter the project
git clone <repo-url> store-intelligence && cd store-intelligence

# 2. Install dependencies
pip install -e ".[dev]" && pip install rich httpx

# 3. Place video files in ./videos/ then calibrate camera zones
python scripts/preview_tripwire.py
# → Open ./data/preview_*.png, verify overlays, adjust app/config.py if needed

# 4. Run detection pipeline (processes all 5 cameras, ~2-4 hours on CPU)
python -m scripts.ingest

# 5. Start the API
uvicorn app.main:app --host 0.0.0.0 --port 8000
```

For immediate API testing **without** running the pipeline (uses synthetic data):
```bash
pip install -e ".[dev]" && pip install rich httpx
python scripts/seed_demo.py
uvicorn app.main:app --reload
```

---

## API Endpoints

| Method | Endpoint | Description |
|--------|----------|-------------|
| `POST` | `/events/ingest` | Ingest batch of detection events (idempotent by event_id) |
| `GET`  | `/stores/{id}/metrics` | Store KPIs: visitors, conversion rate, dwell, queue depth |
| `GET`  | `/stores/{id}/funnel` | Customer journey: Entry → Zone Visit → Billing → Purchase |
| `GET`  | `/stores/{id}/heatmap` | Zone visit frequency + avg dwell, normalised 0-100 |
| `GET`  | `/stores/{id}/anomalies` | Active anomalies with severity and suggested_action |
| `GET`  | `/health` | Service status + STALE_FEED warning per store |
| `GET`  | `/docs` | Interactive Swagger UI |
| `GET`  | `/metrics/prometheus` | Prometheus scrape endpoint |

Primary store ID: **`STORE_BLR_002`**

```bash
curl http://localhost:8000/stores/STORE_BLR_002/metrics
curl http://localhost:8000/health
```

---

## Ingest Events

Send detection events to the API (idempotent — safe to call twice):

```bash
curl -X POST http://localhost:8000/events/ingest \
  -H "Content-Type: application/json" \
  -d '{
    "events": [{
      "event_id": "550e8400-e29b-41d4-a716-446655440000",
      "store_id": "STORE_BLR_002",
      "camera_id": "CAM_ENTRY_01",
      "visitor_id": "VIS_a3f8c2",
      "event_type": "ENTRY",
      "timestamp": "2026-06-02T10:00:00Z",
      "dwell_ms": 0,
      "is_staff": false,
      "confidence": 0.91,
      "metadata": {"session_seq": 1}
    }]
  }'
```

---

## Live Dashboard (Part E)

```bash
# Terminal dashboard — shows metrics updating in real time
python scripts/dashboard.py --store STORE_BLR_002

# Custom API URL or refresh rate
python scripts/dashboard.py --url http://localhost:8000 --refresh 3
```

---

## Running the Detection Pipeline

### Step 1: Place videos
```
videos/
  CAM 1.mp4   ← Entry camera angle 1
  CAM 2.mp4   ← Entry camera angle 2
  CAM 3.mp4   ← Main floor camera
  CAM 4.mp4   ← Main floor camera 2
  CAM 5.mp4   ← Billing counter camera
```

### Step 2: Calibrate camera zones (critical)
```bash
python scripts/preview_tripwire.py
# Opens ./data/preview_CAM_ENTRY_01.png etc.
# Verify: red line sits on the store entrance door for entry cameras
#         coloured polygons cover correct floor zones for floor cameras
# Adjust: edit TRIPWIRE_CONFIGS or FLOOR_ZONE_POLYGONS in app/config.py
python scripts/preview_tripwire.py  # re-check after adjustments
```

### Step 3: Run pipeline
```bash
# Full pipeline (2-4 hours on CPU)
python -m scripts.ingest

# Or use the convenience script
bash scripts/run_pipeline.sh
```

### Camera roles (configured in app/config.py)
| Camera | File | Role | Events Emitted |
|--------|------|------|----------------|
| CAM_ENTRY_01 | CAM 1.mp4 | entry | ENTRY, EXIT, REENTRY |
| CAM_ENTRY_02 | CAM 2.mp4 | entry | ENTRY, EXIT, REENTRY |
| CAM_FLOOR_01 | CAM 3.mp4 | floor | ZONE_ENTER, ZONE_EXIT, ZONE_DWELL |
| CAM_FLOOR_02 | CAM 4.mp4 | floor | ZONE_ENTER, ZONE_EXIT, ZONE_DWELL |
| CAM_BILLING_01 | CAM 5.mp4 | billing | BILLING_QUEUE_JOIN, BILLING_QUEUE_ABANDON |

---

## Docker (optional)

```bash
# Ensure Docker Desktop is running
docker compose up

# With Prometheus
docker compose --profile observability up
```

The container runs `python -m scripts.ingest` first (pipeline), then starts the API. Set `SKIP_PIPELINE=true` to skip video processing and use existing DB data.

---

## Tests

```bash
pytest tests/ -v
# 37 tests covering: tripwire, re-entry, KPI, funnel, anomaly, API
```

---

## Architecture

See [DESIGN.md](DESIGN.md) for full system architecture.
See [CHOICES.md](CHOICES.md) for engineering decisions and trade-offs (including AI-assisted decisions).

```
CAM 1-5.mp4
    │
    ▼
YOLOv11n + ByteTrack (person detection + tracking)
    │
    ├── Entry cameras → TripwireDetector → ENTRY/EXIT/REENTRY events
    ├── Floor cameras → ZoneTracker     → ZONE_ENTER/EXIT/DWELL events
    └── Billing camera → ZoneTracker   → BILLING_QUEUE_JOIN/ABANDON events
    │
    ▼
SQLite (store.db) ← POST /events/ingest
    │
    ▼
FastAPI
    ├── GET /stores/{id}/metrics    (footfall, conversion rate, dwell)
    ├── GET /stores/{id}/funnel     (entry → zone → billing → purchase)
    ├── GET /stores/{id}/heatmap    (zone frequency, normalised 0-100)
    ├── GET /stores/{id}/anomalies  (queue spike, conversion drop, dead zone)
    └── GET /health                 (STALE_FEED warning)
```

---

## Project Structure

```
app/
  config.py          — camera configs, zone polygons, store ID
  database.py        — SQLite schema + async connection
  models.py          — Pydantic event schema and response models
  pipeline/
    camera_processor.py  — YOLO+ByteTrack inference loop, event emission
    tripwire.py          — normalized line-crossing detection
    zone_tracker.py      — floor/billing zone tracking
    staff_filter.py      — yellow-vest HSV staff detection
    reentry.py           — 30-min cooldown deduplication
    group_detector.py    — group entry detection
  api/
    ingest.py        — POST /events/ingest
    stores.py        — /stores/{id}/* routes
    health.py        — GET /health
  business/
    kpi.py           — footfall, dwell, conversion
    funnel_builder.py — session-based funnel
    anomaly_engine.py — spike, long_dwell, orphan_exit detection
scripts/
  ingest.py          — run full video pipeline
  seed_demo.py       — populate DB with synthetic data
  preview_tripwire.py — visualise camera overlays
  dashboard.py       — live terminal dashboard (Part E)
  run_pipeline.sh    — one-command pipeline runner
tests/               — 37 pytest tests
store_layout.json    — zone definitions for STORE_BLR_002
DESIGN.md            — system architecture + AI-assisted decisions
CHOICES.md           — engineering decisions and trade-offs
```
