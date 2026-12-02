#!/bin/bash
# Pack the node software (rootfs/: panel, scripts, services) as an update package.
#   tools/make-node-update.sh <version> [out.tar.gz]   (default: out/xkr-node-<version>.tar.gz)
# Usually called by producer/publish-node.sh. The package holds xkr-node-update/VERSION and
# xkr-node-update/rootfs/ minus what each node keeps as its own (update.conf, bootstrap.conf).
set -euo pipefail
HERE=$(cd "$(dirname "$0")/.." && pwd)
VER=${1:-}
[[ "$VER" =~ ^[0-9A-Za-z.+-]{1,40}$ ]] || { echo "usage: make-node-update.sh <version> [out.tar.gz]" >&2; exit 2; }
OUT=${2:-$HERE/out/xkr-node-$VER.tar.gz}
[[ -f "$HERE/rootfs/usr/local/lib/xkr-node/panel/static/index.html" ]] || { echo "build the panel first (panel-ui: npm run build)" >&2; exit 1; }
TMP=$(mktemp -d); trap 'rm -rf "$TMP"' EXIT
mkdir -p "$TMP/xkr-node-update" "$(dirname "$OUT")"
cp -R "$HERE/rootfs" "$TMP/xkr-node-update/rootfs"
echo "$VER" > "$TMP/xkr-node-update/VERSION"
rm -f "$TMP/xkr-node-update/rootfs/etc/xkr-node/update.conf" "$TMP/xkr-node-update/rootfs/etc/xkr-node/bootstrap.conf"
find "$TMP" \( -name '._*' -o -name .DS_Store \) -delete
COPYFILE_DISABLE=1 tar --no-xattrs --no-mac-metadata --uid 0 --gid 0 -C "$TMP" -czf "$OUT" xkr-node-update 2>/dev/null \
  || tar --owner=0 --group=0 -C "$TMP" -czf "$OUT" xkr-node-update   # GNU tar
echo "$OUT"
