#!/usr/bin/env python3
"""Give one SD card its unit id: unit.json on the card's XKRCONF partition, plus a paper card for the box.

  python3 producer/unit_card.py --conf /Volumes/XKRCONF --board zero3 --image 2026.11.27
  python3 producer/unit_card.py --sample --board zero3      # preview a card, touches no SD card

Writes:
  <conf>/unit.json        the unit id (XKR-XXXXXX), shown in the panel
  <conf>/README.txt       panel address, browser warning, how to reset the password
  cards/<unit>.html       two-sided A6 card (105 x 148 mm) for the box. Front: thanks, QR + address of the
                          panel, setup steps. Back: password reset, power and care, CE + WEEE marks,
                          maker and radio details
                          (https://xkr-pya3vn.local: the node names itself after its unit id)
  units.csv               unit, date, board, image

Open it in a browser and print at 100 % (no "fit to page"), two-sided.
The company details are filled in on the test station's Settings page (saved in producer/card.conf).
What is missing prints as [SET …], so an unfinished card can't go out by mistake.

There is no setup code: the owner chooses the panel password on first visit.
"""

import argparse
import base64
import csv
import datetime
import html
import json
import math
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

PANEL = HERE.parent / "panel-ui" / "public"   # the panel's own fonts and logo
LOGO = PANEL / "logo.svg"

BOARDS = {
    "zero3": {"name": "XKR Node Nano", "power": "USB-C, 5 V, at least 3 A"},
    "pi5": {"name": "XKR Node", "power": "USB-C, 5.1 V, 5 A (27 W)"},
}
# What the EU wants on the product's papers: key: (label, hint, default). The manufacturer is whoever
# puts the product on the market under their own name.
FIELDS = {
    "MAKER_NAME": ("Company name", "", ""),
    "MAKER_ADDRESS": ("Postal address", "Street 1, 123 45 Town, Sweden", ""),
    "MAKER_CONTACT": ("Email or website", "support@example.com", ""),
    "DOC_URL": ("Link to the EU declaration of conformity", "A page on your website", ""),
    "SOURCE_URL": ("Link to the source code", "", "https://github.com/kryptokrona/xkr-node-os"),
    # the most the EU allows in each band, so true for any compliant board
    "RADIO": ("Radio", "", "Wi-Fi 2.4 GHz (max 20 dBm) and 5 GHz (max 23 dBm), Bluetooth (max 20 dBm)"),
}


def rand32(n):
    return "".join(secrets.choice(ALPHABET) for _ in range(n))


def hostname(unit):
    """The node names itself after its unit id on first boot (xkr-firstboot): XKR-PYA3VN -> xkr-pya3vn."""
    return unit.lower()


def load_conf():
    """The company details; missing ones are "[SET …]"."""
    lines = CONF_FILE.read_text().splitlines() if CONF_FILE.exists() else []
    conf = {k.strip(): v.strip() for k, _, v in (x.partition("=") for x in lines if not x.startswith("#"))}
    return {k: conf.get(k) or default or f"[SET {label.upper()}]" for k, (label, _, default) in FIELDS.items()}


def save_conf(values):
    tmp = CONF_FILE.with_suffix(".tmp")
    tmp.write_text("".join(f"{k}={' '.join(str(values.get(k) or '').split())[:200]}\n" for k in FIELDS))
    os.replace(tmp, CONF_FILE)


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
    path = cards / f"{unit}.html"
    path.write_text(cards_html([(unit, board)]))
    return path


# ---------------------------------------------------------------- drawing helpers
def qr_svg(text):
    """The QR code as an SVG, from qrencode's plain text (two characters per square). Its own SVG
    paths are strokes, invisible when filled."""
    if not shutil.which("qrencode"):        # don't fail a card that took 15 minutes to write
        print("warning: qrencode not found, the card has no QR code", file=sys.stderr)
        return '<p style="color:#000;font-size:3mm">no qrencode</p>'
    rows = subprocess.run(["qrencode", "-t", "ASCII", "-m", "0", "-l", "M", "-o", "-", text],
                          capture_output=True, text=True, check=True).stdout.splitlines()
    d = "".join(f"M{m.start() // 2} {y}h{len(m.group()) // 2}v1h-{len(m.group()) // 2}z"
                for y, row in enumerate(rows) for m in re.finditer("#+", row))
    return f'<svg viewBox="0 0 {len(rows)} {len(rows)}"><path d="{d}"/></svg>'


def drawing(path, cls=""):
    """An SVG file's own paths, black unless the CSS colours them."""
    src = path.read_text()
    box = re.search(r'viewBox="([^"]+)"', src).group(1)
    return f'<svg class="{cls}" viewBox="{box}">{"".join(re.findall(r"<path[^>]*/>", src, flags=re.S))}</svg>'


def ribbon():
    """The panel's login backdrop: rows of waves at an angle that fade out from the middle. Solid
    greys instead of transparency, which some printers get wrong."""
    cx, cy, a, out = 49.0, 45.0, math.radians(-40), []
    for row in range(-8, 9):
        for col in range(-6, 7):
            u, v = col * 20.4, row * 13.0
            x, y = cx + u * math.cos(a) - v * math.sin(a), cy + u * math.sin(a) + v * math.cos(a)
            fade = 1 - math.hypot(x - cx, y - cy) / 62
            if fade > 0.04:
                g = round(18 + 26 * fade)
                out.append(f'<use href="#wave" fill="rgb({g},{g},{g})" transform="translate({x:.1f} {y:.1f}) rotate(-40) scale(.125) translate(-88 -27)"/>')
    wave = re.search(r'<path[^>]*\bd="([^"]+)"', LOGO.read_text(), flags=re.S).group(1)
    return f'<svg class="ribbon" preserveAspectRatio="xMidYMin slice" viewBox="0 0 98 138"><defs><path id="wave" d="{wave}"/></defs>{"".join(out)}</svg>'


# ---------------------------------------------------------------- the card
TICKS = ",".join(f"linear-gradient(#fff,#fff) {x} 2mm {y} 0/.2mm 2mm no-repeat,linear-gradient(#fff,#fff) {x} 0 {y} 2mm/2mm .2mm no-repeat"
                 for x in ("left", "right") for y in ("top", "bottom"))
CSS = """
*{box-sizing:border-box;margin:0}
body{background:#888;font-family:Montserrat,Helvetica,Arial,sans-serif;-webkit-print-color-adjust:exact;print-color-adjust:exact}
.sheet{width:105mm;height:148mm;background:#fff;margin:12px auto;break-after:page;overflow:hidden}
.sheet:last-of-type{break-after:auto}
.side{width:98mm;height:138.1mm;position:relative}
.a6 .side{zoom:1.0717}
/* Printers leave the edge of the paper white. So the cards on an A4 sheet are a little smaller than A6,
   the dark runs 2 mm past them, and white ticks in those 2 mm show where to cut. */
.sheet.a4{width:210mm;height:296mm;padding:9.9mm 7mm;display:grid;grid-template-columns:98mm 98mm;grid-auto-rows:138.1mm}
.a4 .front::before{content:"";position:absolute;inset:-2mm;background:TICKS,#121212}
.mono{font-family:'Roboto Mono',Menlo,Consolas,monospace}

.dark{position:relative;z-index:1;height:100%;overflow:hidden;background:#121212;color:#fff;padding:7.5mm 6.5mm 5.5mm;display:flex;flex-direction:column;align-items:center;text-align:center}
.dark>*{position:relative}
.dark>.ribbon{position:absolute;inset:0;width:100%;height:100%}
.logo{display:block;width:20mm;fill:#0eff6b}
.logo path{fill:inherit}
h1{font-size:8.6mm;font-weight:400;line-height:1.1;margin-top:4.5mm}
.sub{font-size:2.9mm;line-height:1.45;color:#b9b9b9;margin-top:2mm}
.qr{width:36.5mm;height:36.5mm;padding:4mm;background:#fff;border-radius:3mm;margin-top:4.5mm}
.qr svg{display:block;width:100%}
.addr{color:#0eff6b;font-size:3.9mm;margin-top:3.5mm}
.steps{width:100%;display:grid;grid-template-columns:1fr 1fr;gap:2mm;margin-top:auto;text-align:left}
.steps div{background:#1c1c1c;border:.2mm solid #3a3a3a;border-radius:2.2mm;padding:2mm 2.4mm 2.2mm;font-size:2.35mm;line-height:1.35;color:#b9b9b9}
.steps b{display:block;font-weight:400;font-size:2.9mm;color:#fff;margin-bottom:.5mm}
.steps i{font-style:normal;color:#0eff6b;margin-right:1.2mm}
.foot{font-size:2.3mm;color:#999;margin-top:3.2mm}

.back{padding:6mm;display:flex;flex-direction:column;color:#222;font-size:2.5mm;line-height:1.4}
.head{display:flex;align-items:center;gap:3mm;font-size:4mm;color:#000;margin-bottom:3.2mm}
.head .logo{width:13mm;fill:#000}
.head .mono{margin-left:auto;font-size:3mm}
.help{border:.2mm solid #bbb;border-radius:2.4mm;padding:2.6mm 3.2mm 2.8mm;margin-bottom:2.4mm}
h2{font-size:3.2mm;font-weight:400;color:#000;margin-bottom:.8mm}
.legal{margin-top:auto;font-size:2.3mm;line-height:1.4}
.marks{display:flex;align-items:center;gap:3mm;margin-bottom:2mm}
.marks .ce{height:7mm}.marks .weee{height:12mm}
.marks svg{flex:none}
.legal b{font-weight:400;color:#000;font-size:2.5mm}
""".replace("TICKS", TICKS)


def front(unit, board):
    address = f"https://{hostname(unit)}.local"
    steps = [("Plug in", "Network cable to your router, then power."), ("Wait a minute", "The light ring shows it starting."),
             ("Scan the code", "On the same network, or type the address."), ("Choose a password", "A short guide does the rest.")]
    boxes = "".join(f"<div><b><i>{n}</i>{title}</b>{text}</div>" for n, (title, text) in enumerate(steps, 1))
    return (f'<div class="side front"><div class="dark">{ribbon()}{drawing(LOGO, "logo")}<h1>Thank you</h1>'
            f'<p class="sub">for your purchase. Your own node helps keep<br>the Kryptokrona network running.</p>'
            f'<div class="qr">{qr_svg(address + "/")}</div><p class="addr mono">{address}</p>'
            f'<div class="steps">{boxes}</div><p class="foot mono">{BOARDS[board]["name"]} · {unit}</p></div></div>')


def back(unit, board, conf):
    b, c = BOARDS[board], {k: html.escape(v) for k, v in conf.items()}
    text = [("The browser warns once",
             "The first time, the browser says the connection is not private. That is expected: the node made its own "
             "certificate, because a box on a home network can't get one from the web. Choose Advanced, then continue."),
            ("Forgot the password?",
             "Power off and take out the microSD card (4 screws underneath). On a computer, put an empty file named RESET on "
             "its XKRCONF drive. Put the card back and power on: the password and settings are cleared, the blockchain stays."),
            ("Power and care",
             f"Power: {b['power']}. Indoor use only, 0 to 35 °C. Keep the vents on the sides and underneath clear, and stand "
             "it on a hard, flat surface.")]
    return (f'<div class="side back"><div class="head">{drawing(LOGO, "logo")}{b["name"]}<span class="mono">{unit}</span></div>'
            + "".join(f'<div class="help"><h2>{h}</h2>{t}</div>' for h, t in text)
            + f'<div class="legal"><div class="marks">{drawing(ASSETS / "ce-mark.svg", "ce")}{drawing(ASSETS / "weee-symbol.svg", "weee")}'
              f'<div><b>{c["MAKER_NAME"]}</b><br>{c["MAKER_ADDRESS"]}<br>{c["MAKER_CONTACT"]}<br>Model: {b["name"]} · Unit: {unit}</div></div>'
              f'Radio: {c["RADIO"]}<br>Do not put in household waste. Take it to a collection point for electrical and electronic '
              f'equipment.<br>Declaration of conformity: {c["DOC_URL"]}<br>Free software (GPL): source at {c["SOURCE_URL"]}</div></div>')


def cards_html(units, a6=True, top=""):
    """A page to print [(unit, board)] from: front, back, front, back. Four to an A4 sheet, or A6."""
    conf, n, sheets = load_conf(), 1 if a6 else 4, ""
    for i in range(0, len(units), n):
        some = units[i:i + n]
        backs = [back(u, b, conf) for u, b in some] + ['<div></div>'] * (n - len(some))
        if not a6:
            backs = [backs[k] for k in (1, 0, 3, 2)]       # turned over its long edge, left is right
        for side in ("".join(front(u, b) for u, b in some), "".join(backs)):
            sheets += f'<section class="sheet {"a6" if a6 else "a4"}">{side}</section>'
    fonts = "".join(f"@font-face{{font-family:'{name}';src:url(data:font/woff2;base64,{base64.b64encode((PANEL / 'fonts' / file).read_bytes()).decode()})}}"
                    for name, file in (("Montserrat", "Montserrat-Regular.woff2"), ("Roboto Mono", "RobotoMono-Regular.woff2")))
    return (f'<!doctype html><html lang="en"><head><meta charset="utf-8"><title>Box cards</title><style>{fonts}'
            f'@page{{size:{"105mm 148mm" if a6 else "A4 portrait"};margin:0}}{CSS}'
            f'@media print{{body{{background:#fff}}.bar{{display:none}}.sheet{{margin:0}}}}</style></head><body>{top}{sheets}</body></html>')


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--conf", help="mounted XKRCONF partition")
    ap.add_argument("--board", required=True, choices=sorted(BOARDS))
    ap.add_argument("--image", default="")
    ap.add_argument("--out", default=str(HERE.parent / "production"))
    ap.add_argument("--sample", action="store_true", help="write the card of an example unit only")
    a = ap.parse_args()
    if a.sample:
        path = write_card("XKR-PYA3VN", a.board, a.out)
        print(path)
        return
    if not a.conf:
        ap.error("--conf is required (or use --sample)")
    unit, card = make(a.conf, a.board, a.image, a.out)
    print(f"{unit}  {card}")


if __name__ == "__main__":
    main()
