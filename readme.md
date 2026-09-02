# Integrated CCTV Command & GIS Platform

Phase 1 Proof of Concept (PoC) for multi-camera stream ingestion, automated license plate recognition (ANPR), watchlist alerting, and GIS route visualization.

## Architecture Highlights
- **Backend:** FastAPI (Python), OpenCV / FFmpeg RTSP Ingestion Pipeline
- **Frontend:** React, Tailwind CSS, MapLibre / Leaflet GIS Mapping
- **Database:** PostgreSQL + PostGIS (Spatial Camera Registry)
- **Protocol Support:** RTSP over TCP, WebRTC, HLS

## Getting Started

### Backend Setup
1. `cd backend`
2. `python -m venv venv`
3. Activate virtual environment:
   - Windows: `venv\Scripts\activate`
   - Linux/Mac: `source venv/bin/activate`
4. `pip install -r requirements.txt`