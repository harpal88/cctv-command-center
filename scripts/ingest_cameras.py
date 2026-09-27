#!/usr/bin/env python3
"""
Sentinel camera registry ingest — district-level coordinates.

Reads:
  discovery_out/cameras_catalogue.json   (30 cameras: id + name)
  discovery_out/probe_cameras.json       (RTSP reachability, codec, resolution)

Upserts:
  cameras (30 rows)
  camera_streams (RTSP + HLS per ONLINE camera)

No external API calls. Coordinates come from a small district table.
"""
import json
import os
import re
import sys
from pathlib import Path

import psycopg2
from psycopg2.extras import Json
from dotenv import load_dotenv
load_dotenv()

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "discovery_out"
CATALOGUE = OUT / "cameras_catalogue.json"
PROBE = OUT / "probe_cameras.json"

DB = dict(
    host=os.environ.get("DB_HOST", "localhost"),
    port=int(os.environ.get("DB_PORT", "5432")),
    dbname=os.environ.get("DB_NAME", "sentinel_registry"),
    user=os.environ.get("DB_USER", "admin"),
    password=os.environ["DB_PASSWORD"],
)

EMAIL = os.environ["SENTINEL_EMAIL"].strip()
PASSWORD = os.environ["SENTINEL_PASSWORD"].strip()
EMAIL_ENC = EMAIL.replace("@", "%40")
RTSP_TMPL = f"rtsp://{EMAIL_ENC}:{PASSWORD}@103.250.160.189:8554/stream/{{cam}}"
HLS_TMPL = "https://cctv.corp8.cloud/{cam}/index.m3u8"


# ---------- district coordinates (city/town centre) ----------
# One row per district. All cameras in the same district share one point.
# Accuracy: a few km — fine for a state-wide map.

DISTRICT_CENTRES = {
    "Ahmedabad":   (23.0225, 72.5714),
    "Gandhinagar": (23.2200, 72.6500),
    "Junagadh":    (21.5222, 70.4579),
    "Somnath":     (20.8880, 70.4010),
    "Rajkot":      (22.2900, 70.8000),
    "Jamnagar":    (22.4700, 70.0700),
    "Dwarka":      (22.2400, 68.9700),
    "Bhavnagar":   (21.7600, 72.1500),
    "Navsari":     (20.8500, 72.9200),
    "Valsad":      (20.6100, 72.9300),
    "Surat":       (21.1702, 72.8311),
    "Patan":       (23.8500, 72.1200),
    "Dahod":       (22.8400, 74.2500),
    "Kutch":       (23.0800, 70.1300),
    "Unknown":     (22.2587, 71.1924),   # Gujarat state centroid
}

# Keyword (normalized, no spaces) -> district.
# Order matters: first match wins, so put specific before generic.
CITY_KEYWORDS = [
    # Ahmedabad
    ("chimanbhai",  "Ahmedabad"),
    ("janpath",     "Ahmedabad"),
    ("ongc",        "Ahmedabad"),
    ("paldi",       "Ahmedabad"),
    ("visat",       "Ahmedabad"),
    ("mohanpura",   "Ahmedabad"),
    ("cnvidhyalaya","Ahmedabad"),
    ("cnvidyalaya", "Ahmedabad"),
    ("kheram",      "Ahmedabad"),
    # Gandhinagar
    ("adalaj",      "Gandhinagar"),
    ("trimandir",   "Gandhinagar"),
    ("dehgam",      "Gandhinagar"),
    ("gandhinagar", "Gandhinagar"),
    # Saurashtra
    ("junagadh",    "Junagadh"),
    ("timbavadi",   "Junagadh"),
    ("majewadi",    "Junagadh"),
    ("dolatpara",   "Junagadh"),
    ("charchowk",   "Junagadh"),
    ("dhanori",     "Junagadh"),
    ("somnath",     "Somnath"),
    ("gir",         "Somnath"),
    ("rajkot",      "Rajkot"),
    ("jamnagar",    "Jamnagar"),
    ("dwarka",      "Dwarka"),
    ("bhavnagar",   "Bhavnagar"),
    # South Gujarat
    ("bilimora",    "Navsari"),
    ("gandevi",     "Navsari"),
    ("khaparia",    "Navsari"),
    ("navsari",     "Navsari"),
    ("valsad",      "Valsad"),
    ("surat",       "Surat"),
    # North
    ("patan",       "Patan"),
    ("dethali",     "Patan"),
    ("dahod",       "Dahod"),
    # Kutch
    ("gandhidham",  "Kutch"),
    ("rambaugh",    "Kutch"),
    ("bhuj",        "Kutch"),
]


def normalize(s: str) -> str:
    """Lowercase, keep only letters+digits. '03 O.N.G.C. Office' -> '03ongcoffice'."""
    return re.sub(r"[^a-z0-9]", "", s.lower())


def classify(name: str) -> tuple[str, float, float]:
    """Return (district, lat, lon). Never returns None."""
    norm = normalize(name)
    for kw, district in CITY_KEYWORDS:
        if kw in norm:
            lat, lon = DISTRICT_CENTRES[district]
            return district, lat, lon
    lat, lon = DISTRICT_CENTRES["Unknown"]
    return "Unknown", lat, lon


# ---------- I/O ----------

def load_json(path: Path):
    if not path.exists():
        sys.exit(f"missing {path} — run the discovery step first")
    return json.loads(path.read_text())


def fetch_catalogue_if_needed():
    """Reuse existing catalogue; only fetch fresh if --refresh given."""
    if CATALOGUE.exists() and "--refresh" not in sys.argv:
        return load_json(CATALOGUE)
    from sentinel_auth import get_session
    print("Refreshing catalogue from portal...")
    s = get_session()
    r = s.get("https://cctv.corp8.cloud/cameras.json", timeout=20)
    r.raise_for_status()
    data = r.json()
    CATALOGUE.write_text(json.dumps(data, indent=2))
    return data


# ---------- DB ----------

def upsert_camera(cur, cid, name, district, lat, lon, status, codec, resolution):
    cur.execute(
        """
        INSERT INTO cameras
          (camera_id, display_name, department_id,
           latitude, longitude, district,
           camera_type, resolution, codec,
           status, analytics_enabled, last_seen_at, discovery_meta)
        VALUES
          (%s, %s,
           (SELECT department_id FROM departments WHERE name = 'Sentinel Grid'),
           %s, %s, %s,
           'IP', %s, %s,
           %s, %s, now(), %s)
        ON CONFLICT (camera_id) DO UPDATE SET
          display_name      = EXCLUDED.display_name,
          department_id     = EXCLUDED.department_id,
          latitude          = EXCLUDED.latitude,
          longitude         = EXCLUDED.longitude,
          district          = EXCLUDED.district,
          resolution        = COALESCE(EXCLUDED.resolution, cameras.resolution),
          codec             = COALESCE(EXCLUDED.codec, cameras.codec),
          status            = EXCLUDED.status,
          analytics_enabled = EXCLUDED.analytics_enabled,
          last_seen_at      = now(),
          updated_at        = now(),
          discovery_meta    = EXCLUDED.discovery_meta
        """,
        (cid, name, lat, lon, district,
         resolution, (codec or "").upper() or None,
         status, status == "ONLINE",
         Json({"source": "cameras.json", "probe_status": status})),
    )
    return cur.rowcount


def upsert_streams(cur, cid, online):
    n = 0
    if online:
        cur.execute(
            """
            INSERT INTO camera_streams
              (camera_id, protocol, url, is_primary,
               requires_auth, auth_scheme, credential_ref,
               verified, status, last_checked_at)
            VALUES (%s, 'RTSP', %s, true, true, 'URL_EMBEDDED',
                    'SENTINEL_EMAIL+SENTINEL_PASSWORD', true, 'ONLINE', now())
            ON CONFLICT (camera_id, protocol, url) DO UPDATE SET
              verified        = EXCLUDED.verified,
              status          = EXCLUDED.status,
              last_checked_at = now()
            """,
            (cid, RTSP_TMPL.format(cam=cid)),
        )
        n += cur.rowcount
    cur.execute(
        """
        INSERT INTO camera_streams
          (camera_id, protocol, url, is_primary,
           requires_auth, auth_scheme, credential_ref, verified, status)
        VALUES (%s, 'HLS', %s, false, true, 'SESSION_COOKIE',
                'SENTINEL_PORTAL', false, 'UNKNOWN')
        ON CONFLICT (camera_id, protocol, url) DO NOTHING
        """,
        (cid, HLS_TMPL.format(cam=cid)),
    )
    n += cur.rowcount
    return n


# ---------- main ----------

def main():
    catalogue = fetch_catalogue_if_needed()
    probe = load_json(PROBE)

    print(f"\n{'id':6s}  {'status':8s}  {'district':12s}  name")
    print("-" * 80)

    rows = []
    for cam in catalogue:
        cid = cam["id"]
        name = cam.get("name", "")
        p = probe.get(cid, {})
        online = bool(p.get("ok"))
        status = "ONLINE" if online else "OFFLINE"
        district, lat, lon = classify(name)
        print(f"{cid:6s}  {status:8s}  {district:12s}  {name}")
        rows.append(dict(cid=cid, name=name, district=district,
                         lat=lat, lon=lon, status=status,
                         codec=p.get("codec"), resolution=p.get("resolution")))

    conn = psycopg2.connect(**DB)
    n_cam = n_str = 0
    with conn, conn.cursor() as cur:
        cur.execute("INSERT INTO departments (name) VALUES ('Sentinel Grid') "
                    "ON CONFLICT (name) DO NOTHING")
        for r in rows:
            n_cam += upsert_camera(cur, r["cid"], r["name"], r["district"],
                                   r["lat"], r["lon"], r["status"],
                                   r["codec"], r["resolution"])
            n_str += upsert_streams(cur, r["cid"], r["status"] == "ONLINE")
    conn.close()

    # authoritative counts, straight from the DB
    conn = psycopg2.connect(**DB)
    with conn, conn.cursor() as cur:
        cur.execute("INSERT INTO departments (name) VALUES ('Sentinel Grid') "
                    "ON CONFLICT (name) DO NOTHING")
        for r in rows:
            upsert_camera(cur, r["cid"], r["name"], r["district"],
                          r["lat"], r["lon"], r["status"],
                          r["codec"], r["resolution"])
            upsert_streams(cur, r["cid"], r["status"] == "ONLINE")

        # authoritative counts — inside the same cursor block
        cur.execute("SELECT COUNT(*) FROM cameras")
        n_cam = cur.fetchone()[0]
        cur.execute("SELECT COUNT(*) FROM camera_streams")
        n_str = cur.fetchone()[0]
        cur.execute("SELECT COUNT(*) FROM cameras WHERE status = 'ONLINE'")
        n_online = cur.fetchone()[0]
    conn.close()

    print(f"\ncameras in table : {n_cam}")
    print(f"streams in table : {n_str}")
    print(f"online cameras   : {n_online}")


if __name__ == "__main__":
    main()