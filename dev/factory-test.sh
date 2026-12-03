#!/bin/bash
# Test rootfs/usr/local/sbin/xkr-factory-test without a board (Linux; CI runs it): a made-up /sys,
# a stand-in xkrd + station (one small server), memtester, vcgencmd and systemctl stand-ins.
# A "minute" is one second here.
#   dev/factory-test.sh
set -euo pipefail
HERE=$(cd "$(dirname "$0")/.." && pwd)
FT=$HERE/rootfs/usr/local/sbin/xkr-factory-test
T=$(mktemp -d); trap 'kill $SRV 2>/dev/null; rm -rf "$T"' EXIT
PORT=8098
fails=0
ok()   { echo "ok    $1"; }
bad()  { echo "FAIL  $1"; fails=$((fails+1)); }
check() { if [[ "$2" == *"$3"* ]]; then ok "$1"; else bad "$1: wanted '$3', got '${2:0:400}'"; fi; }

# the stand-in xkrd (/status from $T/status.json) and station (POST /api/report -> $T/reports/)
mkdir -p "$T/reports" "$T/bin"
cat > "$T/server.py" <<'PY'
import http.server, os, sys
d = sys.argv[1]
class H(http.server.BaseHTTPRequestHandler):
    def log_message(self, *a): pass
    def do_GET(self):
        if self.path != "/status": return self.send_error(404)
        b = open(os.path.join(d, "status.json"), "rb").read()
        self.send_response(200); self.send_header("Content-Length", str(len(b))); self.end_headers(); self.wfile.write(b)
    def do_POST(self):
        if self.path != "/api/report" or os.path.exists(os.path.join(d, "station-down")): return self.send_error(503)
        b = self.rfile.read(int(self.headers["Content-Length"]))
        open(os.path.join(d, "reports", "r%d.json" % len(os.listdir(os.path.join(d, "reports")))), "wb").write(b)
        self.send_response(200); self.send_header("Content-Length", "2"); self.end_headers(); self.wfile.write(b"ok")
http.server.ThreadingHTTPServer(("127.0.0.1", int(sys.argv[2])), H).serve_forever()
PY
python3 -I "$T/server.py" "$T" $PORT & SRV=$!
synced() { printf '{"version":"1.0.0","height":%s,"network_height":2631500,"synced":%s,"peers":{"total":%s},"state":{"mismatch":%s}}' \
  "${1:-2631500}" "${2:-true}" "${3:-8}" "${4:-false}" > "$T/status.json"; }
synced
for _ in $(seq 30); do curl -fs "http://127.0.0.1:$PORT/status" >/dev/null && break; sleep 0.2; done

cat > "$T/bin/memtester" <<'EOF'
#!/bin/sh
[ "${FAKE_MEM:-ok}" = ok ] && { echo "Done."; exit 0; }
echo "  Stuck Address       : testing   0FAILURE: possible bad address line at offset 0x0004"; exit 2
EOF
cat > "$T/bin/vcgencmd" <<'EOF'
#!/bin/sh
echo "throttled=${FAKE_THROTTLED:-0x0}"
EOF
printf '#!/bin/sh\necho "$@" >> "%s/systemctl.log"\n' "$T" > "$T/bin/systemctl"
chmod +x "$T/bin/"*

run() {   # run [env...]: a fresh node; FACTORY_TEST from $CONFTXT
  rm -rf "$T/n" "$T/systemctl.log" "$T/reports/"*; mkdir -p "$T/n/"{data,state,conf,xkrconf,run}
  local s=$T/n/sys
  mkdir -p "$s/class/net/end0" "$s/class/thermal/thermal_zone0" "$s/firmware/devicetree/base" "$s/devices/system/cpu/cpu0/cpufreq"
  echo 1 > "$s/class/net/end0/carrier"; echo "${LINK:-1000}" > "$s/class/net/end0/speed"; echo full > "$s/class/net/end0/duplex"
  echo 02:00:00:aa:bb:cc > "$s/class/net/end0/address"
  echo "${TEMP:-55000}" > "$s/class/thermal/thermal_zone0/temp"
  printf 'Xunlong Orange Pi Zero3\0' > "$s/firmware/devicetree/base/model"; printf '33806c08d4c4\0' > "$s/firmware/devicetree/base/serial-number"
  echo 1512000 > "$s/devices/system/cpu/cpu0/cpufreq/cpuinfo_max_freq"; echo 1512000 > "$s/devices/system/cpu/cpu0/cpufreq/scaling_cur_freq"
  mkdir -p "$s/block/mmcblk0/device"; echo SD > "$s/block/mmcblk0/device/type"; echo 0x000003 > "$s/block/mmcblk0/device/manfid"
  echo 035344534e36344780a1b2c3d4017a00 > "$s/block/mmcblk0/device/cid"; echo 124735488 > "$s/block/mmcblk0/size"
  echo '{"unit": "XKR-T3ST42"}' > "$T/n/state/unit.json"; : > "$T/n/state/.firstboot-done"; echo '{}' > "$T/n/state/settings.json"
  echo BOARD=zero3 > "$T/n/conf/board.env"; echo 2026.12.04 > "$T/n/conf/node-version"; : > "$T/n/conf/xkrd.env"
  : > "$T/n/data/chain.redb"; mkdir "$T/n/data/p2p"; : > "$T/n/data/p2p/peers"
  [[ "${BOOT:-ok}" == none ]] || echo "{\"state\": \"${BOOT:-ok}\", \"speed\": 31457280, \"total\": 8388608, \"reason\": \"checksum mismatch\"}" > "$T/n/state/bootstrap-result.json"
  printf '%s\n' "${CONFTXT:-}" > "$T/n/run/factory.conf"; cp "$T/n/run/factory.conf" "$T/n/xkrconf/FACTORY_TEST"; echo http://x/ > "$T/n/xkrconf/bootstrap.txt"
  env PATH="$T/bin:$PATH" XKR_FACTORY_CONF="$T/n/run/factory.conf" XKR_FACTORY_STATE="$T/n/run/progress.json" \
      XKR_STATE_DIR="$T/n/state" XKR_DATA="$T/n/data" XKR_CONF="$T/n/conf" XKR_RPC="http://127.0.0.1:$PORT" \
      XKR_SYS="$s" XKR_SYSTEMCTL="$T/bin/systemctl" XKR_JOURNALCTL=true XKR_FACTORY_MINUTE=1 \
      XKR_CONFDIR="$T/n/xkrconf" "$@" "$FT" > "$T/n/out.txt" 2>&1 || echo "exit $?" >> "$T/n/out.txt"
}
report()  { cat "$T/n/state/factory-report.json" 2>/dev/null || true; }
failed() { python3 -c 'import json,sys;print(",".join(json.load(open(sys.argv[1]))["failed"]))' "$T/n/state/factory-report.json" 2>/dev/null || true; }
progress() { cat "$T/n/run/progress.json" 2>/dev/null || true; }
BASE="STATION=http://127.0.0.1:$PORT
BURN_MINUTES=2
SYNC_MINUTES=3
CARD_MB=8
MIN_READ_MBS=1
MIN_WRITE_MBS=1"

CONFTXT=$BASE run
r=$(report); [[ -n "$r" ]] || cat "$T/n/out.txt"
check "a good unit passes"                        "$r" '"result": "pass"'
check "  the report names the unit"               "$r" '"unit": "XKR-T3ST42"'
check "  and its serial and MAC"                  "$r" '"mac": "02:00:00:aa:bb:cc"'
check "  the numbers for comparing units"         "$(tr -d '\n ' <<<"$r")" '"temp_max":55'
check "  which SD card it has"                   "$(tr -d '\n ' <<<"$r")" '"cid":"035344534e36344780a1b2c3d4017a00","manfid":"0x000003"'
check "  every check ran"                         "$(grep -o '"name": "[^"]*"' <<<"$r" | tr '\n' ' ')" '"power" "name": "link" "name": "download" "name": "card" "name": "memory" "name": "sync" "name": "burn"'
check "  the station got it"                      "$(cat "$T"/reports/*.json 2>/dev/null)" '"result": "pass"'
check "  the card has a copy"                     "$(cat "$T/n/xkrconf/factory-report.json" 2>/dev/null)" '"result": "pass"'
check "  LEDs: green, reported"                   "$(progress)" '"phase": "pass"'
check "  ..."                                     "$(progress)" '"reported": 1'
check "  FACTORY_TEST and bootstrap.txt are gone" "$(ls "$T/n/xkrconf")" 'factory-report.json'
[[ ! -e "$T/n/xkrconf/FACTORY_TEST" && ! -e "$T/n/xkrconf/bootstrap.txt" ]] && ok "  ...really" || bad "  FACTORY_TEST or bootstrap.txt left"
check "  first boot runs again (state forgotten)" "$(ls -A "$T/n/state" | tr '\n' ' ')" 'factory-report.json '
[[ "$(ls -A "$T/n/state")" == factory-report.json ]] && ok "  ...nothing else left in the state folder" || bad "  state left: $(ls -A "$T/n/state")"
check "  the chain stays, peers go"               "$(ls -A "$T/n/data" | tr '\n' ' ')" 'chain.redb '
[[ "$(ls -A "$T/n/data")" == chain.redb ]] && ok "  ...only the chain" || bad "  data left: $(ls -A "$T/n/data")"
check "  services stopped first"                  "$(cat "$T/systemctl.log" 2>/dev/null)" 'stop xkr-panel.service'
[[ ! -e "$T/n/conf/xkrd.env" ]] && ok "  settings files go" || bad "  xkrd.env left"

CONFTXT="$BASE
AFTER=poweroff" run
check "AFTER=poweroff powers off after a pass"    "$(cat "$T/systemctl.log" 2>/dev/null)" 'poweroff'

CONFTXT=$BASE TEMP=91000 run
r=$(report); [[ -n "$r" ]] || cat "$T/n/out.txt"
check "a hot unit fails"                          "$r" '"failed": ['
check "  on the burn test"                        "$(failed)" 'burn'
check "  LEDs: red"                               "$(progress)" '"phase": "fail"'
[[ -e "$T/n/xkrconf/FACTORY_TEST" && -e "$T/n/state/.firstboot-done" && -e "$T/n/data/p2p" ]] && ok "  nothing is cleaned up" || bad "  a failed unit was cleaned up"
check "  the station got the fail too"            "$(cat "$T"/reports/*.json 2>/dev/null)" '"result": "fail"'

CONFTXT=$BASE LINK=100 run;                     check "a 100 Mb/s link fails"                 "$(failed)" 'link'
CONFTXT=$BASE BOOT=failed run;                  check "a failed chain download fails"         "$(failed)" 'download'
CONFTXT=$BASE BOOT=none run;                    check "no download at all fails"              "$(failed)" 'download'
CONFTXT="$BASE
REQUIRE_BOOTSTRAP=0" BOOT=none run;             check "  unless REQUIRE_BOOTSTRAP=0"          "$(report)" '"result": "pass"'
CONFTXT="$BASE
MIN_READ_MBS=99999" run;                        check "a slow card fails"                     "$(failed)" 'card'
CONFTXT=$BASE run FAKE_MEM=bad;                 check "bad memory fails"                      "$(failed)" 'memory'
CONFTXT=$BASE run FAKE_THROTTLED=0x50005;       check "under-voltage fails"                   "$(failed)" 'power'
synced 2631000 false; CONFTXT=$BASE run;        check "a node that does not sync fails"       "$(failed)" 'sync'
synced 2631500 true 8 true; CONFTXT=$BASE run;  check "a state hash mismatch fails"           "$(failed)" 'sync'
synced
touch "$T/station-down"; CONFTXT=$BASE run; rm "$T/station-down"
check "station down: still a pass"                "$(report)" '"result": "pass"'
check "  LEDs: green blinking (not reported)"     "$(progress)" '"reported": 0'
CONFTXT='STATION=http://x;reboot
BURN_MINUTES=1
BURN_MINUTES=2; rm -rf /
CARD_MB=8
MIN_READ_MBS=1
MIN_WRITE_MBS=1' run
check "strange settings are ignored, not run"     "$(cat "$T/n/out.txt")" 'STATION is not a usable address'
check "  a value that is not a number is skipped" "$(cat "$T/n/out.txt")" 'burn 1 min'

rm -rf "$T/n"; mkdir -p "$T/n/run"
env XKR_FACTORY_CONF="$T/n/run/none" XKR_FACTORY_STATE="$T/n/run/p.json" "$FT"
[[ ! -e "$T/n/run/p.json" ]] && ok "no FACTORY_TEST: does nothing" || bad "ran without FACTORY_TEST"

echo; (( fails == 0 )) && echo "all passed" || { echo "$fails failed"; exit 1; }
