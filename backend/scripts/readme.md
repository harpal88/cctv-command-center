# Sentinel CCTV Command Center — RTSP Stream Ingestion Engine

This directory contains the core stream ingestion module and integration test suite for the **Sentinel CCTV Command Center**. It validates live RTSP video stream ingestion, decoder stability, and Presentation Timestamp (PTS) metrics before passing frames to AI inference pipelines.

---

## Key Capabilities & Architecture

1. **Direct RTSP over TCP Transport:**
   * Bypasses external CDN/edge authentication layers by connecting directly to the origin RTSP stream server (`rtsp://103.250.160.189:8554/stream/<cam_id>`).
   * Forces `rtsp_transport;tcp` via OpenCV's FFmpeg backend configuration to prevent UDP packet dropping and video corruption across NAT routers.

2. **PTS-Driven Frame Timing:**
   * Extracts `CAP_PROP_POS_MSEC` directly from FFmpeg container demuxing.
   * Drives temporal tracking (YOLO, ByteTRACK, DeepSORT) strictly using Presentation Timestamps (PTS) rather than arrival wall-clock time or `CAP_PROP_FPS`.

3. **Fallback & Error Tolerance:**
   * Includes automatic fallback mechanics if the HTTPS camera catalogue endpoint (`/cameras.json`) times out or encounters network restrictions.
   * Tolerates transient decoder macroblock (`MB`) recovery logs common when attaching to live H.264 video feeds mid-stream.

---

