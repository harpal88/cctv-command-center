#!/usr/bin/env python3
"""
Camera Health Monitor

Every HEALTH_INTERVAL seconds, probes each enabled camera via ffmpeg and
writes one row into camera_health.

Metrics per probe:
  - status      ONLINE / DEGRADED / OFFLINE (FPS vs expected)
  - fps         real decode rate over PROBE_SECONDS
  - latency_ms  time from spawn to first frame
  - packet_loss proxy from ffmpeg decode-error count
  - last_frame_at
  - error_count

Run:
  python3 scripts/health_monitor.py

Env:
  HEALTH_INTERVAL      default 60 (seconds)
  HEALTH_PROBE_SECONDS default 15
  HEALTH_PROBE_TIMEOUT default 30
  HEALTH_RETENTION_DAYS default 7
  FFMPEG_BIN           default "ffmpeg"
"""

import os
import sys
import re
import time
import signal
import threading
import subprocess
import logging
from datetime import datetime, timezone
import os, urllib.parse


from dotenv import load_dotenv
load_dotenv()

RTSP_USER = os.environ["SENTINEL_EMAIL"]
RTSP_PASS = os.environ["SENTINEL_PASSWORD"]

def with_credentials(url):
    u = urllib.parse.urlparse(url)
    if u.username:  # already has creds — leave alone
        return url
    user = urllib.parse.quote(RTSP_USER, safe="")
    pwd  = urllib.parse.quote(RTSP_PASS, safe="")
    netloc = f"{user}:{pwd}@{u.hostname}:{u.port or 554}"
    return u._replace(netloc=netloc).geturl()





try:
    import psycopg2
except ImportError:
    sys.exit("pip install psycopg2-binary")

DB = dict(
    host=os.environ.get("DB_HOST", "localhost"),
    port=int(os.environ.get("DB_PORT", "5432")),
    dbname=os.environ.get("DB_NAME", "sentinel_registry"),
    user=os.environ.get("DB_USER", "admin"),
    password=os.environ.get("DB_PASSWORD", ""),
)

HEALTH_INTERVAL   = int(os.environ.get("HEALTH_INTERVAL", "60"))
PROBE_SECONDS = int(os.environ.get("HEALTH_PROBE_SECONDS", "15"))   # was 5
PROBE_TIMEOUT = int(os.environ.get("HEALTH_PROBE_TIMEOUT", "30"))   # was 15
RETENTION_DAYS    = int(os.environ.get("HEALTH_RETENTION_DAYS", "7"))
FFMPEG            = os.environ.get("FFMPEG_BIN", "ffmpeg")

FPS_HEALTHY_FRAC  = 0.75
FPS_DEGRADED_FRAC = 0.30

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
    datefmt="%H:%M:%S"
)
log = logging.getLogger("health")
def _inject_rtsp_creds(url: str) -> str:
    import urllib.parse
    u = urllib.parse.urlparse(url)
    if u.username:
        return url  # already has creds
    user = urllib.parse.quote(os.environ["CAMERA_RTSP_USER"], safe="")
    pwd  = urllib.parse.quote(os.environ["CAMERA_RTSP_PASS"], safe="")
    port = u.port or 554
    netloc = f"{user}:{pwd}@{u.hostname}:{port}"
    return u._replace(netloc=netloc).geturl()

ERR_RE = re.compile(
    r"(error|failed|invalid|timeout|unable to|connection refused|"
    r"no route|corrupt|concealing|could not|decode_slice|"
    r"nal unit|poc)",
    re.IGNORECASE,
)


def fetch_cameras():
    conn = psycopg2.connect(**DB)
    try:
        with conn.cursor() as cur:
            cur.execute(
                            """
                            SELECT c.camera_id,
                                (SELECT s.url FROM camera_streams s
                                    WHERE s.camera_id = c.camera_id
                                    ORDER BY CASE s.protocol WHEN 'RTSP' THEN 1 WHEN 'HLS' THEN 2 ELSE 3 END, s.id
                                    LIMIT 1) AS url,
                                c.fps AS expected_fps
                            FROM cameras c
                            WHERE COALESCE(c.status, 'ONLINE') <> 'MAINTENANCE'
                            ORDER BY c.camera_id
                            """
                        )
            rows = cur.fetchall()
    finally:
        conn.close()

    out = []
    for cid, url, expected_fps in rows:
        if not url:
            write_health_row(cid, {
                "status": "OFFLINE", "fps": 0.0, "latency_ms": None,
                "packet_loss": 100.0, "last_frame_at": None,
                "error_count": 1, "notes": "no stream URL configured",
            })
            continue
        out.append((cid, _inject_rtsp_creds(url), int(expected_fps or 25)))
    return out      # ← you dropped this too

def probe_camera(camera_id, url, expected_fps):
    cmd = [FFMPEG, "-hide_banner", "-nostdin", "-loglevel", "info"]

    if url.startswith(("rtsp://", "rtsps://")):
        cmd += ["-rtsp_transport", "tcp",
                "-timeout", str(PROBE_TIMEOUT * 1_000_000)]
    elif url.startswith(("http://", "https://")):
        cmd += ["-rw_timeout", str(PROBE_TIMEOUT * 1_000_000)]

    cmd += ["-i", url,
            "-t", str(PROBE_SECONDS),
            "-an", "-sn", "-dn",
            "-f", "null", "/dev/null"]

    t0 = time.monotonic()
    first_frame_mono = None
    frames_seen = 0
    error_lines = 0
    notes_parts = []
    stderr_tail = []

    try:
        proc = subprocess.Popen(
            cmd,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.PIPE,
            text=True, bufsize=1,
        )
    except Exception as e:
        return {
            "status": "OFFLINE", "fps": 0.0, "latency_ms": None,
            "packet_loss": 100.0, "last_frame_at": None,
            "error_count": 1, "notes": f"spawn failed: {e!r}",
        }

    def _reader():
        nonlocal error_lines, frames_seen, first_frame_mono
        try:
            for line in proc.stderr:
                stderr_tail.append(line.rstrip())
                if len(stderr_tail) > 20:
                    stderr_tail.pop(0)
                if ERR_RE.search(line):
                    error_lines += 1
                    if len(notes_parts) < 3:
                        notes_parts.append(line.strip()[:140])
                m = re.search(r"frame=\s*(\d+)", line)
                if m:
                    n = int(m.group(1))
                    if n > frames_seen:
                        if first_frame_mono is None and n > 0:
                            first_frame_mono = time.monotonic()
                        frames_seen = n
        except Exception:
            pass

    reader = threading.Thread(target=_reader, daemon=True)
    reader.start()

    try:
        proc.wait(timeout=PROBE_TIMEOUT)
    except subprocess.TimeoutExpired:
        try: proc.kill()
        except Exception: pass
        try: proc.wait(timeout=3)
        except Exception: pass
    reader.join(timeout=2)

        # Measure FPS over the actual decode window, not the startup window
    if first_frame_mono is not None:
        decode_window = time.monotonic() - first_frame_mono
        real_fps = frames_seen / max(decode_window, 0.5)
    else:
        real_fps = 0.0

    if frames_seen == 0 and not notes_parts:
        notes_parts = [" | ".join(stderr_tail[-3:])[:250]] if stderr_tail else ["no stderr"]

    latency_ms = int((first_frame_mono - t0) * 1000) if first_frame_mono else None

    if frames_seen == 0:
        status = "OFFLINE"                                    # no frames = truly offline
    elif real_fps >= expected_fps * FPS_HEALTHY_FRAC:
        status = "ONLINE"
    else:
        status = "DEGRADED"                                   # any frames = at least degraded

    packet_loss = min(100.0, (error_lines / max(frames_seen, 1)) * 100.0) if frames_seen else 100.0

    last_frame_at = None
    if first_frame_mono is not None:
        delta = time.monotonic() - first_frame_mono
        last_frame_at = datetime.fromtimestamp(
            time.time() - delta, tz=timezone.utc)

    return {
        "status": status,
        "fps": round(real_fps, 2),
        "latency_ms": latency_ms,
        "packet_loss": round(packet_loss, 2),
        "last_frame_at": last_frame_at,
        "error_count": error_lines,
        "notes": "; ".join(notes_parts) if notes_parts else None,
    }

def write_health_row(camera_id, m):
    conn = psycopg2.connect(**DB)
    try:
        with conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    INSERT INTO camera_health
                      (camera_id, status, fps, latency_ms,
                       packet_loss, last_frame_at, error_count, notes)
                    VALUES (%s, %s, %s, %s, %s, %s, %s, %s)
                    """,
                    (camera_id, m["status"], m["fps"], m["latency_ms"],
                     m["packet_loss"], m["last_frame_at"],
                     m["error_count"], m["notes"]),
                )
                # ← ADD: keep cameras.status in sync
                cur.execute(
                    "UPDATE cameras SET status = %s WHERE camera_id = %s",
                    (m["status"], camera_id),
                )
    finally:
        conn.close()


def cleanup_old():
    conn = psycopg2.connect(**DB)
    try:
        with conn:
            with conn.cursor() as cur:
                cur.execute(
                    "DELETE FROM camera_health "
                    "WHERE checked_at < now() - (%s || ' days')::interval",
                    (RETENTION_DAYS,),
                )
                log.info("[RETENTION] deleted %d old rows", cur.rowcount)
    finally:
        conn.close()


def main_loop():
    log.info("health_monitor: interval=%ss probe=%ss timeout=%ss retention=%sd",
             HEALTH_INTERVAL, PROBE_SECONDS, PROBE_TIMEOUT, RETENTION_DAYS)

    stop = threading.Event()
    signal.signal(signal.SIGINT, lambda *_: stop.set())
    signal.signal(signal.SIGTERM, lambda *_: stop.set())

    last_cleanup = 0.0
    while not stop.is_set():
        t_cycle = time.monotonic()
        try:
            cams = fetch_cameras()
        except Exception:
            log.exception("fetch_cameras failed")
            stop.wait(HEALTH_INTERVAL)
            continue

        log.info("[CYCLE] probing %d cameras", len(cams))
        for cid, url, fps_expected in cams:
            if stop.is_set():
                break
            try:
                m = probe_camera(cid, url, fps_expected)
                write_health_row(cid, m)
                log.info("[%s] %s fps=%.2f latency=%sms loss=%.1f%% errs=%d",
                         cid, m["status"], m["fps"],
                         m["latency_ms"], m["packet_loss"], m["error_count"])
            except Exception:
                log.exception("[%s] probe failed", cid)
            time.sleep(1.0)   # ← ADD THIS

        if time.monotonic() - last_cleanup > 86400:
            try:
                cleanup_old()
                last_cleanup = time.monotonic()
            except Exception:
                log.exception("cleanup failed")

        elapsed = time.monotonic() - t_cycle
        sleep_for = max(1.0, HEALTH_INTERVAL - elapsed)
        log.info("[CYCLE] done in %.1fs; sleeping %.1fs", elapsed, sleep_for)
        stop.wait(sleep_for)

    log.info("health_monitor stopped")


if __name__ == "__main__":
    main_loop()