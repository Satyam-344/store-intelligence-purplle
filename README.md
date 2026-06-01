---
title: Store Intelligence Purplle
emoji: 🏪
colorFrom: purple
colorTo: indigo
sdk: docker
app_port: 7860
pinned: true
---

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

Primary store ID: **`STORE_BLR_002`**

```bash
curl https://satyam-27-store-intelligence.hf.space/stores/STORE_BLR_002/metrics
curl https://satyam-27-store-intelligence.hf.space/health
```

---

## Architecture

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
    ├── GET /stores/{id}/metrics
    ├── GET /stores/{id}/funnel
    ├── GET /stores/{id}/heatmap
    ├── GET /stores/{id}/anomalies
    └── GET /health
```

See [DESIGN.md](DESIGN.md) and [CHOICES.md](CHOICES.md) for full architecture and engineering decisions.
