from __future__ import annotations

from typing import Any

from pydantic import BaseModel, Field


# ─── Inbound Event Schema (matches the required output schema from the problem) ──

class EventMetadata(BaseModel):
    queue_depth: int | None = None
    sku_zone: str | None = None
    session_seq: int | None = None


class StoreEvent(BaseModel):
    event_id: str = Field(description="UUID-v4, globally unique")
    store_id: str = Field(description="e.g. STORE_BLR_002")
    camera_id: str = Field(description="e.g. CAM_ENTRY_01")
    visitor_id: str = Field(description="Re-ID token, unique per visit session")
    event_type: str = Field(description="ENTRY|EXIT|ZONE_ENTER|ZONE_EXIT|ZONE_DWELL|BILLING_QUEUE_JOIN|BILLING_QUEUE_ABANDON|REENTRY")
    timestamp: str = Field(description="ISO-8601 UTC")
    zone_id: str | None = None
    dwell_ms: int = Field(default=0, description="Duration in milliseconds; 0 for instantaneous")
    is_staff: bool = False
    confidence: float = Field(default=1.0, ge=0.0, le=1.0)
    metadata: EventMetadata = Field(default_factory=EventMetadata)


class IngestRequest(BaseModel):
    events: list[StoreEvent] = Field(max_length=500)


class IngestResult(BaseModel):
    accepted: int
    rejected: int
    duplicate: int
    errors: list[dict[str, Any]] = Field(default_factory=list)


# ─── API Response Models ──────────────────────────────────────────────────────

class ZoneDwellMetric(BaseModel):
    zone_id: str
    avg_dwell_ms: float
    visit_count: int


class StoreMetricsResponse(BaseModel):
    store_id: str
    unique_visitors: int
    conversion_rate: float = Field(description="POS-correlated: billing zone visitors who preceded a transaction")
    avg_dwell_ms: float = Field(description="Average total dwell time across all visitors")
    zone_dwell: list[ZoneDwellMetric] = Field(description="Per-zone average dwell + visit count")
    queue_depth_current: int = Field(description="Latest observed queue depth in billing zone")
    abandonment_rate: float = Field(description="Fraction of billing queue joiners who left without purchase")
    total_transactions: int
    window_start: str | None = None
    window_end: str | None = None


class FunnelStage(BaseModel):
    name: str
    count: int
    pct: float


class FunnelResponse(BaseModel):
    store_id: str
    stages: list[FunnelStage]
    session_count: int = Field(description="Total unique visitor sessions (no double-counting)")


class HeatmapZone(BaseModel):
    zone_id: str
    visit_frequency: int = Field(description="Number of visits to this zone")
    avg_dwell_ms: float
    score: float = Field(description="Normalised 0-100")
    data_confidence: bool = Field(description="False if fewer than 20 sessions in window")


class HeatmapResponse(BaseModel):
    store_id: str
    zones: list[HeatmapZone]
    total_sessions: int


class AnomalyItem(BaseModel):
    anomaly_id: str
    type: str = Field(description="QUEUE_SPIKE|CONVERSION_DROP|DEAD_ZONE|LONG_DWELL|ORPHAN_EXIT")
    severity: str = Field(description="INFO|WARN|CRITICAL")
    description: str
    suggested_action: str
    timestamp: str
    zone_id: str | None = None
    camera_id: str | None = None


class AnomaliesResponse(BaseModel):
    store_id: str
    anomalies: list[AnomalyItem]
    total: int


class StoreHealthStatus(BaseModel):
    store_id: str
    status: str = Field(description="OK|STALE_FEED|NO_DATA")
    last_event_timestamp: str | None = None
    lag_seconds: float | None = None
    cameras_active: list[str] = Field(default_factory=list)


class HealthResponse(BaseModel):
    status: str = Field(description="ok|degraded")
    db: str
    stores: list[StoreHealthStatus]
    pipeline: str
