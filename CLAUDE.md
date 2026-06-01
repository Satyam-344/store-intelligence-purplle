# Store Intelligence System — Project Contract

## Project Purpose

End-to-end retail CCTV analytics pipeline for the Purplle Tech Challenge 2026 (Round 2).
Processes 5 camera feeds offline, counts store visitors, and exposes business metrics via REST API.

## Architecture Summary

```
[CAM 1-5.mp4] → [YOLOv11n + ByteTrack] → [Tripwire Crossing Logic]
      ↓
[Staff Filter] → [Re-entry Dedup] → [Group Detector]
      ↓
[SQLite: store.db]  ←→  [FastAPI Server]
                              ↓
              /health  /metrics  /funnel  /anomalies  /events
                              ↓
                     [Prometheus /metrics/prometheus]
```

- **Pipeline**: YOLOv11n (nano, CPU-safe) + ByteTrack → virtual tripwire → SQLite events
- **API**: FastAPI serving `/metrics`, `/funnel`, `/anomalies`, `/events`, `/health`
- **Deployment**: Single Docker container via `docker compose up` (no GPU required)
- **Observability**: Structured JSON logging + Prometheus metrics endpoint

## Key Constraints

- CPU-only inference (YOLOv11n nano model, no CUDA required)
- Offline video processing (MP4 files, not live RTSP streams)
- SQLite for event storage (single-day scope, ~10k events max)
- No external cloud services required
- Conversion rate = dwell-time based (visitors who stayed >120s / unique entries)

## Critical Files

| File | Purpose |
|------|---------|
| `app/config.py` | All camera tripwire coordinates and settings live here |
| `app/pipeline/tripwire.py` | Core entry/exit line-crossing detection logic |
| `app/pipeline/camera_processor.py` | Per-camera YOLO+ByteTrack inference loop |
| `app/business/kpi.py` | Conversion rate, dwell time, footfall computations |
| `app/database.py` | SQLite schema + async connection pool |
| `DESIGN.md` | Judge-facing system architecture documentation |
| `CHOICES.md` | Judge-facing engineering decisions and trade-offs |

## Development Rules

See [rules.md](rules.md) for full coding standards.

**Key rules:**
- Run `docker compose up` to validate the system before any commit
- Camera tripwire coordinates are normalized 0–1; always run `python scripts/preview_tripwire.py` to calibrate them visually on actual video frames before pipeline execution
- Never commit `data/store.db` to git (it's a generated artifact)
- All API responses must be Pydantic-validated (no raw dicts from endpoints)
- Business logic lives in `app/business/`, NOT inside API route handlers

## Evaluation Targets

| Category | Marks | Key Success Criteria |
|----------|-------|---------------------|
| Detection Pipeline | 30 | Accurate entry/exit counts, re-entry handled, staff excluded |
| API & Business Logic | 35 | All endpoints correct, session-based funnel, anomalies detected |
| Production Readiness | 20 | `docker compose up` one-command, logs, Prometheus metrics, tests pass |
| Engineering Thinking | 15 | DESIGN.md + CHOICES.md are specific, not generic |

## Environment Variables

See `.env.example` for all configurable values. Key ones:
- `VIDEO_DIR` — path to MP4 files (default: `./videos`)
- `DATABASE_URL` — SQLite path (default: `sqlite+aiosqlite:////app/data/store.db`)
- `YOLO_MODEL` — model filename (default: `yolov11n.pt`)
- `REENTRY_COOLDOWN_SECS` — re-entry dedup window (default: `1800`)
- `SKIP_PIPELINE` — set to `true` to skip video processing and use existing DB data

## Running the System

```bash
# One-command full system (processes videos + starts API)
docker compose up

# With Prometheus observability
docker compose --profile observability up

# Local development (no Docker)
pip install -e ".[dev]"
python scripts/preview_tripwire.py   # calibrate first!
python -m scripts.ingest              # run video pipeline
uvicorn app.main:app --reload

# Seed demo data (skip video processing)
python scripts/seed_demo.py
uvicorn app.main:app --reload
```

## Session Notes

For Claude sessions working on this project:
- Check MEMORY.md for persisted context from prior sessions
- The tripwire coordinates in `config.py` may need camera-specific calibration
- The `data/` directory is git-ignored — run `seed_demo.py` or `ingest.py` to populate it
