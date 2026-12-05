#!/bin/bash
# Download what build-image.sh needs: the pinned base image of a board and an xkr release.
#   build/fetch-inputs.sh zero3 1.0.0-alpha in/    -> in/base.img.xz, in/xkr-v…tar.gz, in/SHA256SUMS
#   (and in/uboot.deb when the board pins its own bootloader: UBOOT_DEB)
set -euo pipefail
HERE=$(cd "$(dirname "$0")/.." && pwd)
BOARD=$1 XKR=$2 OUT=$3
# shellcheck source=/dev/null
. "$HERE/boards/$BOARD.env"
[[ -n "${BASE_IMAGE:-}" && -n "${BASE_SHA256:-}" ]] || { echo "boards/$BOARD.env has no BASE_IMAGE/BASE_SHA256" >&2; exit 1; }
mkdir -p "$OUT"; cd "$OUT"
curl -fL --retry 5 --retry-all-errors -sS -o base.img.xz "$BASE_IMAGE"
echo "$BASE_SHA256  base.img.xz" | sha256sum -c
if [[ -n "${UBOOT_DEB:-}" ]]; then
  curl -fL --retry 5 --retry-all-errors -sS -o uboot.deb "$UBOOT_DEB"
  echo "$UBOOT_DEB_SHA256  uboot.deb" | sha256sum -c
fi
R=https://github.com/kryptokrona/xkr/releases/download/v$XKR
curl -fLO --retry 5 --retry-all-errors -sS "$R/SHA256SUMS"
curl -fLO --retry 5 --retry-all-errors -sS "$R/xkr-v$XKR-aarch64-unknown-linux-gnu.tar.gz"
ls -lh
