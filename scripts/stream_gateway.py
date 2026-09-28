"""
Stream Gateway — proxies HLS from cctv.corp8.cloud with session-cookie handling.

Why this exists
---------------
The upstream HLS is AES-128 encrypted, cookie-gated, and served from Cloudflare
behind Caddy. Browsers cannot talk to it directly:

  • No CORS headers on .m3u8 / .ts / enc.key (302 → /auth/login)
  • The 'sentinel' session cookie belongs to cctv.corp8.cloud, not our origin
  • Every resource 302s to /auth/login without the cookie

This module:
  • Reuses the shared cookie cache (discovery_out/sentinel_cookies.json)
  • Refreshes it via sentinel_auth.get_session() if upstream 302s
  • Rewrites the manifest so segments & key resolve to /hls/* on our origin
  • Flips #EXT-X-PLAYLIST-TYPE:VOD → EVENT so hls.js keeps playing
  • Passes segments and the 16-byte AES key through byte-for-byte
  • LRU-caches segments (browser refetches on join — this saves upstream calls)

Registered as a Blueprint so scripts/api.py stays thin.
"""

from __future__ import annotations

import re
import sys
import threading
import time
from collections import OrderedDict
from pathlib import Path

import requests
from flask import Blueprint, Response, jsonify

# Pull sentinel_auth from the same scripts/ directory
sys.path.insert(0, str(Path(__file__).resolve().parent))
from sentinel_auth import get_session, clear_cookies  # noqa: E402

UPSTREAM = "https://cctv.corp8.cloud"
HLS_PREFIX = "/hls"

SEG_CACHE_MAX = 60          # ~60 × ~1 MB ≈ 60 MB
KEY_CACHE_TTL = 3600        # 1 hour

gateway = Blueprint("hls_gateway", __name__)

# ---------------------------------------------------------------- session

_session_lock = threading.Lock()
_session: requests.Session | None = None


def _get_session(force_refresh: bool = False) -> requests.Session:
    global _session
    with _session_lock:
        if _session is None or force_refresh:
            if force_refresh:
                clear_cookies()
            _session = get_session()
        return _session


def _upstream_get(path: str, *, allow_retry: bool = True):
    """GET upstream. On 30x/401, refresh session once and retry."""
    s = _get_session()
    headers = {
        "Referer": f"{UPSTREAM}/",
        "Accept": "*/*",
        "User-Agent": (
            "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
            "AppleWebKit/537.36 (KHTML, like Gecko) "
            "Chrome/152.0.0.0 Safari/537.36"
        ),
    }
    r = s.get(
        f"{UPSTREAM}{path}",
        headers=headers,
        allow_redirects=False,
        timeout=(10, 60),
    )
    if r.status_code in (301, 302, 303, 401) and allow_retry:
        _get_session(force_refresh=True)
        return _upstream_get(path, allow_retry=False)
    return r


# ---------------------------------------------------------------- LRU cache

_seg_cache: "OrderedDict[str, bytes]" = OrderedDict()
_seg_lock = threading.Lock()


def _cache_get(key: str) -> bytes | None:
    with _seg_lock:
        if key in _seg_cache:
            _seg_cache.move_to_end(key)
            return _seg_cache[key]
    return None


def _cache_put(key: str, val: bytes) -> None:
    with _seg_lock:
        _seg_cache[key] = val
        _seg_cache.move_to_end(key)
        while len(_seg_cache) > SEG_CACHE_MAX:
            _seg_cache.popitem(last=False)


# ---------------------------------------------------------------- manifest

_CAM_RE = re.compile(r"^[A-Za-z0-9_-]+$")


def _rewrite_manifest(text: str, cam: str) -> str:
    """
    Rewrite segment + key URIs to /hls/* on our origin.
    Also flip VOD → EVENT so hls.js keeps polling.
    """
    text = text.replace(
        "#EXT-X-PLAYLIST-TYPE:VOD",
        "#EXT-X-PLAYLIST-TYPE:EVENT",
    )

    out: list[str] = []
    for line in text.splitlines():
        stripped = line.strip()
        if not stripped:
            out.append(line)
            continue

        # Rewrite the AES key URI
        if stripped.startswith("#EXT-X-KEY"):
            line = re.sub(r'URI="[^"]*"', f'URI="{HLS_PREFIX}/key"', line)
            out.append(line)
            continue

        # Other directives / comments
        if stripped.startswith("#"):
            out.append(line)
            continue

        # Segment line — normalize to /hls/<cam>/<basename>
        base = stripped.rsplit("/", 1)[-1]
        out.append(f"{HLS_PREFIX}/{cam}/{base}")

    return "\n".join(out) + "\n"


# ---------------------------------------------------------------- routes

@gateway.get(f"{HLS_PREFIX}/<cam>/index.m3u8")
def manifest(cam: str):
    if not _CAM_RE.match(cam):
        return jsonify({"error": "bad camera id"}), 400

    r = _upstream_get(f"/{cam}/index.m3u8")
    if r.status_code != 200:
        return jsonify({
            "error": "upstream manifest failed",
            "status": r.status_code,
            "cam": cam,
        }), 502

    body = _rewrite_manifest(r.text, cam)
    resp = Response(body, mimetype="application/vnd.apple.mpegurl")
    resp.headers["Cache-Control"] = "no-store"
    return resp


@gateway.get(f"{HLS_PREFIX}/<cam>/<segment>")
def segment(cam: str, segment: str):
    if not _CAM_RE.match(cam):
        return jsonify({"error": "bad camera id"}), 400
    if "/" in segment or ".." in segment or not segment.endswith(".ts"):
        return jsonify({"error": "bad segment name"}), 400

    cache_key = f"{cam}/{segment}"
    cached = _cache_get(cache_key)
    if cached is not None:
        return Response(cached, mimetype="video/mp2t")

    r = _upstream_get(f"/{cam}/{segment}")
    if r.status_code != 200:
        return jsonify({
            "error": "upstream segment failed",
            "status": r.status_code,
        }), 502

    data = r.content
    _cache_put(cache_key, data)
    return Response(data, mimetype="video/mp2t")


_key_cache: bytes | None = None
_key_cached_at: float = 0.0
_key_lock = threading.Lock()


@gateway.get(f"{HLS_PREFIX}/key")
def enc_key():
    global _key_cache, _key_cached_at
    with _key_lock:
        now = time.time()
        if _key_cache is not None and (now - _key_cached_at) < KEY_CACHE_TTL:
            return Response(_key_cache, mimetype="application/octet-stream")

    r = _upstream_get("/enc.key")
    if r.status_code != 200:
        return jsonify({
            "error": "upstream key failed",
            "status": r.status_code,
        }), 502

    data = r.content
    with _key_lock:
        _key_cache = data
        _key_cached_at = time.time()
    return Response(data, mimetype="application/octet-stream")


@gateway.get(f"{HLS_PREFIX}/health")
def hls_health():
    """Sanity check — does our cookie still work upstream?"""
    try:
        r = _upstream_get("/cam01/index.m3u8")
        return jsonify({
            "ok": r.status_code == 200,
            "upstream_status": r.status_code,
            "cached_segments": len(_seg_cache),
        }), (200 if r.status_code == 200 else 502)
    except Exception as e:
        return jsonify({"ok": False, "error": str(e)}), 502