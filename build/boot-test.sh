#!/bin/bash
# Boot a finished image in QEMU and check that it becomes a working node.
#
#   sudo build/boot-test.sh out/xkr-node-zero3-2026.12.03.img
#
# The image's own system (partitions, first boot, services, firewall, panel, xkrd) runs on an
# emulated ARM64 machine. QEMU has no Orange Pi or Pi 5, so the kernel is Ubuntu's generic one:
# the board's bootloader, kernel, device tree and LEDs are NOT tested here, only on hardware.
#
# Works on a copy with 2 GiB added, so the data partition has something to grow into. Needs
# Ubuntu (for the kernel packages): qemu-system-arm kmod python3 curl. Writes boot-test.log.
set -euo pipefail
IMG=${1:?usage: boot-test.sh image.img}
[[ $EUID -eq 0 ]] || { echo "run as root (loop devices)" >&2; exit 1; }
LOG=${BOOT_LOG:-$(dirname "$IMG")/boot-test.log}
LIMIT=${BOOT_LIMIT:-1200}                       # seconds until the panel must answer
W=$(mktemp -d "$(dirname "$IMG")/boot-test.XXXXXX"); LOOP="" QEMU="" fails=0
cleanup() {
  set +e
  [[ -n "$QEMU" ]] && kill "$QEMU" 2>/dev/null
  mountpoint -q "$W/mnt" && umount "$W/mnt"
  [[ -n "$LOOP" ]] && losetup -d "$LOOP"
  rm -rf "$W"
}
trap cleanup EXIT
check() { if [[ "$2" == *"$3"* ]]; then echo "ok    $1"; else echo "FAIL  $1: wanted '$3', got '${2:0:300}'"; fails=$((fails+1)); fi; }
part() { lsblk -rno NAME,LABEL "$LOOP" | awk -v l="$1" '$2==l {print "/dev/"$1}'; }
mkdir -p "$W/mnt" "$W/k"

echo "== kernel"
KV=$(apt-cache depends linux-image-virtual | sed -n 's/.*Depends: linux-image-\([0-9].*\)/\1/p' | head -1)
[[ -n "$KV" ]] || { echo "no linux-image-virtual package (run apt-get update)" >&2; exit 1; }
(cd "$W/k" && chmod 777 . && apt-get -qq -o APT::Sandbox::User=root download "linux-image-$KV" "linux-modules-$KV" && for d in *.deb; do dpkg-deb -x "$d" .; done)
echo "$KV"

echo "== test copy"
cp --sparse=always "$IMG" "$W/test.img"
truncate -s +2G "$W/test.img"
LOOP=$(losetup -Pf --show "$W/test.img"); udevadm settle
case "$(basename "$IMG")" in *-pi5-*) ROOTP=2 ;; *) ROOTP=1 ;; esac
before=$(blockdev --getsize64 "$(part XKRDATA)")
mount "$(part XKRCONF)" "$W/mnt"; echo '{"unit": "XKR-B00TST"}' > "$W/mnt/unit.json"; umount "$W/mnt"
mount "${LOOP}p$ROOTP" "$W/mnt"
cp -a "$W"/k/lib/modules/"$KV" "$W/mnt/usr/lib/modules/" 2>/dev/null || cp -a "$W"/k/usr/lib/modules/"$KV" "$W/mnt/usr/lib/modules/"
depmod -b "$W/mnt" "$KV"
# a probe in the test copy: prints the services' state on the serial console
cat > "$W/mnt/usr/local/sbin/boot-probe" <<'EOF'
#!/bin/bash
# to the kernel log, which is on the console: a login prompt there cannot cut it off
exec > >(while IFS= read -r l; do echo "<2>$l" > /dev/kmsg; done) 2>&1
for _ in $(seq 60); do systemctl is-active -q xkr-panel && systemctl is-active -q xkrd && break; sleep 3; done
sleep 20
for u in xkr-firstboot xkrd xkr-panel nftables avahi-daemon ssh xkr-factory-test xkr-miner; do
  echo "PROBE $u=$(systemctl is-active $u)"; done
echo "PROBE failed=$(systemctl --failed --plain --no-legend | awk '{printf "%s ", $1}')"
systemctl is-active -q xkrd || journalctl -u xkrd -n 15 -o cat --no-pager | cut -c1-300
for u in $(systemctl --failed --plain --no-legend | awk '{print $1}'); do journalctl -u "$u" -n 8 -o cat --no-pager | cut -c1-300; done
echo "PROBE hostname=$(hostname)"
echo "PROBE passwords=$(awk -F: '$2 !~ /^[!*]/ {printf "%s ", $1}' /etc/shadow)"
echo "PROBE swap=$(awk 'NR>1 {printf "%s ", $1}' /proc/swaps)$(cat /proc/sys/vm/swappiness)"
echo "PROBE chain-owner=$(stat -c %U /var/lib/xkr)"
echo "PROBE not-root=$(find / /etc /usr /opt -maxdepth 8 -xdev \( -path /proc -o -path /sys -o -path /dev -o -path /run -o -path /tmp -o -path /home -o -path /var \) -prune -o \( -nouser -o -uid +999 \) -print 2>/dev/null | sort -u | head -5 | tr '\n' ' ')"
echo "PROBE done"
sleep 2
EOF
chmod 755 "$W/mnt/usr/local/sbin/boot-probe"
printf '[Service]\nExecStart=/usr/local/sbin/boot-probe\n[Install]\nWantedBy=multi-user.target\n' \
  > "$W/mnt/etc/systemd/system/boot-probe.service"
ln -s ../boot-probe.service "$W/mnt/etc/systemd/system/multi-user.target.wants/boot-probe.service"
umount "$W/mnt"; losetup -d "$LOOP"; LOOP=""

echo "== booting"
accel=tcg cpu=max
[[ "$(uname -m)" == aarch64 && -w /dev/kvm ]] && accel=kvm cpu=host
qemu-system-aarch64 -M virt -accel "$accel" -cpu "$cpu" -smp 4 -m 1024 -nographic -no-reboot \
  -kernel "$W"/k/boot/vmlinuz-"$KV" -append "root=/dev/vda$ROOTP rw rootwait console=ttyAMA0 panic=5" \
  -drive "file=$W/test.img,format=raw,if=virtio,cache=unsafe" \
  -netdev user,id=n,hostfwd=tcp:127.0.0.1:8443-:443 -device virtio-net-pci,netdev=n,romfile= \
  </dev/null > "$LOG" 2>&1 & QEMU=$!
P=https://127.0.0.1:8443 CJ=$W/cookies t0=$(date +%s)
get()  { curl -sk --max-time 20 -b "$CJ" -c "$CJ" "$P$1"; }
post() { curl -sk --max-time 90 -b "$CJ" -c "$CJ" -H 'Content-Type: application/json' -H 'X-XKR: 1' -d "$2" "$P$1"; }
until get /api/state | grep -q setup_needed; do
  kill -0 $QEMU 2>/dev/null || { echo "FAIL  the machine stopped"; tail -40 "$LOG"; exit 1; }
  (( $(date +%s) - t0 < LIMIT )) || { echo "FAIL  no panel after $LIMIT s"; tail -60 "$LOG"; exit 1; }
  sleep 5
done
echo "panel answers after $(( $(date +%s) - t0 )) s ($accel)"
for _ in $(seq 120); do grep -q 'PROBE done' "$LOG" && break; sleep 5; done

probe() { sed -n "s/.*PROBE $1=//p" "$LOG" | tr -d '\r' | tail -1; }
check "first boot ran"                    "$(probe xkr-firstboot)" active
check "xkrd runs"                         "$(probe xkrd)" active
check "the panel runs"                    "$(probe xkr-panel)" active
check "the firewall is up"                "$(probe nftables)" active
check "mDNS runs"                         "$(probe avahi-daemon)" active
check "SSH is off"                        "$(probe ssh)" inactive
check "no factory test without its file"  "$(probe xkr-factory-test)" inactive
check "mining is off"                     "$(probe xkr-miner)" inactive
check "named after its unit id"           "$(probe hostname)" xkr-b00tst
check "1 GB of memory: swap on the card only" "$(probe swap)" "/var/xkr-swap 10"
check "the chain folder belongs to xkr"   "$(probe chain-owner)" xkr
[[ -z "$(probe passwords | tr -d ' ')" ]] && echo "ok    no account has a password" || { echo "FAIL  accounts with a password: $(probe passwords)"; fails=$((fails+1)); }
[[ -z "$(probe not-root | tr -d ' ')" ]] && echo "ok    the system's files belong to root" || { echo "FAIL  not owned by a system account: $(probe not-root)"; fails=$((fails+1)); }
grep -qa 'automatic login' "$LOG" && { echo "FAIL  a console logs in by itself"; fails=$((fails+1)); } || echo "ok    no console logs in by itself"
bad=$(probe failed | tr ' ' '\n' | grep -vE '^(xkr-led|aw859a-.*)\.service$' | grep . || true)      # no LEDs or Wi-Fi chip here
[[ -z "$bad" ]] && echo "ok    no failed services" || { echo "FAIL  failed services: $bad"; fails=$((fails+1)); }

PW=$(head -c 12 /dev/urandom | od -An -tx1 | tr -d ' \n')
check "a new unit asks for a password"    "$(get /api/state)" '"setup_needed": true'
check "setup works"                       "$(post /api/setup "{\"password\":\"$PW\"}")" '"ok": true'
check "the panel sees xkrd"               "$(get /api/status)" '"sync_progress"'
check "settings are saved"                "$(post /api/settings '{"led_brightness":55}')" '"led_brightness": 55'
for _ in 1 2 3; do r=$(post /api/settings '{"mining":false}' || true); [[ "$r" == *'"ok": true'* ]] && break; echo "  (slow, again: $r)"; sleep 10; done
check "the panel may manage the node (sudo)" "$r" '"ok": true'
post /api/action '{"action":"poweroff"}' >/dev/null || true
for _ in $(seq 60); do kill -0 $QEMU 2>/dev/null || break; sleep 3; done
kill -0 $QEMU 2>/dev/null && { echo "FAIL  did not shut down from the panel"; fails=$((fails+1)); } || { echo "ok    shuts down from the panel"; QEMU=""; }

if [[ -z "$QEMU" ]]; then
  LOOP=$(losetup -Pf --show "$W/test.img"); udevadm settle
  after=$(blockdev --getsize64 "$(part XKRDATA)")
  (( after > before + 1900000000 )) && echo "ok    the data partition grew to fill the card" || { echo "FAIL  data partition: $before -> $after"; fails=$((fails+1)); }
fi
echo; (( fails == 0 )) && echo "all passed" || { echo "$fails failed (console: $LOG)"; exit 1; }
