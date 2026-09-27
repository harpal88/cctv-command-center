-- ============================================================
-- Sentinel Registry — Full schema
-- Model 1: Centralised CCTV Registry & GIS Foundation
-- ============================================================

CREATE EXTENSION IF NOT EXISTS postgis;
CREATE EXTENSION IF NOT EXISTS pg_trgm;

DROP TABLE IF EXISTS alerts CASCADE;
DROP TABLE IF EXISTS events CASCADE;
DROP TABLE IF EXISTS watchlist CASCADE;
DROP TABLE IF EXISTS camera_streams CASCADE;
DROP TABLE IF EXISTS cameras CASCADE;
DROP TABLE IF EXISTS departments CASCADE;

-- 1. Departments
CREATE TABLE departments (
    department_id SERIAL PRIMARY KEY,
    name VARCHAR(120) UNIQUE NOT NULL,
    contact_email VARCHAR(120),
    created_at TIMESTAMPTZ DEFAULT now()
);

-- 2. Cameras (Model 1 registry)
CREATE TABLE cameras (
    camera_id VARCHAR(50) PRIMARY KEY,
    display_name VARCHAR(120),
    department_id INT REFERENCES departments(department_id),
    latitude DOUBLE PRECISION NOT NULL,
    longitude DOUBLE PRECISION NOT NULL,
    geom GEOGRAPHY(POINT, 4326),
    address TEXT,
    district VARCHAR(80),
    taluka VARCHAR(80),
    zone VARCHAR(80),
    road_name VARCHAR(120),
    vendor VARCHAR(80),
    vms_vendor VARCHAR(80),
    camera_type VARCHAR(40),
    resolution VARCHAR(20),
    codec VARCHAR(20),
    fps NUMERIC(5,2),
    status VARCHAR(20) DEFAULT 'UNKNOWN'
        CHECK (status IN ('ONLINE','OFFLINE','DEGRADED','MAINTENANCE','UNKNOWN')),
    analytics_enabled BOOLEAN DEFAULT false,
    last_seen_at TIMESTAMPTZ,
    installed_at DATE,
    discovery_meta JSONB,
    created_at TIMESTAMPTZ DEFAULT now(),
    updated_at TIMESTAMPTZ DEFAULT now()
);

CREATE INDEX idx_cameras_geom ON cameras USING GIST (geom);
CREATE INDEX idx_cameras_dept ON cameras(department_id);
CREATE INDEX idx_cameras_status ON cameras(status);

CREATE OR REPLACE FUNCTION set_camera_geom()
RETURNS TRIGGER AS $$
BEGIN
    IF NEW.latitude IS NOT NULL AND NEW.longitude IS NOT NULL THEN
        NEW.geom := ST_SetSRID(
            ST_MakePoint(NEW.longitude, NEW.latitude),
            4326
        )::geography;
    END IF;
    RETURN NEW;
END;
$$ LANGUAGE plpgsql;

CREATE TRIGGER trg_camera_geom
BEFORE INSERT OR UPDATE OF latitude, longitude ON cameras
FOR EACH ROW EXECUTE FUNCTION set_camera_geom();

-- 3. Camera streams (multiple endpoints per camera)
CREATE TABLE camera_streams (
    id BIGSERIAL PRIMARY KEY,
    camera_id VARCHAR(50) REFERENCES cameras(camera_id) ON DELETE CASCADE,
    protocol VARCHAR(20) NOT NULL
        CHECK (protocol IN ('RTSP','HLS','WEBRTC','ONVIF','FILE','OTHER')),
    url TEXT NOT NULL,
    is_primary BOOLEAN DEFAULT false,
    status VARCHAR(20) DEFAULT 'UNKNOWN',
    requires_auth BOOLEAN DEFAULT false,
    auth_scheme VARCHAR(30),
    credential_ref VARCHAR(80),
    verified BOOLEAN DEFAULT false,
    last_checked_at TIMESTAMPTZ,
    discovered_at TIMESTAMPTZ DEFAULT now(),
    created_at TIMESTAMPTZ DEFAULT now(),
    UNIQUE (camera_id, protocol, url)
);

CREATE INDEX idx_streams_camera ON camera_streams(camera_id);

-- 4. Watchlist
CREATE TABLE watchlist (
    watchlist_id BIGSERIAL PRIMARY KEY,
    plate_number VARCHAR(20) NOT NULL,
    normalized_plate VARCHAR(20) NOT NULL,
    reason VARCHAR(255),
    category VARCHAR(50),
    priority VARCHAR(20) DEFAULT 'MEDIUM'
        CHECK (priority IN ('LOW','MEDIUM','HIGH','CRITICAL')),
    source VARCHAR(50),
    source_reference VARCHAR(120),
    vehicle_type VARCHAR(50),
    owner_name VARCHAR(120),
    active BOOLEAN DEFAULT true,
    valid_from TIMESTAMPTZ DEFAULT now(),
    valid_until TIMESTAMPTZ,
    created_at TIMESTAMPTZ DEFAULT now(),
    updated_at TIMESTAMPTZ DEFAULT now()
);

CREATE UNIQUE INDEX uq_watchlist_active_plate_source
ON watchlist(normalized_plate, source)
WHERE active;

CREATE INDEX idx_watchlist_plate_trgm
ON watchlist USING GIN (normalized_plate gin_trgm_ops);

-- 5. Events (ANPR detections)
CREATE TABLE events (
    event_id BIGSERIAL PRIMARY KEY,
    camera_id VARCHAR(50) REFERENCES cameras(camera_id),
    track_id VARCHAR(80),
    event_stage VARCHAR(10)
        CHECK (event_stage IN ('LIVE','FINAL','SNAPSHOT')),
    plate_number VARCHAR(20),
    normalized_plate VARCHAR(20),
    confidence DOUBLE PRECISION
        CHECK (confidence >= 0 AND confidence <= 1),
    combined_confidence DOUBLE PRECISION
        CHECK (combined_confidence >= 0 AND combined_confidence <= 1),
    anchor_engine VARCHAR(40),
    contested BOOLEAN DEFAULT false,
    vehicle_type VARCHAR(50),
    vehicle_bbox JSONB,
    plate_bbox JSONB,
    pts_ms BIGINT,
    video_timestamp TIMESTAMPTZ,
    received_at TIMESTAMPTZ DEFAULT now(),
    stream_generation INT,
    image_path TEXT,
    vehicle_image_path TEXT,
    raw_payload JSONB,
    created_at TIMESTAMPTZ DEFAULT now()
);

CREATE INDEX idx_events_camera_time ON events(camera_id, received_at DESC);
CREATE INDEX idx_events_plate_time ON events(normalized_plate, received_at DESC);
CREATE INDEX idx_events_plate_trgm ON events USING GIN (normalized_plate gin_trgm_ops);
CREATE INDEX idx_events_track ON events(camera_id, track_id, event_stage);
CREATE INDEX idx_events_raw_gin ON events USING GIN (raw_payload);

-- NEW: required by receiver.py's ON CONFLICT clause
CREATE UNIQUE INDEX uq_events_track_stage_pts
ON events (camera_id, track_id, event_stage, pts_ms)
WHERE track_id IS NOT NULL AND pts_ms IS NOT NULL;

-- 6. Alerts
CREATE TABLE alerts (
    alert_id BIGSERIAL PRIMARY KEY,
    event_id BIGINT REFERENCES events(event_id) ON DELETE CASCADE,
    watchlist_id BIGINT REFERENCES watchlist(watchlist_id),
    camera_id VARCHAR(50) REFERENCES cameras(camera_id),
    plate_number VARCHAR(20),
    priority VARCHAR(20),
    status VARCHAR(20) DEFAULT 'NEW'
        CHECK (status IN ('NEW','ACKNOWLEDGED','RESOLVED','FALSE_POSITIVE')),
    message TEXT,
    created_at TIMESTAMPTZ DEFAULT now(),
    acknowledged_at TIMESTAMPTZ,
    acknowledged_by VARCHAR(80),
    notes TEXT
);

CREATE INDEX idx_alerts_status_time ON alerts(status, created_at DESC);
CREATE INDEX idx_alerts_plate ON alerts(plate_number);