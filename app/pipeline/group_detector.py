from __future__ import annotations

import logging
import uuid
from collections import deque
from dataclasses import dataclass

logger = logging.getLogger(__name__)

# Maximum time window (seconds) for considering crossings as a group
_GROUP_WINDOW_SECS = 2.0
# Minimum crossings in same direction to form a group
_MIN_GROUP_SIZE = 2


@dataclass
class PendingCrossing:
    track_id: str
    direction: str
    timestamp: float


class GroupDetector:
    """
    Identifies groups of people entering/exiting together.

    A group is defined as 2+ non-staff crossings in the same direction
    within a 2-second sliding window. All members of the group share
    the same group_id (UUID).

    Groups help downstream analysis understand social dynamics
    (families, couples) and prevent over-counting "unique" visit purposes.
    """

    def __init__(self, window_secs: float = _GROUP_WINDOW_SECS) -> None:
        self.window_secs = window_secs
        # Direction → deque of recent crossings
        self._pending: dict[str, deque[PendingCrossing]] = {
            "entry": deque(),
            "exit": deque(),
        }
        # track_id → group_id assigned
        self._assignments: dict[str, str] = {}

    def add_crossing(
        self, track_id: str, direction: str, timestamp: float
    ) -> str | None:
        """
        Register a crossing and return the group_id if this crossing is
        part of a group, else return None.
        """
        queue = self._pending[direction]

        # Evict crossings outside the time window
        while queue and (timestamp - queue[0].timestamp) > self.window_secs:
            queue.popleft()

        queue.append(PendingCrossing(track_id=track_id, direction=direction, timestamp=timestamp))

        if len(queue) >= _MIN_GROUP_SIZE:
            # Assign or retrieve group_id for all members in this window
            group_id = self._get_or_create_group_id(queue)
            for crossing in queue:
                self._assignments[crossing.track_id] = group_id
            logger.debug(
                "Group detected",
                extra={
                    "direction": direction,
                    "size": len(queue),
                    "group_id": group_id,
                    "track_ids": [c.track_id for c in queue],
                },
            )
            return group_id

        return None

    def _get_or_create_group_id(self, queue: deque[PendingCrossing]) -> str:
        # If any member already has a group_id, reuse it
        for crossing in queue:
            if crossing.track_id in self._assignments:
                return self._assignments[crossing.track_id]
        return str(uuid.uuid4())

    def reset(self) -> None:
        self._pending = {"entry": deque(), "exit": deque()}
        self._assignments.clear()
