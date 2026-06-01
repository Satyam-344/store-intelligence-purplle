from __future__ import annotations

import logging
from dataclasses import dataclass, field

import numpy as np

logger = logging.getLogger(__name__)


@dataclass
class CrossingEvent:
    track_id: str
    direction: str  # "entry" or "exit"
    cx: float  # normalized centroid x
    cy: float  # normalized centroid y


class TripwireDetector:
    """
    Detects when a tracked person crosses a virtual line (tripwire).

    The line is defined by two normalized (0-1) coordinates.
    Entry/exit direction is determined by the sign change of the
    cross-product between the person's centroid and the line vector.

    Sign convention:
      positive side → negative side = entry
      negative side → positive side = exit
    """

    def __init__(self, p1: list[float], p2: list[float]) -> None:
        self.p1 = np.array(p1, dtype=float)
        self.p2 = np.array(p2, dtype=float)
        # direction vector of the tripwire
        self._line_vec = self.p2 - self.p1
        # track_id → last known signed distance
        self._last_side: dict[str, float] = {}

    def _signed_distance(self, cx: float, cy: float) -> float:
        point = np.array([cx, cy], dtype=float)
        # 2D cross product: (p2-p1) × (point-p1)
        v = self._line_vec
        w = point - self.p1
        return float(v[0] * w[1] - v[1] * w[0])

    def update(self, track_id: str, cx: float, cy: float) -> CrossingEvent | None:
        """
        Update tracker with current centroid. Returns a CrossingEvent
        if the track crossed the tripwire since the last update, else None.
        """
        current_dist = self._signed_distance(cx, cy)

        if track_id not in self._last_side:
            self._last_side[track_id] = current_dist
            return None

        prev_dist = self._last_side[track_id]
        self._last_side[track_id] = current_dist

        # No crossing if staying on same side or exactly on the line
        if prev_dist == 0 or current_dist == 0:
            return None
        if (prev_dist > 0) == (current_dist > 0):
            return None

        # Sign changed → crossing detected
        # Negative side = outside store; positive side = inside store
        direction = "entry" if prev_dist < 0 else "exit"
        logger.debug(
            "Tripwire crossing",
            extra={"track_id": track_id, "direction": direction, "cx": cx, "cy": cy},
        )
        return CrossingEvent(track_id=track_id, direction=direction, cx=cx, cy=cy)

    def reset(self, track_id: str | None = None) -> None:
        if track_id is not None:
            self._last_side.pop(track_id, None)
        else:
            self._last_side.clear()
