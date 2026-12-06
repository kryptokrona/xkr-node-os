#!/bin/bash
# Build an XKR Node SD-card image: base OS + xkrd + panel, with or without the chain.
#
#   sudo build/build-image.sh --board zero3|pi5 \
#        --base  Armbian_…_Orangepizero3_trixie_current_minimal.img.xz  (or raspios …lite.img.xz)
#        --xkr   xkr-1.0.0-alpha-aarch64-unknown-linux-gnu.tar.gz  --sums SHA256SUMS
#        [--snapshot snapshot/]          (from producer/make-snapshot.sh: chain.redb + snapshot.json)
#        [--bootstrap-url http://…/]    (no --snapshot: where first boot fetches the chain)
#        [--update-key update-pub.pem] [--version 2026.11.1] [--out out/]
#        [--uboot-deb uboot.deb]         (needed when boards/<board>.env pins UBOOT_DEB)
# Without --snapshot the image is small (no chain; GitHub can build it): at first boot
# xkr-bootstrap fetches the chain from --bootstrap-url or from bootstrap.txt on XKRCONF (the
# factory station), checks it, and otherwise xkrd syncs from the network.
#
# Linux only (loop devices, ext4 tools, chroot). On an x86_64 host it needs qemu-user-static
# with binfmt (apt install qemu-user-static binfmt-support); on an ARM64 host (Pi 5, GitHub's
# ubuntu-24.04-arm runner) nothing extra. Packages: parted e2fsprogs dosfstools xz-utils zstd
# util-linux curl.
#
# Card layout (MBR):
#   raspios: p1 boot FAT | p2 root ext4 (ROOT_SIZE_MB) | p3 XKRCONF FAT 64 MiB | p4 XKRDATA ext4
#   armbian: (u-boot)    | p1 root ext4 (ROOT_SIZE_MB) | p2 XKRCONF FAT 64 MiB | p3 XKRDATA ext4
# XKRDATA is /var/lib/xkr (the chain) and is last, so first boot grows it to fill the card.
# XKRCONF is the small drive a Mac/PC sees: make_cards.py writes the unit id there,
# and an owner can drop a RESET file on it.
set -euo pipefail

HERE=$(cd "$(dirname "$0")/.." && pwd)
BOARD="" BASE="" XKR="" SUMS="" SNAP="" UPKEY="" BOOTURL="" UBOOT_FILE="" OUT="$HERE/out" VERSION=$(date +%Y.%m.%d)
while [[ $# -gt 0 ]]; do
  case "$1" in
    --board) BOARD=$2; shift 2 ;;      --base) BASE=$2; shift 2 ;;
    --xkr) XKR=$2; shift 2 ;;          --sums) SUMS=$2; shift 2 ;;
    --snapshot) SNAP=$2; shift 2 ;;    --update-key) UPKEY=$2; shift 2 ;;
    --bootstrap-url) BOOTURL=$2; shift 2 ;;
    --uboot-deb) UBOOT_FILE=$2; shift 2 ;;
    --version) VERSION=$2; shift 2 ;;  --out) OUT=$2; shift 2 ;;
    *) echo "unknown option $1" >&2; exit 2 ;;
  esac
done
die() { echo "build-image: $*" >&2; exit 1; }
step() { echo; echo "== $*"; }
[[ $EUID -eq 0 ]] || die "run as root (loop devices and chroot)"
[[ -f "$HERE/boards/$BOARD.env" ]] || die "--board must be one of: $(ls "$HERE/boards" | sed 's/.env//' | tr '\n' ' ')"
[[ -f "$BASE" && -f "$XKR" && -f "$SUMS" ]] || die "--base, --xkr and --sums must be files"
[[ -z "$SNAP" || ( -f "$SNAP/chain.redb" && -f "$SNAP/snapshot.json" ) ]] || die "--snapshot must hold chain.redb and snapshot.json"
[[ -z "$BOOTURL" || "$BOOTURL" =~ ^https?:// ]] || die "--bootstrap-url must be an http(s) address"
# shellcheck source=/dev/null
. "$HERE/boards/$BOARD.env"
[[ -z "${UBOOT_DEB:-}" || -f "$UBOOT_FILE" ]] || die "boards/$BOARD.env pins a bootloader: give --uboot-deb (build/fetch-inputs.sh downloads it)"

MNT=$(mktemp -d /tmp/xkr-img.XXXXXX)
LOOP=""
cleanup() {
  set +e
  for m in dev/pts dev proc sys run var/lib/xkr boot/firmware ""; do
    mountpoint -q "$MNT/$m" && umount -l "$MNT/$m"
  done
  [[ -n "$LOOP" ]] && losetup -d "$LOOP"
  rmdir "$MNT" 2>/dev/null
}
trap cleanup EXIT

# ------------------------------------------------------------------ inputs
step "checking the xkr release"
name=$(basename "$XKR")
grep -E "  \*?$name\$" "$SUMS" > /tmp/xkr.sum || die "$name is not listed in $SUMS"
(cd "$(dirname "$XKR")" && sha256sum -c /tmp/xkr.sum) || die "checksum of $name does not match"
XKR_VER=$(echo "$name" | sed -E 's/^xkr-v?(.*)-aarch64-unknown-linux-gnu\.tar\.gz$/\1/')
[[ "$XKR_VER" != "$name" ]] || die "expected an aarch64-unknown-linux-gnu archive, got $name"

if [[ -n "$SNAP" ]]; then
  step "checking the snapshot"
  (cd "$SNAP" && sha256sum -c chain.redb.sha256) || die "chain.redb does not match chain.redb.sha256"
  SNAP_MB=$(( ($(stat -c %s "$SNAP/chain.redb") + 1048575) / 1048576 ))
  DATA_MB=$(( SNAP_MB + SNAP_MB / 25 + 768 ))   # +4 % ext4 overhead, +768 MiB to start with
  echo "snapshot $(python3 -c 'import json,sys;d=json.load(open(sys.argv[1]));print("height",d["height"],"from",d["date"])' "$SNAP/snapshot.json"), ${SNAP_MB} MiB"
else
  DATA_MB=256                                   # grows to the whole card at first boot
  echo "no snapshot: the chain comes from xkr-bootstrap (${BOOTURL:-bootstrap.txt on XKRCONF}) or the network"
fi

mkdir -p "$OUT"
IMG="$OUT/xkr-node-$BOARD-$VERSION.img"
step "unpacking $BASE"
case "$BASE" in
  *.xz)  xz -dc -T0 "$BASE" > "$IMG" ;;
  *.zst) zstd -dc "$BASE" > "$IMG" ;;
  *.gz)  gzip -dc "$BASE" > "$IMG" ;;
  *)     cp --sparse=always "$BASE" "$IMG" ;;
esac

if [[ -n "${UBOOT_DEB:-}" ]]; then
  step "bootloader: $(basename "$UBOOT_DEB")"
  echo "$UBOOT_DEB_SHA256  $UBOOT_FILE" | sha256sum -c --quiet || die "$UBOOT_FILE does not match UBOOT_DEB_SHA256"
  UB=$(mktemp -d)
  dpkg-deb -x "$UBOOT_FILE" "$UB"
  echo "$UBOOT_BIN_SHA256  $UB/$UBOOT_BIN" | sha256sum -c --quiet || die "$UBOOT_BIN in the package does not match UBOOT_BIN_SHA256"
  FIRST=$(sfdisk -J "$IMG" | python3 -c "import json,sys;print(min(p['start'] for p in json.load(sys.stdin)['partitiontable']['partitions']))")
  (( 8192 + $(stat -c %s "$UB/$UBOOT_BIN") <= FIRST * 512 )) || die "the bootloader does not fit before the first partition"
  dd if="$UB/$UBOOT_BIN" of="$IMG" bs=1024 seek=8 conv=notrunc status=none   # Allwinner: SPL at 8 KiB
  rm -rf "$UB"
fi

# ------------------------------------------------------------------ partitions
step "partitioning"
case "$BASE_KIND" in raspios) ROOTP=2 ;; armbian) ROOTP=1 ;; *) die "BASE_KIND?" ;; esac
CONFP=$((ROOTP + 1)); DATAP=$((ROOTP + 2))
ROOT_START=$(sfdisk -J "$IMG" | python3 -c "import json,sys;p=json.load(sys.stdin)['partitiontable']['partitions'];print(p[$ROOTP-1]['start'])")
ROOT_START_MB=$(( ROOT_START * 512 / 1048576 ))
ROOT_END_MB=$(( ROOT_START_MB + ROOT_SIZE_MB ))
CONF_END_MB=$(( ROOT_END_MB + 64 ))
TOTAL_MB=$(( CONF_END_MB + DATA_MB + 1 ))
truncate -s "${TOTAL_MB}M" "$IMG"
parted -s "$IMG" resizepart "$ROOTP" "${ROOT_END_MB}MiB" \
  mkpart primary fat32 "${ROOT_END_MB}MiB" "${CONF_END_MB}MiB" \
  mkpart primary ext4 "${CONF_END_MB}MiB" 100%
sfdisk -l "$IMG"

LOOP=$(losetup -Pf --show "$IMG")
udevadm settle || true
e2fsck -pf "${LOOP}p$ROOTP" || true
resize2fs "${LOOP}p$ROOTP"
mkfs.vfat -F 16 -n XKRCONF "${LOOP}p$CONFP" >/dev/null
mkfs.ext4 -q -F -L XKRDATA -m 1 -E lazy_itable_init=0,lazy_journal_init=0 "${LOOP}p$DATAP"

mount "${LOOP}p$ROOTP" "$MNT"
if [[ "$BASE_KIND" == raspios ]]; then mount "${LOOP}p1" "$MNT/boot/firmware"; fi
mkdir -p "$MNT/var/lib/xkr"
mount "${LOOP}p$DATAP" "$MNT/var/lib/xkr"

# ------------------------------------------------------------------ files
step "installing xkrd $XKR_VER"
install -d "$MNT/opt/xkr/$XKR_VER"
tar -xzf "$XKR" -C "$MNT/opt/xkr/$XKR_VER" --strip-components=1 --no-same-owner
(cd "$MNT/opt/xkr/$XKR_VER" && sha256sum -c --quiet SHA256SUMS) || die "files inside the archive do not match its SHA256SUMS"
ln -sfn "$XKR_VER" "$MNT/opt/xkr/current"
for b in xkrd xkrwallet xkr-walletd xkr-wallet-api xkr-miner; do
  [[ -x "$MNT/opt/xkr/current/$b" ]] && ln -sfn "/opt/xkr/current/$b" "$MNT/usr/local/bin/$b"
done

step "installing the node files"
# owned by root, whoever checked the repository out: sudo refuses an /etc/sudoers.d that isn't
tar -C "$HERE/rootfs" --owner=0 --group=0 --numeric-owner --mode=go-w -cf - . | tar -C "$MNT" --numeric-owner --no-overwrite-dir -xpf -
chmod 755 "$MNT"/usr/local/sbin/xkr-*
chmod 440 "$MNT/etc/sudoers.d/xkr-panel"
grep -E '^(BOARD|XKR_)[A-Z0-9_]*=' "$HERE/boards/$BOARD.env" | sed 's/[[:space:]]*#.*$//' > "$MNT/etc/xkr-node/board.env"
echo "$BOARD" > "$MNT/etc/xkr-node/board"
echo "$VERSION" > "$MNT/etc/xkr-node/image-version"
echo "$VERSION" > "$MNT/etc/xkr-node/node-version"   # node software updates (publish-node.sh) compare with this
[[ -n "$UPKEY" || ! -f "$HERE/producer/update-pub.pem" ]] || UPKEY="$HERE/producer/update-pub.pem"   # the repository's key
if [[ -n "$UPKEY" ]]; then install -m 644 "$UPKEY" "$MNT/etc/xkr-node/update-pub.pem"
else echo "WARNING: no --update-key; in-panel updates stay off on this image" >&2; fi
grep -q '/OWNER/' "$MNT/etc/xkr-node/update.conf" && echo "WARNING: UPDATE_BASE in rootfs/etc/xkr-node/update.conf is still the placeholder; nodes won't find updates" >&2
echo "xkr-node" > "$MNT/etc/hostname"
sed -i '/127.0.1.1/d' "$MNT/etc/hosts"; echo "127.0.1.1 xkr-node" >> "$MNT/etc/hosts"
grep -q XKRDATA "$MNT/etc/fstab" || echo "LABEL=XKRDATA /var/lib/xkr ext4 defaults,noatime,commit=60,x-systemd.device-timeout=30s 0 2" >> "$MNT/etc/fstab"

step "board setup ($BASE_KIND)"
case "$BASE_KIND" in
  raspios)
    CFG="$MNT/boot/firmware/config.txt"; CMD="$MNT/boot/firmware/cmdline.txt"
    if [[ "${XKR_LED_DRIVER:-spi}" == spi ]]; then grep -q '^dtparam=spi=on' "$CFG" || echo "dtparam=spi=on" >> "$CFG"; fi
    # The root partition is no longer last: no resize-root at first boot; no user wizard.
    sed -i -E 's# ?init=/usr/lib/raspberrypi-sys-mods/firstboot##; s# ?resize##' "$CMD"
    rm -f "$MNT/boot/firmware/userconf.txt" "$MNT/boot/firmware/ssh" "$MNT/boot/firmware/ssh.txt"
    ;;
  armbian)
    ENVF="$MNT/boot/armbianEnv.txt"
    if [[ -n "${XKR_ARMBIAN_OVERLAYS:-}" ]]; then
      if grep -q '^overlays=' "$ENVF"; then sed -i "s/^overlays=.*/overlays=$XKR_ARMBIAN_OVERLAYS/" "$ENVF"
      else echo "overlays=$XKR_ARMBIAN_OVERLAYS" >> "$ENVF"; fi
    fi
    # our own overlays (boards/overlays/NAME.dts), compiled here and loaded from /boot/overlay-user
    if [[ -n "${XKR_ARMBIAN_USER_OVERLAYS:-}" ]]; then
      command -v dtc >/dev/null || die "dtc is missing (apt install device-tree-compiler)"
      install -d "$MNT/boot/overlay-user"
      for o in $XKR_ARMBIAN_USER_OVERLAYS; do
        dtc -@ -q -I dts -O dtb -o "$MNT/boot/overlay-user/$o.dtbo" "$HERE/boards/overlays/$o.dts"
      done
      sed -i '/^user_overlays=/d' "$ENVF"; echo "user_overlays=$XKR_ARMBIAN_USER_OVERLAYS" >> "$ENVF"
    fi
    ;;
esac

step "configuring inside the image (chroot)"
mount -t proc proc "$MNT/proc"; mount -t sysfs sys "$MNT/sys"
mount --bind /dev "$MNT/dev"; mount --bind /dev/pts "$MNT/dev/pts"; mount -t tmpfs tmpfs "$MNT/run"
cp -L /etc/resolv.conf "$MNT/run/resolv.conf.build" 2>/dev/null || true
if [[ "$(uname -m)" != aarch64 && -x /usr/bin/qemu-aarch64-static ]]; then
  cp /usr/bin/qemu-aarch64-static "$MNT/usr/bin/"
fi
install -m 755 "$HERE/build/chroot-setup.sh" "$MNT/tmp/chroot-setup.sh"
install -m 644 "$HERE/build/pi5-led-requirements.txt" "$MNT/tmp/pi5-led-requirements.txt"
chroot "$MNT" /tmp/chroot-setup.sh "$BOARD" "$BASE_KIND"
rm -f "$MNT/tmp/chroot-setup.sh" "$MNT/tmp/pi5-led-requirements.txt" "$MNT/usr/bin/qemu-aarch64-static"

XKR_UID=$(awk -F: '$1=="xkr"{print $3}' "$MNT/etc/passwd"); XKR_GID=$(awk -F: '$1=="xkr"{print $3}' "$MNT/etc/group")
if [[ -n "$SNAP" ]]; then
  step "copying the chain snapshot (${SNAP_MB} MiB)"
  cp --sparse=always "$SNAP/chain.redb" "$MNT/var/lib/xkr/chain.redb"
  cp "$SNAP/snapshot.json" "$MNT/etc/xkr-node/snapshot.json"
  (cd "$MNT/var/lib/xkr" && sha256sum chain.redb | cut -d' ' -f1) | cmp -s - <(cut -d' ' -f1 "$SNAP/chain.redb.sha256") \
    || die "chain.redb on the image does not match the snapshot"
fi
[[ -z "$BOOTURL" ]] || sed -i "s|^BOOTSTRAP_URL=.*|BOOTSTRAP_URL=$BOOTURL|" "$MNT/etc/xkr-node/bootstrap.conf"
chown -R "$XKR_UID:$XKR_GID" "$MNT/var/lib/xkr"; chmod 700 "$MNT/var/lib/xkr"

step "finishing"
sync
cleanup; trap - EXIT
LOOP=$(losetup -Pf --show "$IMG"); e2fsck -pf "${LOOP}p$DATAP" || true; e2fsck -pf "${LOOP}p$ROOTP" || true; losetup -d "$LOOP"; LOOP=""
if command -v bmaptool >/dev/null; then bmaptool create -o "$IMG.bmap" "$IMG"; fi
sha256sum "$IMG" | sed "s#$OUT/##" > "$IMG.sha256"
ls -lh "$IMG"
echo "done: $IMG  (flash with producer/make_cards.py)"
