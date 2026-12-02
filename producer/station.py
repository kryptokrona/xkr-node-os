#!/usr/bin/env python3
"""Factory test station: hands the chain to nodes on the test rack and collects their reports.

  python3 producer/station.py --snapshot snapshot/ [--data production/station] [--port 8100]

Then open http://<this machine>:8100 . Standard library only; runs on a Mac, a Pi or any Linux box
on the rack's network. Cards get FACTORY_TEST with STATION=http://<this machine>:8100
(make_cards.py --factory-test does it; or copy the file from http://<this machine>:8100/FACTORY_TEST).

  GET  /snapshot/snapshot.json, chain.redb, chain.redb.sha256   (resumable: HTTP Range)
  POST /api/progress   a node's progress during the test (xkr-factory-test)
  POST /api/report     a node's final report
  POST /api/ship       {"unit": "XKR-…"} from the packing page: only a unit whose last test passed
  GET  /               every unit: testing / passed / failed / shipped, with temperatures and speeds
  GET  /unit/XKR-…     one unit's reports, check by check
  GET  /pack           the packing page: scan the box card's QR code, see SHIP or STOP
  GET  /reports.csv    every report, one line each (for the test record per unit)
  GET  /api/units      the same as the front page, as JSON

The snapshot folder is read on every request, so it can be a symlink that the nightly
make-snapshot.sh run swaps (make the new one in a new folder, then `ln -sfn new snapshot`).
Do the swap while no rack is downloading: a download resumed across a swap fails its checksum.

The station trusts its network: anyone on it can post reports. Keep the rack on its own switch.
"""

import argparse
import csv
import datetime
import html
import io
import json
import os
import re
import socket
import sqlite3
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import unquote, urlparse

UNIT_RE = re.compile(r"XKR-(?:[0-9A-Z]{6}|DEV)")
SNAPSHOT_FILES = {"snapshot.json": "application/json", "chain.redb": "application/octet-stream",
                  "chain.redb.sha256": "text/plain"}
MAX_BODY = 256 * 1024
SILENT_AFTER = 10 * 60          # a testing unit that has not called in for this long is "silent"
CHUNK = 4 << 20

A = None                        # the parsed arguments
DB_LOCK = threading.Lock()
DOWNLOADS = {}                  # id -> {ip, file, sent, total, start, started}
DL_LOCK = threading.Lock()


# ---------------------------------------------------------------- storage
def db():
    c = sqlite3.connect(A.data / "station.db", timeout=30)
    c.row_factory = sqlite3.Row
    return c


def init_db():
    A.data.mkdir(parents=True, exist_ok=True)
    with DB_LOCK, db() as c:
        c.executescript("""
        CREATE TABLE IF NOT EXISTS units (unit TEXT PRIMARY KEY, first_seen INTEGER, last_seen INTEGER,
            ip TEXT, progress TEXT, shipped INTEGER);
        CREATE TABLE IF NOT EXISTS reports (id INTEGER PRIMARY KEY, unit TEXT, received INTEGER,
            ip TEXT, result TEXT, report TEXT);
        CREATE INDEX IF NOT EXISTS reports_unit ON reports(unit);
        """)


def touch_unit(c, unit, ip, progress=None):
    now = int(time.time())
    c.execute("INSERT INTO units(unit, first_seen, last_seen, ip) VALUES(?,?,?,?) "
              "ON CONFLICT(unit) DO UPDATE SET last_seen=excluded.last_seen, ip=excluded.ip", (unit, now, now, ip))
    if progress is not None:
        c.execute("UPDATE units SET progress=? WHERE unit=?", (json.dumps(progress), unit))


def check(report, name):
    for ch in report.get("checks") or []:
        if ch.get("name") == name:
            return ch
    return {}


def units():
    """Every unit with its state, newest first."""
    now = int(time.time())
    out = []
    with DB_LOCK, db() as c:
        rows = c.execute("SELECT * FROM units ORDER BY last_seen DESC").fetchall()
        for u in rows:
            last = c.execute("SELECT * FROM reports WHERE unit=? ORDER BY id DESC LIMIT 1", (u["unit"],)).fetchone()
            n = c.execute("SELECT COUNT(*) FROM reports WHERE unit=?", (u["unit"],)).fetchone()[0]
            prog = json.loads(u["progress"] or "{}")
            rep = json.loads(last["report"]) if last else {}
            started = prog.get("started") or 0
            testing = prog.get("phase") == "running" and (not last or started > (rep.get("finished") or 0))
            if u["shipped"]:
                st = "shipped"
            elif testing:
                st = "silent" if now - u["last_seen"] > SILENT_AFTER else "testing"
            elif last:
                st = last["result"]
            else:
                st = "waiting"
            out.append({
                "unit": u["unit"], "state": st, "ip": u["ip"], "last_seen": u["last_seen"],
                "shipped": u["shipped"], "reports": n, "step": prog.get("step") if testing else None,
                "temp": prog.get("temp") if testing else None, "burn_left": prog.get("burn_left") if testing else None,
                "height": prog.get("height") if testing else None, "network_height": prog.get("network_height") if testing else None,
                "result": last["result"] if last else None, "failed": rep.get("failed") or [],
                "temp_max": check(rep, "burn").get("value"), "card": check(rep, "card").get("value"),
                "download": check(rep, "download").get("value"), "link": check(rep, "link").get("value"),
                "serial": rep.get("serial"), "mac": rep.get("mac"), "board": rep.get("board"),
                "finished": rep.get("finished"),
            })
    return out


# ---------------------------------------------------------------- pages
CSS = """
:root{color-scheme:dark;--bg:#0b0f0e;--card:#131a18;--line:#22302c;--fg:#e6f2ee;--mut:#8aa39b;--acc:#3ddc97;
--ok:#3ddc97;--bad:#ff5a5a;--warn:#ffb347;--info:#6aa8ff}
*{box-sizing:border-box}body{margin:0;background:var(--bg);color:var(--fg);font:15px/1.45 system-ui,-apple-system,Segoe UI,sans-serif}
header{display:flex;gap:24px;align-items:center;padding:14px 24px;border-bottom:1px solid var(--line)}
header b{font-size:17px}header a{color:var(--mut);text-decoration:none}header a.on,header a:hover{color:var(--fg)}
main{padding:20px 24px;max-width:1400px}
.tiles{display:flex;gap:12px;flex-wrap:wrap;margin-bottom:18px}
.tile{background:var(--card);border:1px solid var(--line);border-radius:10px;padding:10px 16px;min-width:120px}
.tile .n{font-size:26px;font-weight:600}.tile .l{color:var(--mut);font-size:13px}
table{width:100%;border-collapse:collapse;background:var(--card);border:1px solid var(--line);border-radius:10px;overflow:hidden}
th,td{text-align:left;padding:8px 12px;border-bottom:1px solid var(--line);white-space:nowrap}
th{color:var(--mut);font-weight:500;font-size:13px}tr:last-child td{border-bottom:0}
td a{color:var(--fg)}.mut{color:var(--mut)}td.mut{white-space:normal;min-width:200px}
.b{display:inline-block;padding:1px 9px;border-radius:99px;font-size:12px;font-weight:600;border:1px solid}
.b.pass,.b.shipped{color:var(--ok);border-color:var(--ok)}.b.fail{color:var(--bad);border-color:var(--bad)}
.b.testing{color:var(--info);border-color:var(--info)}.b.silent,.b.waiting{color:var(--warn);border-color:var(--warn)}
.b.skip,.b.info{color:var(--mut);border-color:var(--line)}
.bad{color:var(--bad)}h2{font-size:16px;margin:22px 0 8px}
input{font:inherit;font-size:28px;padding:14px 18px;width:100%;max-width:640px;background:var(--card);color:var(--fg);
border:2px solid var(--line);border-radius:12px}input:focus{outline:none;border-color:var(--acc)}
#verdict{margin-top:28px;font-size:64px;font-weight:800;letter-spacing:.02em}#why{font-size:20px;color:var(--mut)}
.scroll{overflow-x:auto;border-radius:10px}.empty{padding:40px;text-align:center;color:var(--mut)}
"""


def esc(v):
    return html.escape("" if v is None else str(v))


def ago(t):
    if not t:
        return ""
    s = int(time.time()) - int(t)
    return f"{s}s ago" if s < 90 else f"{s // 60} min ago" if s < 5400 else f"{s // 3600} h ago" if s < 172800 else \
        datetime.datetime.fromtimestamp(t).strftime("%Y-%m-%d %H:%M")


def page(title, body, nav="", refresh=0):
    links = "".join(f'<a href="{h}" class="{"on" if n == nav else ""}">{n}</a>'
                    for n, h in (("Units", "/"), ("Pack", "/pack"), ("Reports (CSV)", "/reports.csv")))
    meta = f'<meta http-equiv="refresh" content="{refresh}">' if refresh else ""
    return (f'<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" '
            f'content="width=device-width,initial-scale=1">{meta}<title>{esc(title)} · XKR test station</title>'
            f'<style>{CSS}</style></head><body><header><b>XKR test station</b>{links}</header>'
            f'<main>{body}</main></body></html>').encode()


def front():
    us = units()
    count = lambda s: sum(1 for u in us if u["state"] == s)
    with DL_LOCK:
        dls = [dict(d) for d in DOWNLOADS.values()]
    rate = sum(d["sent"] / max(1, time.time() - d["started"]) for d in dls)
    snap = snapshot_info()
    tiles = [("testing", count("testing")), ("passed", count("pass")), ("failed", count("fail")),
             ("silent", count("silent")), ("shipped", count("shipped")),
             ("downloading", f'{len(dls)} · {rate / 1e6:.0f} MB/s' if dls else "0")]
    t = "".join(f'<div class="tile"><div class="n">{esc(v)}</div><div class="l">{esc(k)}</div></div>' for k, v in tiles)
    s = (f'<p class="mut">Snapshot: height {esc(snap.get("height"))}, {snap.get("bytes", 0) / 1e9:.1f} GB, '
         f'{esc(snap.get("date"))}</p>' if snap else
         f'<p class="bad">No snapshot in {esc(A.snapshot)}: nodes cannot download the chain.</p>')
    rows = []
    for u in us:
        if u["state"] == "testing":
            what = esc(u["step"] or "")
            if u["step"] == "burn" and u["burn_left"] is not None:
                what += f' · {int(u["burn_left"]) // 60} min left'
            if u["step"] == "sync" and u["height"] and u["network_height"]:
                what += f' · {esc(u["height"])} of {esc(u["network_height"])}'
            if u["temp"] is not None:
                what += f' · {esc(u["temp"])} °C'
        elif u["failed"]:
            what = '<span class="bad">' + esc(", ".join(u["failed"])) + "</span>"
        else:
            what = ""
        rows.append(
            f'<tr><td><a href="/unit/{esc(u["unit"])}">{esc(u["unit"])}</a></td>'
            f'<td><span class="b {esc(u["state"])}">{esc(u["state"])}</span></td><td>{what}</td>'
            f'<td>{esc(u["temp_max"])}</td><td>{esc(u["card"])}</td><td>{esc(u["download"])}</td>'
            f'<td>{esc(u["link"])}</td><td class="mut">{esc(u["ip"])}</td><td class="mut">{ago(u["last_seen"])}</td></tr>')
    if dls:
        dl = "".join(f'<tr><td>{esc(d["ip"])}</td><td>{esc(d["file"])}</td>'
                     f'<td>{(d["start"] + d["sent"]) / max(1, d["total"]) * 100:.0f} %</td>'
                     f'<td>{d["sent"] / max(1, time.time() - d["started"]) / 1e6:.1f} MB/s</td></tr>' for d in dls)
        dl = f'<h2>Downloads now</h2><table><tr><th>Node</th><th>File</th><th>Done</th><th>Speed</th></tr>{dl}</table>'
    else:
        dl = ""
    table = ('<div class="scroll"><table><tr><th>Unit</th><th>State</th><th>Now / failed</th><th>Max temp</th><th>Card</th>'
             "<th>Download</th><th>Link</th><th>Address</th><th>Last heard</th></tr>" + "".join(rows) + "</table></div>"
             if rows else '<div class="empty">No unit has called in yet. Boot a card with FACTORY_TEST.</div>')
    return page("Units", f'<div class="tiles">{t}</div>{s}{table}{dl}', "Units", refresh=10)


def unit_page(unit):
    with DB_LOCK, db() as c:
        u = c.execute("SELECT * FROM units WHERE unit=?", (unit,)).fetchone()
        reps = c.execute("SELECT * FROM reports WHERE unit=? ORDER BY id DESC", (unit,)).fetchall()
    if not u:
        return None
    body = f'<h1>{esc(unit)}</h1>'
    if u["shipped"]:
        body += f'<p><span class="b shipped">shipped</span> {esc(datetime.datetime.fromtimestamp(u["shipped"]))}</p>'
    prog = json.loads(u["progress"] or "{}")
    if prog:
        body += (f'<p class="mut">Last progress: {esc(prog.get("phase"))} · {esc(prog.get("step"))} · '
                 f'{ago(u["last_seen"])} from {esc(u["ip"])}</p>')
    if not reps:
        body += '<p class="mut">No report yet.</p>'
    for r in reps:
        rep = json.loads(r["report"])
        when = datetime.datetime.fromtimestamp(r["received"]).strftime("%Y-%m-%d %H:%M")
        took = (rep.get("finished") or 0) - (rep.get("started") or 0)
        info = " · ".join(esc(x) for x in (rep.get("board"), rep.get("model"), f'serial {rep.get("serial")}',
                                            f'MAC {rep.get("mac")}', f'{rep.get("memory_mb")} MiB',
                                            f'node {rep.get("node_version")}', f'xkrd {rep.get("xkrd")}') if x)
        rows = "".join(f'<tr><td>{esc(ch.get("name"))}</td><td><span class="b {esc(ch.get("status"))}">'
                       f'{esc(ch.get("status"))}</span></td><td>{esc(ch.get("value"))}</td>'
                       f'<td class="mut">{esc(ch.get("detail"))}</td></tr>' for ch in rep.get("checks") or [])
        body += (f'<h2><span class="b {esc(r["result"])}">{esc(r["result"])}</span> &nbsp;{when}'
                 f' <span class="mut">({took // 60} min)</span></h2><p class="mut">{info}</p>'
                 f'<div class="scroll"><table><tr><th>Check</th><th></th><th>Value</th><th>Detail</th></tr>{rows}</table></div>')
    return page(unit, body)


PACK_JS = """
const i=document.getElementById('scan'),v=document.getElementById('verdict'),w=document.getElementById('why');
document.addEventListener('click',()=>i.focus());
i.addEventListener('keydown',async e=>{if(e.key!=='Enter')return;const t=i.value;i.value='';
 v.textContent='…';v.style.color='';w.textContent='';
 try{const r=await fetch('/api/ship',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({scan:t})});
  const d=await r.json();v.textContent=d.ok?'SHIP '+d.unit:'STOP';v.style.color=d.ok?'var(--ok)':'var(--bad)';w.textContent=d.message;
 }catch(x){v.textContent='STOP';v.style.color='var(--bad)';w.textContent='the station did not answer'}});
"""


def pack_page():
    body = ('<p class="mut">Scan the QR code on the box card (or type the unit id) and press Enter. '
            'Only a unit whose last test passed is marked shipped.</p>'
            '<input id="scan" autofocus autocomplete="off" placeholder="XKR-…">'
            f'<div id="verdict"></div><div id="why"></div><script>{PACK_JS}</script>')
    return page("Pack", body, "Pack")


def reports_csv():
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(["unit", "received", "result", "failed", "board", "serial", "mac", "node_version", "xkrd",
                "max_temp", "card", "download", "link", "shipped"])
    with DB_LOCK, db() as c:
        shipped = {r["unit"]: r["shipped"] for r in c.execute("SELECT unit, shipped FROM units")}
        for r in c.execute("SELECT * FROM reports ORDER BY id"):
            rep = json.loads(r["report"])
            w.writerow([r["unit"], datetime.datetime.fromtimestamp(r["received"]).isoformat(timespec="seconds"),
                        r["result"], " ".join(rep.get("failed") or []), rep.get("board"), rep.get("serial"),
                        rep.get("mac"), rep.get("node_version"), rep.get("xkrd"), check(rep, "burn").get("value"),
                        check(rep, "card").get("value"), check(rep, "download").get("value"),
                        check(rep, "link").get("value"),
                        datetime.datetime.fromtimestamp(shipped[r["unit"]]).isoformat(timespec="seconds")
                        if shipped.get(r["unit"]) else ""])
    return buf.getvalue().encode()


def snapshot_info():
    try:
        return json.loads((A.snapshot / "snapshot.json").read_text())
    except (OSError, ValueError):
        return {}


# ---------------------------------------------------------------- HTTP
class Handler(BaseHTTPRequestHandler):
    server_version = "xkr-station"
    protocol_version = "HTTP/1.1"

    def log_message(self, fmt, *args):
        if not A.quiet:
            sys.stderr.write("%s %s\n" % (self.client_address[0], fmt % args))

    def send(self, code, body=b"", ctype="text/html; charset=utf-8", extra=None):
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        for k, v in (extra or {}).items():
            self.send_header(k, v)
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(body)

    def json(self, code, obj):
        self.send(code, json.dumps(obj).encode(), "application/json")

    def body_json(self):
        n = int(self.headers.get("Content-Length") or 0)
        if n > MAX_BODY:
            self.json(413, {"error": "too large"})
            return None
        try:
            d = json.loads(self.rfile.read(n))
            if not isinstance(d, dict):
                raise ValueError
            return d
        except ValueError:
            self.json(400, {"error": "not a JSON object"})
            return None

    # -- GET
    def do_HEAD(self):
        self.do_GET()

    def do_GET(self):
        path = unquote(urlparse(self.path).path)
        if path == "/":
            return self.send(200, front())
        if path == "/pack":
            return self.send(200, pack_page())
        if path == "/reports.csv":
            return self.send(200, reports_csv(), "text/csv; charset=utf-8",
                             {"Content-Disposition": 'attachment; filename="xkr-test-reports.csv"'})
        if path == "/api/units":
            return self.json(200, units())
        if path == "/FACTORY_TEST":
            host = self.headers.get("Host") or f"{local_ip()}:{A.port}"
            return self.send(200, factory_test_text(f"http://{host}").encode(), "text/plain; charset=utf-8",
                             {"Content-Disposition": 'attachment; filename="FACTORY_TEST"'})
        m = re.fullmatch(r"/unit/(XKR-[0-9A-Z]{3,6})", path)
        if m:
            b = unit_page(m.group(1))
            return self.send(200, b) if b else self.send(404, page("Not found", "<p>No such unit.</p>"))
        m = re.fullmatch(r"/snapshot/([a-z0-9.]+)", path)
        if m and m.group(1) in SNAPSHOT_FILES:
            return self.snapshot_file(m.group(1))
        self.send(404, page("Not found", "<p>Nothing here.</p>"))

    def snapshot_file(self, name):
        f = A.snapshot / name
        try:
            fh = open(f, "rb")
        except OSError:
            return self.send(404, b"no such file in the snapshot\n", "text/plain")
        with fh:
            size = os.fstat(fh.fileno()).st_size
            start, end, code = 0, size - 1, 200
            rng = self.headers.get("Range")
            if rng:
                m = re.fullmatch(r"bytes=(\d*)-(\d*)", rng.strip())
                if not m or (not m.group(1) and not m.group(2)):
                    return self.send(416, b"", extra={"Content-Range": f"bytes */{size}"})
                if m.group(1):
                    start = int(m.group(1))
                    end = min(int(m.group(2)), size - 1) if m.group(2) else size - 1
                else:                                   # bytes=-N: the last N bytes
                    start = max(0, size - int(m.group(2)))
                if start >= size or start > end:
                    return self.send(416, b"", extra={"Content-Range": f"bytes */{size}"})
                code = 206
            count = end - start + 1
            self.send_response(code)
            self.send_header("Content-Type", SNAPSHOT_FILES[name])
            self.send_header("Content-Length", str(count))
            self.send_header("Accept-Ranges", "bytes")
            if code == 206:
                self.send_header("Content-Range", f"bytes {start}-{end}/{size}")
            self.end_headers()
            if self.command == "HEAD":
                return
            key = object()
            dl = {"ip": self.client_address[0], "file": name, "sent": 0, "total": size, "start": start,
                  "started": time.time()}
            big = count > CHUNK
            if big:
                with DL_LOCK:
                    DOWNLOADS[key] = dl
            try:
                pos, left = start, count
                while left > 0:
                    n = self.connection.sendfile(fh, offset=pos, count=min(CHUNK, left))
                    if n == 0:
                        break
                    pos += n
                    left -= n
                    dl["sent"] += n
            except (BrokenPipeError, ConnectionResetError, socket.timeout):
                self.close_connection = True
            finally:
                if big:
                    with DL_LOCK:
                        DOWNLOADS.pop(key, None)

    # -- POST
    def do_POST(self):
        path = urlparse(self.path).path
        ip = self.client_address[0]
        if path == "/api/progress":
            d = self.body_json()
            if d is None:
                return
            unit = d.get("unit")
            if not isinstance(unit, str) or not UNIT_RE.fullmatch(unit):
                return self.json(400, {"error": "no valid unit"})
            keep = {k: d[k] for k in ("phase", "step", "started", "temp", "temp_max", "burn_left", "height",
                                      "network_height", "reported", "failed") if k in d}
            with DB_LOCK, db() as c:
                touch_unit(c, unit, ip, keep)
                if keep.get("phase") == "running":      # a new test of a unit sent back from packing
                    c.execute("UPDATE units SET shipped=NULL WHERE unit=? AND shipped < ?",
                              (unit, int(keep.get("started") or 0)))
            return self.json(200, {"ok": True})
        if path == "/api/report":
            d = self.body_json()
            if d is None:
                return
            unit = d.get("unit")
            if not isinstance(unit, str) or not UNIT_RE.fullmatch(unit):
                return self.json(400, {"error": "no valid unit"})
            if d.get("result") not in ("pass", "fail") or not isinstance(d.get("checks"), list):
                return self.json(400, {"error": "result must be pass or fail, with checks"})
            with DB_LOCK, db() as c:
                touch_unit(c, unit, ip)
                c.execute("INSERT INTO reports(unit, received, ip, result, report) VALUES(?,?,?,?,?)",
                          (unit, int(time.time()), ip, d["result"], json.dumps(d)))
            self.log_message("report %s %s", unit, d["result"])
            return self.json(200, {"ok": True})
        if path == "/api/ship":
            d = self.body_json()
            if d is None:
                return
            return self.json(200, ship(str(d.get("scan") or d.get("unit") or "")))
        self.json(404, {"error": "not found"})


def ship(scan):
    """The packing check. The box card's QR holds the panel address (https://xkr-pya3vn.local), so
    accept anything with a unit id in it, in either case."""
    m = re.search(r"xkr-([0-9a-z]{6})", scan, re.I)
    if not m:
        return {"ok": False, "unit": None, "message": "no unit id in what was scanned"}
    unit = "XKR-" + m.group(1).upper()
    with DB_LOCK, db() as c:
        u = c.execute("SELECT * FROM units WHERE unit=?", (unit,)).fetchone()
        last = c.execute("SELECT result, received FROM reports WHERE unit=? ORDER BY id DESC LIMIT 1", (unit,)).fetchone()
        if not u or not last:
            return {"ok": False, "unit": unit, "message": f"{unit} has no test report: test it first"}
        if last["result"] != "pass":
            return {"ok": False, "unit": unit, "message": f"{unit} FAILED its last test: do not ship"}
        prog = json.loads(u["progress"] or "{}")
        if prog.get("phase") == "running" and (prog.get("started") or 0) > last["received"]:
            return {"ok": False, "unit": unit, "message": f"{unit} is being tested again: wait for the result"}
        if u["shipped"]:
            when = datetime.datetime.fromtimestamp(u["shipped"]).strftime("%Y-%m-%d %H:%M")
            return {"ok": True, "unit": unit, "message": f"{unit} passed; already marked shipped {when}"}
        c.execute("UPDATE units SET shipped=? WHERE unit=?", (int(time.time()), unit))
    return {"ok": True, "unit": unit, "message": f"{unit} passed its test; marked shipped"}


def factory_test_text(station):
    return (f"STATION={station}\r\nBURN_MINUTES={A.burn_minutes}\r\nSYNC_MINUTES={A.sync_minutes}\r\n")


def local_ip():
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        s.connect(("10.255.255.255", 1))           # no packet is sent; picks the LAN interface
        return s.getsockname()[0]
    except OSError:
        return "127.0.0.1"
    finally:
        s.close()


def main():
    global A
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--snapshot", type=Path, required=True, help="folder with snapshot.json + chain.redb")
    ap.add_argument("--data", type=Path, default=Path(__file__).resolve().parent.parent / "production" / "station")
    ap.add_argument("--port", type=int, default=8100)
    ap.add_argument("--bind", default="0.0.0.0")
    ap.add_argument("--burn-minutes", type=int, default=60, help="for the FACTORY_TEST file it hands out")
    ap.add_argument("--sync-minutes", type=int, default=90)
    ap.add_argument("--quiet", action="store_true")
    A = ap.parse_args()
    init_db()
    snap = snapshot_info()
    if not snap:
        print(f"warning: no snapshot.json in {A.snapshot}; nodes cannot download the chain", file=sys.stderr)
    srv = ThreadingHTTPServer((A.bind, A.port), Handler)
    srv.daemon_threads = True
    url = f"http://{local_ip()}:{A.port}"
    print(f"XKR test station on {url}  (snapshot height {snap.get('height', '-')}, data in {A.data})")
    print(f"FACTORY_TEST for the cards:\n  " + factory_test_text(url).replace("\r\n", "\n  ").rstrip())
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
