from __future__ import annotations

import aiosqlite
from fastapi import APIRouter, Depends

from app.business.kpi import compute_metrics
from app.database import get_db
from app.models import MetricsResponse

router = APIRouter()


@router.get("/metrics", response_model=MetricsResponse, tags=["business"])
async def metrics(db: aiosqlite.Connection = Depends(get_db)) -> MetricsResponse:
    """
    Store KPIs computed from the processed CCTV event data.

    Returns footfall, unique visitors, average dwell time, conversion rate,
    peak hour, number of active cameras, and pipeline processing status.
    """
    data = await compute_metrics(db)
    return MetricsResponse(**data)
