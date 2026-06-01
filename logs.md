# Logging Conventions

## Format

All logs use structured JSON format. Every log entry includes:

```json
{
  "timestamp": "2026-04-10T14:32:15.123Z",
  "level": "INFO",
  "logger": "store_intelligence.pipeline.camera_processor",
  "message": "Camera 1 processing started",
  "camera_id": 1,
  "frame": 0
}
```

## Setup

Logging is configured in `app/observability/metrics_exporter.py` via:

```python
import logging
import json

class JSONFormatter(logging.Formatter):
    def format(self, record):
        log = {
            "timestamp": self.formatTime(record, "%Y-%m-%dT%H:%M:%S.%fZ"),
            "level": record.levelname,
            "logger": record.name,
            "message": record.getMessage(),
        }
        if hasattr(record, "extra"):
            log.update(record.extra)
        return json.dumps(log)
```

## Logger Names and Levels

| Logger | Default Level | Purpose |
|--------|--------------|---------|
| `store_intelligence.pipeline.runner` | INFO | Per-camera run start/finish, errors |
| `store_intelligence.pipeline.camera_processor` | INFO | Frame count, detection rate, events emitted |
| `store_intelligence.pipeline.tripwire` | DEBUG | Per-crossing events (verbose, disable in prod) |
| `store_intelligence.pipeline.staff_filter` | DEBUG | Staff detection decisions |
| `store_intelligence.business.kpi` | INFO | KPI computation results |
| `store_intelligence.business.anomaly_engine` | INFO | Anomalies detected |
| `store_intelligence.api` | INFO | HTTP request/response (handled by uvicorn access log) |

## Key Log Events

### Pipeline events

```json
// Pipeline start
{"level": "INFO", "message": "Starting pipeline", "cameras": [1,2,3,4,5], "video_dir": "/app/videos"}

// Camera processing start
{"level": "INFO", "message": "Processing camera", "camera_id": 1, "video_path": "/app/videos/CAM 1.mp4", "total_frames": 54000}

// Per-100-frame progress
{"level": "DEBUG", "message": "Progress", "camera_id": 1, "frame": 100, "fps": 4.2, "entries": 3, "exits": 1}

// Camera done
{"level": "INFO", "message": "Camera complete", "camera_id": 1, "frames_processed": 54000, "entries": 47, "exits": 43, "duration_seconds": 3812}

// Entry event
{"level": "DEBUG", "message": "Entry recorded", "camera_id": 1, "track_id": "42", "is_staff": false, "group_id": null, "confidence": 0.87}

// Exit event
{"level": "DEBUG", "message": "Exit recorded", "camera_id": 1, "track_id": "42", "dwell_seconds": 312}

// Re-entry suppressed
{"level": "DEBUG", "message": "Re-entry suppressed (cooldown)", "camera_id": 1, "track_id": "42", "last_seen_seconds_ago": 450}
```

### Anomaly events

```json
{"level": "WARNING", "message": "Anomaly detected", "type": "spike", "description": "Entry rate 3.2x baseline at 14:32", "severity": "high"}
{"level": "WARNING", "message": "Anomaly detected", "type": "long_dwell", "description": "Track cam3_t42 in store for 3720s", "severity": "medium"}
```

### API events

```json
{"level": "INFO", "message": "Metrics requested", "unique_visitors": 198, "conversion_rate": 0.34}
```

## Log Levels Guide

- **DEBUG**: Verbose per-event data (frame-by-frame, individual crossings) — disable in production
- **INFO**: Significant state transitions (camera start/finish, anomalies, API calls)
- **WARNING**: Anomaly conditions, degraded performance (low FPS, skipped frames)
- **ERROR**: Failures that allow system to continue (one camera failed, DB write error)
- **CRITICAL**: Failures that halt the system (DB unreachable, no video files found)

## Log Suppression

To reduce noise during video processing, set in `.env`:

```
LOG_LEVEL=INFO       # Suppress DEBUG logs
PIPELINE_LOG_LEVEL=WARNING  # Suppress INFO pipeline logs too
```
