# Sentinel ANPR — Gujarat Police CCTV Hackathon 2026

Integrated CCTV registry, ANPR pipeline, and alert platform for the
Gujarat Police Innovation Hackathon (Phase 1 — Sandbox Round).

## Architecture

Model 1 (Centralised CCTV Registry & GIS Foundation) + selective AI analytics.

    Sentinel Grid  ──→  probe + ingest  ──→  Postgres/PostGIS registry
         │                                        │
         └──→  Kaggle ANPR pipeline  ──→  receiver.py  ──→  events
                                                             │
                                                     watchlist lookup
                                                             │
                                                             ▼
                                                         alerts

## Components

| Component | Path | Purpose |
|---|---|---|
| Registry ingest | `scripts/ingest_cameras.py` | Fetch catalogue, upsert cameras + streams |
| Stream probe | `scripts/probe_cameras.py` | RTSP reachability, codec, resolution |
| Portal auth | `scripts/sentinel_auth.py` | Session login to `cctv.corp8.cloud` |
| Status refresh | `scripts/refresh_status.py` | Re-probe OFFLINE cameras |
| Event receiver | `scripts/receiver.py` | HTTP endpoint → DB + watchlist alert |
| DB schema | `db/schema.sql` | Tables, indexes, triggers |
| Migrations | `db/migrations/*.sql` | Incremental schema changes |

## Setup

    # 1. Database
    docker compose up -d
    docker exec -i sentinel_db psql -U admin -d sentinel_registry < db/schema.sql
    docker exec -i sentinel_db psql -U admin -d sentinel_registry < db/seed.sql

    # 2. Python
    pip install -r requirements.txt
    cp .env.example .env   # then fill in real credentials

    # 3. Ingest the camera grid
    python scripts/sentinel_auth.py login
    python scripts/probe_cameras.py
    python scripts/ingest_cameras.py

    # 4. Start the event receiver
    python scripts/receiver.py

## Live demo queries

Cross-camera movement for a plate:

    SELECT e.received_at, e.camera_id, c.district, e.confidence
    FROM events e JOIN cameras c USING (camera_id)
    WHERE e.normalized_plate = 'GJ16CN0490'
    ORDER BY e.received_at;

Active alerts:

    SELECT alert_id, camera_id, plate_number, priority, message, status
    FROM alerts WHERE status = 'NEW' ORDER BY created_at DESC;