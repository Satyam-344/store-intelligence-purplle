from __future__ import annotations

import logging

import cv2
import numpy as np

from app.config import settings

logger = logging.getLogger(__name__)

# Yellow hue range in HSV (OpenCV HSV: H is 0-179, S/V are 0-255)
_YELLOW_H_MIN = 20
_YELLOW_H_MAX = 35
_YELLOW_S_MIN = 100
_YELLOW_S_MAX = 255
_YELLOW_V_MIN = 100
_YELLOW_V_MAX = 255


class StaffFilter:
    """
    Detects store staff by identifying yellow vest/uniform in the torso region
    of a detected person's bounding box.

    Uses HSV color thresholding. Falls back to exclusion zone check if provided.
    """

    def __init__(
        self,
        yellow_ratio_threshold: float | None = None,
        exclusion_zones: list[list[list[float]]] | None = None,
    ) -> None:
        self.yellow_ratio_threshold = (
            yellow_ratio_threshold or settings.staff_yellow_ratio_threshold
        )
        # Exclusion zones: list of polygons in normalized coords [[x,y], ...]
        self.exclusion_zones = exclusion_zones or []

    def is_staff(
        self,
        frame: np.ndarray,
        x1: float, y1: float, x2: float, y2: float,
        frame_w: int, frame_h: int,
    ) -> bool:
        """
        Returns True if the person at (x1,y1,x2,y2) is likely staff.
        Coordinates are normalized 0-1.
        """
        # Exclusion zone check first (faster, no image processing)
        cx_norm = (x1 + x2) / 2
        cy_norm = (y1 + y2) / 2
        if self._in_exclusion_zone(cx_norm, cy_norm):
            return True

        return self._yellow_vest_detected(frame, x1, y1, x2, y2, frame_w, frame_h)

    def _yellow_vest_detected(
        self,
        frame: np.ndarray,
        x1: float, y1: float, x2: float, y2: float,
        frame_w: int, frame_h: int,
    ) -> bool:
        try:
            # Convert normalized coords to pixel coords
            px1 = max(0, int(x1 * frame_w))
            py1 = max(0, int(y1 * frame_h))
            px2 = min(frame_w, int(x2 * frame_w))
            py2 = min(frame_h, int(y2 * frame_h))

            if px2 <= px1 or py2 <= py1:
                return False

            roi = frame[py1:py2, px1:px2]
            if roi.size == 0:
                return False

            # Focus on torso region (middle 40% vertically)
            h = roi.shape[0]
            torso_start = int(h * 0.3)
            torso_end = int(h * 0.7)
            torso_roi = roi[torso_start:torso_end, :]
            if torso_roi.size == 0:
                return False

            hsv = cv2.cvtColor(torso_roi, cv2.COLOR_BGR2HSV)
            lower = np.array([_YELLOW_H_MIN, _YELLOW_S_MIN, _YELLOW_V_MIN])
            upper = np.array([_YELLOW_H_MAX, _YELLOW_S_MAX, _YELLOW_V_MAX])
            mask = cv2.inRange(hsv, lower, upper)

            yellow_pixels = int(np.sum(mask > 0))
            total_pixels = torso_roi.shape[0] * torso_roi.shape[1]
            if total_pixels == 0:
                return False

            ratio = yellow_pixels / total_pixels
            is_staff = ratio >= self.yellow_ratio_threshold

            if is_staff:
                logger.debug(
                    "Staff detected via yellow vest",
                    extra={"yellow_ratio": round(ratio, 3), "threshold": self.yellow_ratio_threshold},
                )
            return is_staff
        except Exception:
            return False

    def _in_exclusion_zone(self, cx_norm: float, cy_norm: float) -> bool:
        for zone in self.exclusion_zones:
            polygon = np.array(zone, dtype=np.float32)
            point = (cx_norm, cy_norm)
            if cv2.pointPolygonTest(polygon, point, False) >= 0:
                return True
        return False
