"""
Read API for the CCTV Command Center.
Run:  python scripts/api.py
Test: curl localhost:5001/api/health
"""

from __future__ import annotations

import os
from contextlib import contextmanager

import psycopg2
import psycopg2.extras
from dotenv import load_dotenv
from flask import Flask, jsonify, request
from flask_cors import CORS
from stream_gateway import gateway as hls_gateway

load_dotenv()

DB_CONFIG = {
    "host":     os.getenv("DB_HOST", "localhost"),
    "port":     int(os.getenv("DB_PORT", "5432")),
    "dbname":   os.getenv("DB_NAME", "sentinel_registry"),
    "user":     os.getenv("DB_USER", "admin"),
    "password": os.getenv("DB_PASSWORD", ""),
}

app = Flask(__name__)
CORS(app)
app.register_blueprint(hls_gateway)

@contextmanager
def db():
    conn = psycopg2.connect(**DB_CONFIG)
    try:
        yield conn
    finally:
        conn.close()


def query(sql, params=None):
    with db() as conn:
        with conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor) as cur:
            cur.execute(sql, params or ())
            return [dict(r) for r in cur.fetchall()]


def query_one(sql, params=None):
    rows = query(sql, params)
    return rows[0] if rows else None


@app.errorhandler(Exception)
def _on_error(e):
    return jsonify({"error": str(e), "type": type(e).__name__}), 500


@app.get("/")
def index():
    return jsonify({
        "service": "cctv-command-center-api",
        "endpoints": [
            "/api/health", "/api/stats",
            "/api/cameras", "/api/cameras/<camera_id>",
            "/api/events?plate=&camera=&limit=",
            "/api/alerts", "/api/watchlist",
            "/api/vehicle/<plate>/history",
            "/api/vehicle/<plate>/history",
            "/hls/<cam>/index.m3u8  (live HLS proxy)"
        ],
    })


@app.get("/api/health")
def health():
    row = query_one("SELECT now() AS server_time, version() AS pg_version")
    counts = query_one("""
        SELECT
          (SELECT COUNT(*) FROM cameras)                        AS cameras,
          (SELECT COUNT(*) FROM cameras WHERE status='ONLINE')  AS cameras_online,
          (SELECT COUNT(*) FROM events)                         AS events,
          (SELECT COUNT(*) FROM alerts)                         AS alerts,
          (SELECT COUNT(*) FROM watchlist WHERE active)         AS watchlist_active
    """)
    return jsonify({"ok": True, **row, **counts})


@app.get("/api/stats")
def stats():
    online = query_one("SELECT COUNT(*) AS c FROM cameras WHERE status='ONLINE'")["c"]
    total  = query_one("SELECT COUNT(*) AS c FROM cameras")["c"]
    new_alerts = query_one("SELECT COUNT(*) AS c FROM alerts WHERE status='NEW'")["c"]
    return jsonify({
        "cameras_online": online,
        "cameras_total": total,
        "alerts_new": new_alerts,
    })


@app.get("/api/cameras")
def cameras():
    return jsonify(query("""
        SELECT
          camera_id,
          display_name,
          district,
          status,
          codec,
          resolution,
          fps,
          vendor,
          vms_vendor,
          camera_type,
          latitude  AS lat,
          longitude AS lon
        FROM cameras
        ORDER BY camera_id
    """))


@app.get("/api/cameras/<camera_id>")
def camera_detail(camera_id):
    cam = query_one("""
        SELECT
          camera_id, display_name, district, status, codec, resolution,
          vendor, vms_vendor, camera_type,
          latitude AS lat, longitude AS lon
        FROM cameras
        WHERE camera_id = %s
    """, (camera_id,))
    if not cam:
        return jsonify({"error": "camera not found"}), 404

    streams = query("""
        SELECT protocol, url, status, verified
        FROM camera_streams
        WHERE camera_id = %s
        ORDER BY protocol
    """, (camera_id,))

    return jsonify({**cam, "streams": streams})


@app.get("/api/events")
def events():
    plate = request.args.get("plate")
    cam   = request.args.get("camera")
    limit = min(int(request.args.get("limit", 100)), 1000)

    sql = """
        SELECT
          e.event_id,
          e.camera_id,
          c.display_name AS camera_name,
          c.district,
          e.plate_number,
          e.normalized_plate,
          e.confidence,
          e.combined_confidence,
          e.vehicle_type,
          e.pts_ms,
          e.received_at,
          e.event_stage,
          e.track_id
        FROM events e
        LEFT JOIN cameras c ON c.camera_id = e.camera_id
        WHERE 1=1
    """
    params = []
    if plate:
        sql += " AND e.normalized_plate ILIKE %s"
        params.append(f"%{plate.upper()}%")
    if cam:
        sql += " AND e.camera_id = %s"
        params.append(cam)

    sql += " ORDER BY e.received_at DESC LIMIT %s"
    params.append(limit)
    return jsonify(query(sql, params))


@app.get("/api/alerts")
def alerts():
    return jsonify(query("""
        SELECT
          a.alert_id,
          a.status,
          a.priority,
          a.message,
          a.created_at,
          a.camera_id,
          c.display_name AS camera_name,
          c.district,
          e.plate_number,
          e.normalized_plate,
          e.pts_ms,
          e.received_at,
          w.reason,
          w.category,
          w.source
        FROM alerts a
        LEFT JOIN events    e ON e.event_id = a.event_id
        LEFT JOIN cameras   c ON c.camera_id = a.camera_id
        LEFT JOIN watchlist w ON w.watchlist_id = a.watchlist_id
        ORDER BY a.created_at DESC
        LIMIT 200
    """))





@app.get("/api/vehicle/<plate>/history")
def vehicle_history(plate):
    norm = "".join(ch for ch in plate.upper() if ch.isalnum())

    events = query("""
        SELECT
          e.event_id,
          e.camera_id,
          c.display_name AS camera_name,
          c.district,
          c.latitude  AS lat,
          c.longitude AS lon,
          e.plate_number,
          e.confidence,
          e.combined_confidence,
          e.vehicle_type,
          e.pts_ms,
          e.received_at,
          e.event_stage,
          e.track_id
        FROM events e
        LEFT JOIN cameras c ON c.camera_id = e.camera_id
        WHERE e.normalized_plate = %s
           OR REPLACE(REPLACE(UPPER(e.plate_number),'-',''),' ','') = %s
        ORDER BY e.received_at ASC
    """, (norm, norm))

    matched = query_one("""
        SELECT plate_number, reason, priority, source, category
        FROM watchlist
        WHERE normalized_plate = %s AND active = TRUE
        LIMIT 1
    """, (norm,))

    cameras_visited = sorted({e["camera_id"] for e in events if e["camera_id"]})

    return jsonify({
        "plate": plate,
        "normalized_plate": norm,
        "on_watchlist": bool(matched),
        "watchlist_entry": matched,
        "camera_count": len(cameras_visited),
        "cameras_visited": cameras_visited,
        "first_seen": events[0]["received_at"] if events else None,
        "last_seen":  events[-1]["received_at"] if events else None,
        "events": events,
    })
@app.route("/api/watchlist", methods=["GET", "POST"])
def watchlist():
    if request.method == "POST":
        body = request.get_json(force=True) or {}

        plate = (body.get("plate_number") or "").strip().upper()
        if not plate:
            return jsonify({"error": "plate_number is required"}), 400

        norm = "".join(ch for ch in plate if ch.isalnum())
        category = body.get("category") or "STOLEN"
        priority = (body.get("priority") or "MEDIUM").upper()
        source   = body.get("source") or "Manual"
        reason   = body.get("reason") or f"Manual entry: {category}"

        allowed_prio = {"LOW", "MEDIUM", "HIGH", "CRITICAL"}
        if priority not in allowed_prio:
            return jsonify({"error": f"priority must be one of {sorted(allowed_prio)}"}), 400

        with db() as conn:
            with conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor) as cur:
                cur.execute(
                    """
                    INSERT INTO watchlist (
                      plate_number, normalized_plate, reason,
                      category, priority, source, active
                    ) VALUES (%s, %s, %s, %s, %s, %s, TRUE)
                    ON CONFLICT (normalized_plate, source) WHERE active
                    DO UPDATE SET
                      reason     = EXCLUDED.reason,
                      category   = EXCLUDED.category,
                      priority   = EXCLUDED.priority,
                      updated_at = now()
                    RETURNING watchlist_id, plate_number, normalized_plate,
                              category, priority, source, reason, active, created_at
                    """,
                    (plate, norm, reason, category, priority, source),
                )
                row = cur.fetchone()
            conn.commit()

        return jsonify(dict(row)), 201

    # GET — unchanged
    return jsonify(query("""
        SELECT watchlist_id, plate_number, normalized_plate,
               reason, priority, source, category, active, created_at
        FROM watchlist
        ORDER BY active DESC, priority DESC, created_at DESC
    """))

@app.delete("/api/watchlist/<int:watchlist_id>")
def deactivate_watchlist_entry(watchlist_id):
    """Soft-delete: flip active to false."""
    with db() as conn:
        with conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor) as cur:
            cur.execute(
                """
                UPDATE watchlist
                SET active = FALSE, updated_at = now()
                WHERE watchlist_id = %s
                RETURNING watchlist_id, plate_number, active
                """,
                (watchlist_id,),
            )
            row = cur.fetchone()
        conn.commit()

    if not row:
        return jsonify({"error": "entry not found"}), 404
    return jsonify(dict(row))

@app.post("/api/alerts/<int:alert_id>/status")
def update_alert_status(alert_id):
    """Update alert status: ACKNOWLEDGED, RESOLVED, FALSE_POSITIVE, NEW."""
    body = request.get_json(force=True) or {}
    new_status = (body.get("status") or "").upper()
    allowed = {"NEW", "ACKNOWLEDGED", "RESOLVED", "FALSE_POSITIVE"}
    if new_status not in allowed:
        return jsonify({"error": f"status must be one of {sorted(allowed)}"}), 400

    acknowledged_by = body.get("by")  # optional operator id

    with db() as conn:
        with conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor) as cur:
            cur.execute(
                """
                UPDATE alerts
                SET status = %s,
                    acknowledged_at = CASE
                        WHEN %s = 'ACKNOWLEDGED' AND acknowledged_at IS NULL THEN now()
                        WHEN %s IN ('NEW') THEN NULL
                        ELSE acknowledged_at
                    END,
                    acknowledged_by = COALESCE(%s, acknowledged_by)
                WHERE alert_id = %s
                RETURNING alert_id, status, acknowledged_at, acknowledged_by
                """,
                (new_status, new_status, new_status, acknowledged_by, alert_id),
            )
            row = cur.fetchone()
            if not row:
                return jsonify({"error": "alert not found"}), 404
        conn.commit()

    return jsonify(dict(row))


if __name__ == "__main__":
    print("Read API on http://0.0.0.0:5001")
    app.run(host="0.0.0.0", port=5001, debug=False)