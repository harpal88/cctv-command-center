import getpass
from pathlib import Path
import requests

BASE = "https://cctv.corp8.cloud"
PLAYLIST_URL = f"{BASE}/cam04/index.m3u8"
KEY_URL = f"{BASE}/enc.key"
SEGMENT_URL = f"{BASE}/cam04/seg00000.ts"

password = getpass.getpass("Access password: ")

s = requests.Session()

s.headers.update({
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/152.0.0.0 Safari/537.36"
    ),
    "Accept": "*/*",
})

# --------------------------------------------------
# 1. Login
# --------------------------------------------------

print("\n[1] Login")

r = s.post(
    f"{BASE}/auth/login",
    data={"password": password},
    headers={
        "Content-Type": "application/x-www-form-urlencoded",
        "Origin": BASE,
        "Referer": f"{BASE}/auth/login",
    },
    allow_redirects=False,
    timeout=(10, 60),
)

print("Status :", r.status_code)
print("Cookie :", "YES" if s.cookies.get("sentinel") else "NO")

# --------------------------------------------------
# 2. Download AES key
# --------------------------------------------------

print("\n[2] GET encryption key")

r = s.get(
    KEY_URL,
    headers={
        "Referer": f"{BASE}/",
    },
    allow_redirects=False,
    timeout=(10, 30),
)

print("Status       :", r.status_code)
print("Content-Type :", r.headers.get("Content-Type"))
print("Size         :", len(r.content))
print("First bytes  :", r.content[:16].hex())

if r.status_code == 200:
    Path("cam04_enc.key").write_bytes(r.content)
    print("Saved        : cam04_enc.key")

# --------------------------------------------------
# 3. Download ONE segment
# --------------------------------------------------

print("\n[3] GET first HLS segment")

r = s.get(
    SEGMENT_URL,
    headers={
        "Referer": f"{BASE}/",
    },
    allow_redirects=False,
    timeout=(10, 60),
)

print("Status       :", r.status_code)
print("Content-Type :", r.headers.get("Content-Type"))
print("Size         :", len(r.content))
print("First bytes  :", r.content[:32].hex())

if r.status_code == 200:
    Path("cam04_seg00000.ts").write_bytes(r.content)
    print("Saved        : cam04_seg00000.ts")