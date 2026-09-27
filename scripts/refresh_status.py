#!/usr/bin/env python3
"""
Re-probe OFFLINE cameras, update probe_cameras.json.
Does NOT touch the DB — run ingest_cameras.py after this to reconcile.
"""
import json, os, subprocess, sys
from pathlib import Path
from dotenv import load_dotenv
load_dotenv()

ROOT = Path(__file__).resolve().parent.parent
PROBE = ROOT / "discovery_out" / "probe_cameras.json"

EMAIL_ENC = os.environ["SENTINEL_EMAIL"].strip().replace("@", "%40")
PASSWORD = os.environ["SENTINEL_PASSWORD"].strip()
RTSP = f"rtsp://{EMAIL_ENC}:{PASSWORD}@103.250.160.189:8554/stream/{{cam}}"


def probe(cam: str, timeout_s: int = 4) -> dict:
    cmd = [
        "ffprobe", "-v", "error", "-rtsp_transport", "tcp",
        "-select_streams", "v:0",
        "-show_entries", "stream=codec_name,width,height",
        "-of", "json",
        "-timeout", str(timeout_s * 1_000_000),
        RTSP.format(cam=cam),
    ]
    try:
        r = subprocess.run(cmd, capture_output=True, timeout=timeout_s + 3, text=True)
        if r.returncode != 0:
            return {"ok": False}
        data = json.loads(r.stdout or "{}")
        s = (data.get("streams") or [{}])[0]
        if not s:
            return {"ok": False}
        return {"ok": True, "codec": s.get("codec_name"),
                "resolution": f"{s.get('width')}x{s.get('height')}"}
    except Exception:
        return {"ok": False}


def main():
    only_all = "--all" in sys.argv
    cached = json.loads(PROBE.read_text()) if PROBE.exists() else {}

    if only_all:
        targets = sorted(cached.keys())
    else:
        targets = [c for c, v in cached.items() if not v.get("ok")]

    print(f"checking {len(targets)} cameras ...")
    changes = 0
    for cam in targets:
        before = cached.get(cam, {}).get("ok", False)
        result = probe(cam)
        cached[cam] = result
        if result["ok"] != before:
            changes += 1
            print(f"  {cam}  {'OFFLINE → ONLINE' if result['ok'] else 'ONLINE → OFFLINE'}")

    PROBE.write_text(json.dumps(cached, indent=2))
    online = sum(1 for v in cached.values() if v.get("ok"))
    print(f"\nstatus changes : {changes}")
    print(f"online now     : {online}/{len(cached)}")
    print(f"updated        : {PROBE}")


if __name__ == "__main__":
    main()