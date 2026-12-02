#!/bin/bash
# Push a node software update (panel, scripts, services) to the nodes.
#
#   producer/publish-node.sh 1.2.0 --channel beta     # your own test node(s) first
#   producer/publish-node.sh 1.2.0                    # then everyone (stable)
#   producer/publish-node.sh 1.2.0 --dry-run          # build + sign + verify, upload nothing
#   options: --channel beta|stable (default stable)  --notes "text"  --conf producer/publish.conf
#            --from DIR   take the current manifest.json(+.sig) from DIR instead of the release
#
# 1. builds the panel and packs rootfs/ (tools/make-node-update.sh)
# 2. fetches the channel's current manifest and checks its signature: the node part is added to
#    it, the xkrd part is kept as it is (publish-update.sh keeps the node part the same way)
# 3. signs it with a new seq and uploads xkr-node-<version>.tar.gz + manifest.json(.sig) to the
#    <channel> release of UPDATE_REPO. Nodes take it nightly (if they install updates by
#    themselves) or from System > Install; a node goes back to the old files if the panel or
#    xkrd does not come up afterwards.
# The release must be public: the nodes download without logging in.
set -euo pipefail
HERE=$(cd "$(dirname "$0")" && pwd) ROOT=$(cd "$(dirname "$0")/.." && pwd)
die() { echo "publish-node: $*" >&2; exit 1; }

VER="" CHANNEL=stable DRY=0 NOTES="" CONF="$HERE/publish.conf" FROM=""
while [[ $# -gt 0 ]]; do
  case "$1" in
    --channel) CHANNEL=${2:-}; shift 2 ;;
    --dry-run) DRY=1; shift ;;
    --notes)   NOTES=${2:-}; shift 2 ;;
    --conf)    CONF=${2:-}; shift 2 ;;
    --from)    FROM=${2:-}; shift 2 ;;
    -h|--help) sed -n '2,18p' "$0"; exit 0 ;;
    -*) die "unknown option $1" ;;
    *) [[ -z "$VER" ]] || die "one version only"; VER=$1; shift ;;
  esac
done
[[ "$VER" =~ ^[0-9][0-9A-Za-z.+-]{0,39}$ ]] || die "usage: publish-node.sh <version, e.g. 1.2.0> [--channel beta|stable] [--dry-run]"
[[ "$CHANNEL" == beta || "$CHANNEL" == stable ]] || die "--channel is beta or stable"
# shellcheck source=/dev/null
[[ -f "$CONF" ]] && . "$CONF"
KEY=${XKR_UPDATE_KEY:-update-key.pem} PUB=${XKR_UPDATE_PUB:-update-pub.pem}
[[ -f "$KEY" ]] || die "signing key $KEY not found (producer/sign-release.sh keygen, or set XKR_UPDATE_KEY)"
[[ -f "$PUB" ]] || die "public key $PUB not found"
[[ -n "${UPDATE_REPO:-}" && "$UPDATE_REPO" != OWNER/* ]] || { (( DRY )) && UPDATE_REPO=OWNER/xkr-node-updates || die "set UPDATE_REPO in $CONF"; }
(( DRY )) || command -v gh >/dev/null || die "the gh CLI is needed to upload (or use --dry-run)"
KEY=$(cd "$(dirname "$KEY")" && pwd)/$(basename "$KEY"); PUB=$(cd "$(dirname "$PUB")" && pwd)/$(basename "$PUB")
[[ -z "$FROM" ]] || FROM=$(cd "$FROM" && pwd)
sha() { { sha256sum "$1" 2>/dev/null || shasum -a 256 "$1"; } | cut -d' ' -f1; }

# 1. the package
if [[ -d "$ROOT/panel-ui/node_modules" ]]; then
  (cd "$ROOT/panel-ui" && npm run build >/dev/null) || die "panel build failed"
else
  echo "note: panel-ui has no node_modules, using the panel already built in rootfs/"
fi
WORK=$(mktemp -d); trap 'rm -rf "$WORK"' EXIT
NAME="xkr-node-$VER.tar.gz"
"$ROOT/tools/make-node-update.sh" "$VER" "$WORK/$NAME" >/dev/null
cd "$WORK"
mkdir check && tar -xzf "$NAME" -C check
[[ "$(cat check/xkr-node-update/VERSION)" == "$VER" ]] || die "package VERSION mismatch"
for f in check/xkr-node-update/rootfs/usr/local/sbin/xkr-*; do
  if head -1 "$f" | grep -q python; then python3 -I -c 'import sys; compile(open(sys.argv[1]).read(), sys.argv[1], "exec")' "$f"
  else bash -n "$f"; fi || die "$(basename "$f") does not parse"
done
find check -name '*.py' -print0 | xargs -0 -n1 python3 -I -c 'import sys; compile(open(sys.argv[1]).read(), sys.argv[1], "exec")' || die "python does not parse"
echo "package: $NAME ($(du -h "$NAME" | cut -f1)), $(find check/xkr-node-update/rootfs -type f | wc -l | tr -d ' ') files"

# 2. the current manifest of the channel
if [[ -n "$FROM" ]]; then cp "$FROM/manifest.json" "$FROM/manifest.json.sig" .
elif command -v gh >/dev/null && gh release download "$CHANNEL" --repo "$UPDATE_REPO" -p 'manifest.json' -p 'manifest.json.sig' >/dev/null 2>&1; then :
else curl -fsSL -o manifest.json "https://github.com/$UPDATE_REPO/releases/download/$CHANNEL/manifest.json" \
     && curl -fsSL -o manifest.json.sig "https://github.com/$UPDATE_REPO/releases/download/$CHANNEL/manifest.json.sig" \
     || die "no manifest on $CHANNEL yet: publish an xkrd release first (publish-update.sh), or use --from"
fi
openssl pkeyutl -verify -pubin -inkey "$PUB" -rawin -in manifest.json -sigfile manifest.json.sig >/dev/null \
  || die "the current $CHANNEL manifest is not signed with $PUB"

URL="https://github.com/$UPDATE_REPO/releases/download/$CHANNEL/$NAME"
python3 -I - "$VER" "$URL" "$(sha "$NAME")" "$NOTES" <<'PY' || die "could not update the manifest"
import json, sys, time
ver, url, sha, notes = sys.argv[1:]
m = json.load(open("manifest.json"))
assert m.get("target") == "aarch64-unknown-linux-gnu" and m.get("version"), "the manifest has no xkrd part"
m["node"] = {"version": ver, "url": url, "sha256": sha, "notes": notes}
m["seq"] = max(int(time.time()), int(m.get("seq", 0)) + 1)     # nodes refuse a lower seq
json.dump(m, open("manifest.json", "w"), indent=1)
print(json.dumps(m, indent=1))
PY

# 3. sign, check, upload
cp "$PUB" update-pub.pem
XKR_UPDATE_KEY=$KEY "$HERE/sign-release.sh" sign-file manifest.json >/dev/null || die "signing failed"
if (( DRY )); then
  mkdir -p "$ROOT/out/publish-dry-run"
  cp "$NAME" manifest.json manifest.json.sig "$ROOT/out/publish-dry-run/"
  echo "dry run: package + signed manifest in out/publish-dry-run/, nothing uploaded (channel would be $CHANNEL)"
  exit 0
fi
gh release view "$CHANNEL" --repo "$UPDATE_REPO" >/dev/null 2>&1 \
  || gh release create "$CHANNEL" --repo "$UPDATE_REPO" --title "XKR Node updates: $CHANNEL" \
       --notes "Signed update manifest and packages for nodes on the $CHANNEL channel." \
       $([[ "$CHANNEL" == beta ]] && echo --prerelease)
gh release upload "$CHANNEL" "$NAME" --clobber --repo "$UPDATE_REPO"       # the package before the manifest that names it
gh release upload "$CHANNEL" manifest.json manifest.json.sig --clobber --repo "$UPDATE_REPO"
echo "published node software $VER to $CHANNEL"
