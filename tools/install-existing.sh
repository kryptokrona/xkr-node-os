#!/bin/bash
# install-existing.sh: set up the XKR Node software on a machine that already runs Debian 13
# (trixie, arm64), the way build/build-image.sh + build/chroot-setup.sh set up an SD card, and
# move a node that was started by hand (e.g. in tmux) into it. Its chain, Hugin identity and
# peers move along, so nothing re-syncs.
#
# Run as root from the bundle tools/make-install-bundle.sh made (it holds rootfs/ next to this):
#   sudo ./install-existing.sh --owner alice --release /home/alice/xkr-v1.0.0-aarch64-unknown-linux-gnu \
#        --data /home/alice/.xkr --tmux node --payout SEKR... --public-name mynode.example.org
#   sudo ./install-existing.sh --rollback      # back to the hand-started node (see the end)
#   sudo ./install-existing.sh --upgrade       # already installed: only the newer node files
#                                              # (panel, scripts, services) from this bundle
#
# The same as an image:
#   users xkr / xkr-panel / xkr-led / xkr-miner / xkr-admin (key-only, off until a key is added
#   in the panel); xkrd, panel (80/443), health check, update timer and miner units; xkr-admin
#   behind sudo for the panel; nftables firewall; journald limits; unattended security updates
#   (with a reboot at 04:30 when a package needs one); avahi; a TLS certificate; a unit id.
# Not the same, because people already use this machine:
#   - passwords, the owner's account, SSH and its config stay as they are (XKR_KEEP_SSH=1:
#     the panel's SSH switch and factory reset only touch the xkr-admin key); the firewall lets
#     SSH in from anywhere, as before
#   - the host name and SSH host keys stay; no partitions are touched (no XKRCONF/XKRDATA:
#     the chain moves to /var/lib/xkr on the same filesystem, and a RESET file can't be used)
#   - no LED strip (xkr-led stays off) unless --led is given
#   - xkrd is copied from --release (wallet files in that folder are not copied); in-panel
#     updates stay off until /etc/xkr-node/update-pub.pem exists
set -euo pipefail
HERE=$(cd "$(dirname "$0")" && pwd)
BACKUP=/var/backups/xkr-node-install
DATA=/var/lib/xkr STATE=/var/lib/xkr-node CONF=/etc/xkr-node
OWNER="" RELEASE="" OLD_DATA="" TMUX_SESSION="" PAYOUT="" PUBNAME="" BOARD=pi4 LED=0 ROLLBACK=0 UPGRADE=0
while [[ $# -gt 0 ]]; do
  case "$1" in
    --owner) OWNER=$2; shift 2 ;;          --release) RELEASE=$2; shift 2 ;;
    --data) OLD_DATA=$2; shift 2 ;;        --tmux) TMUX_SESSION=$2; shift 2 ;;
    --payout) PAYOUT=$2; shift 2 ;;        --public-name) PUBNAME=$2; shift 2 ;;
    --board) BOARD=$2; shift 2 ;;          --led) LED=1; shift ;;
    --rollback) ROLLBACK=1; shift ;;       --upgrade) UPGRADE=1; shift ;;
    *) echo "unknown option $1" >&2; exit 2 ;;
  esac
done
die() { echo "install-existing: $*" >&2; exit 1; }
step() { echo; echo "== $*"; }
[[ $EUID -eq 0 ]] || die "run as root (sudo)"

# ------------------------------------------------------------------ rollback
if [[ $ROLLBACK == 1 ]]; then
  [[ -f "$BACKUP/rollback.env" ]] || die "nothing to roll back ($BACKUP/rollback.env is missing)"
  # shellcheck source=/dev/null
  . "$BACKUP/rollback.env"
  step "stopping the node services"
  systemctl disable --now xkr-panel.service xkrd.service xkr-health.timer xkr-update.timer \
    xkr-miner.service xkr-miner-guard.timer xkr-led.service >/dev/null 2>&1 || true
  step "moving the chain back to $OLD_DATA"
  [[ -e "$OLD_DATA" ]] && die "$OLD_DATA exists already; move it away first"
  mv "$DATA" "$OLD_DATA"
  chown -R "$OWNER:$OWNER" "$OLD_DATA"; chmod 775 "$OLD_DATA"
  step "firewall off (as before)"
  systemctl disable --now nftables.service >/dev/null 2>&1 || true
  nft flush ruleset 2>/dev/null || true
  [[ -f "$BACKUP/files/etc/nftables.conf" ]] && cp -a "$BACKUP/files/etc/nftables.conf" /etc/nftables.conf
  rm -f "$BACKUP/rollback.env"
  echo
  echo "Rolled back. Start the node again as $OWNER, e.g.:"
  echo "  tmux new -s ${TMUX_SESSION:-node} -c $RELEASE '$OLD_CMD'"
  echo "Packages, users and the panel files stay installed but are off; run this script again to switch back."
  exit 0
fi

# ------------------------------------------------------------------ upgrade
# What a signed node software update does (xkr-admin node-update-run), from this bundle instead:
# only node files, the machine's own files kept, a backup first, then a reload and restarts.
if [[ $UPGRADE == 1 ]]; then
  [[ -f "$STATE/.firstboot-done" ]] || die "not installed yet: run it without --upgrade first"
  [[ -d "$HERE/rootfs/usr/local/lib/xkr-node/panel/static" ]] || die "run it from the install bundle (rootfs/ missing next to it)"
  VER=$(cat "$HERE/VERSION" 2>/dev/null || echo "local-$(date +%Y.%m.%d)")
  OLDVER=$(cat "$CONF/node-version" 2>/dev/null || echo unknown)
  step "node software $OLDVER -> $VER"
  NEW=$(mktemp -d); trap 'rm -rf "$NEW"' EXIT
  tar -C "$HERE/rootfs" --exclude='._*' -cf - . | tar -C "$NEW" -xf - --no-same-owner
  rm -f "$NEW/etc/ssh/sshd_config.d/10-xkr-node.conf"          # this machine keeps its own SSH
  [[ -f "$CONF/bootstrap.conf" ]] && rm -f "$NEW/etc/xkr-node/bootstrap.conf"   # and its own settings
  sed -i 's|^    tcp dport { 11897, 11898, 3333, 37889 } accept$|&\n    # this machine: the owner'"'"'s SSH from anywhere, as before the install (XKR_KEEP_SSH)\n    tcp dport 22 accept|' "$NEW/etc/nftables.conf"
  grep -q '^    tcp dport 22 accept$' "$NEW/etc/nftables.conf" || die "could not add the SSH rule to the new nftables.conf"
  nft -c -f "$NEW/etc/nftables.conf" || die "the new firewall does not load"
  visudo -cqf "$NEW/etc/sudoers.d/xkr-panel" || die "the new sudoers file is not valid"
  for f in "$NEW"/usr/local/sbin/xkr-*; do
    if head -1 "$f" | grep -q python; then python3 -I -c 'import sys; compile(open(sys.argv[1]).read(), sys.argv[1], "exec")' "$f"
    else bash -n "$f"; fi || die "$(basename "$f") does not parse"
  done
  [[ -f "$CONF/update-pub.pem" || ! -f "$HERE/update-pub.pem" ]] || install -m 644 "$HERE/update-pub.pem" "$CONF/update-pub.pem"
  CHANGED=$(cd "$NEW" && find . -type f | sed 's|^\./||' | while read -r f; do cmp -s "/$f" "$NEW/$f" || echo "$f"; done)
  if [[ -z "$CHANGED" ]]; then echo "nothing changed"; echo "$VER" > "$CONF/node-version"; exit 0; fi
  echo "$CHANGED" | sed 's/^/  /'
  mkdir -p "$BACKUP"; B="$BACKUP/upgrade-$(date +%Y%m%d-%H%M%S).tar"
  (cd / && echo "$CHANGED" | while read -r f; do [[ -e "/$f" ]] && echo "$f"; done | tar -cf "$B" -T -)
  echo "old files backed up to $B (restore: tar -C / -xf $B)"
  tar -C "$NEW" -cf - . | tar -C / -xf - --no-same-owner --no-overwrite-dir
  chmod 755 /usr/local/sbin/xkr-*; chmod 440 /etc/sudoers.d/xkr-panel; chmod -R u=rwX,go=rX /usr/local/lib/xkr-node
  echo "$VER" > "$CONF/node-version"
  step "reloading and restarting what changed"
  systemctl daemon-reload
  udevadm control --reload 2>/dev/null || true
  grep -qx 'etc/nftables.conf' <<<"$CHANGED" && systemctl reload-or-restart nftables.service
  grep -qx 'etc/avahi/services/xkr-node.service' <<<"$CHANGED" && systemctl try-reload-or-restart avahi-daemon.service
  for u in $(sed -nE 's#^etc/systemd/system/([^/]*\.(service|timer))$#\1#p' <<<"$CHANGED"); do
    case "$u" in xkr-firstboot.service|xkr-update.service|xkr-health.service|xkr-miner-guard.service|xkr-panel.service) continue ;; esac
    systemctl is-active --quiet "$u" && { echo "  restart $u"; systemctl restart "$u"; }
  done
  grep -qx 'usr/local/lib/xkr-node/led.py' <<<"$CHANGED" && systemctl is-active --quiet xkr-led && systemctl restart xkr-led
  systemctl restart xkr-panel
  for _ in $(seq 30); do sleep 2; curl -fsk --max-time 3 https://127.0.0.1/api/state >/dev/null 2>&1 && break; done \
    || die "the panel is not answering; restore the old files: tar -C / -xf $B && systemctl daemon-reload && systemctl restart xkr-panel"
  echo; echo "Node software $VER installed; the panel is up. Updates from now on: System › Node software."
  exit 0
fi

# ------------------------------------------------------------------ checks
step "checking"
[[ -d "$HERE/rootfs/usr/local/lib/xkr-node/panel" ]] || die "run it from the install bundle (rootfs/ missing next to it)"
[[ "$(uname -m)" == aarch64 ]] || die "arm64 only"
. /etc/os-release; [[ "${VERSION_CODENAME:-}" == trixie ]] || die "Debian 13 (trixie) only, this is ${PRETTY_NAME:-unknown}"
[[ -n "$OWNER" ]] && id "$OWNER" >/dev/null 2>&1 || die "--owner must be the account that runs the node now"
[[ -x "$RELEASE/xkrd" && -f "$RELEASE/libbare-kit.so" && -d "$RELEASE/bridge" ]] || die "--release must hold xkrd, libbare-kit.so and bridge/"
[[ -f "$OLD_DATA/chain.redb" ]] || die "--data must hold chain.redb"
[[ -z "$PAYOUT" || "$PAYOUT" =~ ^(SEKR|Xkr)[1-9A-HJ-NP-Za-km-z]{80,110}$ ]] || die "--payout is not an XKR address"
[[ -z "$PUBNAME" || "$PUBNAME" =~ ^[A-Za-z0-9]([A-Za-z0-9.-]{0,251}[A-Za-z0-9])?$ ]] || die "--public-name is not a host name"
if [[ -e "$DATA" ]]; then
  [[ -d "$DATA" && -z "$(ls -A "$DATA")" ]] || die "$DATA exists and is not empty"
fi
[[ "$(stat -c %d "$OLD_DATA")" == "$(stat -c %d /var/lib)" ]] \
  || die "$OLD_DATA is on another filesystem than /var/lib: the chain would be copied, not moved; move it by hand"
XKR_VER="$("$RELEASE/xkrd" --version 2>/dev/null | awk '{print $NF; exit}')-local"
[[ "$XKR_VER" =~ ^[0-9A-Za-z.+-]+$ ]] || XKR_VER="local-$(date +%Y%m%d)"
OLD_CMD=""
if [[ -n "$TMUX_SESSION" ]]; then
  runuser -u "$OWNER" -- tmux has-session -t "$TMUX_SESSION" 2>/dev/null || die "no tmux session $TMUX_SESSION for $OWNER"
fi
pid=$(pgrep -u "$OWNER" -x xkrd | head -1 || true)
[[ -n "$pid" ]] && OLD_CMD=$(tr '\0' ' ' < "/proc/$pid/cmdline")
echo "owner $OWNER, xkrd $XKR_VER from $RELEASE, chain in $OLD_DATA, node running: ${pid:-no}"

# ------------------------------------------------------------------ packages and users
step "packages"
export DEBIAN_FRONTEND=noninteractive
apt-get update
apt-get install -y --no-install-recommends \
  python3 sudo openssl curl ca-certificates iproute2 \
  avahi-daemon libnss-mdns nftables qrencode \
  openssh-server unattended-upgrades needrestart

step "users"
id xkr        >/dev/null 2>&1 || useradd --system --home-dir /var/lib/xkr --no-create-home --shell /usr/sbin/nologin xkr
id xkr-panel  >/dev/null 2>&1 || useradd --system --home-dir /var/lib/xkr-node --no-create-home --shell /usr/sbin/nologin xkr-panel
id xkr-led    >/dev/null 2>&1 || useradd --system --no-create-home --shell /usr/sbin/nologin xkr-led
id xkr-miner  >/dev/null 2>&1 || useradd --system --no-create-home --shell /usr/sbin/nologin xkr-miner
usermod -aG xkr-panel xkr-led
id xkr-admin  >/dev/null 2>&1 || useradd --create-home --shell /bin/bash xkr-admin
usermod -aG systemd-journal xkr-admin
passwd -l xkr-admin >/dev/null
echo "xkr-admin ALL=(ALL) NOPASSWD: ALL" > /etc/sudoers.d/xkr-admin; chmod 440 /etc/sudoers.d/xkr-admin

# ------------------------------------------------------------------ files
step "xkrd $XKR_VER -> /opt/xkr"
install -d "/opt/xkr/$XKR_VER"
for f in xkrd xkr-miner xkrwallet xkr-walletd xkr-wallet-api libbare-kit.so LICENSE README.md; do
  [[ -e "$RELEASE/$f" ]] && install -m "$([[ -x "$RELEASE/$f" && $f != *.so ]] && echo 755 || echo 644)" "$RELEASE/$f" "/opt/xkr/$XKR_VER/$f"
done
# the Hyperswarm bridge: without it xkrd only has its plain TCP connections, and no Hugin
rm -rf "/opt/xkr/$XKR_VER/bridge"; cp -r "$RELEASE/bridge" "/opt/xkr/$XKR_VER/bridge"; chmod -R u=rwX,go=rX "/opt/xkr/$XKR_VER/bridge"
ln -sfn "$XKR_VER" /opt/xkr/current
for b in xkrd xkrwallet xkr-walletd xkr-wallet-api xkr-miner; do
  [[ -x "/opt/xkr/current/$b" ]] && ln -sfn "/opt/xkr/current/$b" "/usr/local/bin/$b"
done

step "node files (files they replace go to $BACKUP/files)"
install -d -m 700 "$BACKUP/files"
(cd "$HERE/rootfs" && find . -type f ! -name '._*') | while read -r f; do
  t="/${f#./}"
  if [[ -f "$t" && ! -e "$BACKUP/files$t" ]] && ! cmp -s "$t" "$HERE/rootfs/$f"; then
    install -D -m 600 "$t" "$BACKUP/files$t"
  fi
done
tar -C "$HERE/rootfs" --exclude='._*' --exclude='./etc/ssh/sshd_config.d/10-xkr-node.conf' -cf - . \
  | tar -C / -xf - --no-same-owner --no-overwrite-dir
chmod 755 /usr/local/sbin/xkr-*
chmod 440 /etc/sudoers.d/xkr-panel
visudo -cq

case "$BOARD" in
  pi4) BOARD_NAME="Raspberry Pi 4 (installed on Debian)"; CACHE=384; P2POOL=1 ;;
  pi5) BOARD_NAME="Raspberry Pi 5 (installed on Debian)"; CACHE=384; P2POOL=1 ;;
  *)   BOARD_NAME="$BOARD (installed on Debian)"; CACHE=128; P2POOL=0 ;;
esac
{
  echo "BOARD=$BOARD"
  echo "XKR_DB_CACHE_MB=$CACHE"
  echo "XKR_P2POOL=$P2POOL"
  if [[ $LED == 1 ]]; then echo "XKR_LED_DRIVER=spi"; echo "XKR_LED_SPI=/dev/spidev0.0"; echo "XKR_LED_COUNT=16"; echo "XKR_LED_ORDER=GRB"
  else echo "XKR_LED_DRIVER=none"; fi
  echo "XKR_KEEP_SSH=1"
} > "$CONF/board.env"
echo "# $BOARD_NAME" >> "$CONF/board.env"
echo "$BOARD" > "$CONF/board"
echo "installed-$(date +%Y.%m.%d)" > "$CONF/image-version"
[[ -f "$CONF/update-pub.pem" || ! -f "$HERE/update-pub.pem" ]] || install -m 644 "$HERE/update-pub.pem" "$CONF/update-pub.pem"   # signed updates
cat "$HERE/VERSION" 2>/dev/null > "$CONF/node-version" || echo "local-$(date +%Y.%m.%d)" > "$CONF/node-version"

# The firewall of the image, plus SSH from anywhere (it was reachable before; locking the owner
# out of their own machine is not an option).
sed -i 's|^    tcp dport { 11897, 11898, 3333, 37889 } accept$|&\n    # this machine: the owner'"'"'s SSH from anywhere, as before the install (XKR_KEEP_SSH)\n    tcp dport 22 accept|' /etc/nftables.conf
grep -q '^    tcp dport 22 accept$' /etc/nftables.conf || die "could not add the SSH rule to /etc/nftables.conf"
nft -c -f /etc/nftables.conf

step "system settings (as on the image)"
mkdir -p /etc/systemd/journald.conf.d
cat > /etc/systemd/journald.conf.d/xkr-node.conf <<'J'
[Journal]
Storage=persistent
SystemMaxUse=64M
SyncIntervalSec=5min
J
cat > /etc/apt/apt.conf.d/52xkr-node <<'A'
Unattended-Upgrade::Origins-Pattern {
  "origin=Debian,codename=${distro_codename},label=Debian";
  "origin=Debian,codename=${distro_codename}-updates";
  "origin=Debian,codename=${distro_codename}-security,label=Debian-Security";
};
Unattended-Upgrade::Automatic-Reboot "true";
Unattended-Upgrade::Automatic-Reboot-Time "04:30";
Unattended-Upgrade::MinimalSteps "true";
Unattended-Upgrade::AutoFixInterruptedDpkg "true";
APT::Periodic::Update-Package-Lists "1";
APT::Periodic::Unattended-Upgrade "1";
APT::Periodic::AutocleanInterval "7";
A
mkdir -p /etc/needrestart/conf.d
cat > /etc/needrestart/conf.d/xkr-node.conf <<'N'
$nrconf{restart} = 'a';          # restart affected services without asking
$nrconf{kernelhints} = 0;        # the kernel is updated with the image, not by apt
N
sed -i 's/^#\?publish-workstation=.*/publish-workstation=no/' /etc/avahi/avahi-daemon.conf

# ------------------------------------------------------------------ identity and settings
step "unit id, TLS certificate, settings"
install -d -m 750 -o xkr-panel -g xkr-panel "$STATE"
if [[ ! -f "$STATE/unit.json" ]]; then
  python3 -I -c 'import json,secrets,sys
a="23456789ABCDEFGHJKLMNPQRSTUVWXYZ"
json.dump({"unit":"XKR-"+"".join(secrets.choice(a) for _ in range(6))}, open(sys.argv[1],"w"))' "$STATE/unit.json"
  chmod 644 "$STATE/unit.json"
fi
H=$(hostname)
if [[ ! -f "$CONF/tls/cert.pem" ]]; then
  install -d -m 750 -o root -g xkr-panel "$CONF/tls"
  san="DNS:$H.local,DNS:$H,DNS:xkr-node.local"
  [[ -n "$PUBNAME" ]] && san+=",DNS:$PUBNAME"
  for ip in $(hostname -I); do san+=",IP:$ip"; done
  openssl req -x509 -newkey ec -pkeyopt ec_paramgen_curve:prime256v1 -nodes -days 3650 \
    -subj "/CN=$H.local/O=XKR Node" -addext "subjectAltName=$san" \
    -addext "keyUsage=digitalSignature" -addext "extendedKeyUsage=serverAuth" \
    -keyout "$CONF/tls/key.pem" -out "$CONF/tls/cert.pem" 2>/dev/null
  chown root:xkr-panel "$CONF/tls/key.pem" "$CONF/tls/cert.pem"
  chmod 640 "$CONF/tls/key.pem"; chmod 644 "$CONF/tls/cert.pem"
fi
if [[ ! -f "$STATE/settings.json" ]]; then
  # what the hand-started node ran with: a public node with the relay and p2pool
  python3 -I -c 'import json,sys
s={"mode":"public","hugin":True,"p2pool":True,"hugin_payout":sys.argv[2],"public_name":sys.argv[3]}
json.dump(s, open(sys.argv[1],"w"), indent=2)' "$STATE/settings.json" "$PAYOUT" "$PUBNAME"
  chown xkr-panel:xkr-panel "$STATE/settings.json"; chmod 640 "$STATE/settings.json"
fi
touch "$STATE/.firstboot-done"      # xkr-firstboot: only the RESET check from now on

# ------------------------------------------------------------------ the switch
cat > "$BACKUP/rollback.env" <<R
OWNER=$(printf %q "$OWNER")
OLD_DATA=$(printf %q "$OLD_DATA")
RELEASE=$(printf %q "$RELEASE")
TMUX_SESSION=$(printf %q "$TMUX_SESSION")
OLD_CMD=$(printf %q "${OLD_CMD:-./xkrd}")
R
chmod 600 "$BACKUP/rollback.env"

if [[ -n "$pid" ]]; then
  step "stopping the hand-started node (pid $pid)"
  if [[ -n "$TMUX_SESSION" ]]; then runuser -u "$OWNER" -- tmux send-keys -t "$TMUX_SESSION" C-c
  else kill -TERM "$pid"; fi
  for _ in $(seq 120); do kill -0 "$pid" 2>/dev/null || break; sleep 1; done
  kill -0 "$pid" 2>/dev/null && die "xkrd did not stop within 2 minutes; nothing was moved (stop it, then run this again)"
fi

step "moving the chain: $OLD_DATA -> $DATA"
[[ -d "$DATA" ]] && rmdir "$DATA"
mv "$OLD_DATA" "$DATA"
chown -R xkr:xkr "$DATA"; chmod 700 "$DATA"

XKR_ADMIN_UNIT=1 /usr/local/sbin/xkr-admin apply-settings

step "starting"
systemctl daemon-reload
udevadm control --reload 2>/dev/null || true
systemctl enable xkr-firstboot.service xkrd.service xkr-panel.service xkr-update.timer xkr-health.timer \
  nftables.service avahi-daemon.service unattended-upgrades.service
[[ $LED == 1 ]] && systemctl enable xkr-led.service
systemctl restart nftables.service avahi-daemon.service
systemctl start xkr-firstboot.service
systemctl start xkrd.service xkr-panel.service xkr-update.timer xkr-health.timer
[[ $LED == 1 ]] && systemctl start xkr-led.service

echo -n "waiting for xkrd "
for _ in $(seq 90); do curl -fs --max-time 2 http://127.0.0.1:11898/status >/dev/null && break; echo -n .; sleep 2; done
echo
if curl -fs --max-time 2 http://127.0.0.1:11898/status >/dev/null; then echo "xkrd answers"; else echo "xkrd does not answer yet: journalctl -u xkrd -f"; fi
systemctl is-active xkr-panel.service >/dev/null && echo "panel running" || echo "panel NOT running: journalctl -u xkr-panel"

echo
echo "Done. Panel: https://$H.local  or  https://$(hostname -I | awk '{print $1}')"
echo "TLS fingerprint (the browser warns once): $(openssl x509 -in "$CONF/tls/cert.pem" -noout -fingerprint -sha256 | cut -d= -f2)"
echo "Unit $(python3 -I -c 'import json,sys;print(json.load(open(sys.argv[1]))["unit"])' "$STATE/unit.json")"
echo "Logs: journalctl -u xkrd -f      Back to the hand-started node: sudo $0 --rollback"
