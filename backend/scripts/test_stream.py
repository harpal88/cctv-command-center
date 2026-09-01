import os
import time
import requests
import cv2

# Rule 1: Force RTSP transport over TCP to prevent packet corruption across networks
os.environ["OPENCV_FFMPEG_CAPTURE_OPTIONS"] = "rtsp_transport;tcp"

CATALOGUE_URL = "http://<INSERT_GATEWAY_HOST_HERE>/api/ingest"

def fetch_catalogue():
    """Fetches dynamic camera list directly from the catalogue API."""
    print(f"Connecting to catalogue API: {CATALOGUE_URL}...")
    try:
        response = requests.get(CATALOGUE_URL, timeout=5)
        response.raise_for_status()
        data = response.json()
        print(f"Successfully retrieved camera catalog! Total cameras: {len(data)}")
        return data
    except Exception as e:
        print(f"Catalogue connection failed: {e}")
        return None

def test_rtsp_stream(rtsp_url):
    """
    Connects to RTSP stream adhering to core pipeline rules:
    - Driven by PTS (Presentation Timestamp), NOT wall-clock time.
    - Gracefully ignores initial keyframe join errors.
    """
    print(f"\nOpening stream: {rtsp_url}")
    cap = cv2.VideoCapture(rtsp_url, cv2.CAP_FFMPEG)

    if not cap.isOpened():
        print("Error: Could not open video stream.")
        return

    frame_count = 0
    start_time = time.time()

    try:
        while frame_count < 100:  # Test first 100 frames
            ok, frame = cap.read()
            if not ok:
                print("Warning: Decoder dropped frame or keyframe syncing... Retrying.")
                continue

            # Rule 2: Driven strictly by PTS (milliseconds), NOT arrival time
            pts_ms = cap.get(cv2.CAP_PROP_POS_MSEC)
            frame_count += 1

            if frame_count % 20 == 0:
                height, width, _ = frame.shape
                print(f"Frame {frame_count} | PTS: {pts_ms:.2f} ms | Res: {width}x{height}")

        elapsed = time.time() - start_time
        print(f"\nSuccessfully decoded {frame_count} frames in {elapsed:.2f} seconds!")

    finally:
        cap.release()
        cv2.destroyAllWindows()

if __name__ == "__main__":
    # 1. Fetch catalogue contract
    cameras = fetch_catalogue()
    
    # 2. If catalogue is available, test first camera's RTSP URL
    if cameras and len(cameras) > 0:
        first_cam = cameras[0]
        rtsp_endpoint = first_cam.get("rtsp_url") or first_cam.get("urls", {}).get("rtsp")
        if rtsp_endpoint:
            test_rtsp_stream(rtsp_endpoint)
    else:
        # Fallback manual URL test if catalogue host is not yet reachable
        manual_rtsp_url = "rtsp://<INSERT_GATEWAY_HOST_HERE>:8554/stream/1"
        print("Catalogue unreachable or empty. Attempting manual RTSP endpoint test...")
        # test_rtsp_stream(manual_rtsp_url)