from __future__ import annotations

import aiosqlite
from fastapi import APIRouter, Depends

from app.business.funnel_builder import build_funnel
from app.database import get_db
from app.models import FunnelResponse, FunnelStage

router = APIRouter()


@router.get("/funnel", response_model=FunnelResponse, tags=["business"])
async def funnel(db: aiosqlite.Connection = Depends(get_db)) -> FunnelResponse:
    """
    Customer journey funnel — stages from entry to engaged visit.

    Stages: entered → browsed (dwell>30s) → engaged (dwell>120s) → exited
    Session-based: no double counting per visitor.
    """
    stages_data = await build_funnel(db)
    stages = [FunnelStage(**s) for s in stages_data]
    return FunnelResponse(stages=stages)
