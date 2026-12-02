#!/bin/bash
# Development stand-in for xkr-admin: logs the call, answers like the real one.
# Updates: writes update-state.json into the state dir, as the real one does.
S=${XKR_STATE_DIR:-/tmp}
echo "$(date +%T) xkr-admin $*" >> "$S/admin.log"
ustate() {  # merge key=json-value pairs into update-state.json
  python3 -I - "$S/update-state.json" "$@" <<'PY'
import json, sys
p = sys.argv[1]
try: s = json.load(open(p))
except (OSError, ValueError): s = {}
for kv in sys.argv[2:]:
    k, _, v = kv.partition("="); s[k] = json.loads(v)
json.dump(s, open(p, "w"), indent=1)
PY
}
current() { python3 -I -c 'import json,sys
try: print(json.load(open(sys.argv[1])).get("current") or "1.0.0-alpha")
except (OSError, ValueError): print("1.0.0-alpha")' "$S/update-state.json"; }
check() {
  local cur; cur=$(current)
  local avail=true; [[ "$cur" == 1.0.0-alpha-2 ]] && avail=false
  local ncur; ncur=$(python3 -I -c 'import json,sys
try: print(json.load(open(sys.argv[1])).get("node_current") or "2026.11.20")
except (OSError, ValueError): print("2026.11.20")' "$S/update-state.json")
  local navail=true; [[ "$ncur" == 2026.12.02 ]] && navail=false
  ustate checked="$(date +%s)" check_error=null current="\"$cur\"" latest='"1.0.0-alpha-2"' \
         notes='"Faster sync, Hugin relay fixes."' available="$avail" last_seq=1795913672 \
         node_current="\"$ncur\"" node_latest='"2026.12.02"' node_available="$navail" \
         node_notes='"Graphs on the status page."'
  cat "$S/update-state.json"
}
case "${1:-}" in
  update-check) check ;;
  update-apply) sleep 2; ustate current='"1.0.0-alpha-2"' available=false \
                  last_result="\"$(date +%s) updated 1.0.0-alpha -> 1.0.0-alpha-2\""
                echo "updated to xkrd 1.0.0-alpha-2" ;;
  node-update-apply)  # the real one runs detached and restarts the panel
    ustate node_state='"installing"' node_started="$(date +%s)"
    ( sleep 8; ustate node_state=null node_current='"2026.12.02"' node_available=false \
        last_result="\"$(date +%s) node software 2026.11.20 -> 2026.12.02\"" ) >/dev/null 2>&1 &
    echo "installing" ;;
  auto-update)  check >/dev/null; echo "up to date or installed (dev)" ;;
  ssh-enable)   [[ "${2:-}" =~ ^ssh- ]] || { echo "bad key" >&2; exit 1; }; echo "ssh on" ;;
  factory-reset) rm -f "$S/auth.json" "$S/settings.json" "$S/miner.state"; echo "reset done" ;;
  apply-mining) # stand-in for xkr-miner-guard: the state file it writes
    if grep -q '"mining": true' "$S/settings.json"; then
      echo '{"state": "mining", "reason": "", "temp_c": 57.4, "hashrate": 151.2, "accepted": 12, "rejected": 0, "seen": 4102444800, "mining": true, "updated": 4102444800}' > "$S/miner.state"; echo "mining on"
    else rm -f "$S/miner.state"; echo "mining off"; fi ;;
  *) echo "ok ($1)" ;;
esac
