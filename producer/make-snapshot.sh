#!/bin/bash
# Make the chain snapshot that goes on every card, from a fully synced xkrd.
#
#   producer/make-snapshot.sh --data-dir /var/lib/xkr --xkrd /opt/xkr/current/xkrd \
#        [--service xkrd] [--out snapshot/]
#
# 1. reads height and top hash from the running node (/status), then stops it cleanly
# 2. `xkrd db compact`      packs the file (smaller image, faster flashing)
# 3. `xkrd db verify-state` recomputes the state hashes against the built-in list
# 4. copies only chain.redb: private-node secret, Hugin identity and peer lists stay
#    behind, so no two units share an identity
# 5. writes chain.redb.sha256 and snapshot.json, starts the node again
#
# Run it on a Linux box or Mac with a synced node; the node must use the same xkrd release
# as the image (or one with the same database schema).
set -euo pipefail
DATA="" XKRD="" SERVICE="" OUT=snapshot RPC=http://127.0.0.1:11898
while [[ $# -gt 0 ]]; do
  case "$1" in
    --data-dir) DATA=$2; shift 2 ;; --xkrd) XKRD=$2; shift 2 ;;
    --service) SERVICE=$2; shift 2 ;; --out) OUT=$2; shift 2 ;; --rpc) RPC=$2; shift 2 ;;
    *) echo "unknown option $1" >&2; exit 2 ;;
  esac
done
[[ -f "$DATA/chain.redb" && -x "$XKRD" ]] || { echo "need --data-dir (with chain.redb) and --xkrd" >&2; exit 2; }

status=$(curl -fs --max-time 5 "$RPC/status") || { echo "the node is not answering at $RPC" >&2; exit 1; }
read -r height top synced < <(python3 -c 'import json,sys;d=json.load(sys.stdin);print(d["height"],d["top_block_hash"],d["synced"])' <<<"$status")
[[ "$synced" == True ]] || { echo "the node is not synced yet (height $height)" >&2; exit 1; }
echo "node at height $height ($top)"

if [[ -n "$SERVICE" ]]; then sudo systemctl stop "$SERVICE"
else echo "stop xkrd now (Ctrl-C or SIGTERM), then press Enter"; read -r; fi
trap '[[ -n "$SERVICE" ]] && sudo systemctl start "$SERVICE"' EXIT

"$XKRD" db compact --data-dir "$DATA"
"$XKRD" db verify-state --data-dir "$DATA"
"$XKRD" db stats --data-dir "$DATA" > "$DATA/.snapshot-stats.txt" || true

mkdir -p "$OUT"
cp --sparse=always "$DATA/chain.redb" "$OUT/chain.redb" 2>/dev/null || cp "$DATA/chain.redb" "$OUT/chain.redb"
(cd "$OUT" && { sha256sum chain.redb 2>/dev/null || shasum -a 256 chain.redb; } > chain.redb.sha256)
mv "$DATA/.snapshot-stats.txt" "$OUT/db-stats.txt" 2>/dev/null || true
python3 - "$OUT" "$height" "$top" "$("$XKRD" --version 2>/dev/null | head -1)" <<'PY'
import json, os, sys, datetime
out, height, top, ver = sys.argv[1:5]
json.dump({"height": int(height), "top_block_hash": top, "xkrd": ver,
           "date": datetime.date.today().isoformat(),
           "bytes": os.path.getsize(os.path.join(out, "chain.redb")),
           "sha256": open(os.path.join(out, "chain.redb.sha256")).read().split()[0]},
          open(os.path.join(out, "snapshot.json"), "w"), indent=1)
PY
echo "snapshot in $OUT:"; cat "$OUT/snapshot.json"
