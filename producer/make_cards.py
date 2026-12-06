#!/usr/bin/env python3
"""Flash XKR Node cards: write the image, then give each card its own unit id and box card.

  python3 producer/make_cards.py --board zero3 --factory-test http://10.0.0.2:8100
  python3 producer/make_cards.py --board zero3 --disk disk4 --disk disk5 --verify
  python3 producer/make_cards.py --board zero3 --image out/xkr-node-zero3-2026.11.27.img

Without --image it uses the newest image published on GitHub: downloaded once, checked, and kept in
~/.xkr-station/images until a newer one is out. Without internet it uses the one it has.

--factory-test puts FACTORY_TEST on each card: it boots into the burn-in test, fetches the chain
from that station (producer/station.py) and reports there. After a pass the node removes the
file itself, so the same card goes in the box.

macOS (diskutil + dd to /dev/rdiskN) or Linux (lsblk + dd). Asks for sudo for the raw writes.
Several --disk at once are written in parallel (a USB hub with several readers); the unit
ids are then added one card at a time.

Safety: only external, removable disks between 28 and 140 GB are accepted, and you type the
disk names back before anything is written.
"""

import argparse
import hashlib
import json
import lzma
import os
import platform
import plistlib
import re
import subprocess
import sys
import threading
import time
import urllib.request
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import unit_card  # noqa: E402

MAC = platform.system() == "Darwin"
MIN_GB, MAX_GB = 28, 140
RELEASES = os.environ.get("XKR_RELEASES", "https://api.github.com/repos/kryptokrona/xkr-node-os/releases?per_page=100")
IMAGES = Path(os.environ.get("XKR_IMAGES", Path.home() / ".xkr-station" / "images"))   # not in a synced folder


def run(cmd, **kw):
    return subprocess.run(cmd, check=True, text=True, capture_output=True, **kw).stdout


# ---------------------------------------------------------------- disks
def candidate_disks():
    """[(name, size_bytes, description)] of external removable disks."""
    out = []
    if MAC:
        pl = plistlib.loads(run(["diskutil", "list", "-plist", "external", "physical"]).encode())
        for d in pl.get("WholeDisks", []):
            info = plistlib.loads(run(["diskutil", "info", "-plist", d]).encode())
            if info.get("Internal") or not (info.get("RemovableMedia") or info.get("Ejectable")):
                continue
            out.append((d, info.get("TotalSize", info.get("Size", 0)),
                        f'{info.get("MediaName", "")} {info.get("BusProtocol", "")}'.strip()))
    else:
        j = json.loads(run(["lsblk", "-J", "-b", "-d", "-o", "NAME,SIZE,RM,TRAN,TYPE,MODEL"]))
        for d in j["blockdevices"]:
            if d["type"] == "disk" and (d["rm"] or d["tran"] in ("usb", "mmc")):
                out.append((d["name"], int(d["size"]), f'{d.get("model") or ""} {d.get("tran") or ""}'.strip()))
    return [d for d in out if MIN_GB * 1e9 <= d[1] <= MAX_GB * 1e9]


def raw_path(name):
    return f"/dev/r{name}" if MAC else f"/dev/{name}"


def unmount(name):
    if MAC:
        subprocess.run(["diskutil", "unmountDisk", f"/dev/{name}"], check=True, capture_output=True)
    else:
        for line in run(["lsblk", "-ln", "-o", "NAME,MOUNTPOINT", f"/dev/{name}"]).splitlines():
            parts = line.split()
            if len(parts) == 2:
                subprocess.run(["sudo", "umount", f"/dev/{parts[0]}"], check=False)


def flash(name, image, results):
    t0 = time.time()
    try:
        unmount(name)
        bs = "4m" if MAC else "4M"
        cmd = ["sudo", "dd", f"if={image}", f"of={raw_path(name)}", f"bs={bs}", "status=progress"]
        if not MAC:
            cmd += ["oflag=direct", "conv=fsync"]
        print(f"[{name}] writing {image.name} …", flush=True)
        subprocess.run(cmd, check=True)
        subprocess.run(["sync"], check=False)
        results[name] = ("ok", time.time() - t0)
    except subprocess.CalledProcessError as e:
        results[name] = (f"write failed ({e.returncode})", time.time() - t0)


def fat_ranges(image):
    """Byte ranges of the image's FAT partitions (XKRCONF), from its MBR."""
    with image.open("rb") as f:
        mbr = f.read(512)
    out = []
    for i in range(4):
        e = mbr[446 + 16 * i: 462 + 16 * i]
        start, count = int.from_bytes(e[8:12], "little"), int.from_bytes(e[12:16], "little")
        if e[4] in (0x01, 0x04, 0x06, 0x0B, 0x0C, 0x0E) and count:
            out.append((start * 512, (start + count) * 512))
    return out


def verify(name, image):
    """Read the card back over the image's length and compare it (catches fake cards).
    The FAT partition (XKRCONF) is left out: macOS mounts it as soon as dd is done and writes
    its own files there, and the unit id goes on it next anyway."""
    size, skip = image.stat().st_size, fat_ranges(image)
    unmount(name)
    p = subprocess.Popen(["sudo", "dd", f"if={raw_path(name)}", f"bs={'4m' if MAC else '4M'}",
                          f"count={(size + (4 << 20) - 1) // (4 << 20)}"], stdout=subprocess.PIPE)
    pos, ok = 0, True
    with image.open("rb") as f:
        while pos < size:
            want = min(8 << 20, size - pos)
            a, b = f.read(want), p.stdout.read(want)
            while len(b) < len(a):                      # pipes hand out partial reads
                more = p.stdout.read(len(a) - len(b))
                if not more:
                    break
                b += more
            if len(b) < len(a):
                ok = False
                break
            if a != b:
                a, b = bytearray(a), bytearray(b)
                for lo, hi in skip:                     # blank the FAT partition in both
                    lo, hi = max(lo, pos) - pos, min(hi, pos + want) - pos
                    if lo < hi:
                        a[lo:hi] = b[lo:hi] = bytes(hi - lo)
                if a != b:
                    ok = False
                    break
            pos += want
    p.stdout.close()
    p.kill() if not ok else None
    p.wait()
    return ok


def mount_conf(name):
    """Mount the card's XKRCONF partition and return (mountpoint, cleanup)."""
    if MAC:
        for _ in range(20):  # macOS re-reads the partition table after dd; give it a moment
            subprocess.run(["diskutil", "mountDisk", f"/dev/{name}"], capture_output=True)
            pl = plistlib.loads(run(["diskutil", "list", "-plist", f"/dev/{name}"]).encode())
            for disk in pl.get("AllDisksAndPartitions", []):
                for part in disk.get("Partitions", []):
                    if part.get("VolumeName") == "XKRCONF" and part.get("MountPoint"):
                        return part["MountPoint"], lambda: subprocess.run(
                            ["diskutil", "eject", f"/dev/{name}"], capture_output=True)
            time.sleep(1.5)
        raise RuntimeError("XKRCONF partition did not mount")
    subprocess.run(["sudo", "partprobe", f"/dev/{name}"], check=False)
    time.sleep(1)
    dev = None
    for line in run(["lsblk", "-ln", "-o", "NAME,LABEL", f"/dev/{name}"]).splitlines():
        parts = line.split()
        if len(parts) == 2 and parts[1] == "XKRCONF":
            dev = f"/dev/{parts[0]}"
    if not dev:
        raise RuntimeError("no XKRCONF partition on the card")
    mnt = f"/tmp/xkrconf-{name}"
    os.makedirs(mnt, exist_ok=True)
    subprocess.run(["sudo", "mount", "-o", f"uid={os.getuid()},gid={os.getgid()}", dev, mnt], check=True)
    return mnt, lambda: (subprocess.run(["sudo", "umount", mnt]), subprocess.run(["sudo", "eject", f"/dev/{name}"]))


def write_factory_test(conf_dir, station, burn_minutes, temp_max=None):
    """FACTORY_TEST on XKRCONF (see rootfs/usr/local/sbin/xkr-factory-test)."""
    tmp = Path(conf_dir) / "FACTORY_TEST.tmp"
    tmp.write_text(f"STATION={station}\r\nBURN_MINUTES={int(burn_minutes)}\r\n"
                   + (f"TEMP_MAX={int(temp_max)}\r\n" if temp_max else ""))
    os.replace(tmp, Path(conf_dir) / "FACTORY_TEST")


# ---------------------------------------------------------------- the newest published image
def latest_image(board):
    have = sorted(IMAGES.glob(f"xkr-node-{board}-*.img"), key=lambda p: p.stat().st_mtime)
    try:
        with urllib.request.urlopen(RELEASES, timeout=20) as r:
            releases = json.load(r)
        files = next(({x["name"]: x["browser_download_url"] for x in rel["assets"]}
                      for rel in sorted(releases, key=lambda rel: rel["published_at"] or "", reverse=True)
                      if rel["tag_name"].startswith("image-") and not rel["prerelease"] and not rel["draft"]
                      and any(x["name"].startswith(f"xkr-node-{board}-") for x in rel["assets"])), {})
        name = next((n for n in files if re.fullmatch(rf"xkr-node-{board}-[0-9A-Za-z.]+\.img\.xz", n)), None)
        if not name:
            sys.exit(f"no image for {board} is published yet: run the Image workflow on GitHub with publish, or use --image")
        image = IMAGES / name[:-3]
        if image.exists():
            print(f"image: {image.name} (the newest, already here)")
            return image
        with urllib.request.urlopen(files[name + ".sha256"], timeout=20) as r:
            want = r.read(200).decode().split()[0]
        fetch_image(files[name], want, image)
    except (OSError, KeyError, ValueError, EOFError, lzma.LZMAError) as e:
        if not have:
            sys.exit(f"could not get the image: {e}")
        print(f"WARNING: could not get the newest image ({e}); using {have[-1].name}")
        return have[-1]
    for old in have:
        old.unlink()
    return image


def fetch_image(url, want, image):
    """Download and unpack in one go. It gets its real name only if the checksum is right."""
    IMAGES.mkdir(parents=True, exist_ok=True)
    part, sha, xz, got = image.with_suffix(".part"), hashlib.sha256(), lzma.LZMADecompressor(), 0
    try:
        with urllib.request.urlopen(url, timeout=60) as r, part.open("wb") as f:
            total = int(r.headers.get("Content-Length") or 0)
            while block := r.read(1 << 20):
                sha.update(block)
                got += len(block)
                data = xz.decompress(block)
                for i in range(0, len(data), 1 << 16):
                    piece = data[i:i + (1 << 16)]
                    f.write(piece) if piece.strip(b"\0") else f.seek(len(piece), 1)      # empty parts take no space
                print(f"\rdownloading {image.name}: {got >> 20} of {total >> 20} MB ", end="", flush=True)
            f.truncate(f.tell())
        print()
        if sha.hexdigest() != want or not xz.eof:
            raise ValueError("the download is damaged: its checksum is wrong")
        os.replace(part, image)
    finally:
        part.unlink(missing_ok=True)


# ---------------------------------------------------------------- main
def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--image", type=Path, help="an image file; without it: the newest published one")
    ap.add_argument("--board", required=True, choices=["pi5", "zero3"])
    ap.add_argument("--disk", action="append", default=[], help="disk4 (macOS) / sdb (Linux); repeatable")
    ap.add_argument("--verify", action="store_true", help="read every card back and compare (doubles the time)")
    ap.add_argument("--out", type=Path, default=HERE.parent / "production")
    ap.add_argument("--factory-test", metavar="STATION_URL",
                    help="burn-in test on first boot against this station, e.g. http://10.0.0.2:8100")
    ap.add_argument("--burn-minutes", type=int, default=60, help="with --factory-test")
    ap.add_argument("--temp-max", type=int, help="with --factory-test: hottest allowed °C (the test's default is 85)")
    a = ap.parse_args()
    if a.factory_test and not re.fullmatch(r"https?://[][A-Za-z0-9._:-]+/?", a.factory_test):
        sys.exit(f"--factory-test needs the station's address, like http://10.0.0.2:8100 (got {a.factory_test})")

    image = (a.image or latest_image(a.board)).resolve()
    if not image.is_file():
        sys.exit(f"no image at {image}")
    sumfile = Path(str(image) + ".sha256")
    image_version = image.stem.rsplit("-", 1)[-1]
    if sumfile.exists():
        print("image checksum on file; build-image.sh made it (not re-hashing)")

    disks = {d[0]: d for d in candidate_disks()}
    if not disks:
        sys.exit(f"no removable card between {MIN_GB} and {MAX_GB} GB found")
    chosen = a.disk or []
    if not chosen:
        print("Cards found:")
        for n, size, desc in disks.values():
            print(f"  {n:8} {size / 1e9:6.1f} GB  {desc}")
        chosen = input("Disk(s) to write, separated by spaces: ").split()
    for n in chosen:
        if n not in disks:
            sys.exit(f"{n} is not one of the removable cards listed: {', '.join(disks)}")
        if disks[n][1] < image.stat().st_size:
            sys.exit(f"{n} ({disks[n][1] / 1e9:.1f} GB) is smaller than the image")
    print(f"\nThis ERASES {', '.join(chosen)} and writes {image.name} ({image.stat().st_size / 1e9:.1f} GB).")
    if input(f"Type the disk name(s) again to go on [{' '.join(chosen)}]: ").split() != chosen:
        sys.exit("not confirmed, nothing written")
    subprocess.run(["sudo", "-v"], check=True)  # ask for the password once, up front

    results = {}
    threads = [threading.Thread(target=flash, args=(n, image, results)) for n in chosen]
    for t in threads:
        t.start()
    for t in threads:
        t.join()

    print()
    for n in chosen:
        status, secs = results[n]
        if status != "ok":
            print(f"[{n}] {status}")
            continue
        if a.verify:
            print(f"[{n}] verifying …", flush=True)
            if not verify(n, image):
                print(f"[{n}] VERIFY FAILED: do not use this card (fake capacity or bad card)")
                continue
        try:
            mnt, done = mount_conf(n)
            unit, card = unit_card.make(mnt, a.board, image_version, a.out)
            if a.factory_test:
                write_factory_test(mnt, a.factory_test.rstrip("/"), a.burn_minutes, a.temp_max)
            subprocess.run(["sync"])
            done()
            print(f"[{n}] {unit}  ({secs / 60:.1f} min)  box card {card}"
                  + ("  [factory test]" if a.factory_test else ""))
            if MAC and not a.factory_test:      # else the station prints it once the unit has passed
                subprocess.run(["open", str(card)])
        except Exception as e:  # noqa: BLE001
            print(f"[{n}] written, but the unit id failed: {e}. Run unit_card.py on its XKRCONF drive.")
    print(f"\ncards and units.csv are in {a.out}")


if __name__ == "__main__":
    main()
