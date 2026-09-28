-- Cross-camera plate matches — derived from events, refreshed by receiver.py
CREATE TABLE IF NOT EXISTS cross_camera_matches (
  match_id         BIGSERIAL PRIMARY KEY,
  normalized_plate TEXT        NOT NULL,
  cameras          TEXT[]      NOT NULL,
  sighting_count   INT         NOT NULL,
  first_seen       TIMESTAMPTZ,
  last_seen        TIMESTAMPTZ,
  window_sec       INT         NOT NULL,
  event_ids        BIGINT[]    NOT NULL,
  created_at       TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE INDEX IF NOT EXISTS idx_xcam_plate
  ON cross_camera_matches (normalized_plate, created_at DESC);

CREATE INDEX IF NOT EXISTS idx_xcam_cameras
  ON cross_camera_matches USING GIN (cameras);