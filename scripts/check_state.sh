#!/usr/bin/env bash
# Quick project state check.
set -e
cd "$(dirname "$0")/.."

echo "=== files ==="
ls scripts/*.py 2>/dev/null

echo
echo "=== discovery_out ==="
ls -la discovery_out/ 2>/dev/null

echo
echo "=== catalogue entry count ==="
python - <<'PY'
import json
try:
    print(len(json.load(open("discovery_out/cameras_catalogue.json"))))
except Exception as e:
    print("err:", e)
PY

echo
echo "=== probe summary ==="
python - <<'PY'
import json
try:
    d = json.load(open("discovery_out/probe_cameras.json"))
    ok = [k for k, v in d.items() if v.get("ok")]
    print(f"reachable: {len(ok)}/{len(d)}")
    for k in sorted(d):
        if d[k].get("ok"):
            print(f"  {k} {d[k]['codec']} {d[k]['resolution']}")
except Exception as e:
    print("err:", e)
PY

echo
echo "=== DB counts ==="
docker exec -i sentinel_db psql -U admin -d sentinel_registry -c "
SELECT 'cameras' AS t, COUNT(*) FROM cameras
UNION ALL SELECT 'camera_streams', COUNT(*) FROM camera_streams
UNION ALL SELECT 'events', COUNT(*) FROM events
UNION ALL SELECT 'alerts', COUNT(*) FROM alerts;
"

echo
echo "=== cameras by status ==="
docker exec -i sentinel_db psql -U admin -d sentinel_registry -c "
SELECT status, COUNT(*) FROM cameras GROUP BY status ORDER BY status;
"

echo
echo "=== cameras by district ==="
docker exec -i sentinel_db psql -U admin -d sentinel_registry -c "
SELECT district, COUNT(*) FROM cameras GROUP BY district ORDER BY district;
"

echo
echo "=== sample camera rows ==="
docker exec -i sentinel_db psql -U admin -d sentinel_registry -c "
SELECT camera_id, district, status, codec, resolution
FROM cameras ORDER BY camera_id LIMIT 8;
"

echo
echo "=== sample stream rows ==="
docker exec -i sentinel_db psql -U admin -d sentinel_registry -c "
SELECT camera_id, protocol, status, verified
FROM camera_streams ORDER BY camera_id LIMIT 8;
"