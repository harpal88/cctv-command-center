import os
import cv2
import threading
import time
from ultralytics import YOLO

class RTSPStreamReader:
    """Runs in the background, constantly emptying the RTSP buffer."""
    def __init__(self, src):
        os.environ["OPENCV_FFMPEG_CAPTURE_OPTIONS"] = "rtsp_transport;tcp"
        self.stream = cv2.VideoCapture(src, cv2.CAP_FFMPEG)
        self.ret, self.frame = self.stream.read()
        self.stopped = False
        
        # Start a background thread to read frames instantly
        threading.Thread(target=self.update, daemon=True).start()

    def update(self):
        while not self.stopped:
            if not self.stream.isOpened():
                self.stopped = True
                return
            # Constantly grab the newest frame
            self.ret, self.frame = self.stream.read()
            # Adding a tiny sleep prevents the thread from locking the CPU 100%
            time.sleep(0.005) 

    def read(self):
        return self.frame

    def stop(self):
        self.stopped = True
        self.stream.release()

# ---------------------------------------------------------
# MAIN AI LOOP
# ---------------------------------------------------------
print("[1/3] Loading YOLOv8 AI Model...")
model = YOLO('yolov8n.pt') 

RTSP_URL = "rtsp://103.250.160.189:8554/stream/cam04"
print(f"[2/3] Connecting to stream via background thread...")
video_stream = RTSPStreamReader(RTSP_URL)
time.sleep(1) # Let the buffer fill up

print("[3/3] Launching smooth AI preview...")
print("      --> Press 'q' to stop.")

while True:
    frame = video_stream.read()
    
    if frame is None:
        continue

    # Run AI Inference (only processes the newest frame, skipping older ones)
    results = model(frame, classes=[2, 5, 7], verbose=False)
    annotated_frame = results[0].plot()

    cv2.imshow("Sentinel AI - Multi-Threaded", annotated_frame)

    if cv2.waitKey(1) & 0xFF == ord('q'):
        print("Stopping...")
        break

video_stream.stop()
cv2.destroyAllWindows()