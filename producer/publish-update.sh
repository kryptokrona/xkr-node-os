#!/bin/bash
# Push an xkrd release to the nodes.
#
#   producer/publish-update.sh 1.0.0-alpha-2 --channel beta     # your own test node(s) first
#   producer/publish-update.sh 1.0.0-alpha-2                    # then everyone (stable)
#   producer/publish-update.sh 1.0.0-alpha-2 --dry-run          # build + sign + verify, upload nothing
#   options: --channel beta|stable (default stable)  --notes "text"  --conf producer/publish.conf
#
# 1. downloads the official aarch64 archive and SHA256SUMS from github.com/kryptokrona/xkr (tag v<version>)
# 2. checks the archive against SHA256SUMS, and the files inside against its own SHA256SUMS
# 3. signs manifest.json (url = that official download: nothing is re-hosted) with sign-release.sh
# 4. uploads manifest.json + .sig to release <channel> of UPDATE_REPO (gh CLI, logged in)
# Nodes on that channel find it within a day (xkr-update.timer) or at once with "Check now".
set -euo pipefail
HERE=$(cd "$(dirname "$0")" && pwd)
die() { echo "publish-update: $*" >&2; exit 1; }

VER="" CHANNEL=stable DRY=0 NOTES="" CONF="$HERE/publish.conf"
while [[ $# -gt 0 ]]; do
  case "$1" in
    --channel) CHANNEL=${2:-}; shift 2 ;;
    --dry-run) DRY=1; shift ;;
    --notes)   NOTES=${2:-}; shift 2 ;;
    --conf)    CONF=${2:-}; shift 2 ;;
    -h|--help) sed -n '2,15p' "$0"; exit 0 ;;
    -*) die "unknown option $1" ;;
    *) [[ -z "$VER" ]] || die "one version only"; VER=$1; shift ;;
  esac
done
VER=${VER#v}
[[ "$VER" =~ ^[0-9][0-9A-Za-z.+-]{0,39}$ ]] || die "usage: publish-update.sh <version, e.g. 1.0.0-alpha-2> [--channel beta|stable] [--dry-run]"
[[ "$CHANNEL" == beta || "$CHANNEL" == stable ]] || die "--channel is beta or stable"
# shellcheck source=/dev/null
[[ -f "$CONF" ]] && . "$CONF"
KEY=${XKR_UPDATE_KEY:-update-key.pem} PUB=${XKR_UPDATE_PUB:-update-pub.pem}
[[ -f "$KEY" ]] || die "signing key $KEY not found (producer/sign-release.sh keygen, or set XKR_UPDATE_KEY)"
[[ -f "$PUB" ]] || die "public key $PUB not found"
if (( ! DRY )); then
  [[ -n "${UPDATE_REPO:-}" && "$UPDATE_REPO" != OWNER/* ]] || die "set UPDATE_REPO in $CONF"
  command -v gh >/dev/null || die "the gh CLI is needed to upload (or use --dry-run)"
fi
sha() { { sha256sum "$1" 2>/dev/null || shasum -a 256 "$1"; } | cut -d' ' -f1; }

TAG="v$VER" NAME="xkr-v$VER-aarch64-unknown-linux-gnu.tar.gz"
BASE="https://github.com/kryptokrona/xkr/releases/download/$TAG"
WORK=$(mktemp -d); trap 'rm -rf "$WORK"' EXIT
KEY=$(cd "$(dirname "$KEY")" && pwd)/$(basename "$KEY"); PUB=$(cd "$(dirname "$PUB")" && pwd)/$(basename "$PUB")
cd "$WORK"

echo "downloading $NAME"
curl -fsSL --retry 3 -o "$NAME" "$BASE/$NAME" || die "no $NAME in release $TAG"
curl -fsSL --retry 3 -o SHA256SUMS "$BASE/SHA256SUMS" || die "release $TAG has no SHA256SUMS"
want=$(awk -v n="$NAME" '{f=$2; sub(/^\*/,"",f)} f==n {print $1}' SHA256SUMS)
[[ "$want" =~ ^[0-9a-f]{64}$ ]] || die "$NAME is not listed in SHA256SUMS"
[[ "$(sha "$NAME")" == "$want" ]] || die "$NAME does not match SHA256SUMS"
mkdir x && tar -xzf "$NAME" -C x --strip-components=1
[[ -x x/xkrd ]] || die "the archive has no xkrd"
[[ -f x/SHA256SUMS ]] || die "the archive has no internal SHA256SUMS"
(cd x && { sha256sum -c --quiet SHA256SUMS 2>/dev/null || shasum -a 256 -c --quiet SHA256SUMS; }) || die "files inside the archive do not match its SHA256SUMS"
echo "checked: archive and its contents match the release checksums"

cp "$PUB" update-pub.pem             # sign-release.sh verifies with ./update-pub.pem
XKR_UPDATE_KEY=$KEY "$HERE/sign-release.sh" sign "$NAME" "$BASE/$NAME" "$NOTES" >/dev/null
openssl pkeyutl -verify -pubin -inkey "$PUB" -rawin -in manifest.json -sigfile manifest.json.sig >/dev/null \
  || die "signature does not verify with $PUB"
# keep the node software part of the manifest already on the channel (publish-node.sh)
mkdir old
if (cd old && { gh release download "$CHANNEL" --repo "${UPDATE_REPO:-x/x}" -p 'manifest.json' -p 'manifest.json.sig' >/dev/null 2>&1 \
      || { curl -fsSL -o manifest.json "https://github.com/${UPDATE_REPO:-x/x}/releases/download/$CHANNEL/manifest.json" \
           && curl -fsSL -o manifest.json.sig "https://github.com/${UPDATE_REPO:-x/x}/releases/download/$CHANNEL/manifest.json.sig"; }; }) 2>/dev/null; then
  openssl pkeyutl -verify -pubin -inkey "$PUB" -rawin -in old/manifest.json -sigfile old/manifest.json.sig >/dev/null \
    || die "the current $CHANNEL manifest is not signed with $PUB"
  if python3 -I -c 'import json,sys; o=json.load(open(sys.argv[1])); n=o.get("node")
if not n: sys.exit(1)
m=json.load(open("manifest.json")); m["node"]=n; m["seq"]=max(m["seq"], int(o.get("seq",0))+1)
json.dump(m, open("manifest.json","w"), indent=1)' old/manifest.json; then
    XKR_UPDATE_KEY=$KEY "$HERE/sign-release.sh" sign-file manifest.json >/dev/null
    echo "kept node software $(python3 -I -c 'import json; print(json.load(open("manifest.json"))["node"]["version"])') from the current manifest"
  fi
fi
python3 -I - "$VER" <<'PY' || die "manifest check failed"
import json, sys
m = json.load(open("manifest.json"))
assert m["version"] == sys.argv[1], ("version", m["version"])        # = the image's /opt/xkr/<version>
assert m["target"] == "aarch64-unknown-linux-gnu"
assert isinstance(m["seq"], int) and m["seq"] > 1.7e9
print(json.dumps(m, indent=1))
PY

if (( DRY )); then
  mkdir -p "$HERE/../out/publish-dry-run"
  cp manifest.json manifest.json.sig "$HERE/../out/publish-dry-run/"
  echo "dry run: signed manifest in out/publish-dry-run/, nothing uploaded (channel would be $CHANNEL)"
  exit 0
fi

gh release view "$CHANNEL" --repo "$UPDATE_REPO" >/dev/null 2>&1 \
  || gh release create "$CHANNEL" --repo "$UPDATE_REPO" --title "XKR Node updates: $CHANNEL" \
       --notes "Signed xkrd update manifest for nodes on the $CHANNEL channel." \
       $([[ "$CHANNEL" == beta ]] && echo --prerelease)
gh release upload "$CHANNEL" manifest.json manifest.json.sig --clobber --repo "$UPDATE_REPO"
echo "published xkrd $VER to $CHANNEL: https://github.com/$UPDATE_REPO/releases/download/$CHANNEL/manifest.json"
