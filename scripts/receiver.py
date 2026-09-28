#!/usr/bin/env python3
"""
Sentinel ANPR Receiver — Phase 1.

Kaggle pipeline POSTs accepted ANPR events here.
This service:
  1. Saves plate + vehicle images to disk
  2. Inserts into `events`
  3. Cross-checks `watchlist`
  4. Inserts into `alerts` when a match is found
  5. Returns match info to the caller

POST /event
Header:  X-Auth-Key: <RECEIVER_KEY>
Body:    JSON (see README / example below)
"""
import threading 
import time
import base64
import json
import logging
import os
import re
import sys
from datetime import datetime, timezone
from pathlib import Path

from dotenv import load_dotenv
from flask import Flask, request, jsonify

load_dotenv()

try:
    import psycopg2
    from psycopg2.extras import Json
except ImportError:
    sys.exit("Install psycopg2-binary:  pip install psycopg2-binary")


# ---------------- config ----------------

DB = dict(
    host=os.environ.get("DB_HOST", "localhost"),
    port=int(os.environ.get("DB_PORT", "5432")),
    dbname=os.environ.get("DB_NAME", "sentinel_registry"),
    user=os.environ.get("DB_USER", "admin"),
    password=os.environ.get("DB_PASSWORD", ""),
)
RECEIVER_KEY = os.environ.get("RECEIVER_KEY", "").strip()
PLATE_IMAGE_DIR = Path(os.environ.get("PLATE_IMAGE_DIR", "plate_images"))
PLATE_IMAGE_DIR.mkdir(parents=True, exist_ok=True)

if not DB["password"]:
    sys.exit("DB_PASSWORD not set in .env")
if not RECEIVER_KEY:
    sys.exit("RECEIVER_KEY not set in .env")


logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
    datefmt="%H:%M:%S",
)
log = logging.getLogger("receiver")

app = Flask(__name__)


# ---------------- helpers ----------------

PLATE_RE = re.compile(r"[^A-Z0-9]")


def normalize_plate(s: str) -> str:
    """GJ-16 CN 0490 → GJ16CN0490. Uppercase, strip all non-alphanumerics."""
    if not s:
        return ""
    return PLATE_RE.sub("", s.upper())


def save_image(b64: str, prefix: str, plate: str, pts_ms: int | None) -> str | None:
    """Decode base64 JPEG, write to disk, return relative path."""
    if not b64:
        return None
    try:
        raw = base64.b64decode(b64, validate=False)
    except Exception as e:
        log.warning("image decode failed (%s): %s", prefix, e)
        return None

    ts = int(pts_ms) if pts_ms is not None else int(datetime.now().timestamp() * 1000)
    safe_plate = normalize_plate(plate) or "UNKNOWN"
    fname = f"{safe_plate}_{prefix}_{ts}.jpg"
    path = PLATE_IMAGE_DIR / fname
    path.write_bytes(raw)
    return str(path)


def lookup_watchlist(cur, normalized_plate: str):
    """Return (watchlist_id, reason, priority, category) or None."""
    if not normalized_plate:
        return None
    cur.execute(
        """
        SELECT watchlist_id, reason, priority, category
        FROM watchlist
        WHERE active = true
          AND normalized_plate = %s
        ORDER BY
          CASE priority
            WHEN 'CRITICAL' THEN 1
            WHEN 'HIGH'     THEN 2
            WHEN 'MEDIUM'   THEN 3
            WHEN 'LOW'      THEN 4
            ELSE 5
          END
        LIMIT 1
        """,
        (normalized_plate,),
    )
    return cur.fetchone()


def insert_event(cur, payload: dict, image_path: str | None,
                 vehicle_image_path: str | None) -> tuple[int, bool]:
    """Insert or dedup. Returns (event_id, created_flag)."""
    plate_raw = payload.get("plate_number") or payload.get("plate") or ""
    norm = normalize_plate(plate_raw)
    camera_id = payload.get("camera_id")
    stage = payload.get("event_stage", "FINAL")

    # ---- window dedup: one FINAL event per camera+plate per 60s ----
    if stage == "FINAL" and norm and camera_id:
        cur.execute(
            """
            SELECT event_id, confidence
            FROM events
            WHERE camera_id = %s
              AND normalized_plate = %s
              AND event_stage = 'FINAL'
              AND received_at > now() - interval '60 seconds'
            ORDER BY received_at DESC
            LIMIT 1
            """,
            (camera_id, norm),
        )
        row = cur.fetchone()
        if row is not None:
            existing_id, existing_conf = row
            new_conf = payload.get("confidence") or 0.0
            if new_conf <= (existing_conf or 0.0):
                return existing_id, False   # duplicate — skip
            cur.execute("DELETE FROM events WHERE event_id = %s", (existing_id,))
            # fall through — insert new (better) one

    cur.execute(
        """
        INSERT INTO events (
          camera_id, track_id, event_stage,
          plate_number, normalized_plate,
          confidence, combined_confidence,
          anchor_engine, contested,
          vehicle_type, vehicle_bbox, plate_bbox,
          pts_ms, video_timestamp,
          image_path, vehicle_image_path,
          raw_payload
        ) VALUES (
          %s, %s, %s,
          %s, %s,
          %s, %s,
          %s, %s,
          %s, %s, %s,
          %s, %s,
          %s, %s,
          %s
        )
        ON CONFLICT (camera_id, track_id, event_stage, pts_ms)
        WHERE track_id IS NOT NULL AND pts_ms IS NOT NULL
        DO UPDATE SET
          confidence          = EXCLUDED.confidence,
          combined_confidence = EXCLUDED.combined_confidence,
          image_path          = EXCLUDED.image_path,
          vehicle_image_path  = EXCLUDED.vehicle_image_path,
          raw_payload         = EXCLUDED.raw_payload
        RETURNING event_id
        """,
        (
            payload.get("camera_id"),
            payload.get("track_id"),
            payload.get("event_stage", "FINAL"),
            plate_raw,
            norm,
            payload.get("confidence"),
            payload.get("combined_confidence"),
            payload.get("anchor_engine"),
            bool(payload.get("contested", False)),
            payload.get("vehicle_type"),
            Json(payload.get("vehicle_bbox")),
            Json(payload.get("plate_bbox")),
            int(payload["pts_ms"]) if payload.get("pts_ms") is not None else None,
            payload.get("video_timestamp"),
            image_path,
            vehicle_image_path,
            Json(payload),
        ),
    )
    return cur.fetchone()[0], True


def insert_alert(cur, event_id: int, camera_id: str,
                 normalized_plate: str, watch: tuple) -> int:
    wl_id, reason, priority, category = watch
    cur.execute(
        """
        INSERT INTO alerts (
          event_id, watchlist_id, camera_id,
          plate_number, priority, status, message
        ) VALUES (%s, %s, %s, %s, %s, 'NEW', %s)
        RETURNING alert_id
        """,
        (
            event_id, wl_id, camera_id, normalized_plate, priority,
            f"Watchlist match [{category}]: {reason}",
        ),
    )
    return cur.fetchone()[0]


# ---------------- routes ----------------

@app.route("/health", methods=["GET"])
def health():
    try:
        conn = psycopg2.connect(**DB)
        with conn.cursor() as cur:
            cur.execute("SELECT COUNT(*) FROM events")
            n_events = cur.fetchone()[0]
            cur.execute("SELECT COUNT(*) FROM alerts WHERE status = 'NEW'")
            n_alerts = cur.fetchone()[0]
        conn.close()
        return jsonify(status="ok", events=n_events, open_alerts=n_alerts)
    except Exception as e:
        return jsonify(status="error", error=str(e)), 500

@app.route("/", methods=["GET"])
def index():
    return jsonify(
        service="sentinel-receiver",
        status="running",
        endpoints={
            "health": "GET /health",
            "event":  "POST /event (X-Auth-Key required)",
        },
    )

@app.route("/event", methods=["POST"])
def receive_event():
    # 1. Auth
    key = request.headers.get("X-Auth-Key", "")
    if key != RECEIVER_KEY:
        return jsonify(error="unauthorized"), 401

    # 2. Parse
    try:
        payload = request.get_json(force=True)
    except Exception as e:
        return jsonify(error=f"bad json: {e}"), 400

    camera_id = payload.get("camera_id")
    plate_raw = payload.get("plate_number") or payload.get("plate") or ""
    norm_plate = normalize_plate(plate_raw)
    conf = payload.get("confidence")
    pts = payload.get("pts_ms")

    if not camera_id or not norm_plate:
        return jsonify(error="missing camera_id or plate"), 400

    # 3. Save images
    plate_img_path = save_image(
        payload.get("image_b64") or payload.get("plate_image_b64"),
        "plate", norm_plate, pts,
    )
    vehicle_img_path = save_image(
        payload.get("vehicle_image_b64"),
        "vehicle", norm_plate, pts,
    )

    # 4. DB transaction
    conn = psycopg2.connect(**DB)
    try:
        with conn:
            with conn.cursor() as cur:
                event_id, created = insert_event(
                    cur, payload, plate_img_path, vehicle_img_path
                )

                watch = None
                alert_id = None
                if created:
                    watch = lookup_watchlist(cur, norm_plate)
                    if watch:
                        alert_id = insert_alert(
                            cur, event_id, camera_id, norm_plate, watch
                        )

        # 5. Log
        match_str = " ⚠ WATCHLIST" if watch else ""
        log.info(
            "[EVENT] %s | %s | conf=%s | pts=%sms%s%s",
            camera_id, norm_plate, conf, pts,
            f" | event_id={event_id}",
            match_str,
        )
        if watch:
            log.warning(
                "[ALERT] %s | %s | %s | alert_id=%s",
                camera_id, norm_plate, watch[2], alert_id,
            )

        return jsonify(
            status="ok",
            event_id=event_id,
            normalized_plate=norm_plate,
            watchlist_match=(
                {
                    "matched": True,
                    "reason": watch[1],
                    "priority": watch[2],
                    "category": watch[3],
                    "alert_id": alert_id,
                }
                if watch else {"matched": False}
            ),
            image_saved=bool(plate_img_path),
            vehicle_image_saved=bool(vehicle_img_path),
        )

    except Exception as e:
        log.exception("receive_event failed")
        return jsonify(error=str(e)), 500
    finally:
        conn.close()

# ---------------- cross-camera matcher ----------------

MATCH_WINDOW_SEC  = int(os.environ.get("MATCH_WINDOW_SEC", "1800"))   # 30 min
MATCH_POLL_SEC    = int(os.environ.get("MATCH_POLL_SEC", "15"))
MATCH_COOLDOWN_SEC = int(os.environ.get("MATCH_COOLDOWN_SEC", "600")) # 10 min


def _cross_camera_match_loop():
    """Every MATCH_POLL_SEC, find plates seen on >=2 distinct cameras in the
    last MATCH_WINDOW_SEC and persist new (plate, camera-set) combos.
    Deduped by cooldown so the same pair isn't re-emitted every 15 s."""
    log.info("[MATCHER] started window=%ss poll=%ss cooldown=%ss",
             MATCH_WINDOW_SEC, MATCH_POLL_SEC, MATCH_COOLDOWN_SEC)
    while True:
        time.sleep(MATCH_POLL_SEC)
        try:
            conn = psycopg2.connect(**DB)
            try:
                with conn:
                    with conn.cursor() as cur:
                        cur.execute(
                            """
                            WITH recent AS (
                                SELECT event_id, camera_id,
                                       normalized_plate, received_at
                                FROM events
                                WHERE received_at >
                                      now() - (%s || ' seconds')::interval
                                  AND event_stage = 'FINAL'
                                  AND normalized_plate IS NOT NULL
                                  AND normalized_plate <> ''
                            ),
                            grouped AS (
                                SELECT normalized_plate,
                                       array_agg(DISTINCT camera_id)
                                           AS cameras,
                                       array_agg(event_id ORDER BY received_at)
                                           AS event_ids,
                                       COUNT(*)              AS n,
                                       MIN(received_at)      AS first_seen,
                                       MAX(received_at)      AS last_seen
                                FROM recent
                                GROUP BY normalized_plate
                                HAVING COUNT(DISTINCT camera_id) >= 2
                            )
                            INSERT INTO cross_camera_matches
                              (normalized_plate, cameras, sighting_count,
                               first_seen, last_seen, window_sec, event_ids)
                            SELECT g.normalized_plate, g.cameras, g.n,
                                   g.first_seen, g.last_seen, %s, g.event_ids
                            FROM grouped g
                            WHERE NOT EXISTS (
                                SELECT 1 FROM cross_camera_matches x
                                WHERE x.normalized_plate = g.normalized_plate
                                  AND x.created_at >
                                      now() - (%s || ' seconds')::interval
                            )
                            RETURNING match_id, normalized_plate,
                                      cameras, sighting_count
                            """,
                            (MATCH_WINDOW_SEC, MATCH_WINDOW_SEC,
                             MATCH_COOLDOWN_SEC),
                        )
                        for row in cur.fetchall():
                            log.warning(
                                "[CROSS-CAM] plate=%s cameras=%s "
                                "sightings=%d match_id=%d",
                                row[1], ",".join(row[2]), row[3], row[0],
                            )
            finally:
                conn.close()
        except Exception:
            log.exception("cross-camera matcher loop failed")


def start_cross_camera_matcher():
    t = threading.Thread(target=_cross_camera_match_loop, daemon=True)
    t.start()
    return t


if __name__ == "__main__":
    log.info("Sentinel receiver starting on :5000")
    log.info("DB: %s@%s:%s/%s", DB["user"], DB["host"], DB["port"], DB["dbname"])
    log.info("Plate images: %s", PLATE_IMAGE_DIR.resolve())

    start_cross_camera_matcher()      # ← ADD THIS

    app.run(host="0.0.0.0", port=5000)