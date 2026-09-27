-- Needed for receiver.py's ON CONFLICT clause.
-- Partial unique index: only enforced when both columns are non-null.
CREATE UNIQUE INDEX IF NOT EXISTS uq_events_track_stage_pts
ON events (camera_id, track_id, event_stage, pts_ms)
WHERE track_id IS NOT NULL AND pts_ms IS NOT NULL;