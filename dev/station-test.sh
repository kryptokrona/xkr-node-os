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
echo '{"version": "1.0.0", "node": {"version": "2026.12.10"}}' > "$T/manifest.json"
# a stand-in qrencode, and a copy of the station (it saves its settings next to itself)
mkdir -p "$T/bin" "$T/p"; cp -R "$HERE/producer" "$T/p/"; ln -s "$HERE/panel-ui" "$T/p/panel-ui"
printf '#!/bin/sh\nprintf "##  ##\\\\n  ##  \\\\n##  ##\\\\n"\n' > "$T/bin/qrencode"; chmod +x "$T/bin/qrencode"
PATH="$T/bin:$PATH" python3 -I "$T/p/producer/station.py" --updates-url "file://$T/manifest.json" --snapshot "$T/snap" --data "$T/data" --backup "$T/backup" --backup-every 1 --port $PORT --bind 127.0.0.1 \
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
  printf '{"unit":"%s","result":"%s","failed":%s,"started":%s,"finished":%s,"board":"zero3","serial":"board-%s","mac":"02:00:00:00:00:01","checks":[{"name":"card","status":"pass","value":"write 21 MB/s, read 70 MB/s","detail":""},{"name":"burn","status":"%s","value":"max 71 °C","detail":"%s"}]}' \
    "$1" "$2" "$([[ $2 == fail ]] && echo '["burn"]' || echo '[]')" "$(( $(date +%s) - 3600 ))" "$(date +%s)" "$1" "$2" "${3:-}"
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
check "the same report sent twice"             "$(R=$(report XKR-EEEEE5 pass); post report "$R"; post report "$R")" 200200
check "  is stored once"                       "$(curl -fs "$S/reports.csv" | grep -c EEEEE5)" 1
check "a post from another web page: refused"  "$(curl -s -o /dev/null -w '%{http_code}' -H 'Content-Type: text/plain' -d '{"scan":"XKR-AAAAA1"}' "$S/api/ship")" 415
check "the CSV has every report"               "$(curl -fs "$S/reports.csv" | wc -l | tr -d ' ')" 4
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

# ---- shipped: the records end there
check "a shipped unit's report is refused"     "$(post report "$(report XKR-BBBBB2 fail)")" 403
check "  and its progress"                     "$(post progress '{"unit":"XKR-BBBBB2","phase":"running","started":1}')" 403
check "  and notes about it"                   "$(post event '{"unit":"XKR-BBBBB2","kind":"note","note":"x"}')" 409
check "taken back for testing"                 "$(post event '{"unit":"XKR-BBBBB2","kind":"reopened"}')" 200
check "  it must be tested again to ship"      "$(ship XKR-BBBBB2)" 'test it again first'
check "  and can report again"                 "$(post report "$(report XKR-BBBBB2 pass again)")" 200
check "  then it ships"                        "$(ship XKR-BBBBB2)" '"ok": true'

# ---- units that pass but stand out
m() { printf '{"unit":"%s","result":"pass","failed":[],"board":"zero3","checks":[],"finished":%s,"metrics":{"temp_max":%s,"write_mbs":%s}}' "$1" "$(date +%s)" "$2" "$3"; }
for i in 0 1 2 3 4 5 6 7 8 9; do post report "$(m "XKR-GGGG0$i" $((65 + i % 4)) $((20 + i % 3)))" >/dev/null; done
post report "$(m XKR-HHHHH1 82 21)" >/dev/null
check "a hot unit among its siblings stops"    "$(ship XKR-HHHHH1)" 'hottest under load 82'
check "  a normal one ships"                   "$(ship XKR-GGGG03)" '"ok": true'
check "  an approval needs a reason"           "$(post event '{"unit":"XKR-HHHHH1","kind":"approved"}')" 400
check "  approved with one, it ships"          "$(post event '{"unit":"XKR-HHHHH1","kind":"approved","note":"sensor next to the window"}'; ship XKR-HHHHH1)" '"ok": true'
q=$(curl -fs "$S/quality")
check "the quality page counts"                "$q" 'passed first time'
check "  shows what fails"                     "$q" '<td>burn</td>'
check "  marks the unusual unit"               "$q" '⚠ XKR-HHHHH1'
check "  and says the records are intact"      "$q" 'nothing has been changed'

# ---- parts, mix-ups, the shelf
p() {   # p UNIT BOARD-SERIAL CARD-CID [days ago] [xkrd]
  printf '{"unit":"%s","result":"pass","failed":[],"board":"zero3","serial":"%s","xkrd":"%s","node_version":"2026.12.10","checks":[],"finished":%s,"card":{"cid":"%s","manfid":"0x000003","name":"SN64G","serial":"0x1","date":"09/2026","gb":64}}' \
    "$1" "$2" "${5:-1.0.0}" "$(( $(date +%s) - ${4:-0} * 86400 ))" "$3"; }
post report "$(p XKR-JJJJJ1 b1 c1)" >/dev/null; post report "$(p XKR-JJJJJ2 b1 c2)" >/dev/null
check "a board tested again as another unit"   "$(ship XKR-JJJJJ1)" 'its board is now in XKR-JJJJJ2'
check "  the new unit ships"                   "$(ship XKR-JJJJJ2)" '"ok": true'
post report "$(p XKR-JJJJJ3 b1 c3)" >/dev/null
check "a board that was already shipped"       "$(ship XKR-JJJJJ3)" 'already shipped as XKR-JJJJJ2'
post report "$(p XKR-JJJJJ4 b4 c4)" >/dev/null; post report "$(p XKR-JJJJJ4 b5 c4)" >/dev/null
check "a card moved to another board"          "$(ship XKR-JJJJJ4)" 'now on another board'
post report "$(p XKR-JJJJJ5 b6 c6 60 1.0.0-alpha-2)" >/dev/null
check "60 days on the shelf, older software"   "$(ship XKR-JJJJJ5)" 'xkrd 1.0.0-alpha-2 (now 1.0.0)'
post report "$(p XKR-JJJJJ6 b7 c7 60)" >/dev/null
check "  current software may wait"            "$(ship XKR-JJJJJ6)" '"ok": true'
check "SD cards by batch"                      "$(curl -fs "$S/quality")" '<td>SanDisk SN64G 64 GB</td><td>09/2026</td>'
check "odd values do no harm"                  "$(post report '{"unit":"XKR-KKKKK1","result":"pass","checks":[1,{"name":{}}],"finished":"x","metrics":[],"failed":7,"card":3}'; curl -s -o /dev/null -w ' %{http_code}' "$S/"; curl -s -o /dev/null -w ' %{http_code}' "$S/quality")" '200 200 200'

# ---- repair help
post report "$(report XKR-LLLLL1 fail)" >/dev/null
check "a failed unit says what to try"         "$(curl -fs "$S/unit/XKR-LLLLL1")" 'Reseat the heatsink'
check "  a repair is noted"                    "$(post event '{"unit":"XKR-LLLLL1","kind":"repair","check":"burn","fix":"New thermal pad"}')" 200
check "  only a known one"                     "$(post event '{"unit":"XKR-LLLLL1","kind":"repair","check":"burn","fix":"Hit it"}')" 400
post report "$(report XKR-LLLLL1 pass fixed)" >/dev/null; post report "$(report XKR-LLLLL2 fail)" >/dev/null
check "  what helped is remembered"            "$(curl -fs "$S/unit/XKR-LLLLL2")" 'New thermal pad</td><td class="mut">helped 1 of 1 times'

# ---- box cards
cards=$(curl -fs "$S/cards")
check "a passed unit's card can be printed"    "$cards" '/unit/XKR-LLLLL1'
nocheck "  a failed unit's cannot"             "$cards" 'XKR-LLLLL2'
check "no card without the company details"    "$cards" 'fill in: Company name'
curl -fs -H 'Content-Type: application/json' -d '{"MAKER_NAME":"A & <b>Co</b>\nSOURCE_URL=x","MAKER_ADDRESS":"a","MAKER_CONTACT":"c","DOC_URL":"d"}' "$S/api/settings" >/dev/null
check "  saved in the settings, escaped"       "$(curl -fs "$S/settings")" 'value="A &amp; &lt;b&gt;Co&lt;/b&gt; SOURCE_URL=x"'
check "  and on the card"                      "$(curl -fs "$S/settings/card")" '<b>A &amp; &lt;b&gt;Co'
pr() { curl -s -w '%{http_code}' "$S/cards/print?size=$1&units=$2"; }
check "the card is made"                       "$(pr a4 XKR-LLLLL1)" 'https://xkr-lllll1.local'
check "  not for a failed unit, also by hand"  "$(pr a4 XKR-LLLLL1,XKR-LLLLL2)" 409
post event '{"unit":"XKR-LLLLL1","kind":"printed"}' >/dev/null
nocheck "  printed: off the list"              "$(curl -fs "$S/cards")" '/unit/XKR-LLLLL1'

# ---- the card writer's image: newest published one, downloaded once, checked
rel() { head -c 3000000 /dev/urandom > "$T/i"; head -c 9000000 /dev/zero >> "$T/i"; mv "$T/i" "$T/xkr-node-zero3-$1.img"
  (cd "$T"; xz -kf "xkr-node-zero3-$1.img"; sha256sum "xkr-node-zero3-$1.img.xz" > "xkr-node-zero3-$1.img.xz.sha256")
  python3 -c 'import json,sys; v,t=sys.argv[1:]; n=[f"xkr-node-zero3-{v}.img.xz"+x for x in ("",".sha256")]
print(json.dumps(dict(tag_name="image-"+v,published_at=v,prerelease=False,draft=False,assets=[dict(name=x,browser_download_url=f"file://{t}/{x}") for x in n])))' "$1" "$T"; }
img() { XKR_RELEASES="file://$T/${1:-rel.json}" XKR_IMAGES="$T/images" python3 -c "import sys; sys.path.insert(0,'$HERE/producer'); sys.dont_write_bytecode=True
import make_cards; print(make_cards.latest_image('zero3'))" 2>&1 | tr '\r' '\n'; }
echo '[]' > "$T/rel.json"
check "no image published"                     "$(img)" 'no image for zero3 is published yet'
A1=$(rel 2026.01.01); echo "[$A1]" > "$T/rel.json"
img >/dev/null; check "the image is downloaded whole" "$(cmp "$T/images/xkr-node-zero3-2026.01.01.img" "$T/xkr-node-zero3-2026.01.01.img" && echo same)" same
check "  only once"                            "$(img)" 'already here'
check "  used without internet"                "$(img none.json)" 'WARNING'
A2=$(rel 2026.01.02); echo "[$A1,$A2]" > "$T/rel.json"; cp "$T/xkr-node-zero3-2026.01.01.img.xz" "$T/xkr-node-zero3-2026.01.02.img.xz"
check "  a damaged one is refused"             "$(img)" 'checksum is wrong); using xkr-node-zero3-2026.01.01'
(cd "$T"; xz -kf xkr-node-zero3-2026.01.02.img); img >/dev/null
check "  a newer one replaces it"              "$(ls "$T/images")" 'xkr-node-zero3-2026.01.02.img'
nocheck "  and the old one is gone"            "$(ls "$T/images")" '2026.01.01'

# ---- records: permanent, backed up, changes show
sleep 3
V() { python3 -I "$HERE/producer/station.py" --verify --data "$1" 2>&1 || true; }
sql() { python3 -I -c 'import sqlite3,sys
c=sqlite3.connect(sys.argv[1])
try: c.executescript(sys.argv[2]); c.commit(); print("done")
except sqlite3.Error as e: print(e)' "$1" "$2"; }
mkdir "$T/restore"; cp "$T"/backup/station-*.db "$T/restore/station.db"
check "the backup restores and checks out"     "$(V "$T/restore")" 'as they were written'
check "a report cannot be changed"             "$(sql "$T/restore/station.db" "UPDATE reports SET result='pass'")" 'permanent'
check "  nor deleted"                          "$(sql "$T/restore/station.db" "DELETE FROM events")" 'permanent'
sql "$T/restore/station.db" "DROP TRIGGER reports_u; UPDATE reports SET report=replace(report,'fail','pass'), result='pass' WHERE result='fail'" >/dev/null
check "a change behind its back shows"         "$(V "$T/restore")" 'CHANGED: report'
cp "$T"/backup/station-*.db "$T/restore/station.db"
sql "$T/restore/station.db" "DROP TRIGGER events_d; DELETE FROM events WHERE id=2" >/dev/null
check "  a removed log entry too"              "$(V "$T/restore")" 'CHANGED: entry'

echo; (( fails == 0 )) && echo "all passed" || { echo "$fails failed"; cat "$T/station.log"; exit 1; }
