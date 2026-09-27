import cv2
import os
import time

RTSP_URL = "rtsp://103.250.160.189:8554/stream/cam12"
OUTPUT_DIR = r"E:\hp\cctv-command-center\cam12_frames"

os.makedirs(OUTPUT_DIR, exist_ok=True)

os.environ["OPENCV_FFMPEG_CAPTURE_OPTIONS"] = "rtsp_transport;tcp"

cap = cv2.VideoCapture(RTSP_URL, cv2.CAP_FFMPEG)

if not cap.isOpened():
    raise SystemExit("Could not open cam12 RTSP")

print("RTSP connected")
print("Saving frames for 30 seconds...")

start = time.time()
frame_count = 0
saved = 0

while time.time() - start < 30:
    ret, frame = cap.read()

    if not ret:
        print("Frame read failed")
        continue

    frame_count += 1

    # Save approximately every 1 second
    if frame_count % 15 == 0:
        path = os.path.join(
            OUTPUT_DIR,
            f"frame_{saved:04d}.jpg"
        )

        cv2.imwrite(path, frame)
        saved += 1

        print(f"Saved {path}")

cap.release()

print()
print(f"Frames received : {frame_count}")
print(f"Frames saved    : {saved}")
print(f"Output directory: {OUTPUT_DIR}")