from __future__ import annotations

import json
import logging
import logging.config

from fastapi import FastAPI
from prometheus_client import Gauge
from prometheus_fastapi_instrumentator import Instrumentator

from app.config import settings

logger = logging.getLogger(__name__)

# Custom Prometheus gauges for business metrics
footfall_gauge = Gauge("store_footfall_total", "Total entry events (non-staff)")
unique_visitors_gauge = Gauge("store_unique_visitors", "Unique visitor sessions")
avg_dwell_gauge = Gauge("store_avg_dwell_seconds", "Average visitor dwell time in seconds")
conversion_gauge = Gauge("store_conversion_rate", "Fraction of visitors who dwelt >120s (0-1)")
cameras_active_gauge = Gauge("store_cameras_active", "Number of cameras processed successfully")


def setup_logging() -> None:
    """Configure structured logging for the application."""
    log_config = {
        "version": 1,
        "disable_existing_loggers": False,
        "formatters": {
            "json": {
                "()": "app.observability.metrics_exporter.JSONFormatter",
            },
            "plain": {
                "format": "%(asctime)s | %(name)s | %(levelname)s | %(message)s",
            },
        },
        "handlers": {
            "console": {
                "class": "logging.StreamHandler",
                "formatter": "plain",
                "level": settings.log_level,
            },
        },
        "root": {
            "handlers": ["console"],
            "level": settings.log_level,
        },
        "loggers": {
            "uvicorn.access": {
                "handlers": ["console"],
                "level": "INFO",
                "propagate": False,
            },
        },
    }
    logging.config.dictConfig(log_config)


class JSONFormatter(logging.Formatter):
    """Structured JSON log formatter."""

    def format(self, record: logging.LogRecord) -> str:
        log: dict = {
            "timestamp": self.formatTime(record, "%Y-%m-%dT%H:%M:%S"),
            "level": record.levelname,
            "logger": record.name,
            "message": record.getMessage(),
        }
        if hasattr(record, "extra"):
            log.update(record.extra)
        # Include any extra fields attached to the log record
        for key, value in record.__dict__.items():
            if key not in {
                "name", "msg", "args", "created", "filename", "funcName",
                "levelname", "levelno", "lineno", "module", "msecs",
                "pathname", "process", "processName", "relativeCreated",
                "stack_info", "thread", "threadName", "exc_info", "exc_text",
                "message", "asctime",
            } and not key.startswith("_"):
                log[key] = value
        return json.dumps(log)


def setup_prometheus(app: FastAPI) -> None:
    """Attach Prometheus metrics to the FastAPI app."""
    Instrumentator(
        should_group_status_codes=True,
        should_ignore_untemplated=True,
        should_respect_env_var=False,
        should_instrument_requests_inprogress=True,
        excluded_handlers=["/metrics/prometheus"],
        inprogress_labels=True,
    ).instrument(app).expose(app, endpoint="/metrics/prometheus", include_in_schema=False)
    logger.info("Prometheus metrics endpoint registered at /metrics/prometheus")


async def update_business_gauges(db: object) -> None:
    """Refresh Prometheus business metric gauges from the KPI cache."""
    try:
        async with db.execute("SELECT value FROM kpi_cache WHERE key='metrics'") as cur:  # type: ignore[union-attr]
            row = await cur.fetchone()  # type: ignore[union-attr]
        if row:
            data = json.loads(row[0])
            footfall_gauge.set(data.get("footfall", 0))
            unique_visitors_gauge.set(data.get("unique_visitors", 0))
            avg_dwell_gauge.set(data.get("avg_dwell_time_seconds", 0))
            conversion_gauge.set(data.get("conversion_rate", 0))
            cameras_active_gauge.set(data.get("cameras_active", 0))
    except Exception as exc:
        logger.warning("Could not update business gauges", extra={"error": str(exc)})
