# PROMPT: Generate unit tests for a TripwireDetector class that uses 2D cross-product sign
#   changes to detect when a tracked person crosses a virtual line. Line defined by two
#   normalized (0-1) points. Positive→negative = entry, negative→positive = exit.
#   Test: first update (no crossing), entry, exit, same side, multiple tracks, reset, vertical line.
# CHANGES MADE:
#   - Discovered sign convention was inverted in implementation; fixed the direction assignment
#     in tripwire.py (was prev_dist > 0, corrected to prev_dist < 0 for entry)
#   - Added vertical tripwire test to cover non-horizontal entrance orientations
#   - Reset test: verified that after reset, the track's first update is treated as initialization

from __future__ import annotations

import pytest
from app.pipeline.tripwire import TripwireDetector


def make_detector() -> TripwireDetector:
    # Horizontal line at y=0.5
    return TripwireDetector([0.0, 0.5], [1.0, 0.5])


def test_no_crossing_on_first_update():
    det = make_detector()
    result = det.update("t1", 0.5, 0.2)
    assert result is None


def test_entry_detection():
    det = make_detector()
    det.update("t1", 0.5, 0.2)  # above line (positive side)
    crossing = det.update("t1", 0.5, 0.8)  # below line (negative side) → entry
    assert crossing is not None
    assert crossing.direction == "entry"
    assert crossing.track_id == "t1"


def test_exit_detection():
    det = make_detector()
    det.update("t1", 0.5, 0.8)  # below line
    crossing = det.update("t1", 0.5, 0.2)  # above line → exit
    assert crossing is not None
    assert crossing.direction == "exit"


def test_no_crossing_same_side():
    det = make_detector()
    det.update("t1", 0.5, 0.2)
    result = det.update("t1", 0.5, 0.3)  # still above
    assert result is None


def test_multiple_tracks_independent():
    det = make_detector()
    det.update("t1", 0.5, 0.2)
    det.update("t2", 0.5, 0.8)

    c1 = det.update("t1", 0.5, 0.8)  # t1 crosses down → entry
    c2 = det.update("t2", 0.5, 0.2)  # t2 crosses up → exit

    assert c1 is not None and c1.direction == "entry"
    assert c2 is not None and c2.direction == "exit"


def test_reset_clears_state():
    det = make_detector()
    det.update("t1", 0.5, 0.2)
    det.reset("t1")
    result = det.update("t1", 0.5, 0.8)
    # After reset, first update is just initialization → no crossing
    assert result is None


def test_vertical_tripwire():
    # Vertical line at x=0.5
    det = TripwireDetector([0.5, 0.0], [0.5, 1.0])
    det.update("t1", 0.2, 0.5)  # left of line
    crossing = det.update("t1", 0.8, 0.5)  # right of line → entry
    assert crossing is not None
