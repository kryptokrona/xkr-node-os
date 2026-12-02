#!/bin/bash
# Make the bundle tools/install-existing.sh runs from: rootfs/ (with the built panel) + the script.
#   tools/make-install-bundle.sh [out.tar.gz]      (default: out/xkr-node-install.tar.gz)
# XKR_NODE_VERSION=1.2.0 sets the node software version it installs (default: local-<date>).
set -euo pipefail
HERE=$(cd "$(dirname "$0")/.." && pwd)
OUT=${1:-$HERE/out/xkr-node-install.tar.gz}
[[ -f "$HERE/rootfs/usr/local/lib/xkr-node/panel/static/index.html" ]] || { echo "build the panel first (panel-ui: npm run build)" >&2; exit 1; }
TMP=$(mktemp -d); trap 'rm -rf "$TMP"' EXIT
mkdir -p "$TMP/xkr-node-install" "$(dirname "$OUT")"
cp -R "$HERE/rootfs" "$TMP/xkr-node-install/rootfs"
echo "${XKR_NODE_VERSION:-local-$(date +%Y.%m.%d)}" > "$TMP/xkr-node-install/VERSION"
[[ -f "$HERE/producer/update-pub.pem" ]] && install -m 644 "$HERE/producer/update-pub.pem" "$TMP/xkr-node-install/update-pub.pem"
install -m 755 "$HERE/tools/install-existing.sh" "$TMP/xkr-node-install/install-existing.sh"
find "$TMP" \( -name '._*' -o -name .DS_Store \) -delete
COPYFILE_DISABLE=1 tar --no-xattrs --no-mac-metadata --uid 0 --gid 0 -C "$TMP" -czf "$OUT" xkr-node-install
echo "$OUT ($(du -h "$OUT" | cut -f1))"
