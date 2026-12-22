SENTINEL — INTEGRATED VIDEO MANAGEMENT & ANALYTICS PLATFORM
Gujarat Police Innovation Hackathon 2026 — Phase 1 (Sandbox Round)

═══════════════════════════════════════════════════════════════

WHAT'S IN THIS PACKAGE

01_Documentation/
  • Sentinel_HLD_v1.0.pdf        — Full High-Level Design (27 pages)
  • Sentinel_Pitch_Deck_v1.0.pdf — 15-slide pitch deck

02_Demonstrations/
  • Own_Feed_Demo.mp4            — Pipeline on participant-provided footage
  • Government_Feed_Demo.mp4     — Platform on hackathon-provided feeds

03_Output_Report/
  • sentinel_output_report.csv   — Full ANPR detection log with timestamps
  • sentinel_watchlist_hits.csv  — Watchlist match / alert trail


═══════════════════════════════════════════════════════════════

PHASE 1 VERIFIED BASELINE

  Registered cameras           30
  Stream endpoints             59 (RTSP + HLS)
  ANPR events persisted        130
  Alerts generated             3
  Watchlist entries            6
  Health samples               1,622
  Detector FPS (single cam)    36–39 (Tesla T4 benchmark)
  End-to-end alert latency     < 3 s

  Production VM                GCP g2-standard-8 (asia-south1-c)
                               1× NVIDIA L4, 150 GB NVMe

═══════════════════════════════════════════════════════════════

ARCHITECTURE POSITION

  Model 1 (Registry + GIS)     Mandatory foundation
  Model 2 (Direct RTSP/HLS)    Primary integration path
+++++++
  Model 4 (Central AI)         Selective — high-value streams only

  Control plane / data plane separated.
  AI as a pluggable analytics layer — not the centre of the system.

═══════════════════════════════════════════════════════════════

VERIFIED OCR READS

  GJ16CN0490   combined 0.975   Accepted
  GJ11VV5707   combined 0.982   Accepted (contested — anchor kept)
  GJ03PD3581   combined 0.969   Accepted
  GJ08DM6074   combined 0.875   Accepted (1 dissenting engine)

═══════════════════════════════════════════════════════════════

TECHNOLOGY STACK

  Frontend      HTML/CSS/JS · Leaflet · HLS.js · Socket.IO
  Backend       Flask · Flask-SocketIO · psycopg2
  Database      PostgreSQL 16 + PostGIS 3.4 + pg_trgm
  AI Runtime    PyTorch · TensorRT · Ultralytics
  OCR           AwirosIN · PaddleOCR · CCT · SVTR (5-engine consensus)
  Streaming     FFmpeg (RTSP/TCP) · HLS proxy with cookie handling
  Container     Docker · Docker Compose
  Cloud         GCP L4 (asia-south1-c)
  Tunnel        ngrok

═══════════════════════════════════════════════════════════════

CONTACT

Harpalsinh chudasama
harpalsinh7984@gmail.com