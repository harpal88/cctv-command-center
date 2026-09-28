"""
Read API for the CCTV Command Center.
Run:  python scripts/api.py
Test: curl localhost:5001/api/camera_health
"""

from __future__ import annotations

import io, csv, json, os, select, threading, time, logging
from contextlib import contextmanager

from dotenv import load_dotenv
load_dotenv()                                    # ← MUST run before auth import

import psycopg2
import psycopg2.extras
import psycopg2.extensions
from flask import Flask, jsonify, request
from flask_cors import CORS
from flask_socketio import SocketIO
from stream_gateway import gateway as hls_gateway
from werkzeug.security import check_password_hash, generate_password_hash

from auth import make_token, require_auth, require_role, current_user

DB_CONFIG = {
    "host":     os.getenv("DB_HOST", "localhost"),
    "port":     int(os.getenv("DB_PORT", "5432")),
    "dbname":   os.getenv("DB_NAME", "sentinel_registry"),
    "user":     os.getenv("DB_USER", "admin"),
    "password": os.getenv("DB_PASSWORD", ""),
}

app = Flask(__name__)
CORS(app)

socketio = SocketIO(app, cors_allowed_origins="*", async_mode="threading")

logging.basicConfig(level=logging.INFO,
                    format="%(asctime)s [%(levelname)s] %(message)s",
                    datefmt="%H:%M:%S")
log = logging.getLogger("api")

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

def dept_clause(alias="c"):
    """Return (sql_fragment, params_list) to scope queries to the caller's department.
    Admin / unauthenticated / no-dept users get no filter."""
    u = current_user()
    if not u:
        return "", []
    if u.get("role") == "ADMIN":
        return "", []
    dept = u.get("dept_id")
    if not dept:
        return "", []
    return f" AND {alias}.department_id = %s", [dept]

from werkzeug.exceptions import HTTPException

@app.errorhandler(Exception)
def _on_error(e):
    if isinstance(e, HTTPException):
        return jsonify({"error": e.description, "type": e.name}), e.code
    return jsonify({"error": str(e), "type": type(e).__name__}), 500


@app.get("/")
def index():
    return jsonify({
        "service": "cctv-command-center-api",
        "endpoints": [
            "/api/camera_health", "/api/stats",
            "/api/cameras", "/api/cameras/<camera_id>",
            "/api/events?plate=&camera=&limit=",
            "/api/alerts", "/api/watchlist",
            "/api/vehicle/<plate>/history",
            "/hls/<cam>/index.m3u8  (live HLS proxy)",
            "/api/auth/login", "/api/auth/me",
            "/api/watchlist/bulk (POST, CSV)",
            "/api/cameras/bulk  (POST, CSV)",
            "/api/coverage/gaps?buffer_m=50",
            "/api/watchlist/<id>  (PUT — edit)",
"/api/alerts          (POST — manual alert)",
        ],
    })

@app.post("/api/auth/login")
def auth_login():
    body = request.get_json(force=True) or {}
    u = (body.get("username") or "").strip()
    p = body.get("password") or ""
    if not u or not p:
        return jsonify({"error": "username and password required"}), 400
    row = query_one("""
        SELECT user_id, username, password_hash, role, department_id, full_name, active
        FROM users WHERE username = %s
    """, (u,))
    if not row or not row["active"] or not check_password_hash(row["password_hash"], p):
        return jsonify({"error": "invalid credentials"}), 401
    with db() as conn, conn.cursor() as cur:
        cur.execute("UPDATE users SET last_login_at = now() WHERE user_id = %s", (row["user_id"],))
        conn.commit()
    row.pop("password_hash")
    return jsonify({"token": make_token(row), "user": row})

@app.get("/api/auth/me")
@require_auth
def auth_me():
    return jsonify(current_user())

@app.post("/api/watchlist/bulk")
@require_role("watchlist")
def watchlist_bulk():
    f = request.files.get("file")
    if not f:
        return jsonify({"error": "no file uploaded (field name must be 'file')"}), 400
    text = f.read().decode("utf-8-sig", errors="replace")
    reader = csv.DictReader(io.StringIO(text))
    if not reader.fieldnames:
        return jsonify({"error": "empty CSV"}), 400

    required = {"plate_number"}
    if not required.issubset({h.strip().lower() for h in reader.fieldnames}):
        return jsonify({"error": f"CSV must contain columns: {sorted(required)}"}), 400

    added = updated = 0
    errors = []
    allowed_prio = {"LOW","MEDIUM","HIGH","CRITICAL"}

    with db() as conn, conn.cursor() as cur:
        for i, raw in enumerate(reader, start=2):
            row = { (k or "").strip().lower(): (v or "").strip() for k, v in raw.items() }
            plate = row.get("plate_number", "").upper()
            if not plate:
                errors.append({"line": i, "error": "empty plate_number"}); continue
            norm = "".join(ch for ch in plate if ch.isalnum())
            category = row.get("category") or "STOLEN"
            priority = (row.get("priority") or "MEDIUM").upper()
            if priority not in allowed_prio:
                errors.append({"line": i, "error": f"bad priority '{priority}'"}); continue
            source = row.get("source") or "CSV Import"
            reason = row.get("reason") or f"Bulk import: {category}"
            try:
                cur.execute("""
                    INSERT INTO watchlist (plate_number, normalized_plate,
                                           reason, category, priority, source, active)
                    VALUES (%s,%s,%s,%s,%s,%s,TRUE)
                    ON CONFLICT (normalized_plate, source) WHERE active
                    DO UPDATE SET reason=EXCLUDED.reason,
                                  category=EXCLUDED.category,
                                  priority=EXCLUDED.priority,
                                  updated_at=now()
                    RETURNING (xmax = 0) AS inserted
                """, (plate, norm, reason, category, priority, source))
                was_new = cur.fetchone()[0]
                if was_new: added += 1
                else:       updated += 1
            except Exception as e:
                errors.append({"line": i, "error": str(e)[:160]})
        conn.commit()

    return jsonify({"added": added, "updated": updated,
                    "failed": len(errors), "errors": errors[:50]})

@app.post("/api/cameras/bulk")
@require_role("cameras")
def cameras_bulk():
    f = request.files.get("file")
    if not f:
        return jsonify({"error": "no file uploaded"}), 400
    text = f.read().decode("utf-8-sig", errors="replace")
    reader = csv.DictReader(io.StringIO(text))

    required = {"camera_id","latitude","longitude"}
    if not required.issubset({h.strip().lower() for h in reader.fieldnames}):
        return jsonify({"error": f"CSV must contain: {sorted(required)}"}), 400

    allowed_status = {"ONLINE","OFFLINE","DEGRADED","MAINTENANCE","UNKNOWN"}
    added = updated = 0
    errors = []

    with db() as conn, conn.cursor() as cur:
        for i, raw in enumerate(reader, start=2):
            r = { (k or "").strip().lower(): (v or "").strip() for k, v in raw.items() }
            cid = r.get("camera_id")
            if not cid:
                errors.append({"line": i, "error": "missing camera_id"}); continue
            try:
                lat = float(r.get("latitude") or "")
                lon = float(r.get("longitude") or "")
            except ValueError:
                errors.append({"line": i, "error": "bad lat/lon"}); continue
            status = (r.get("status") or "UNKNOWN").upper()
            if status not in allowed_status:
                errors.append({"line": i, "error": f"bad status '{status}'"}); continue

            try:
                cur.execute("""
                    INSERT INTO cameras (
                      camera_id, display_name, district, taluka, zone, road_name,
                      latitude, longitude, vendor, vms_vendor, camera_type,
                      resolution, codec, fps, status, department_id
                    ) VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)
                    ON CONFLICT (camera_id) DO UPDATE SET
                      display_name = EXCLUDED.display_name,
                      district = EXCLUDED.district,
                      latitude = EXCLUDED.latitude,
                      longitude = EXCLUDED.longitude,
                      status = EXCLUDED.status,
                      updated_at = now()
                    RETURNING (xmax = 0) AS inserted
                """, (
                    cid, r.get("display_name") or cid,
                    r.get("district") or None, r.get("taluka") or None,
                    r.get("zone") or None, r.get("road_name") or None,
                    lat, lon,
                    r.get("vendor") or None, r.get("vms_vendor") or None,
                    r.get("camera_type") or None, r.get("resolution") or None,
                    r.get("codec") or None,
                    float(r["fps"]) if r.get("fps") else None,
                    status,
                    int(r["department_id"]) if r.get("department_id") else None,
                ))
                was_new = cur.fetchone()[0]
                if was_new: added += 1
                else:       updated += 1
            except Exception as e:
                errors.append({"line": i, "error": str(e)[:160]})
        conn.commit()

    return jsonify({"added": added, "updated": updated,
                    "failed": len(errors), "errors": errors[:50]})

@app.get("/api/coverage/gaps")
def coverage_gaps():
    buffer_m = max(10, min(int(request.args.get("buffer_m", 50)), 500))
    clause, params = dept_clause("c")

    bufs = query(f"""
        SELECT c.camera_id, c.district,
               ST_AsGeoJSON(ST_Buffer(c.geom, %s)::geometry) AS geojson
        FROM cameras c
        WHERE c.geom IS NOT NULL {clause}
    """, [buffer_m, *params])

    districts = query(f"""
        SELECT
          COALESCE(c.district, '(unassigned)') AS district,
          COUNT(*)                             AS camera_count,
          COUNT(*) FILTER (WHERE c.status='ONLINE') AS online_count,
          ST_Area(ST_Union(ST_Buffer(c.geom, %s)::geometry)::geography)/1e6 AS covered_km2
        FROM cameras c
        WHERE c.geom IS NOT NULL {clause}
        GROUP BY c.district
        ORDER BY camera_count DESC
    """, [buffer_m, *params])

    all_districts = query(f"""
        SELECT DISTINCT c.district FROM cameras c
        WHERE c.district IS NOT NULL {clause}
        ORDER BY c.district
    """, params)

    covered = {d["district"] for d in districts}
    gaps = [d["district"] for d in all_districts if d["district"] not in covered]

    total_covered = query_one(f"""
        SELECT ST_Area(ST_Union(ST_Buffer(c.geom, %s)::geometry)::geography)/1e6 AS km2
        FROM cameras c WHERE c.geom IS NOT NULL {clause}
    """, [buffer_m, *params])["km2"] or 0

    return jsonify({
        "buffer_m": buffer_m,
        "total_covered_km2": round(float(total_covered), 3),
        "buffers": bufs,
        "districts": districts,
        "districts_without_cameras": gaps,
    })

@app.get("/api/stats")
def stats():
    clause, params = dept_clause("c")
    row = query_one(f"""
        WITH visible_cameras AS (
            SELECT camera_id, status FROM cameras c WHERE 1=1 {clause}
        )
        SELECT
          (SELECT COUNT(*) FROM visible_cameras WHERE status='ONLINE') AS cameras_online,
          (SELECT COUNT(*) FROM visible_cameras)                       AS cameras_total,
          (SELECT COUNT(*) FROM alerts a
             JOIN visible_cameras vc ON vc.camera_id = a.camera_id
             WHERE a.status='NEW')                                     AS alerts_new,
          (SELECT COUNT(*) FROM events e
             JOIN visible_cameras vc ON vc.camera_id = e.camera_id)    AS events
    """, params)
    return jsonify(row)


@app.get("/api/cameras")
def cameras():
    clause, params = dept_clause("c")
    return jsonify(query(f"""
        SELECT
          c.camera_id, c.display_name, c.district, c.status,
          c.codec, c.resolution, c.fps, c.vendor, c.vms_vendor, c.camera_type,
          c.latitude AS lat, c.longitude AS lon
        FROM cameras c
        WHERE 1=1 {clause}
        ORDER BY c.camera_id
    """, params))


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

    clause, dparams = dept_clause("c")
    sql += clause
    params.extend(dparams)
    sql += " ORDER BY e.received_at DESC LIMIT %s"
    params.append(limit)
    return jsonify(query(sql, params))


@app.get("/api/alerts")
def alerts():
    clause, params = dept_clause("c")
    return jsonify(query(f"""
        SELECT
          a.alert_id, a.status, a.priority, a.message, a.created_at,
          a.camera_id, c.display_name AS camera_name, c.district,
          e.plate_number, e.normalized_plate, e.pts_ms, e.received_at,
          w.reason, w.category, w.source
        FROM alerts a
        LEFT JOIN events    e ON e.event_id = a.event_id
        LEFT JOIN cameras   c ON c.camera_id = a.camera_id
        LEFT JOIN watchlist w ON w.watchlist_id = a.watchlist_id
        WHERE 1=1 {clause}
        ORDER BY a.created_at DESC
        LIMIT 200
    """, params))



@app.get("/api/vehicle/<plate>/history")
def vehicle_history(plate):
    norm = "".join(ch for ch in plate.upper() if ch.isalnum())

    clause, dparams = dept_clause("c")
    events = query(f"""
        SELECT e.event_id, e.camera_id, c.display_name AS camera_name,
               c.district, c.latitude AS lat, c.longitude AS lon,
               e.plate_number, e.confidence, e.combined_confidence,
               e.vehicle_type, e.pts_ms, e.received_at,
               e.event_stage, e.track_id
        FROM events e
        LEFT JOIN cameras c ON c.camera_id = e.camera_id
        WHERE (e.normalized_plate = %s
               OR REPLACE(REPLACE(UPPER(e.plate_number),'-',''),' ','') = %s)
              {clause}
        ORDER BY e.received_at ASC
    """, [norm, norm, *dparams])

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
@require_role("watchlist")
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


@app.put("/api/watchlist/<int:watchlist_id>")
@require_role("watchlist")
def update_watchlist_entry(watchlist_id):
    body = request.get_json(force=True) or {}
    allowed_prio = {"LOW","MEDIUM","HIGH","CRITICAL"}
    fields = {}
    if "category" in body: fields["category"] = body["category"]
    if "priority" in body:
        p = (body["priority"] or "").upper()
        if p not in allowed_prio:
            return jsonify({"error": "bad priority"}), 400
        fields["priority"] = p
    if "reason" in body:   fields["reason"]  = body["reason"]
    if "source" in body:   fields["source"]  = body["source"]
    if not fields:
        return jsonify({"error": "nothing to update"}), 400
    sets = ", ".join(f"{k} = %s" for k in fields)
    with db() as conn:
        with conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor) as cur:
            cur.execute(
                f"UPDATE watchlist SET {sets}, updated_at = now() "
                f"WHERE watchlist_id = %s RETURNING *",
                (*fields.values(), watchlist_id),
            )
            row = cur.fetchone()
        conn.commit()
    if not row:
        return jsonify({"error": "not found"}), 404
    return jsonify(dict(row))

@app.post("/api/alerts/<int:alert_id>/status")
@require_role("alerts")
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


@app.post("/api/alerts")
@require_role("alerts")
def create_manual_alert():
    body = request.get_json(force=True) or {}
    plate = (body.get("plate_number") or "").strip().upper()
    if not plate:
        return jsonify({"error": "plate_number required"}), 400
    norm = "".join(ch for ch in plate if ch.isalnum())
    priority = (body.get("priority") or "MEDIUM").upper()
    if priority not in {"LOW","MEDIUM","HIGH","CRITICAL"}:
        return jsonify({"error": "bad priority"}), 400
    camera_id = body.get("camera_id") or None
    message = body.get("message") or "Manual alert raised by operator"
    with db() as conn:
        with conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor) as cur:
            cur.execute("""
                INSERT INTO alerts (camera_id, plate_number, priority, status, message)
                VALUES (%s, %s, %s, 'NEW', %s)
                RETURNING alert_id, camera_id, plate_number, priority, status,
                          message, created_at
            """, (camera_id, norm, priority, message))
            row = cur.fetchone()
        conn.commit()
    return jsonify(dict(row)), 201

@app.route("/api/camera_health", methods=["GET"])
def get_health_all():
    clause, params = dept_clause("c")
    conn = psycopg2.connect(**DB_CONFIG)
    try:
        with conn.cursor() as cur:
            cur.execute(f"""
                WITH latest AS (
                  SELECT DISTINCT ON (camera_id)
                    camera_id, checked_at, status, fps,
                    latency_ms, packet_loss, last_frame_at,
                    error_count, notes
                  FROM camera_health
                  ORDER BY camera_id, checked_at DESC
                )
                SELECT
                  c.camera_id, l.status, l.fps, l.latency_ms, l.packet_loss,
                  l.last_frame_at, l.error_count, l.notes, l.checked_at,
                  (SELECT AVG(fps) FROM camera_health h
                   WHERE h.camera_id = c.camera_id
                     AND h.checked_at > now() - interval '1 hour')     AS avg_fps_1h,
                  (SELECT COUNT(*) FROM camera_health h
                   WHERE h.camera_id = c.camera_id
                     AND h.checked_at > now() - interval '24 hours'
                     AND h.status = 'OFFLINE')                         AS offline_count_24h
                FROM cameras c
                LEFT JOIN latest l ON l.camera_id = c.camera_id
                WHERE 1=1 {clause}
                ORDER BY c.camera_id
            """, params)
            rows = cur.fetchall()
    finally:
        conn.close()

    cameras = []
    for r in rows:
        cameras.append({
            "camera_id": r[0],
            "status": r[1] or "UNKNOWN",
            "fps": float(r[2]) if r[2] is not None else None,
            "latency_ms": r[3],
            "packet_loss": float(r[4]) if r[4] is not None else None,
            "last_frame_at": r[5].isoformat() if r[5] else None,
            "error_count": r[6],
            "notes": r[7],
            "checked_at": r[8].isoformat() if r[8] else None,
            "avg_fps_1h": float(r[9]) if r[9] is not None else None,
            "offline_count_24h": r[10] or 0,
        })

    summary = {
        "total":    len(cameras),
        "online":   sum(1 for x in cameras if x["status"] == "ONLINE"),
        "degraded": sum(1 for x in cameras if x["status"] == "DEGRADED"),
        "offline":  sum(1 for x in cameras if x["status"] in ("OFFLINE", "UNKNOWN")),
        "unknown":  sum(1 for x in cameras if x["status"] == "UNKNOWN"),
    }
    return jsonify(summary=summary, cameras=cameras)


@app.route("/api/camera_health/<camera_id>", methods=["GET"])
def get_health_one(camera_id):
    minutes = int(request.args.get("minutes", "60"))
    minutes = max(5, min(minutes, 7 * 24 * 60))

    conn = psycopg2.connect(**DB_CONFIG)
    try:
        with conn.cursor() as cur:
            cur.execute(
                """
                SELECT checked_at, status, fps, latency_ms,
                       packet_loss, error_count
                FROM camera_health
                WHERE camera_id = %s
                  AND checked_at > now() - (%s || ' minutes')::interval
                ORDER BY checked_at ASC
                """,
                (camera_id, minutes),
            )
            rows = cur.fetchall()
    finally:
        conn.close()

    return jsonify(
        camera_id=camera_id, minutes=minutes,
        samples=[
            {
                "ts": r[0].isoformat(),
                "status": r[1],
                "fps": float(r[2]) if r[2] is not None else None,
                "latency_ms": r[3],
                "packet_loss": float(r[4]) if r[4] is not None else None,
                "error_count": r[5],
            }
            for r in rows
        ],
    )

def _alert_listener():
    """Background thread: LISTEN alerts_channel, emit each alert to all WS clients."""
    while True:
        try:
            conn = psycopg2.connect(**DB_CONFIG)
            conn.set_isolation_level(psycopg2.extensions.ISOLATION_LEVEL_AUTOCOMMIT)
            cur = conn.cursor()
            cur.execute("LISTEN alerts_channel;")
            log.info("[WS] listening on alerts_channel")

            while True:
                # 30 s timeout so we can check for shutdown / reconnect
                if select.select([conn], [], [], 30) == ([], [], []):
                    continue
                conn.poll()
                while conn.notifies:
                    note = conn.notifies.pop(0)
                    try:
                        payload = json.loads(note.payload)
                    except Exception:
                        log.warning("[WS] bad payload: %r", note.payload[:200])
                        continue
                    socketio.emit("alert", payload)
                    log.info("[WS] emitted alert_id=%s plate=%s cam=%s",
                             payload.get("alert_id"),
                             payload.get("plate_number"),
                             payload.get("camera_id"))
        except Exception as e:
            log.exception("[WS] listener crashed, retrying in 5s: %s", e)
            time.sleep(5)

if __name__ == "__main__":
    threading.Thread(target=_alert_listener, daemon=True).start()
    print("Read API + WebSocket on http://0.0.0.0:5001")
    socketio.run(app, host="0.0.0.0", port=5001,
                 debug=False, allow_unsafe_werkzeug=True)