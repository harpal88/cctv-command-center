#!/usr/bin/env python3
"""Probe cam01..cam30 over RTSP and report which exist + their specs."""
import json
import os
import shutil
import subprocess
import sys
from urllib.parse import quote

from dotenv import load_dotenv
load_dotenv()  # reads .env in cwd


EMAIL = os.environ.get("SENTINEL_EMAIL", "")
PASSWORD = os.environ.get("SENTINEL_PASSWORD", "")
if not EMAIL or not PASSWORD:
    sys.exit("Set SENTINEL_EMAIL and SENTINEL_PASSWORD env vars first.")

if not shutil.which("ffprobe"):
    sys.exit("ffprobe not found in PATH.")

EMAIL_ENC = quote(EMAIL, safe="")
HOST = "103.250.160.189:8554"

def probe(cam_id: str, timeout_s: int = 6):
    url = f"rtsp://{EMAIL_ENC}:{PASSWORD}@{HOST}/stream/{cam_id}"
    cmd = [
        "ffprobe", "-v", "error",
        "-rtsp_transport", "tcp",
        "-select_streams", "v:0",
        "-show_entries", "stream=codec_name,width,height,pix_fmt",
        "-of", "json",
        "-timeout", str(timeout_s * 1_000_000),
        url,
    ]
    try:
        r = subprocess.run(cmd, capture_output=True, timeout=timeout_s + 4, text=True)
        if r.returncode != 0:
            return {"ok": False, "error": r.stderr.strip().splitlines()[-1][:120] if r.stderr.strip() else "unknown"}
        data = json.loads(r.stdout or "{}")
        streams = data.get("streams") or []
        if not streams:
            return {"ok": False, "error": "no video stream"}
        s = streams[0]
        return {
            "ok": True,
            "codec": s.get("codec_name"),
            "resolution": f"{s.get('width')}x{s.get('height')}",
            "pix_fmt": s.get("pix_fmt"),
        }
    except subprocess.TimeoutExpired:
        return {"ok": False, "error": "timeout"}
    except Exception as e:
        return {"ok": False, "error": str(e)[:120]}


def main():
    results = {}
    for i in range(1, 31):
        cam = f"cam{i:02d}"
        print(f"Probing {cam}...", end=" ", flush=True)
        r = probe(cam)
        results[cam] = r
        if r["ok"]:
            print(f"OK  {r['codec']:5s} {r['resolution']}")
        else:
            print(f"FAIL  {r['error']}")

    with open("discovery_out/probe_cameras.json", "w") as f:
        json.dump(results, f, indent=2)

    ok = [c for c, r in results.items() if r["ok"]]
    print()
    print(f"Reachable: {len(ok)} / 30")
    print(" ", ", ".join(ok))
    print(f"Saved → discovery_out/probe_cameras.json")


if __name__ == "__main__":
    main()