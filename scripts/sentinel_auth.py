#!/usr/bin/env python3
"""
sentinel_auth.py — login helper for the Sentinel portal.

Public API:
    get_session()  ->  requests.Session   (logged in, cookies cached)
    clear_cookies()                       (force re-login)

Cache:  discovery_out/sentinel_cookies.json  (valid ~1 year)

CLI:
    python sentinel_auth.py login    # force fresh login
    python sentinel_auth.py check    # verify cached session works
    python sentinel_auth.py clear    # wipe cache
"""

import json
import os
import sys
from pathlib import Path

import requests
from dotenv import load_dotenv

load_dotenv()

PORTAL = "https://cctv.corp8.cloud"
LOGIN_URL = f"{PORTAL}/auth/login"
CAMERAS_JSON = f"{PORTAL}/cameras.json"

EMAIL = os.environ.get("SENTINEL_EMAIL", "").strip()
PASSWORD = os.environ.get("SENTINEL_PASSWORD", "").strip()

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "discovery_out"
OUT.mkdir(exist_ok=True)
COOKIE_JAR = OUT / "sentinel_cookies.json"

UA = "Mozilla/5.0 (X11; Linux x86_64) sentinel-client/1.0"


def _new_session() -> requests.Session:
    s = requests.Session()
    s.headers.update({"User-Agent": UA, "Accept": "*/*"})
    return s


def _load_cookies(s: requests.Session) -> bool:
    if not COOKIE_JAR.exists():
        return False
    try:
        data = json.loads(COOKIE_JAR.read_text())
        s.cookies.update(data)
        return "sentinel" in s.cookies
    except Exception:
        return False


def _save_cookies(s: requests.Session) -> None:
    data = requests.utils.dict_from_cookiejar(s.cookies)
    if data:
        COOKIE_JAR.write_text(json.dumps(data, indent=2))


def _is_logged_in(s: requests.Session) -> bool:
    try:
        r = s.get(CAMERAS_JSON, timeout=15, allow_redirects=False)
        return r.status_code == 200 and r.headers.get("Content-Type", "").startswith("application/json")
    except Exception:
        return False


def _do_login() -> requests.Session:
    if not EMAIL or not PASSWORD:
        sys.exit("Set SENTINEL_EMAIL and SENTINEL_PASSWORD in .env")

    s = _new_session()
    r = s.post(LOGIN_URL, data={"email": EMAIL, "password": PASSWORD},
               timeout=20, allow_redirects=False)

    if r.status_code not in (302, 303):
        raise RuntimeError(f"login failed: status={r.status_code} body={r.text[:200]}")

    if "sentinel" not in s.cookies:
        raise RuntimeError(f"login did not set 'sentinel' cookie; got {list(s.cookies)}")

    _save_cookies(s)
    return s


def get_session() -> requests.Session:
    """Return a logged-in session. Uses cache if valid, else logs in."""
    s = _new_session()
    if _load_cookies(s) and _is_logged_in(s):
        return s
    return _do_login()


def clear_cookies() -> None:
    if COOKIE_JAR.exists():
        COOKIE_JAR.unlink()
        print(f"removed {COOKIE_JAR}")


def _check() -> None:
    s = _new_session()
    if not _load_cookies(s):
        print("no cookie cache found")
        return
    ok = _is_logged_in(s)
    print(f"cached session valid: {ok}")
    if ok:
        print(f"cookie names: {list(s.cookies)}")


if __name__ == "__main__":
    cmd = sys.argv[1] if len(sys.argv) > 1 else "check"
    if cmd == "login":
        s = _do_login()
        print(f"✓ login OK, cookie saved to {COOKIE_JAR}")
    elif cmd == "check":
        _check()
    elif cmd == "clear":
        clear_cookies()
    else:
        print(__doc__)