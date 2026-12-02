#!/bin/bash
# Test rootfs/usr/local/sbin/xkr-bootstrap without a card or a real chain (Linux; CI runs it):
# a web folder with a made-up chain.redb + snapshot.json, and a stand-in for `xkrd db verify-state`.
#   dev/bootstrap-test.sh
set -euo pipefail
HERE=$(cd "$(dirname "$0")/.." && pwd)
T=$(mktemp -d); trap 'kill $SRV 2>/dev/null; rm -rf "$T"' EXIT
BOOT=$HERE/rootfs/usr/local/sbin/xkr-bootstrap
fails=0
check() { if [[ "$2" == *"$3"* ]]; then echo "ok    $1"; else echo "FAIL  $1: wanted '$3', got '$2'"; fails=$((fails+1)); fi; }

# the server: 8 MiB of "chain"
mkdir -p "$T/www/good" "$T/www/badsum"; ln -s good "$T/www/snapshot"
head -c 8388608 /dev/urandom > "$T/www/good/chain.redb"
sum=$(sha256sum "$T/www/good/chain.redb" | cut -d' ' -f1)
printf '{"height": 2631400, "top_block_hash": "%s", "bytes": 8388608, "sha256": "%s", "date": "2026-12-02"}\n' "$(printf 'ab%.0s' {1..32})" "$sum" > "$T/www/good/snapshot.json"
cp "$T/www/good/chain.redb" "$T/www/badsum/chain.redb"
sed "s/$sum/$(printf '0%.0s' {1..64})/" "$T/www/good/snapshot.json" > "$T/www/badsum/snapshot.json"
(cd "$T/www" && exec python3 -m http.server 8099 --bind 127.0.0.1 >/dev/null 2>&1) & SRV=$!
for _ in $(seq 20); do curl -fs http://127.0.0.1:8099/good/snapshot.json >/dev/null && break; sleep 0.3; done

# the stand-in for xkrd: verify-state passes unless FAKE_VERIFY=fail
cat > "$T/xkrd" <<'EOF'
#!/bin/bash
[[ "$1 $2" == "db verify-state" ]] || exit 2
[[ "$3" == --db && -f "$4" ]] || { echo "no --db file" >&2; exit 2; }
[[ "${FAKE_VERIFY:-ok}" == ok ]] || { echo "state hash mismatch at span 12" >&2; exit 1; }
EOF
chmod +x "$T/xkrd"

run() {   # run <case> [env...]: a fresh node each time
  local c=$1; shift
  rm -rf "$T/n"; mkdir -p "$T/n/data" "$T/n/conf" "$T/n/state"
  env XKR_DATA="$T/n/data" XKR_CONF="$T/n/conf" XKR_BOOTSTRAP_STATE="$T/n/progress.json" \
      XKR_BOOTSTRAP_RESULT="$T/n/state/result.json" XKR_XKRD="$T/xkrd" XKR_RUN_AS= \
      XKR_UPDATE_LOCK="$T/lock" XKR_BOOTSTRAP_TRIES=1 "$@" "$BOOT" > "$T/n/out.txt" 2>&1
  echo "exit=$? $(cat "$T/n/state/result.json" 2>/dev/null) $(ls "$T/n/data")"
}

r=$(run good XKR_BOOTSTRAP_URL=http://127.0.0.1:8099/good/)
check "fetches, checks and installs the chain"   "$r" '"state": "ok"'
check "  chain.redb is in place"                  "$r" 'chain.redb'
cmp -s "$T/n/data/chain.redb" "$T/www/good/chain.redb" && echo "ok      identical to the served file" || { echo "FAIL    not identical"; fails=$((fails+1)); }
check "  reports the speed"                       "$r" '"speed":'
check "  copies snapshot.json"                    "$(ls "$T/n/conf")" 'snapshot.json'

r=$(run url-from-conf sh -c "echo BOOTSTRAP_URL=http://127.0.0.1:8099/good > $T/n/conf/bootstrap.conf; exec \"\$0\"" )
check "the URL can come from bootstrap.conf"      "$r" '"state": "ok"'

r=$(run station XKR_FACTORY_CONF="$T/n/factory.conf" sh -c "echo STATION=http://127.0.0.1:8099/ > $T/n/factory.conf; exec \"\$0\"")
check "a factory test card fetches from STATION/snapshot" "$r" '"state": "ok"'

r=$(run badsum XKR_BOOTSTRAP_URL=http://127.0.0.1:8099/badsum)
check "a wrong checksum is refused"               "$r" 'checksum mismatch'
[[ "$r" != *chain.redb* ]] && echo "ok      and nothing is installed" || { echo "FAIL    a chain was installed"; fails=$((fails+1)); }

r=$(run badchain XKR_BOOTSTRAP_URL=http://127.0.0.1:8099/good FAKE_VERIFY=fail)
check "a chain failing xkrd's state check is refused" "$r" "did not pass xkrd's state check"
[[ "$r" != *chain.redb* ]] && echo "ok      and nothing is installed" || { echo "FAIL    a chain was installed"; fails=$((fails+1)); }

r=$(run missing XKR_BOOTSTRAP_URL=http://127.0.0.1:8099/nothing)
check "no snapshot.json: falls back to syncing"   "$r" 'no snapshot.json'

r=$(run nourl)
check "no source: does nothing"                   "$r" 'exit=0  '

r=$(run badurl XKR_BOOTSTRAP_URL='http://x;rm -rf /')
check "a strange address is refused"              "$r" 'not a usable address'

mkdir -p "$T/n2/data"; : > "$T/n2/data/chain.redb"
env XKR_DATA="$T/n2/data" XKR_BOOTSTRAP_URL=http://127.0.0.1:8099/good XKR_BOOTSTRAP_STATE="$T/n2/p.json" "$BOOT"
[[ ! -e "$T/n2/p.json" ]] && echo "ok    a node that has a chain is left alone" || { echo "FAIL  touched a node that has a chain"; fails=$((fails+1)); }

echo; (( fails == 0 )) && echo "all passed" || { echo "$fails failed"; exit 1; }
