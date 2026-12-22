# Sentinel — Integrated Video Management & Analytics Platform

> Registry-first, event-driven intelligence for heterogeneous government CCTV estates.

**Gujarat Police Innovation Hackathon 2026 · Phase 1 (Sandbox Round)**


# 📂 Complete submission:
https://drive.google.com/drive/folders/1gcOpuv7R1c3ER5Wf-eYyenDlMWxz-iqV

# 💻 GitHub:
https://github.com/harpal88/cctv-command-center


---

## Overview

Sentinel is a unified CCTV integration and AI-powered video analytics platform. It ingests heterogeneous CCTV feeds (RTSP/HLS, H.264/H.265, multi-vendor), performs real-time Automatic Number Plate Recognition (ANPR) using a five-engine consensus OCR pipeline anchored on the Awiros ANPR model, cross-references every detected plate against a watchlist database, and surfaces actionable intelligence through a GIS-enabled command center.

The platform implements **Model 1 (Centralised CCTV Registry & GIS Foundation)** as its mandatory base layer, augmented with a hybrid **Model 2 + selective Model 4** approach: direct per-camera RTSP integration, unified HLS viewing, and centralised AI inference on GPU.

---

## Phase 1 Verified Baseline

| Metric | Value |
|---|---|
| Registered cameras | 30 |
| Stream endpoints | 59 (RTSP + HLS) |
| ANPR events persisted | 130 |
| Alerts generated | 3 |
| Watchlist entries | 6 |
| Health samples | 1,622 |
| Detector FPS (single camera) | 36–39 (Tesla T4 benchmark) |
| End-to-end alert latency | < 3 s (detection → toast) |
| Production VM | GCP `g2-standard-8` · 1× NVIDIA L4 · 150 GB NVMe |

**Sample verified OCR reads:**

| Plate | Combined confidence | Status |
|---|---|---|
| GJ16CN0490 | 0.975 | Accepted |
| GJ11VV5707 | 0.982 | Accepted (contested) |
| GJ03PD3581 | 0.969 | Accepted |
| GJ08DM6074 | 0.875 | Accepted (1 dissent) |

---

## Architecture

```
┌──────────────────────────────────────────────────────────────────────┐
│                     SENTINEL GRID (Upstream CCTV)                    │
│   ~30 simulated cameras · 7 departments · H.264 / H.265 · RTSP + HLS │
└────────────────────────────┬─────────────────────────────────────────┘
                             │
         ┌───────────────────┼───────────────────┐
         ▼                   ▼                   ▼
  ┌──────────────┐    ┌──────────────┐    ┌──────────────────┐
  │  DISCOVERY   │    │  AI PIPELINE │    │   HLS GATEWAY    │
  │  (Control)   │    │  (GPU Worker)│    │  (Cookie Proxy)  │
  └──────┬───────┘    └──────┬───────┘    └────────┬─────────┘
         │                   │                     │
         └─────────┬─────────┴─────────────────────┘
                   ▼
         ┌─────────────────────────────┐
         │      RECEIVER (Events)      │
         │  POST /event → normalize →  │
         │  dedup → watchlist → alert  │
         └──────────────┬──────────────┘
                        ▼
         ┌─────────────────────────────┐
         │  PostgreSQL 16 + PostGIS    │
         │  events · cameras · alerts  │
         └──────────────┬──────────────┘
                        ▼
         ┌─────────────────────────────┐
         │  API + WebSocket (Flask)    │
         │  JWT · RBAC · LISTEN/NOTIFY │
         └──────────────┬──────────────┘
                        ▼
         ┌─────────────────────────────┐
         │  Command Center (Web UI)    │
         │  GIS · Live · Events · etc. │
         └─────────────────────────────┘
```

**Control plane / data plane separation.** The API manages identity, policy, sessions, search, and workflow; it does not carry every video frame. Video, inference, and events live in the data plane.

---

## Key Capabilities

### Registry & GIS (Model 1 — mandatory)

- Canonical camera identity independent of vendor / IP / VMS
- Bulk CSV onboarding and manual entry
- PostGIS geometry for map rendering and coverage analysis
- Health history with hysteresis (`avg_fps_1h`, `offline_count_24h`)
- Coverage gap analysis using `ST_Buffer` and `ST_Area`

### Stream Ingestion

- FFmpeg RTSP over TCP with decoder watchdog and bounded exponential backoff
- PTS-driven timing from FFmpeg `showinfo` filter (never `CAP_PROP_FPS`)
- Frame health gate rejecting flat / saturated / noisy frames
- HLS proxy with manifest rewrite, AES-128 key passthrough, and auto re-auth on upstream 302/401

### AI / ANPR

- YOLO11 plate detector (TensorRT `.engine`, FP16, 960 px)
- ByteTrack multi-plate tracking with tuned thresholds
- Golden-crop selection: top-5 crops per track by quality + temporal + visual novelty
- Five-engine OCR consensus:
  - **AwirosIN** (SVTR_HGNet) — anchor, weight 1.40
  - **PaddleServer** — weight 1.05
  - **CCT** — weight 1.00
  - **PaddleMobile** — weight 0.95
  - **SVTR** — weight 0.75
- Contested-read arbitration: strong non-anchor disagreement preserved
- Temporal lock: 3 consecutive agreeing reads before a plate is trusted

### Events, Watchlist & Alerting

- Canonical event envelope with video PTS + ingest time
- Idempotent ingestion via partial unique index + 60-second window dedup
- Watchlist correlation with priority-aware alert creation
- Real-time WebSocket push via PostgreSQL `LISTEN/NOTIFY`
- Cross-camera matcher: 30-minute window, 10-minute cooldown, `event_ids[]` trail

### Command Center

- GIS map with camera layers, route visualization, coverage overlay
- Live view: 3-slot HLS with per-camera ANPR panel
- Events search with plate / camera / limit filters and CSV export
- Alerts workflow: acknowledge, resolve, false-positive, manual raise
- Camera registry with bulk CSV, hover preview, click-to-modal live view
- Watchlist CRUD with bulk CSV import
- Health dashboard with FPS sparklines and cached fallback
- Dark / light theme, keyboard shortcuts, RBAC-gated tabs

---

## Technology Stack

| Layer | Technology |
|---|---|
| Frontend | Single-file HTML/CSS/JS · Leaflet · HLS.js · Socket.IO |
| API | Flask · Flask-SocketIO · psycopg2 |
| Auth | JWT (HS256) · RBAC · department-scoped queries |
| Database | PostgreSQL 16 + PostGIS 3.4 + `pg_trgm` |
| AI Runtime | PyTorch · TensorRT · Ultralytics · Supervision |
| OCR | AwirosIN · PaddleOCR · CCT · SVTR (OpenOCR) |
| Streaming | FFmpeg (RTSP/TCP) · HLS proxy with cookie handling |
| Container | Docker (PostGIS) · Docker Compose |
| Cloud | GCP `g2-standard-8` (asia-south1-c) with NVIDIA L4 |
| Tunnel | ngrok (HTTPS bridge between AI worker and receiver) |

---

## Repository Structure

```
sentinel/
├── frontend/
│   ├── login.html             # Sign-in with role shortcuts
│   └── map.html               # Command center (single 132 KB file)
├── scripts/
│   ├── api.py                 # Flask read API + WebSocket + HLS mount
│   ├── auth.py                # JWT + RBAC helpers
│   ├── receiver.py            # Event ingress + watchlist + matcher
│   ├── stream_gateway.py      # HLS proxy (cookie-aware rewrite)
│   ├── health_monitor.py      # Periodic camera health probe
│   ├── sentinel_auth.py       # Portal session login + cookie cache
│   ├── probe_cameras.py       # ffprobe discovery over RTSP/TCP
│   ├── ingest_cameras.py      # Registry upsert + district geocoding
│   ├── refresh_status.py      # Re-probe OFFLINE cameras
│   ├── check_state.sh         # Read-only diagnostics
│   └── repo_audit.sh          # Full repo audit
├── db/
│   ├── schema.sql             # Full schema, one-shot
│   ├── seed.sql               # Departments + watchlist reference
│   └── migrations/
│       ├── 001_initial_schema.md
│       ├── 002_add_events_unique_track_index.sql
│       ├── 003_cross_camera_matches.sql
│       └── 004_camera_health.sql
├── discovery_out/             # Probe results + cookie cache (gitignored)
├── docker-compose.yml         # PostGIS 16-3.4
├── demo.sh                    # Full-stack local launcher
├── run.txt                    # Operator cheat-sheet
├── requirements.txt
└── readme.md
```

**VM-side AI pipeline** (deployed separately on GCP L4):

- `anpr_pipeline.py` — multi-camera capture, YOLO, ByteTrack, OCR consensus
- `setup.sh` — one-time install (apt, venv, Paddle, TensorRT, Ultralytics)
- `bootstrap.py` — cache redirection, weight download, smoke tests
- `start.sh` — tmux session management with GPU sanity check

---

## Quick Start

### 1. Prerequisites

- Python 3.10+
- Docker + Docker Compose
- FFmpeg in PATH
- Sentinel portal credentials (`SENTINEL_EMAIL`, `SENTINEL_PASSWORD`)

### 2. Database

```bash
docker compose up -d
docker exec -i sentinel_db psql -U admin -d sentinel_registry < db/schema.sql
docker exec -i sentinel_db psql -U admin -d sentinel_registry < db/seed.sql
```

### 3. Python environment

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
```

### 4. Configure

```bash
cp .env.example .env
# Edit .env with your credentials
```

### 5. Onboard cameras

```bash
python scripts/sentinel_auth.py login
python scripts/probe_cameras.py
python scripts/ingest_cameras.py
```

### 6. Run the platform

```bash
# Terminal 1 — event receiver (with cross-camera matcher)
python scripts/receiver.py

# Terminal 2 — read API + WebSocket + HLS gateway
python scripts/api.py

# Terminal 3 — public tunnel
ngrok http 5000 --url=<your-fixed-url>

# Terminal 4 — frontend
python3 -m http.server 8000 -d frontend
```

Open `http://localhost:8000/login.html`.

### One-command launcher

```bash
bash demo.sh          # start everything
bash demo.sh --stop   # stop
```

---

## Configuration

| Variable | Purpose | Default |
|---|---|---|
| `DB_HOST` / `DB_PORT` / `DB_NAME` / `DB_USER` / `DB_PASSWORD` | PostgreSQL | `localhost:5432/sentinel_registry` |
| `SENTINEL_EMAIL` / `SENTINEL_PASSWORD` | Grid portal credentials | required |
| `SENTINEL_PC_ENDPOINT` | Receiver URL (public) | required |
| `SENTINEL_KEY` / `RECEIVER_KEY` | Shared secret | required |
| `JWT_SECRET` / `JWT_TTL_HOURS` | API auth | generated, 8h |
| `PLATE_IMAGE_DIR` | Snapshot storage | `plate_images` |
| `MATCH_WINDOW_SEC` / `MATCH_POLL_SEC` / `MATCH_COOLDOWN_SEC` | Cross-camera matcher | 1800 / 15 / 600 |

---

## API Endpoints

| Method | Path | Purpose | Auth |
|---|---|---|---|
| POST | `/api/auth/login` | Operator login | Public |
| GET | `/api/auth/me` | Current user | JWT |
| GET | `/api/cameras` | List cameras | Scoped JWT |
| GET | `/api/cameras/<id>` | Camera detail + streams | Scoped JWT |
| POST | `/api/cameras/bulk` | Bulk CSV onboarding | Admin |
| GET | `/api/events` | Search events | Scoped JWT |
| GET | `/api/vehicle/<plate>/history` | Movement trail | Scoped JWT |
| GET | `/api/alerts` | List alerts | Scoped JWT |
| POST | `/api/alerts/<id>/status` | Acknowledge / resolve | Operator |
| POST | `/api/alerts` | Manual alert | Operator |
| GET | `/api/watchlist` | List watchlist | Scoped JWT |
| POST | `/api/watchlist/bulk` | Bulk CSV import | Watchlist role |
| PUT | `/api/watchlist/<id>` | Edit entry | Watchlist role |
| DELETE | `/api/watchlist/<id>` | Soft-delete | Watchlist role |
| GET | `/api/coverage/gaps` | Coverage gap analysis | Scoped JWT |
| GET | `/api/camera_health` | Fleet health | Scoped JWT |
| GET | `/api/stats` | Header counters | Scoped JWT |
| GET | `/hls/<cam>/index.m3u8` | Proxied HLS manifest | JWT |
| GET | `/hls/<cam>/<segment>.ts` | Proxied HLS segment | JWT |
| GET | `/hls/key` | AES-128 key passthrough | JWT |

---

## Security

- **Identity:** JWT HS256, 8-hour TTL, `sub` / `username` / `role` / `dept_id` claims
- **RBAC:** 4 roles — ADMIN, POLICE_OPERATOR, ANALYST, VIEWER
- **Department scoping:** every read filtered server-side via `dept_clause()`
- **Transport:** HTTPS everywhere; upstream credentials stay server-side
- **Browser boundary:** browser never receives CDN cookies
- **PII minimisation:** plates and snapshots only; no face images stored in Phase 1
- **Audit trail:** `events.raw_payload` stores full inference JSON for forensic replay
- **Health hysteresis:** 3 consecutive misses before demotion to OFFLINE

---

## Verification

Read-only project state:

```bash
bash scripts/repo_audit.sh       # full structure + DB + processes
bash scripts/check_state.sh      # cameras + events + alerts counts
```

Database snapshot:

```bash
docker exec -i sentinel_db psql -U admin -d sentinel_registry -c "
SELECT 'cameras' t, COUNT(*) FROM cameras
UNION ALL SELECT 'streams', COUNT(*) FROM camera_streams
UNION ALL SELECT 'events', COUNT(*) FROM events
UNION ALL SELECT 'alerts', COUNT(*) FROM alerts
UNION ALL SELECT 'watchlist', COUNT(*) FROM watchlist
UNION ALL SELECT 'xcamera', COUNT(*) FROM cross_camera_matches
UNION ALL SELECT 'health', COUNT(*) FROM camera_health;"
```

---

## Phase 1 Deliverables

- [x] Working registry + GIS (Model 1 mandatory)
- [x] Multi-vendor stream ingestion (H.264 / H.265 over RTSP + HLS)
- [x] Five-engine OCR consensus with contested-case handling
- [x] Watchlist correlation with real-time alerts
- [x] Cross-camera movement history + GIS route
- [x] Department-scoped RBAC + JWT
- [x] Health monitoring with hysteresis
- [x] High-Level Design document
- [x] Pitch deck (15 slides)
- [ ] Own-feed demonstration video
- [ ] Government-feed demonstration video + output report
- [ ] Submission links package

---

## Roadmap

**Phase 2 — Grand Finale (4–6 weeks)**

- Kubernetes deployment for finalist environment
- Face Recognition System (FRS) against AFIS / NAFIS
- Server-side overlay on HLS stream
- Camera-level analytics config UI
- Cross-camera WebSocket alerts
- Rate limiting + API keys for external consumers

**Phase 3 — Production Hardening (3–6 months)**

- Encryption at rest for plate images and DB volumes
- Retention policy engine with legal hold
- Automated model retraining loop
- Federated learning across departments
- Multi-language OCR (Gujarati / Hindi)
- Multi-region DR with RPO < 5 min, RTO < 30 min

**Phase 4 — Statewide Rollout (6–18 months)**

- Regional edge PoPs at 6–8 Gujarat locations
- Integration with VAHAN / SARTHI / eGujCop / AFIS / NAFIS
- Statewide vehicle movement graph
- Anomaly detection (crowd, abandoned objects, wrong-way)
- Mobile command app for field officers

---

## Design Principles

1. **Registry-first** — every physical camera gets a stable Sentinel ID independent of vendor / IP / VMS
2. **Event-driven** — structured events are the primary unit of storage and query, not raw video
3. **Selective analytics** — not every camera runs full ANPR; configurable per camera
4. **Fail-isolated** — AI, viewing, and recording are independent workloads
5. **GPU-elastic** — GPU serves inference and decode only; backend, DB, and UI remain CPU-only
6. **Vendor-neutral** — open standards, no proprietary SDK lock-in
7. **Honest limits** — working PoC baseline separated from target-state scale throughout

---

## License

Internal — Gujarat Police Innovation Hackathon 2026 Phase 1 submission.

---

## Contact

State Crime Record Bureau (SCRB)
Next to Police Bhawan, Sector 18, Gandhinagar, Gujarat 382009
`sentinel.hackathon@gujarat.gov.in`