#!/bin/bash
# Test producer/station.py (Linux; CI runs it): xkr-bootstrap fetches the chain through it (also
# resuming a cut download), reports and progress go in, the pages show them, packing only lets
# passed units through.
#   dev/station-test.sh
set -euo pipefail
HERE=$(cd "$(dirname "$0")/.." && pwd)
T=$(mktemp -d); trap 'kill $SRV 2>/dev/null; rm -rf "$T"' EXIT
PORT=8101 S=http://127.0.0.1:8101
fails=0
ok()  { echo "ok    $1"; }
bad() { echo "FAIL  $1"; fails=$((fails+1)); }
check() { if [[ "$2" == *"$3"* ]]; then ok "$1"; else bad "$1: wanted '$3', got '${2:0:300}'"; fi; }
nocheck() { if [[ "$2" != *"$3"* ]]; then ok "$1"; else bad "$1: did not want '$3'"; fi; }

# a 12 MiB "chain" (bigger than the station's 4 MiB send chunk)
mkdir -p "$T/snap"
head -c 12582912 /dev/urandom > "$T/snap/chain.redb"
sum=$(sha256sum "$T/snap/chain.redb" | cut -d' ' -f1)
printf '{"height": 2631400, "top_block_hash": "%s", "bytes": 12582912, "sha256": "%s", "date": "2026-12-03"}\n' \
  "$(printf 'ab%.0s' {1..32})" "$sum" > "$T/snap/snapshot.json"
python3 -I "$HERE/producer/station.py" --snapshot "$T/snap" --data "$T/data" --port $PORT --bind 127.0.0.1 \
  --burn-minutes 45 --quiet > "$T/station.log" 2>&1 & SRV=$!
for _ in $(seq 30); do curl -fs "$S/" >/dev/null && break; sleep 0.2; done

# ---- serving the snapshot
check "snapshot.json"                          "$(curl -fs "$S/snapshot/snapshot.json")" '"height": 2631400'
check "chain.redb in full"                     "$(curl -fs "$S/snapshot/chain.redb" | sha256sum)" "$sum"
check "a range"                                "$(curl -fs -r 100-199 "$S/snapshot/chain.redb" | wc -c | tr -d ' ')" 100
check "  the right bytes"                      "$(curl -fs -r 100-199 "$S/snapshot/chain.redb" | od -An -tx1 | tr -d ' \n')" \
                                               "$(tail -c +101 "$T/snap/chain.redb" | head -c 100 | od -An -tx1 | tr -d ' \n')"
check "past the end: 416"                      "$(curl -s -o /dev/null -w '%{http_code}' -r 99999999- "$S/snapshot/chain.redb")" 416
check "nothing else is served"                 "$(curl -s -o /dev/null -w '%{http_code}' "$S/snapshot/../station.db")" 404
check "  not even other files in the folder"   "$(touch "$T/snap/secret"; curl -s -o /dev/null -w '%{http_code}' "$S/snapshot/secret")" 404

# ---- xkr-bootstrap through the station, from a factory card's STATION
cat > "$T/xkrd" <<'EOF'
#!/bin/bash
[[ "$1 $2 $3" == "db verify-state --db" && -f "$4" ]]
EOF
chmod +x "$T/xkrd"
boot() {
  env XKR_DATA="$T/n/data" XKR_CONF="$T/n/conf" XKR_BOOTSTRAP_STATE="$T/n/p.json" XKR_BOOTSTRAP_RESULT="$T/n/r.json" \
      XKR_XKRD="$T/xkrd" XKR_RUN_AS= XKR_UPDATE_LOCK="$T/lock" XKR_BOOTSTRAP_TRIES=1 XKR_FACTORY_CONF="$T/n/factory" \
      "$HERE/rootfs/usr/local/sbin/xkr-bootstrap" > "$T/n/out.txt" 2>&1
}
rm -rf "$T/n"; mkdir -p "$T/n/data" "$T/n/conf"; printf 'STATION=%s\r\nBURN_MINUTES=45\r\n' "$S" > "$T/n/factory"
boot
check "xkr-bootstrap gets the chain from the station" "$(cat "$T/n/r.json")" '"state": "ok"'
cmp -s "$T/n/data/chain.redb" "$T/snap/chain.redb" && ok "  identical" || bad "  not identical"
rm -rf "$T/n"; mkdir -p "$T/n/data/.bootstrap" "$T/n/conf"; printf 'STATION=%s/\n' "$S" > "$T/n/factory"
head -c 5000000 "$T/snap/chain.redb" > "$T/n/data/.bootstrap/chain.redb.part"      # a power cut at 5 MB
boot
check "a cut download resumes"                 "$(cat "$T/n/r.json")" '"state": "ok"'
cmp -s "$T/n/data/chain.redb" "$T/snap/chain.redb" && ok "  identical" || bad "  not identical"
check "  only the rest was fetched"            "$(python3 -c 'import json,sys;d=json.load(open(sys.argv[1]));print(d["speed"]*d["seconds"] < 12582912 or d["seconds"]==0)' "$T/n/r.json")" True

# ---- reports and progress
post() { curl -s -o /dev/null -w '%{http_code}' -H 'Content-Type: application/json' --data-binary "$2" "$S/api/$1"; }
report() {   # report UNIT pass|fail [detail]
  printf '{"unit":"%s","result":"%s","failed":%s,"started":%s,"finished":%s,"board":"zero3","serial":"abc123","mac":"02:00:00:00:00:01","checks":[{"name":"card","status":"pass","value":"write 21 MB/s, read 70 MB/s","detail":""},{"name":"burn","status":"%s","value":"max 71 °C","detail":"%s"}]}' \
    "$1" "$2" "$([[ $2 == fail ]] && echo '["burn"]' || echo '[]')" "$(( $(date +%s) - 3600 ))" "$(date +%s)" "$2" "${3:-}"
}
check "a progress ping"                        "$(post progress '{"unit":"XKR-AAAAA1","phase":"running","step":"burn","started":1,"temp":64,"burn_left":1500}')" 200
check "a pass report"                          "$(post report "$(report XKR-AAAAA1 pass)")" 200
check "a fail report"                          "$(post report "$(report XKR-BBBBB2 fail '<script>alert(1)</script>')")" 200
check "a unit still testing"                   "$(post progress "{\"unit\":\"XKR-CCCCC3\",\"phase\":\"running\",\"step\":\"burn\",\"started\":$(date +%s),\"temp\":66,\"burn_left\":1500}")" 200
check "no unit: refused"                       "$(post report '{"result":"pass","checks":[]}')" 400
check "a bad unit id: refused"                 "$(post report '{"unit":"../../etc","result":"pass","checks":[]}')" 400
check "not JSON: refused"                      "$(post report 'hello')" 400
check "too large: refused"                     "$(head -c 300000 /dev/zero | tr '\0' 'a' | sed 's/^/{"unit":"XKR-AAAAA1","x":"/; s/$/"}/' | curl -s -o /dev/null -w '%{http_code}' -H 'Content-Type: application/json' --data-binary @- "$S/api/report")" 413

page=$(curl -fs "$S/")
check "the page lists the passed unit"         "$page" 'XKR-AAAAA1'
check "  and its state"                        "$page" '<span class="b pass">pass</span>'
check "  the failed unit and what failed"      "$page" '<span class="bad">burn</span>'
check "  the unit under test, with its step"   "$page" 'burn · 25 min left · 66 °C'
check "  the snapshot"                         "$page" 'height 2631400'
u=$(curl -fs "$S/unit/XKR-BBBBB2")
check "a unit's page has its checks"           "$u" 'write 21 MB/s, read 70 MB/s'
check "  text from a node is escaped"          "$u" '&lt;script&gt;alert(1)&lt;/script&gt;'
nocheck "  never raw"                          "$u" '<script>alert(1)'
check "unknown unit: 404"                      "$(curl -s -o /dev/null -w '%{http_code}' "$S/unit/XKR-ZZZZZZ")" 404
check "the CSV has every report"               "$(curl -fs "$S/reports.csv" | wc -l | tr -d ' ')" 3
check "the units as JSON"                      "$(curl -fs "$S/api/units")" '"state": "testing"'
check "FACTORY_TEST to copy onto a card"       "$(curl -fs "$S/FACTORY_TEST")" "STATION=$S"
check "  with the burn time"                   "$(curl -fs "$S/FACTORY_TEST")" 'BURN_MINUTES=45'

# ---- packing
ship() { curl -fs -H 'Content-Type: application/json' --data-binary "{\"scan\":\"$1\"}" "$S/api/ship"; }
check "a passed unit ships (QR: panel address)" "$(ship 'https://xkr-aaaaa1.local')" '"ok": true'
check "  and is marked shipped"                "$(curl -fs "$S/")" '<span class="b shipped">shipped</span>'
check "  a second scan says so"                "$(ship XKR-AAAAA1)" 'already marked shipped'
check "a failed unit is stopped"               "$(ship XKR-BBBBB2)" '"ok": false'
check "  and says why"                         "$(ship XKR-BBBBB2)" 'FAILED its last test'
check "an untested unit is stopped"            "$(ship XKR-DDDDD4)" 'has no test report'
check "a unit being tested is stopped"         "$(ship XKR-CCCCC3)" '"ok": false'
check "a scan without a unit id"               "$(ship 'hello')" 'no unit id'
post progress "{\"unit\":\"XKR-BBBBB2\",\"phase\":\"running\",\"step\":\"power\",\"started\":$(date +%s)}" >/dev/null
sleep 1; post report "$(report XKR-BBBBB2 pass)" >/dev/null
check "a failed unit that passes a retest ships" "$(ship XKR-BBBBB2)" '"ok": true'

echo; (( fails == 0 )) && echo "all passed" || { echo "$fails failed"; cat "$T/station.log"; exit 1; }
