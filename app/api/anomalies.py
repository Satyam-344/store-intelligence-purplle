from __future__ import annotations

import aiosqlite
from fastapi import APIRouter, Depends

from app.business.anomaly_engine import get_anomalies
from app.database import get_db
from app.models import AnomaliesResponse, AnomalyItem

router = APIRouter()


@router.get("/anomalies", response_model=AnomaliesResponse, tags=["business"])
async def anomalies(db: aiosqlite.Connection = Depends(get_db)) -> AnomaliesResponse:
    """
    Detected anomalies in store traffic patterns.

    Types:
    - spike: sudden entry rate increase (>2x 2-hour rolling baseline)
    - long_dwell: visitor in store for >1 hour
    - orphan_exit: exit event with no corresponding entry (possible tracking artifact)
    """
    anomaly_data = await get_anomalies(db)
    items = [AnomalyItem(**a) for a in anomaly_data]
    return AnomaliesResponse(anomalies=items, total=len(items))
