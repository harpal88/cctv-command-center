CREATE TABLE IF NOT EXISTS camera_health (
  health_id      BIGSERIAL PRIMARY KEY,
  camera_id      VARCHAR(50) NOT NULL REFERENCES cameras(camera_id) ON DELETE CASCADE,
  checked_at     TIMESTAMPTZ NOT NULL DEFAULT now(),
  status         VARCHAR(20) NOT NULL,
  fps            NUMERIC(5,2),
  latency_ms     INTEGER,
  packet_loss    NUMERIC(5,2),
  last_frame_at  TIMESTAMPTZ,
  error_count    INTEGER DEFAULT 0,
  notes          TEXT,
  CONSTRAINT camera_health_status_check
    CHECK (status IN ('ONLINE','DEGRADED','OFFLINE','UNKNOWN'))
);

CREATE INDEX IF NOT EXISTS idx_health_camera_time
  ON camera_health (camera_id, checked_at DESC);

CREATE INDEX IF NOT EXISTS idx_health_time
  ON camera_health (checked_at DESC);