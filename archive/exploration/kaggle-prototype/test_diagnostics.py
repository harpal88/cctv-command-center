import sys
import requests

sys.stdout.reconfigure(line_buffering=True)

BASE_URL = "https://cctv.corp8.cloud"
AUTH_ENDPOINT = f"{BASE_URL}/auth/login"
TOKEN = "98V9-FT2Z-NKEF"

session = requests.Session()

# Match standard browser request headers
session.headers.update({
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64)",
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,image/webp,*/*;q=0.8",
})

def test_form_login():
    print("1. Sending authentication request (disabling automatic redirect to inspect headers)...")
    
    # Try standard URL-encoded form data instead of JSON payload
    form_data = {
        "token": TOKEN,
        "key": TOKEN,
        "access_token": TOKEN
    }

    try:
        # allow_redirects=False allows us to capture the 302 Location header directly
        response = session.post(AUTH_ENDPOINT, data=form_data, allow_redirects=False, timeout=10)
        
        print(f"   [+] Status Code: {response.status_code}")
        print(f"   [+] Response Headers: {dict(response.headers)}")
        
        if "Location" in response.headers:
            print(f"   [+] Redirect Location: {response.headers['Location']}")
            
        print(f"   [+] Session Cookies set: {session.cookies.get_dict()}")

    except Exception as e:
        print(f"   [-] Request failed: {e}")

if __name__ == "__main__":
    test_form_login()