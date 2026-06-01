from __future__ import annotations

import aiosqlite
from fastapi import APIRouter, Depends, Query

from app.database import get_db
from app.models import EventItem, EventsResponse

router = APIRouter()


@router.get("/events", response_model=EventsResponse, tags=["raw"])
async def events(
    limit: int = Query(default=50, ge=1, le=500),
    event_type: str | None = Query(default=None),
    camera_id: int | None = Query(default=None),
    db: aiosqlite.Connection = Depends(get_db),
) -> EventsResponse:
    """
    Raw detection events from the pipeline.

    Supports filtering by event_type (entry/exit) and camera_id.
    Returns events ordered by most recent first.
    """
    params: list = []
    where_clauses = []

    if event_type:
        where_clauses.append("event_type = ?")
        params.append(event_type)
    if camera_id is not None:
        where_clauses.append("camera_id = ?")
        params.append(camera_id)

    where_sql = ("WHERE " + " AND ".join(where_clauses)) if where_clauses else ""

    async with db.execute(
        f"SELECT COUNT(*) FROM events {where_sql}", params
    ) as cur:
        row = await cur.fetchone()
        total = int(row[0]) if row else 0

    params_with_limit = params + [limit]
    async with db.execute(
        f"""SELECT id, event_type, track_id, camera_id, timestamp,
                   confidence, is_staff, group_id, dwell_secs
            FROM events {where_sql}
            ORDER BY timestamp DESC
            LIMIT ?""",
        params_with_limit,
    ) as cur:
        rows = await cur.fetchall()

    items = [
        EventItem(
            id=r[0],
            event_type=r[1],
            track_id=r[2],
            camera_id=r[3],
            timestamp=r[4],
            confidence=r[5],
            is_staff=bool(r[6]),
            group_id=r[7],
            dwell_secs=r[8],
        )
        for r in rows
    ]
    return EventsResponse(events=items, total=total)
