import getpass
import requests

BASE = "https://cctv.corp8.cloud"
HLS_URL = f"{BASE}/cam04/index.m3u8"

password = getpass.getpass("Access password: ")

session = requests.Session()

# Match the browser/curl request as closely as practical
session.headers.update({
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/152.0.0.0 Safari/537.36"
    ),
    "Accept": "*/*",
})

print("\n[1] Login")

login = session.post(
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

print("Status       :", login.status_code)
print("Location     :", login.headers.get("Location"))
print("Set-Cookie   :", "YES" if login.headers.get("Set-Cookie") else "NO")

print("\n[2] Cookies received")

for cookie in session.cookies:
    print(
        f"Cookie       : {cookie.name}"
        f" | domain={cookie.domain}"
        f" | path={cookie.path}"
    )

print("\n[3] GET HLS playlist")

hls = session.get(
    HLS_URL,
    headers={
        "Accept": "*/*",
        "Referer": f"{BASE}/",
        "Range": "bytes=0-",
    },
    allow_redirects=False,
    timeout=(10, 30),
)

print("Status       :", hls.status_code)
print("Content-Type :", hls.headers.get("Content-Type"))
print("Size         :", len(hls.content))

print("\nPlaylist preview:")
print(hls.text[:1000])