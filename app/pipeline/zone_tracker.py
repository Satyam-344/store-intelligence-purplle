from __future__ import annotations

import logging
from dataclasses import dataclass, field

import numpy as np

logger = logging.getLogger(__name__)


@dataclass
class ZoneEvent:
    track_id: str
    event_type: str      # ZONE_ENTER | ZONE_EXIT | ZONE_DWELL | BILLING_QUEUE_JOIN | BILLING_QUEUE_ABANDON
    zone_id: str
    dwell_ms: int = 0    # 0 for ENTER; milliseconds for EXIT/DWELL
    queue_depth: int | None = None


class ZoneTracker:
    """
    Tracks which named zone each person is currently occupying.

    Uses point-in-polygon (cv2.pointPolygonTest) to assign each detected
    centroid to a zone. Emits:
    - ZONE_ENTER when a track enters a new zone
    - ZONE_EXIT  when a track leaves a zone
    - ZONE_DWELL every `dwell_interval_secs` of continuous presence
    - BILLING_QUEUE_JOIN when entering the billing zone while queue_depth > 0
    - BILLING_QUEUE_ABANDON placeholder (resolved post-hoc via POS correlation)

    Zone polygons are defined in normalized (0-1) coordinates.
    """

    def __init__(
        self,
        zones: dict[str, list[list[float]]],
        dwell_interval_secs: int = 30,
        is_billing: bool = False,
    ) -> None:
        self.zones = zones  # zone_id → list of [x, y] polygon points
        self.dwell_interval_secs = dwell_interval_secs
        self.is_billing = is_billing

        # track_id → current zone_id (None = no zone)
        self._current_zone: dict[str, str | None] = {}
        # track_id → timestamp when they entered current zone
        self._zone_entry_time: dict[str, float] = {}
        # track_id → last dwell event timestamp
        self._last_dwell_emit: dict[str, float] = {}

        # For billing: current people count in zone (queue depth proxy)
        self._billing_occupants: set[str] = set()

    def update(
        self, track_id: str, cx: float, cy: float, timestamp: float
    ) -> list[ZoneEvent]:
        """
        Update tracker with the current centroid (normalized 0-1).
        Returns a list of ZoneEvents to emit (may be empty).
        """
        import cv2
        events: list[ZoneEvent] = []

        # Determine which zone the centroid is in
        new_zone: str | None = None
        for zone_id, polygon_pts in self.zones.items():
            polygon = np.array(polygon_pts, dtype=np.float32)
            result = cv2.pointPolygonTest(polygon, (float(cx), float(cy)), False)
            if result >= 0:  # inside or on boundary
                new_zone = zone_id
                break

        prev_zone = self._current_zone.get(track_id)

        # Zone transition
        if new_zone != prev_zone:
            # Emit EXIT for previous zone
            if prev_zone is not None:
                entry_time = self._zone_entry_time.get(track_id, timestamp)
                dwell_ms = max(0, int((timestamp - entry_time) * 1000))
                events.append(ZoneEvent(
                    track_id=track_id,
                    event_type="ZONE_EXIT",
                    zone_id=prev_zone,
                    dwell_ms=dwell_ms,
                ))
                if self.is_billing:
                    self._billing_occupants.discard(track_id)
                logger.debug(
                    "Zone exit",
                    extra={"track_id": track_id, "zone": prev_zone, "dwell_ms": dwell_ms},
                )

            # Emit ENTER for new zone
            if new_zone is not None:
                queue_depth = None
                event_type = "ZONE_ENTER"

                if self.is_billing:
                    queue_depth = len(self._billing_occupants)
                    if queue_depth > 0:
                        event_type = "BILLING_QUEUE_JOIN"
                    self._billing_occupants.add(track_id)

                events.append(ZoneEvent(
                    track_id=track_id,
                    event_type=event_type,
                    zone_id=new_zone,
                    dwell_ms=0,
                    queue_depth=queue_depth,
                ))
                self._zone_entry_time[track_id] = timestamp
                self._last_dwell_emit[track_id] = timestamp
                logger.debug(
                    "Zone enter",
                    extra={"track_id": track_id, "zone": new_zone, "queue_depth": queue_depth},
                )

            self._current_zone[track_id] = new_zone

        elif new_zone is not None:
            # Same zone — check if ZONE_DWELL should be emitted
            last_dwell = self._last_dwell_emit.get(track_id, timestamp)
            if (timestamp - last_dwell) >= self.dwell_interval_secs:
                entry_time = self._zone_entry_time.get(track_id, timestamp)
                dwell_ms = int((timestamp - entry_time) * 1000)
                events.append(ZoneEvent(
                    track_id=track_id,
                    event_type="ZONE_DWELL",
                    zone_id=new_zone,
                    dwell_ms=dwell_ms,
                ))
                self._last_dwell_emit[track_id] = timestamp
                logger.debug(
                    "Zone dwell",
                    extra={"track_id": track_id, "zone": new_zone, "dwell_ms": dwell_ms},
                )

        return events

    def get_billing_queue_depth(self) -> int:
        return len(self._billing_occupants)

    def flush_track(self, track_id: str, timestamp: float) -> list[ZoneEvent]:
        """Emit final EXIT if a track disappears from the frame."""
        events: list[ZoneEvent] = []
        current_zone = self._current_zone.get(track_id)
        if current_zone is not None:
            entry_time = self._zone_entry_time.get(track_id, timestamp)
            dwell_ms = max(0, int((timestamp - entry_time) * 1000))
            events.append(ZoneEvent(
                track_id=track_id,
                event_type="ZONE_EXIT",
                zone_id=current_zone,
                dwell_ms=dwell_ms,
            ))
            if self.is_billing:
                self._billing_occupants.discard(track_id)
        self._current_zone.pop(track_id, None)
        self._zone_entry_time.pop(track_id, None)
        self._last_dwell_emit.pop(track_id, None)
        return events

    def reset(self) -> None:
        self._current_zone.clear()
        self._zone_entry_time.clear()
        self._last_dwell_emit.clear()
        self._billing_occupants.clear()
