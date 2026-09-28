#!/usr/bin/env bash
# demo.sh — start the full demo stack on the PC.
# Usage:  bash demo.sh          (start)
#         bash demo.sh --stop   (stop)

set -u

NGROK_URL="https://domonique-uncarpeted-foolhardily.ngrok-free.dev"
NGROK_LOCAL_PORT=5000
RECEIVER_DIR="/mnt/e/hp/cctv-command-center"
PG_CONTAINER="sentinel_db"

# ---------- --stop mode ----------
if [ "${1:-}" = "--stop" ]; then
    echo "[stop] killing ngrok + receiver..."
    tmux kill-session -t ngrok    2>/dev/null || true
    tmux kill-session -t receiver 2>/dev/null || true
    pkill -f "ngrok http"                 2>/dev/null || true
    pkill -f "python scripts/receiver.py" 2>/dev/null || true
    pkill -f "python receiver.py"         2>/dev/null || true
    sleep 1
    echo "[stop] done. Postgres container left running."
    exit 0
fi

echo "=========================================="
echo " SENTINEL ANPR — DEMO LAUNCHER"
echo "=========================================="

# ----- 1. Clean up old processes -----
echo "[1/6] Cleaning stale processes..."
tmux kill-session -t ngrok    2>/dev/null || true
tmux kill-session -t receiver 2>/dev/null || true
pkill -f "ngrok http"                 2>/dev/null || true
pkill -f "python scripts/receiver.py" 2>/dev/null || true
pkill -f "python receiver.py"         2>/dev/null || true
sleep 1

# ----- 2. Postgres (Docker) -----
echo "[2/6] Postgres:"
if docker ps --format '{{.Names}}' | grep -q "^${PG_CONTAINER}$"; then
    echo "  ${PG_CONTAINER} already running"
else
    echo "  starting ${PG_CONTAINER}..."
    docker start "${PG_CONTAINER}" >/dev/null || {
        echo "  FAIL: could not start ${PG_CONTAINER}"
        exit 1
    }
    sleep 3
fi

docker exec -i "${PG_CONTAINER}" psql -U admin -d sentinel_registry -c \
  "SELECT COUNT(*) AS events_so_far FROM events;" 2>/dev/null || \
  echo "  (warning: couldn't query DB)"

# ----- 3. Receiver (START FIRST — ngrok needs it) -----
echo "[3/6] Starting receiver..."
cd "${RECEIVER_DIR}" || { echo "  FAIL: ${RECEIVER_DIR} missing"; exit 1; }

tmux kill-session -t receiver 2>/dev/null || true
tmux new -d -s receiver \
    "cd ${RECEIVER_DIR} && (source .venv/bin/activate 2>/dev/null || source venv/bin/activate 2>/dev/null || true) && python scripts/receiver.py"

# Wait up to 15s for receiver to be alive on :5000
RECEIVER_OK=0
for i in $(seq 1 15); do
    sleep 1
    if curl -sf http://localhost:5000/health >/dev/null 2>&1; then
        echo "  ✅ receiver alive on :5000 (took ${i}s)"
        RECEIVER_OK=1
        break
    fi
done
if [ "$RECEIVER_OK" = "0" ]; then
    echo "  ❌ receiver failed to start"
    echo "     check: tmux capture-pane -t receiver -p"
    exit 1
fi

# ----- 4. ngrok tunnel -----
echo "[4/6] Starting ngrok tunnel..."
tmux kill-session -t ngrok 2>/dev/null || true
pkill -f "ngrok http" 2>/dev/null || true
sleep 1

tmux new -d -s ngrok "ngrok http ${NGROK_LOCAL_PORT} --url=${NGROK_URL}"

# Wait up to 20s for ngrok to actually bind
NGROK_OK=0
for i in $(seq 1 20); do
    sleep 1
    PUBLIC=$(curl -s http://localhost:4040/api/tunnels 2>/dev/null \
        | python3 -c 'import sys,json
try:
    d=json.load(sys.stdin)
    ts=[t for t in d.get("tunnels",[]) if t.get("public_url")=="'"${NGROK_URL}"'"]
    print(ts[0]["public_url"] if ts else "")
except Exception:
    print("")' 2>/dev/null)
    if [ -n "$PUBLIC" ]; then
        echo "  ✅ ngrok tunnel up: ${PUBLIC} (took ${i}s)"
        NGROK_OK=1
        break
    fi
done
if [ "$NGROK_OK" = "0" ]; then
    echo "  ❌ ngrok tunnel not established"
    echo "     check: tmux capture-pane -t ngrok -p"
    echo "     or:    curl -s http://localhost:4040/api/tunnels | python3 -m json.tool"
    exit 1
fi

# ----- 5. Verify end-to-end -----
echo "[5/6] Verifying bridge..."
RESP=$(curl -s -X POST "${NGROK_URL}/event" \
    -H "Content-Type: application/json" \
    -H "X-Auth-Key: my-secret-123" \
    -H "ngrok-skip-browser-warning: 1" \
    -d '{"camera_id":"cam06","plate_number":"TESTPLATE","confidence":0.5,"pts_ms":1,"event_stage":"FINAL"}' \
    2>/dev/null || echo "FAILED")

if echo "$RESP" | grep -q '"status":"ok"'; then
    echo "  ✅ bridge verified"
    echo "     ${RESP:0:180}"
    docker exec -i "${PG_CONTAINER}" psql -U admin -d sentinel_registry -c \
      "DELETE FROM events WHERE normalized_plate = 'TESTPLATE';" >/dev/null 2>&1 || true
    echo "     (test row removed)"
else
    echo "  ❌ bridge failed"
    echo "     ${RESP:0:200}"
    echo "  check: tmux capture-pane -t receiver -p"
    echo "         tmux capture-pane -t ngrok -p"
    exit 1
fi