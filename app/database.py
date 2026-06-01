from __future__ import annotations

import logging
from contextlib import asynccontextmanager
from pathlib import Path
from typing import AsyncGenerator

import aiosqlite

from app.config import settings

logger = logging.getLogger(__name__)

_DB_PATH: str = ""


def _resolve_db_path() -> str:
    url = settings.database_url
    if url.startswith("sqlite+aiosqlite:///"):
        path = url[len("sqlite+aiosqlite:///"):]
    elif url.startswith("sqlite:///"):
        path = url[len("sqlite:///"):]
    else:
        path = url
    return path


async def init_db() -> None:
    global _DB_PATH
    _DB_PATH = _resolve_db_path()
    Path(_DB_PATH).parent.mkdir(parents=True, exist_ok=True)
    async with aiosqlite.connect(_DB_PATH) as db:
        await db.executescript(_SCHEMA_SQL)
        await db.commit()
    logger.info("Database initialized", extra={"db_path": _DB_PATH})


async def get_db() -> AsyncGenerator[aiosqlite.Connection, None]:
    if not _DB_PATH:
        raise RuntimeError("Database not initialized. Call init_db() first.")
    async with aiosqlite.connect(_DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        yield db


@asynccontextmanager
async def get_db_ctx() -> AsyncGenerator[aiosqlite.Connection, None]:
    """Async context manager for use in scripts (not FastAPI Depends)."""
    if not _DB_PATH:
        await init_db()
    async with aiosqlite.connect(_DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        yield db


def get_db_path() -> str:
    return _DB_PATH or _resolve_db_path()


_SCHEMA_SQL = """
-- Core event table matching the required event schema
CREATE TABLE IF NOT EXISTS events (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    event_id      TEXT    NOT NULL UNIQUE,          -- uuid-v4, globally unique
    store_id      TEXT    NOT NULL,                  -- e.g. STORE_BLR_002
    camera_id     TEXT    NOT NULL,                  -- e.g. CAM_ENTRY_01
    visitor_id    TEXT    NOT NULL,                  -- Re-ID token, unique per visit session
    event_type    TEXT    NOT NULL,                  -- ENTRY|EXIT|ZONE_ENTER|ZONE_EXIT|ZONE_DWELL|BILLING_QUEUE_JOIN|BILLING_QUEUE_ABANDON|REENTRY
    timestamp     TEXT    NOT NULL,                  -- ISO-8601 UTC
    timestamp_epoch REAL  NOT NULL,                  -- Unix epoch for range queries
    zone_id       TEXT,                              -- null for ENTRY/EXIT
    dwell_ms      INTEGER NOT NULL DEFAULT 0,        -- duration in milliseconds
    is_staff      INTEGER NOT NULL DEFAULT 0,        -- 0/1
    confidence    REAL    NOT NULL DEFAULT 1.0,
    queue_depth   INTEGER,                           -- metadata.queue_depth
    sku_zone      TEXT,                              -- metadata.sku_zone
    session_seq   INTEGER,                           -- metadata.session_seq
    created_at    REAL    NOT NULL DEFAULT (unixepoch('now'))
);

CREATE INDEX IF NOT EXISTS idx_events_event_id    ON events(event_id);
CREATE INDEX IF NOT EXISTS idx_events_store_id    ON events(store_id);
CREATE INDEX IF NOT EXISTS idx_events_visitor_id  ON events(visitor_id);
CREATE INDEX IF NOT EXISTS idx_events_event_type  ON events(event_type);
CREATE INDEX IF NOT EXISTS idx_events_timestamp   ON events(timestamp_epoch);
CREATE INDEX IF NOT EXISTS idx_events_store_type  ON events(store_id, event_type);

-- POS transactions for conversion rate computation
CREATE TABLE IF NOT EXISTS pos_transactions (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    store_id        TEXT    NOT NULL,
    transaction_id  TEXT    NOT NULL UNIQUE,
    timestamp       TEXT    NOT NULL,
    timestamp_epoch REAL    NOT NULL,
    basket_value_inr REAL   NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_pos_store_time ON pos_transactions(store_id, timestamp_epoch);

-- Pipeline execution tracking
CREATE TABLE IF NOT EXISTS pipeline_runs (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    store_id    TEXT    NOT NULL,
    camera_id   TEXT    NOT NULL,
    started_at  REAL,
    finished_at REAL,
    frames_proc INTEGER DEFAULT 0,
    status      TEXT    NOT NULL DEFAULT 'running'
);

-- Store registry (populated from store_layout.json or seed data)
CREATE TABLE IF NOT EXISTS stores (
    store_id    TEXT PRIMARY KEY,
    name        TEXT,
    city        TEXT,
    open_hour   INTEGER DEFAULT 10,
    close_hour  INTEGER DEFAULT 21,
    zones       TEXT    -- JSON array of zone names
);

-- Pre-computed KPI cache
CREATE TABLE IF NOT EXISTS kpi_cache (
    key        TEXT PRIMARY KEY,
    value      TEXT NOT NULL,
    updated_at REAL NOT NULL DEFAULT (unixepoch('now'))
);
"""
