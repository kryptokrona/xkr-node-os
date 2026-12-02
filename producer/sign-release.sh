#!/bin/bash
# Sign an xkrd update for the nodes. Usually called by producer/publish-update.sh.
#
#   producer/sign-release.sh keygen                      # once: update-key.pem (keep offline!) + update-pub.pem
#   producer/sign-release.sh sign xkr-v1.0.1-aarch64-unknown-linux-gnu.tar.gz \
#        https://github.com/kryptokrona/xkr/releases/download/v1.0.1/xkr-v1.0.1-aarch64-unknown-linux-gnu.tar.gz [notes]
#   producer/sign-release.sh sign-file manifest.json     # sign a manifest as it is (publish-node.sh)
#
# `sign` writes manifest.json + manifest.json.sig. "seq" is the signing time: nodes refuse a
# manifest with a lower seq than one they have seen, so an old manifest can't be replayed to
# downgrade them. Upload both files next to each other (publish-update.sh does). Nodes check the Ed25519 signature with
# update-pub.pem (copied into the image by build-image.sh --update-key) and the archive's
# SHA-256 before installing, and roll back if the new xkrd does not start.
set -euo pipefail
KEY=${XKR_UPDATE_KEY:-update-key.pem}
case "${1:-}" in
  keygen)
    [[ -e "$KEY" ]] && { echo "$KEY exists" >&2; exit 1; }
    (umask 077; openssl genpkey -algorithm ed25519 -out "$KEY")
    openssl pkey -in "$KEY" -pubout -out update-pub.pem
    echo "made $KEY (private: keep it off the build machine) and update-pub.pem (goes in the image)"
    ;;
  sign)
    tgz=$2 url=$3 notes=${4:-}
    name=$(basename "$tgz")
    ver=$(echo "$name" | sed -E 's/^xkr-v?(.*)-aarch64-unknown-linux-gnu\.tar\.gz$/\1/')
    sum=$({ sha256sum "$tgz" 2>/dev/null || shasum -a 256 "$tgz"; } | cut -d' ' -f1)
    seq=$(date +%s)
    python3 -c 'import json,sys; print(json.dumps({"version":sys.argv[1],"target":"aarch64-unknown-linux-gnu","url":sys.argv[2],"sha256":sys.argv[3],"seq":int(sys.argv[5]),"notes":sys.argv[4]}, indent=1))' \
      "$ver" "$url" "$sum" "$notes" "$seq" > manifest.json
    openssl pkeyutl -sign -inkey "$KEY" -rawin -in manifest.json -out manifest.json.sig
    openssl pkeyutl -verify -pubin -inkey update-pub.pem -rawin -in manifest.json -sigfile manifest.json.sig
    cat manifest.json
    ;;
  sign-file)
    m=${2:?manifest file}
    openssl pkeyutl -sign -inkey "$KEY" -rawin -in "$m" -out "$m.sig"
    openssl pkeyutl -verify -pubin -inkey update-pub.pem -rawin -in "$m" -sigfile "$m.sig"
    ;;
  *) sed -n '2,13p' "$0"; exit 2 ;;
esac
