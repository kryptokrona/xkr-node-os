#!/bin/bash
# Run the panel on this laptop against the mock node:  dev/run-dev.sh [state-dir]
# Open http://127.0.0.1:8080. A fresh state dir starts at setup (choose a password).
set -euo pipefail
HERE=$(cd "$(dirname "$0")" && pwd)
STATE=${1:-$HERE/state}
mkdir -p "$STATE/conf"
if [[ ! -f "$STATE/unit.json" ]]; then
  python3 "$HERE/../producer/unit_card.py" --conf "$STATE/conf" --board zero3 --image dev --out "$STATE"
  cp "$STATE/conf/unit.json" "$STATE/unit.json"
fi
python3 "$HERE/fake_history.py" "$STATE/history.json"
python3 "$HERE/mock_xkrd.py" 11898 & MOCK=$!
trap 'kill $MOCK 2>/dev/null' EXIT
export XKR_STATE_DIR=$STATE XKR_RPC=http://127.0.0.1:11898 XKR_TLS_DIR= \
       XKR_HTTP_PORT=${PORT:-8080} XKR_BIND=:: XKR_ADMIN="$HERE/fake-admin.sh" XKR_JOURNAL="$HERE/fake-journal.sh" \
       XKR_BOARD_FILE=/nonexistent XKR_VERSION_FILE=/nonexistent XKR_REBOOT_FLAG="$STATE/reboot-required" \
       XKR_MINER_STATE="$STATE/miner.state" XKR_HISTORY_SEED="$STATE/history.json" XKR_HISTORY_RUN="$STATE/history-run.json"
exec python3 "$HERE/../rootfs/usr/local/lib/xkr-node/panel/server.py"
