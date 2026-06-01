# PROMPT: Generate unit tests for a ReentryDeduplicator class that suppresses duplicate
#   visitor ENTRY events within a cooldown window. Key: (camera_id, track_id). After cooldown
#   elapsed, re-entry is allowed. Test boundary conditions: exact cooldown, cameras independent,
#   tracks independent, reset.
# CHANGES MADE:
#   - Added boundary test at exactly cooldown_secs (should pass) and cooldown_secs-1 (should fail)
#   - Verified that different cameras with same track_id are treated independently
#     (ByteTrack resets IDs per video file so cam1/track42 ≠ cam2/track42)

from __future__ import annotations

import pytest
from app.pipeline.reentry import ReentryDeduplicator


def test_first_entry_always_recorded():
    dedup = ReentryDeduplicator(cooldown_secs=1800)
    assert dedup.should_record_entry(1, "track_1", 1000.0) is True


def test_immediate_reentry_suppressed():
    dedup = ReentryDeduplicator(cooldown_secs=1800)
    dedup.should_record_entry(1, "track_1", 1000.0)
    assert dedup.should_record_entry(1, "track_1", 1001.0) is False


def test_reentry_after_cooldown_recorded():
    dedup = ReentryDeduplicator(cooldown_secs=1800)
    dedup.should_record_entry(1, "track_1", 1000.0)
    assert dedup.should_record_entry(1, "track_1", 1000.0 + 1801) is True


def test_different_cameras_independent():
    dedup = ReentryDeduplicator(cooldown_secs=1800)
    dedup.should_record_entry(1, "track_1", 1000.0)
    # Same track_id on different camera = different key
    assert dedup.should_record_entry(2, "track_1", 1001.0) is True


def test_different_tracks_independent():
    dedup = ReentryDeduplicator(cooldown_secs=1800)
    dedup.should_record_entry(1, "track_1", 1000.0)
    assert dedup.should_record_entry(1, "track_2", 1001.0) is True


def test_reset_clears_all():
    dedup = ReentryDeduplicator(cooldown_secs=1800)
    dedup.should_record_entry(1, "track_1", 1000.0)
    dedup.reset()
    assert dedup.should_record_entry(1, "track_1", 1001.0) is True


def test_exact_cooldown_boundary():
    dedup = ReentryDeduplicator(cooldown_secs=1800)
    dedup.should_record_entry(1, "t1", 1000.0)
    # Exactly at boundary
    assert dedup.should_record_entry(1, "t1", 2800.0) is True
    # One second before boundary
    dedup2 = ReentryDeduplicator(cooldown_secs=1800)
    dedup2.should_record_entry(1, "t1", 1000.0)
    assert dedup2.should_record_entry(1, "t1", 2799.0) is False
