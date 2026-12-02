#!/usr/bin/env python3
"""Give one SD card its unit id: unit.json on the card's XKRCONF partition, plus a paper card for the box.

  python3 producer/unit_card.py --conf /Volumes/XKRCONF --board zero3 --image 2026.11.27
  python3 producer/unit_card.py --sample --board zero3      # preview a card, touches no SD card

Writes:
  <conf>/unit.json        the unit id (XKR-XXXXXX), shown in the panel
  <conf>/README.txt       panel address, browser warning, how to reset the password
  cards/<unit>.svg        A6 card (105 x 148 mm) for the box: setup steps, QR + address of the panel,
                          password reset, power and care, CE + WEEE marks, maker and radio details
                          (https://xkr-pya3vn.local: the node names itself after its unit id)
  units.csv               unit, date, board, image

Print the card at 100 % (no "fit to page") on A6, or on A4 and cut it out along the thin frame.
The maker details come from producer/card.conf (see card.conf for the keys). Unset keys print as
[SET KEY IN card.conf], so an unfinished card can't go out by mistake.

There is no setup code: the owner chooses the panel password on first visit.
"""

import argparse
import csv
import datetime
import html
import json
import os
import re
import secrets
import shutil
import subprocess
import sys
from pathlib import Path

ALPHABET = "0123456789ABCDEFGHJKMNPQRSTVWXYZ"  # Crockford: no I, L, O, U
HERE = Path(__file__).resolve().parent
ASSETS = HERE / "assets"
CONF_FILE = HERE / "card.conf"

W, H = 105.0, 148.0  # A6, mm
M = 8.0               # margin
SANS = "Helvetica, Arial, sans-serif"
MONO = "Menlo, Consolas, monospace"

BOARDS = {
    "zero3": {"name": "XKR Node Nano", "board": "Orange Pi Zero 3", "power": "USB-C, 5 V, at least 3 A",
              "radio_key": "RADIO_ZERO3"},
    "pi5": {"name": "XKR Node Mini", "board": "Raspberry Pi 5", "power": "USB-C, 5.1 V, 5 A (27 W)",
            "radio_key": "RADIO_PI5"},
}
CONF_KEYS = ["MAKER_NAME", "MAKER_ADDRESS", "MAKER_CONTACT", "DOC_URL", "SOURCE_URL",
             "RADIO_ZERO3", "RADIO_PI5"]


def rand32(n):
    return "".join(secrets.choice(ALPHABET) for _ in range(n))


def hostname(unit):
    """The node names itself after its unit id on first boot (xkr-firstboot): XKR-PYA3VN -> xkr-pya3vn."""
    return unit.lower()


def load_conf():
    conf = {}
    if CONF_FILE.exists():
        for line in CONF_FILE.read_text().splitlines():
            line = line.strip()
            if line and not line.startswith("#") and "=" in line:
                k, v = line.split("=", 1)
                conf[k.strip()] = v.strip().strip('"')
    missing = [k for k in CONF_KEYS if not conf.get(k)]
    for k in missing:
        conf[k] = f"[SET {k} IN card.conf]"
    if missing:
        print(f"warning: card.conf is missing {', '.join(missing)}; the card says so in capitals",
              file=sys.stderr)
    return conf


def make(conf_dir, board, image, out_dir):
    unit = "XKR-" + rand32(6)
    conf = Path(conf_dir)
    tmp = conf / "unit.json.tmp"
    tmp.write_text(json.dumps({"unit": unit}))
    os.replace(tmp, conf / "unit.json")
    (conf / "README.txt").write_text(
        "XKR Node configuration drive.\r\n\r\n"
        "Forgot the panel password? Create an empty file named RESET here, put the card back\r\n"
        "and power on. The password and settings are removed (the blockchain stays) and the\r\n"
        "panel asks for a new password.\r\n\r\n"
        "The panel is at https://" + hostname(unit) + ".local (also on the card in the box). The\r\n"
        "browser warns about its certificate the first time: that is expected, the certificate was\r\n"
        "made by this node itself. Choose to continue.\r\n\r\n"
        "Do not edit unit.json.\r\n")

    card = write_card(unit, board, out_dir)

    log = Path(out_dir) / "units.csv"
    new = not log.exists()
    with log.open("a", newline="") as f:
        w = csv.writer(f)
        if new:
            w.writerow(["unit", "made", "board", "image"])
        w.writerow([unit, datetime.datetime.now().isoformat(timespec="seconds"), board, image])
    return unit, card


def write_card(unit, board, out_dir):
    cards = Path(out_dir) / "cards"
    cards.mkdir(parents=True, exist_ok=True)
    path = cards / f"{unit}.svg"
    path.write_text(card_svg(unit, f"https://{hostname(unit)}.local/", board, load_conf()))
    return path


# ---------------------------------------------------------------- drawing helpers
def qr_paths(text):
    """QR as SVG <path> data via qrencode (brew install qrencode / apt install qrencode)."""
    if not shutil.which("qrencode"):
        return None, 0
    svg = subprocess.run(["qrencode", "-t", "SVG", "-m", "0", "-l", "M", "--svg-path", "-o", "-", text],
                         capture_output=True, text=True, check=True).stdout
    size = int(float(re.search(r'viewBox="0 0 ([\d.]+)', svg).group(1)))
    d = re.search(r'<path[^>]* d="([^"]+)"', svg).group(1)
    return d, size


def mark(name, x, y, h):
    """Place an official mark from assets/ (unchanged artwork) h mm tall with its top-left at x, y."""
    src = (ASSETS / name).read_text()
    vb = [float(v) for v in re.search(r'viewBox="([^"]+)"', src).group(1).replace(",", " ").split()]
    paths = "".join(re.findall(r"<path\b[^>]*/>", src, flags=re.S))
    w = h * vb[2] / vb[3]
    return (f'<svg x="{x:.2f}" y="{y:.2f}" width="{w:.2f}" height="{h:.2f}" '
            f'viewBox="{" ".join(f"{v:g}" for v in vb)}"><g fill="#000">{paths}</g></svg>'), w


def wrap(text, width, size):
    """Greedy word wrap for Helvetica: about 0.5 em per character on average."""
    per_line = max(8, int(width / (size * 0.5)))
    lines, cur = [], ""
    for word in text.split():
        if cur and len(cur) + 1 + len(word) > per_line:
            lines.append(cur)
            cur = word
        else:
            cur = f"{cur} {word}" if cur else word
    if cur:
        lines.append(cur)
    return lines


class Flow:
    """Text that flows down the card, one block after another."""

    def __init__(self, y):
        self.y = y
        self.out = []

    def text(self, s, x=M, size=2.4, width=W - 2 * M, weight=400, color="#000", lead=1.32, family=SANS):
        for line in wrap(s, width, size):
            self.y += size * lead
            self.out.append(f'<text x="{x:.2f}" y="{self.y:.2f}" font-family="{family}" font-size="{size}" '
                            f'font-weight="{weight}" fill="{color}">{html.escape(line)}</text>')

    def heading(self, s, gap=2.4):
        self.y += gap
        self.text(s, size=2.8, weight=700)
        self.y += 0.4

    def gap(self, mm):
        self.y += mm

    def rule(self):
        self.y += 2.2
        self.out.append(f'<line x1="{M}" y1="{self.y:.2f}" x2="{W - M}" y2="{self.y:.2f}" '
                        f'stroke="#000" stroke-width="0.2"/>')


# ---------------------------------------------------------------- the card
def card_svg(unit, url, board, conf):
    b = BOARDS[board]
    e = html.escape
    address = url.rstrip("/")
    parts = []

    # Header
    parts.append(f'<text x="{M}" y="{M + 5}" font-family="{SANS}" font-size="6" font-weight="700">'
                 f'{e(b["name"])}</text>')
    parts.append(f'<text x="{W - M}" y="{M + 5}" text-anchor="end" font-family="{MONO}" font-size="3.2">'
                 f'{e(unit)}</text>')
    parts.append(f'<text x="{M}" y="{M + 9.6}" font-family="{SANS}" font-size="2.6" fill="#444">'
                 f'Kryptokrona full node on {e(b["board"])}</text>')

    # Steps on the left, QR on the right
    qr_size, qr_x, qr_y = 30.0, W - M - 30.0, M + 13.0
    d, n = qr_paths(url)
    if d:
        s = qr_size / n
        parts.append(f'<g transform="translate({qr_x:.2f} {qr_y:.2f}) scale({s:.4f})"><path d="{d}" fill="#000"/></g>')
    else:
        print("warning: qrencode not found, the card has no QR code", file=sys.stderr)
        parts.append(f'<rect x="{qr_x}" y="{qr_y}" width="{qr_size}" height="{qr_size}" fill="none" '
                     f'stroke="#000" stroke-width="0.3" stroke-dasharray="1 1"/>'
                     f'<text x="{qr_x + qr_size / 2}" y="{qr_y + qr_size / 2}" text-anchor="middle" '
                     f'font-family="{SANS}" font-size="2.4">no qrencode</text>')

    steps = [
        ("Plug in", "Network cable to your router, then power."),
        ("Wait a minute", "The light ring shows it starting."),
        ("Scan the code", "Or type the address below, on the same network."),
        ("Choose a password", "A short guide does the rest."),
    ]
    f = Flow(qr_y - 3.2)
    col = qr_x - M - 4
    for i, (title, detail) in enumerate(steps, 1):
        f.text(f"{i}. {title}", size=2.9, width=col, weight=700)
        f.text(detail, x=M + 3.6, size=2.4, width=col - 3.6, color="#333")
        f.gap(0.9)
    parts += f.out

    # Address, full width under the QR
    ay = max(qr_y + qr_size, f.y) + 6.5
    parts.append(f'<text x="{W / 2}" y="{ay:.2f}" text-anchor="middle" font-family="{MONO}" font-size="4.3" '
                 f'font-weight="700">{e(address)}</text>')

    f = Flow(ay + 0.4)
    f.heading("The browser warns once")
    f.text("The first time, the browser says the connection is not private. That is expected: the node "
           "made its own certificate, because a box on a home network can't get one from the web. Choose "
           "Advanced, then continue. The browser remembers it.", color="#222")
    f.heading("Forgot the password?")
    f.text("Power off and take out the microSD card (4 screws underneath). On a computer, put an empty "
           "file named RESET on its XKRCONF drive. Put the card back and power on: the password and "
           "settings are cleared, the blockchain stays.", color="#222")
    f.heading("Power and care")
    f.text(f"Power: {b['power']}. Indoor use only, 0 to 35 °C. Keep the vents on the sides and "
           "underneath clear, and stand it on a hard, flat surface.", color="#222")
    f.rule()

    # Regulatory block: marks on the left, maker and radio details beside them
    ce, ce_w = mark("ce-mark.svg", M, f.y + 3.0, 7.0)
    weee, weee_w = mark("weee-symbol.svg", M + ce_w + 3.0, f.y + 2.0, 11.0)
    parts += [ce, weee]
    tx = M + ce_w + 3.0 + weee_w + 3.5
    g = Flow(f.y + 0.6)
    small = dict(x=tx, size=2.15, width=W - M - tx, color="#222", lead=1.3)
    g.text(conf["MAKER_NAME"], **{**small, "weight": 700, "color": "#000"})
    g.text(conf["MAKER_ADDRESS"], **small)
    g.text(conf["MAKER_CONTACT"], **small)
    g.text(f"Model: {b['name']}  ·  Unit: {unit}", **small)
    g.text(f"Radio: {conf[b['radio_key']]}", **small)
    f.y = max(g.y, f.y + 14.0)
    f.out += g.out
    f.gap(1.0)
    small = dict(size=2.15, color="#222", lead=1.3)
    f.text("Do not put in household waste. Take it to a collection point for electrical and electronic "
           "equipment.", **small)
    f.text(f"Declaration of conformity: {conf['DOC_URL']}", **small)
    f.text(f"Free software (GPL): source at {conf['SOURCE_URL']}", **small)
    if f.y > H - 4:
        print(f"warning: card text runs to {f.y:.1f} mm, past the {H:.0f} mm card", file=sys.stderr)

    parts += f.out
    body = "\n".join(parts)
    return f"""<svg xmlns="http://www.w3.org/2000/svg" width="{W}mm" height="{H}mm" viewBox="0 0 {W} {H}">
<rect width="{W}" height="{H}" fill="#fff"/>
<rect x="0.1" y="0.1" width="{W - 0.2}" height="{H - 0.2}" fill="none" stroke="#bbb" stroke-width="0.2"/>
{body}
</svg>
"""


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--conf", help="mounted XKRCONF partition")
    ap.add_argument("--board", required=True, choices=sorted(BOARDS))
    ap.add_argument("--image", default="")
    ap.add_argument("--out", default=str(HERE.parent / "production"))
    ap.add_argument("--sample", action="store_true", help="write cards/SAMPLE-<board>.svg only")
    a = ap.parse_args()
    if a.sample:
        cards = Path(a.out) / "cards"
        cards.mkdir(parents=True, exist_ok=True)
        path = cards / f"SAMPLE-{a.board}.svg"
        path.write_text(card_svg("XKR-PYA3VN", "https://xkr-pya3vn.local/", a.board, load_conf()))
        print(path)
        return
    if not a.conf:
        ap.error("--conf is required (or use --sample)")
    unit, card = make(a.conf, a.board, a.image, a.out)
    print(f"{unit}  {card}")


if __name__ == "__main__":
    main()
