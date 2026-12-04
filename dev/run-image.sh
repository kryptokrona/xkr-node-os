#!/bin/bash
# Run a Nano image on a Mac as a virtual machine with the board's own kernel and 1 GB of memory.
#
#   dev/run-image.sh xkr-node-zero3-….img     first time: makes the machine in ~/xkr-test-node
#   dev/run-image.sh                          start it again (the chain and settings stay)
#   dev/run-image.sh stop
#
# The panel is at https://localhost:8443 and p2pool's miner port at 3333 (this Mac only). memory.log gets
# a line a minute. Faster than a real Nano: the processor and SD card are not imitated. Needs:
# brew install qemu e2fsprogs.
set -euo pipefail
W=${XKR_VM:-$HOME/xkr-test-node} MB=${XKR_VM_MB:-1024}
DEBUGFS=$(brew --prefix e2fsprogs)/sbin/debugfs
running() { [[ -f "$W/pid" ]] && kill -0 "$(cat "$W/pid")" 2>/dev/null; }

if [[ "${1:-}" == stop ]]; then
  running || { echo "not running"; exit 0; }
  echo system_powerdown | nc -U "$W/monitor" >/dev/null 2>&1 & sleep 1
  for _ in $(seq 90); do running || { echo "stopped"; exit 0; }; sleep 1; done
  echo "it does not shut down; force it with: kill $(cat "$W/pid")" >&2; exit 1
fi
# a second one finds the port taken and gives up
relay() { nohup python3 "$(dirname "$0")/vm-relay.py" "$(cat "$W/pid")" >>"$W/relay.log" 2>&1 </dev/null & }
running && { relay; echo "already running: https://localhost:8443"; exit 0; }

if [[ -n "${1:-}" ]]; then
  [[ ! -e "$W/disk.img" ]] || { echo "$W/disk.img exists: delete it first to start over" >&2; exit 1; }
  mkdir -p "$W"
  cp -c "$1" "$W/new.img" 2>/dev/null || cp "$1" "$W/new.img"
  # grows to a 32 GB card; takes space only as it fills
  python3 -c 'import os,sys; os.truncate(sys.argv[1], 31*10**9//512*512)' "$W/new.img"
  ROOT="$W/new.img?offset=$(( $(od -An -tu4 -j454 -N4 "$W/new.img") * 512 ))"
  K=$("$DEBUGFS" -R "ls -p /boot" "$ROOT" 2>/dev/null | tr '/' '\n' | grep '^vmlinuz-' | head -1)
  "$DEBUGFS" -R "dump /boot/$K $W/vmlinuz" "$ROOT" 2>/dev/null
  # logs memory use to the second serial port
  cat > "$W/probe" <<'P'
#!/bin/bash
while :; do
  x=$(pgrep -x xkrd | head -1)
  echo "$(date +%H:%M) used=$(free -m | awk '/^Mem/{u=$3;a=$7} /^Swap/{s=$3} END{print u"MB available="a"MB swap="s"MB"}') xkrd=$(awk '/^(VmRSS|RssAnon|VmHWM|VmSwap)/{printf "%s%dMB ",$1,$2/1024}' "/proc/$x/status" 2>/dev/null)chain=$(du -sm /var/lib/xkr 2>/dev/null | cut -f1)MB oom=$(journalctl -k -b --no-pager 2>/dev/null | grep -c 'Out of memory') restarts=$(systemctl show -P NRestarts xkrd)" > /dev/ttyS1
  sleep 60
done
P
  printf '[Service]\nExecStart=/usr/local/sbin/vm-probe\n[Install]\nWantedBy=multi-user.target\n' > "$W/probe.service"
  printf '%s\n' "cd /usr/local/sbin" "write $W/probe vm-probe" "sif vm-probe mode 0100755" "cd /etc/systemd/system" \
    "write $W/probe.service vm-probe.service" "cd multi-user.target.wants" "symlink vm-probe.service ../vm-probe.service" > "$W/cmd"
  "$DEBUGFS" -w -f "$W/cmd" "$ROOT" >/dev/null 2>&1
  rm "$W/cmd" "$W/probe" "$W/probe.service"
  mv "$W/new.img" "$W/disk.img"
fi
[[ -f "$W/disk.img" ]] || { sed -n '2,11p' "$0"; exit 1; }

qemu-system-aarch64 -name xkr-test-node -M virt,gic-version=3 -accel hvf -cpu host -smp 4 -m "$MB" -display none \
  -kernel "$W/vmlinuz" -append "root=/dev/sda1 rw rootwait console=ttyS0,115200 panic=5" \
  -chardev "file,id=c,path=$W/console.log" -device pci-serial,chardev=c \
  -chardev "file,id=m,path=$W/memory.log,append=on" -device pci-serial,chardev=m \
  -device qemu-xhci,id=x -drive "file=$W/disk.img,format=raw,if=none,id=d,discard=unmap" -device usb-storage,drive=d,bus=x.0 \
  -netdev "user,id=n$(printf ',hostfwd=tcp:127.0.0.1:%s-:443' {18443..18450}),hostfwd=tcp:127.0.0.1:3333-:3333" -device usb-net,netdev=n,bus=x.0 \
  -monitor "unix:$W/monitor,server,nowait" -pidfile "$W/pid" -daemonize
relay
echo "started with $MB MB: https://localhost:8443 in about a minute"
