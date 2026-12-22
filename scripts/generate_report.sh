#!/usr/bin/env bash
# ============================================================
# Sentinel — Output Report Generator
# Produces: CSV + Markdown + terminal pretty-print
# Usage: bash scripts/generate_report.sh
# ============================================================

set -euo pipefail

DB="sentinel_db"
DB_USER="admin"
DB_NAME="sentinel_registry"
TS=$(date +%Y%m%d_%H%M)
OUT_DIR="reports"
mkdir -p "$OUT_DIR"

CSV="$OUT_DIR/sentinel_output_report_${TS}.csv"
SUMMARY_CSV="$OUT_DIR/.summary_${TS}.csv"
MD="$OUT_DIR/sentinel_output_report_${TS}.md"

# ── 1. Pull full detection log ──────────────────────────────
echo "[1/4] Querying database..."

docker exec -i "$DB" psql -U "$DB_USER" -d "$DB_NAME" -c "\
COPY (
  SELECT
    e.event_id,
    e.camera_id,
    COALESCE(c.display_name, e.camera_id)  AS camera_name,
    COALESCE(c.district, 'Unassigned')     AS district,
    COALESCE(e.plate_number, '')           AS plate_raw,
    COALESCE(e.normalized_plate, '')       AS plate_normalized,
    ROUND(e.confidence::numeric, 4)        AS confidence,
    ROUND(e.combined_confidence::numeric, 4) AS combined_conf,
    COALESCE(e.anchor_engine, '')          AS anchor,
    CASE WHEN e.contested THEN 'YES' ELSE 'NO' END AS contested,
    e.event_stage,
    COALESCE(e.pts_ms, 0)                  AS pts_ms,
    to_char(e.received_at AT TIME ZONE 'UTC', 'YYYY-MM-DD HH24:MI:SS') AS received_utc,
    CASE WHEN w.watchlist_id IS NOT NULL THEN 'YES' ELSE 'NO' END AS wl_match,
    COALESCE(w.category, '')               AS wl_category,
    COALESCE(w.priority, '')               AS wl_priority
  FROM events e
  LEFT JOIN cameras   c ON c.camera_id = e.camera_id
  LEFT JOIN watchlist w ON w.normalized_plate = e.normalized_plate
                       AND w.active = TRUE
  WHERE e.event_stage = 'FINAL'
    AND e.normalized_plate IS NOT NULL
    AND e.normalized_plate <> ''
  ORDER BY e.received_at DESC
) TO STDOUT WITH CSV HEADER" > "$CSV"

ROWS=$(($(wc -l < "$CSV") - 1))
echo "      → $ROWS detections written to $CSV"

# ── 2. Pull per-plate summary ───────────────────────────────
docker exec -i "$DB" psql -U "$DB_USER" -d "$DB_NAME" -c "\
COPY (
  SELECT
    e.normalized_plate,
    COUNT(*)                       AS sightings,
    COUNT(DISTINCT e.camera_id)    AS cameras,
    ROUND(AVG(e.combined_confidence)::numeric, 3) AS avg_conf,
    MAX(CASE WHEN w.watchlist_id IS NOT NULL THEN 'YES' ELSE 'NO' END) AS on_watchlist
  FROM events e
  LEFT JOIN watchlist w ON w.normalized_plate = e.normalized_plate AND w.active
  WHERE e.event_stage='FINAL'
    AND e.normalized_plate IS NOT NULL
    AND e.normalized_plate <> ''
  GROUP BY e.normalized_plate
  ORDER BY sightings DESC, avg_conf DESC
) TO STDOUT WITH CSV HEADER" > "$SUMMARY_CSV"

# ── 3. Build Markdown report via Python ─────────────────────
echo "[2/4] Building Markdown report..."

python3 - "$CSV" "$SUMMARY_CSV" "$MD" "$ROWS" <<'PYEOF'
import csv, sys
from datetime import datetime, timezone

csv_path, summary_path, md_path, rows = sys.argv[1], sys.argv[2], sys.argv[3], sys.argv[4]

def to_md_table(rows, headers=None):
    if not rows:
        return "_No data_\n"
    if headers is None:
        headers = list(rows[0].keys())
    out = ["| " + " | ".join(headers) + " |"]
    out.append("|" + "|".join(["---"] * len(headers)) + "|")
    for r in rows:
        cells = []
        for h in headers:
            v = r.get(h, "")
            v = str(v).replace("|", "\\|")
            cells.append(v if v else "—")
        out.append("| " + " | ".join(cells) + " |")
    return "\n".join(out) + "\n"

# Load full detection log
with open(csv_path, newline='', encoding='utf-8') as f:
    detections = list(csv.DictReader(f))

# Load summary
with open(summary_path, newline='', encoding='utf-8') as f:
    summary = list(csv.DictReader(f))

now = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")

with open(md_path, 'w', encoding='utf-8') as md:
    md.write("# Sentinel — Output Report\n\n")
    md.write(f"**Generated:** {now}  \n")
    md.write("**Source:** Gujarat Police Innovation Hackathon 2026 · Phase 1 (Sandbox Round)  \n")
    md.write(f"**Total detections:** {rows}  \n")
    md.write(f"**Unique plates:** {len(summary)}  \n\n")
    md.write("---\n\n")

    md.write("## Summary (per plate)\n\n")
    md.write(to_md_table(summary))

    md.write("\n---\n\n")
    md.write("## Full Detection Log\n\n")
    md.write(to_md_table(detections))

    md.write("\n---\n\n")
    md.write("## Column Reference\n\n")
    md.write("| Column | Description |\n|---|---|\n")
    md.write("| event_id | Unique detection ID |\n")
    md.write("| camera_id | Canonical Sentinel camera ID |\n")
    md.write("| camera_name | Display name |\n")
    md.write("| district | Gujarat district |\n")
    md.write("| plate_raw | Raw OCR output |\n")
    md.write("| plate_normalized | Searchable key (A-Z0-9 only) |\n")
    md.write("| confidence | Per-detection confidence |\n")
    md.write("| combined_conf | 5-engine consensus score |\n")
    md.write("| anchor | Anchor engine (AwirosIN) |\n")
    md.write("| contested | Strong non-anchor disagreement present |\n")
    md.write("| event_stage | LIVE / FINAL |\n")
    md.write("| pts_ms | Video PTS in milliseconds |\n")
    md.write("| received_utc | Ingest timestamp |\n")
    md.write("| wl_match | Watchlist match flag |\n")
    md.write("| wl_category | STOLEN / BOLO / SUSPECT |\n")
    md.write("| wl_priority | LOW / MEDIUM / HIGH / CRITICAL |\n\n")
    md.write("_Generated by Sentinel — Integrated Video Management & Analytics Platform_\n")

print(f"  → Markdown written: {md_path}")
print(f"  → Plates in summary: {len(summary)}")
print(f"  → Detections in log: {len(detections)}")
PYEOF

# ── 4. Terminal pretty-print ────────────────────────────────
echo "[3/4] Terminal preview:"
echo ""

printf "\033[1;36m┌─────────────────────────────────────────────────────────────┐\033[0m\n"
printf "\033[1;36m│  SENTINEL — OUTPUT REPORT SNAPSHOT                          │\033[0m\n"
printf "\033[1;36m└─────────────────────────────────────────────────────────────┘\033[0m\n"
echo ""

docker exec -i "$DB" psql -U "$DB_USER" -d "$DB_NAME" -c "
  SELECT
    e.normalized_plate   AS plate,
    COUNT(*)             AS sightings,
    COUNT(DISTINCT e.camera_id) AS cameras,
    ROUND(AVG(e.combined_confidence)::numeric, 3) AS avg_conf,
    MAX(CASE WHEN w.watchlist_id IS NOT NULL THEN '★ YES' ELSE '  no' END) AS wl
  FROM events e
  LEFT JOIN watchlist w ON w.normalized_plate = e.normalized_plate AND w.active
  WHERE e.event_stage='FINAL'
    AND e.normalized_plate IS NOT NULL
    AND e.normalized_plate <> ''
  GROUP BY e.normalized_plate
  ORDER BY sightings DESC, avg_conf DESC
  LIMIT 15;"

echo ""
printf "\033[1;33mLatest 10 detections:\033[0m\n"
echo ""

docker exec -i "$DB" psql -U "$DB_USER" -d "$DB_NAME" -c "
  SELECT
    to_char(e.received_at AT TIME ZONE 'UTC', 'HH24:MI:SS') AS time,
    e.camera_id,
    COALESCE(e.normalized_plate, '—') AS plate,
    ROUND(e.combined_confidence::numeric, 3) AS conf,
    CASE WHEN e.contested THEN 'Y' ELSE '-' END AS ctr
  FROM events e
  WHERE e.event_stage='FINAL'
  ORDER BY e.received_at DESC
  LIMIT 10;"

# ── 5. Final summary ────────────────────────────────────────
echo ""
echo "[4/4] Complete."
echo ""
printf "\033[1;32m  ✓ CSV      → %s\033[0m\n" "$CSV"
printf "\033[1;32m  ✓ Markdown → %s\033[0m\n" "$MD"
echo ""
echo "  Attach the CSV + Markdown to your Phase 1 submission."
echo ""

# Cleanup temp
rm -f "$SUMMARY_CSV"