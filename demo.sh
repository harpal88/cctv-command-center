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

# ----- 3. ngrok tunnel -----
echo "[3/6] Starting ngrok tunnel..."
tmux new -d -s ngrok "ngrok http ${NGROK_LOCAL_PORT} --url=${NGROK_URL}"
sleep 4

HTTP_CODE=$(curl -s -o /dev/null -w "%{http_code}" "${NGROK_URL}/" 2>/dev/null || echo "000")
case "$HTTP_CODE" in
    200|400|401|404) echo "  tunnel up (HTTP ${HTTP_CODE})" ;;
    *)               echo "  WARNING: tunnel unreachable (HTTP ${HTTP_CODE})"
                     echo "  check: tmux attach -t ngrok" ;;
esac

# ----- 4. Receiver -----
echo "[4/6] Starting receiver..."
cd "${RECEIVER_DIR}" || { echo "  FAIL: ${RECEIVER_DIR} missing"; exit 1; }

tmux new -d -s receiver \
    "cd ${RECEIVER_DIR} && (source venv/bin/activate 2>/dev/null || true) && python scripts/receiver.py"
sleep 4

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
    # clean up the test row so it doesn't pollute the DB
    docker exec -i "${PG_CONTAINER}" psql -U admin -d sentinel_registry -c \
      "DELETE FROM events WHERE normalized_plate = 'TESTPLATE';" >/dev/null 2>&1 || true
    echo "     (test row removed)"
else
    echo "  ❌ bridge failed"
    echo "     ${RESP:0:180}"
    echo "  check: tmux attach -t receiver"
    echo "         tmux attach -t ngrok"
fi

# ----- 6. Summary -----
echo ""
echo "=========================================="
echo " PC SIDE READY"
echo "=========================================="
echo " Postgres : docker exec -it ${PG_CONTAINER} psql -U admin -d sentinel_registry"
echo " ngrok    : tmux attach -t ngrok"
echo " receiver : tmux attach -t receiver"
echo " stop all : bash demo.sh --stop"
echo ""
echo " Now on the VM:"
echo "   bash ~/anpr_project/start.sh"
echo "=========================================="