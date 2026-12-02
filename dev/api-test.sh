#!/bin/bash
# API checks against a running dev panel:  dev/api-test.sh http://127.0.0.1:8080 [state-dir]
# Start from a fresh state dir (dev/run-dev.sh <dir>); the state dir defaults to dev/state.
set -uo pipefail
B=$1 STATE=${2:-$(cd "$(dirname "$0")" && pwd)/state} CJ=$(mktemp) fails=0
post() { curl -s -b "$CJ" -c "$CJ" -H 'Content-Type: application/json' -H 'X-XKR: 1' -d "$2" "$B$1"; }
get()  { curl -s -b "$CJ" -c "$CJ" "$B$1"; }
code() { curl -s -o /dev/null -w '%{http_code}' -b "$CJ" -c "$CJ" "$@"; }
check() { if [[ "$2" == *"$3"* ]]; then echo "ok    $1"; else echo "FAIL  $1: got $2"; fails=$((fails+1)); fi; }

check "fresh unit needs setup"        "$(get /api/state)" '"setup_needed": true'
check "status needs login"            "$(code "$B/api/status")" 401
check "POST without X-XKR refused"    "$(code -X POST -d '{}' "$B/api/login")" 403
check "setup without X-XKR refused"   "$(code -X POST -H 'Content-Type: application/json' -d '{"password":"longenough1"}' "$B/api/setup")" 403
check "short password refused"        "$(post /api/setup '{"password":"short"}')" "at least 10"
check "setup"                         "$(post /api/setup '{"password":"correct horse"}')" '"ok": true'
check "setup only once"               "$(post /api/setup '{"password":"other password"}')" "already set up"
check "logged in after setup"         "$(get /api/state)" '"logged_in": true'
check "status has node + system"      "$(get /api/status)" '"sync_progress"'
check "guide not done yet"            "$(get /api/status)" '"guide_done": false'
check "guide done"                    "$(post /api/settings '{"guide_done":true}')" '"guide_done": true'
check "bad payout address refused"    "$(post /api/settings '{"hugin_payout":"SEKR; rm -rf /"}')" "not an XKR address"
check "switch to private node"        "$(post /api/settings '{"mode":"private","led_brightness":70}')" '"mode": "private"'
ADDR="SEKR$(printf 'a%.0s' {1..95})"
check "mining off by default"         "$(get /api/status)" '"miner": null'
check "mining needs p2pool"           "$(post /api/settings '{"mining":true}')" "needs p2pool on"
check "mining needs a payout address" "$(post /api/settings '{"p2pool":true,"hugin_payout":"","mining":true}')" "needs a payout address"
check "mining must be a bool"         "$(post /api/settings '{"mining":"yes"}')" "true or false"
check "too many threads refused"      "$(post /api/settings '{"mining_threads":999}')" "threads must be 1-"
ON='{"p2pool":true,"hugin_payout":"'$ADDR'","mining":true}'   # in a variable: bash 3.2 brace-expands it inside $(...)
check "mining on"                     "$(post /api/settings "$ON")" '"mining": true'
check "miner status in /api/status"   "$(get /api/status)" '"state": "mining"'
check "the miner's own hashrate"      "$(get /api/status)" '"hashrate": 151.2'
check "the miner's own shares"        "$(get /api/status)" '"accepted": 12'
check "p2pool off refused while mining" "$(post /api/settings '{"p2pool":false}')" "turn mining off first"
check "payout cleared refused while mining" "$(post /api/settings '{"hugin_payout":""}')" "needs a payout address"
check "mining off"                    "$(post /api/settings '{"mining":false}')" '"mining": false'
check "miner gone when off"           "$(get /api/status)" '"miner": null'
check "p2pool off once mining is off" "$(post /api/settings '{"p2pool":false}')" '"p2pool": false'
check "invite read from the log"      "$(get /api/invite)" '"text": "xkr:'
check "update state before a check"   "$(get /api/update)" '"checked": null'
check "auto-update on by default"     "$(get /api/update)" '"auto_update": true'
check "GET does not run a check"      "$(get /api/update)" '"available": null'
check "check now"                     "$(post /api/action '{"action":"update-check"}')" '"available": true'
check "cached state after the check"  "$(get /api/update)" '"latest": "1.0.0-alpha-2"'
check "release notes shown"           "$(get /api/update)" 'Faster sync'
check "auto-update must be a bool"    "$(post /api/settings '{"auto_update":"no"}')" "true or false"
check "auto-update off"               "$(post /api/settings '{"auto_update":false}')" '"auto_update": false'
check "auto-update off is kept"       "$(get /api/update)" '"auto_update": false'
check "no reboot pending"             "$(get /api/update)" '"reboot_required": false'
touch "$STATE/reboot-required"; echo "libc6 openssl" > "$STATE/reboot-required.pkgs"
check "reboot pending shown"          "$(get /api/update)" '"reboot_required": true'
check "packages that need it"         "$(get /api/update)" '"openssl"'
rm -f "$STATE/reboot-required" "$STATE/reboot-required.pkgs"
check "install update"                "$(post /api/action '{"action":"update-apply"}')" 'updated to xkrd 1.0.0-alpha-2'
check "up to date after install"      "$(get /api/update)" '"current": "1.0.0-alpha-2"'
check "bad ssh key refused"           "$(post /api/action '{"action":"ssh","enable":true,"key":"evil; reboot"}')" "paste one public key"
check "unknown action refused"        "$(post /api/action '{"action":"rm"}')" "unknown action"
check "path traversal blocked"        "$(code --path-as-is "$B/static/../server.py")" 404
check "logout"                        "$(post /api/logout '{}')" '"ok": true'
check "logged out"                    "$(code "$B/api/status")" 401
for i in 1 2 3 4; do post /api/login '{"password":"nope"}' >/dev/null; done
check "brute force throttled"         "$(post /api/login '{"password":"correct horse"}')" "too many attempts"
sleep 3
check "login after the wait"          "$(post /api/login '{"password":"correct horse"}')" '"ok": true'
check "factory reset needs password"  "$(post /api/action '{"action":"factory-reset","password":"x"}')" "password is wrong"
check "factory reset"                 "$(post /api/action '{"action":"factory-reset","password":"correct horse"}')" '"ok": true'
check "setup needed again"            "$(get /api/state)" '"setup_needed": true'
rm -f "$CJ"
echo; [[ $fails == 0 ]] && echo "all passed" || { echo "$fails failed"; exit 1; }
