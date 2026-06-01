from __future__ import annotations

import logging
import time

from app.config import settings

logger = logging.getLogger(__name__)


class ReentryDeduplicator:
    """
    Prevents double-counting visitors who re-enter the store within the cooldown window.

    Uses (camera_id, track_id) as the key because ByteTrack track IDs reset
    per video file, so the same integer can belong to different people across cameras.

    If a person re-enters after the cooldown, they are counted again as a new visit.
    """

    def __init__(self, cooldown_secs: int | None = None) -> None:
        self.cooldown_secs = cooldown_secs or settings.reentry_cooldown_secs
        # (camera_id, track_id) → timestamp of last recorded entry
        self._last_entry: dict[tuple[int, str], float] = {}

    def should_record_entry(self, camera_id: int, track_id: str, timestamp: float) -> bool:
        """
        Returns True if this entry should be recorded (first time or outside cooldown).
        Returns False if it's a re-entry within the cooldown window.
        """
        key = (camera_id, track_id)
        last = self._last_entry.get(key)

        if last is None:
            self._last_entry[key] = timestamp
            return True

        elapsed = timestamp - last
        if elapsed >= self.cooldown_secs:
            self._last_entry[key] = timestamp
            return True

        logger.debug(
            "Re-entry suppressed (cooldown)",
            extra={
                "camera_id": camera_id,
                "track_id": track_id,
                "last_seen_seconds_ago": round(elapsed, 1),
                "cooldown_secs": self.cooldown_secs,
            },
        )
        return False

    def record_exit(self, camera_id: int, track_id: str) -> None:
        """Optionally clear the last entry on confirmed exit (not required but supported)."""
        pass

    def reset(self) -> None:
        self._last_entry.clear()
