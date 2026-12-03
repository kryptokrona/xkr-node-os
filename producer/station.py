#!/usr/bin/env python3
"""Factory test station: hands the chain to nodes on the test rack and collects their reports.

  python3 producer/station.py --snapshot snapshot/ [--backup production/station-backup] [--port 8100]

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
  GET  /quality        how the production is doing: first-pass yield, what fails, every unit's
                       numbers side by side with the unusual ones marked
  POST /api/event      {"unit", "kind": approved|reopened|note, "note"} from a unit's page
  GET  /reports.csv    every report, one line each (for the test record per unit)
  GET  /api/units      the same as the front page, as JSON

Records cover a unit until it is shipped, never a customer's node: reports from a shipped unit are
refused and not stored, until someone here takes it back for testing ("reopened" on its page).

Every report and every event (tested, approved, shipped, reopened, note) is a line in
a log that the database refuses to change or delete. Each line holds the hash of the one before it,
so an edit made behind the database's back shows up (`station.py --verify`, and on /quality).
The live database is in ~/.xkr-station (--data): keep it out of synced folders. A checked copy goes
to --backup within a minute of a change: one file per day, the last 60 days plus the first of
every month. To restore, stop the station and copy a backup to <data>/station.db.

The snapshot folder is read on every request, so it can be a symlink that the nightly
make-snapshot.sh run swaps (make the new one in a new folder, then `ln -sfn new snapshot`).
Do the swap while no rack is downloading: a download resumed across a swap fails its checksum.

The station trusts its network: anyone on it can post reports. Keep the rack on its own switch.
"""

import argparse
import csv
import datetime
import hashlib
import html
import io
import json
import os
import re
import socket
import shutil
import sqlite3
import statistics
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
BACKUP = {"at": 0, "error": None, "dirty": True}
# what is compared between units: name -> (label, unit, which way is bad, smallest difference that matters)
METRICS = {
    "temp_max": ("Hottest under load", "°C", +1, 5), "temp_idle": ("Temperature before load", "°C", +1, 5),
    "write_mbs": ("Card write", "MB/s", -1, 0.2), "read_mbs": ("Card read", "MB/s", -1, 0.2),
    "download_mbs": ("Chain download", "MB/s", -1, 0.3), "clock_min_mhz": ("Lowest clock under load", "MHz", -1, 0.1),
}
MIN_SIBLINGS = 8                # compare a unit only when this many others of its board are known
EVENTS = {"approved": "Approve", "note": "Add note", "reopened": "Take back for testing"}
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
            ip TEXT, result TEXT, report TEXT, digest TEXT UNIQUE);
        CREATE INDEX IF NOT EXISTS reports_unit ON reports(unit);
        CREATE TABLE IF NOT EXISTS events (id INTEGER PRIMARY KEY, at INTEGER, unit TEXT, kind TEXT,
            detail TEXT, prev TEXT, hash TEXT);
        CREATE INDEX IF NOT EXISTS events_unit ON events(unit);
        CREATE TRIGGER IF NOT EXISTS events_u BEFORE UPDATE ON events BEGIN SELECT RAISE(ABORT, 'the log is permanent'); END;
        CREATE TRIGGER IF NOT EXISTS events_d BEFORE DELETE ON events BEGIN SELECT RAISE(ABORT, 'the log is permanent'); END;
        CREATE TRIGGER IF NOT EXISTS reports_u BEFORE UPDATE ON reports BEGIN SELECT RAISE(ABORT, 'reports are permanent'); END;
        CREATE TRIGGER IF NOT EXISTS reports_d BEFORE DELETE ON reports BEGIN SELECT RAISE(ABORT, 'reports are permanent'); END;
        """)


def event_hash(prev, at, unit, kind, detail):
    return hashlib.sha256(json.dumps([prev, at, unit, kind, detail]).encode()).hexdigest()


def log_event(c, unit, kind, **detail):
    last = c.execute("SELECT hash FROM events ORDER BY id DESC LIMIT 1").fetchone()
    prev, at, d = (last["hash"] if last else ""), int(time.time()), json.dumps(detail, sort_keys=True)
    c.execute("INSERT INTO events(at, unit, kind, detail, prev, hash) VALUES(?,?,?,?,?,?)",
              (at, unit, kind, d, prev, event_hash(prev, at, unit, kind, d)))
    BACKUP["dirty"] = True


def verify_log(c):
    """None if the log and the reports are as they were written, else what is wrong."""
    prev, seen = "", set()
    for e in c.execute("SELECT * FROM events ORDER BY id"):
        if e["prev"] != prev or e["hash"] != event_hash(prev, e["at"], e["unit"], e["kind"], e["detail"]):
            return f'entry {e["id"]} ({e["unit"]}, {e["kind"]}) was changed, or one before it is missing'
        prev = e["hash"]
        if e["kind"] == "tested":
            seen.add(json.loads(e["detail"])["digest"])
    for r in c.execute("SELECT id, unit, report, digest, result FROM reports"):
        if hashlib.sha256(r["report"].encode()).hexdigest() != r["digest"] or json.loads(r["report"])["result"] != r["result"]:
            return f'report {r["id"]} ({r["unit"]}) was changed'
        if r["digest"] not in seen:
            return f'report {r["id"]} ({r["unit"]}) is not in the log'
        seen.discard(r["digest"])
    return f"{len(seen)} report(s) in the log are missing" if seen else None


def backup_now():
    """A checked copy in --backup: made locally first, so a synced folder only sees finished files."""
    tmp = A.data / "backup.tmp"
    tmp.unlink(missing_ok=True)
    src, dst = db(), sqlite3.connect(tmp)
    try:
        src.backup(dst)
        dst.row_factory = sqlite3.Row
        if dst.execute("PRAGMA integrity_check").fetchone()[0] != "ok":
            raise OSError("the copy is damaged")
        wrong = verify_log(dst)
        if wrong:                                  # never replace a good backup with a tampered one
            raise OSError(wrong)
    finally:
        src.close()
        dst.close()
    A.backup.mkdir(parents=True, exist_ok=True)
    today = A.backup / f"station-{datetime.date.today().isoformat()}.db"
    part = today.with_suffix(".part")
    shutil.copyfile(tmp, part)
    os.replace(part, today)
    tmp.unlink()
    days = sorted(A.backup.glob("station-????-??-??.db"))
    months = {}
    for f in days:
        months.setdefault(f.name[8:15], f)         # the first one of each month stays
    for f in days[:-60]:
        if f not in months.values():
            f.unlink()


def backup_loop():
    while True:
        if BACKUP["dirty"]:
            BACKUP["dirty"] = False
            try:
                backup_now()
                BACKUP.update(at=int(time.time()), error=None)
            except (OSError, sqlite3.Error, ValueError, KeyError) as e:
                BACKUP.update(error=str(e), dirty=True)
                print(f"BACKUP FAILED: {e}", file=sys.stderr)
        time.sleep(A.backup_every)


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


def unusual(reports):
    """{unit: [why]}: numbers far from the other units of the same board (median and MAD, so a few
    bad units do not hide each other). `reports` is {unit: its latest report}."""
    out = {}
    for m, (label, u, bad, least) in METRICS.items():
        boards = {}
        for unit, r in reports.items():
            v = (r.get("metrics") or {}).get(m)
            if isinstance(v, (int, float)):
                boards.setdefault(r.get("board"), []).append((unit, v))
        for vals in boards.values():
            if len(vals) <= MIN_SIBLINGS:
                continue
            med = statistics.median(v for _, v in vals)
            mad = statistics.median(abs(v - med) for _, v in vals)
            far = max(3.5 * 1.4826 * mad, least if least >= 1 else least * med)
            for unit, v in vals:
                if (v - med) * bad > far:
                    out.setdefault(unit, []).append(f"{label.lower()} {v:g} {u}, the others {med:g}")
    return out


def latest_reports(c):
    return {r["unit"]: json.loads(r["report"]) for r in c.execute(
        "SELECT unit, report FROM reports WHERE id IN (SELECT MAX(id) FROM reports GROUP BY unit)")}


def approved(c, unit):
    """Looked at and approved by hand since its last test?"""
    e = c.execute("SELECT kind FROM events WHERE unit=? AND kind IN ('tested','approved','reopened') "
                  "ORDER BY id DESC LIMIT 1", (unit,)).fetchone()
    return bool(e) and e["kind"] == "approved"


def units():
    """Every unit with its state, newest first."""
    now = int(time.time())
    out = []
    with DB_LOCK, db() as c:
        rows = c.execute("SELECT * FROM units ORDER BY last_seen DESC").fetchall()
        odd = unusual(latest_reports(c))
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
                "unusual": [] if testing or approved(c, u["unit"]) else odd.get(u["unit"], []),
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
.bad{color:var(--bad)}.warn{color:var(--warn);white-space:normal}td .warn{display:inline-block;min-width:220px}
button{font:inherit;padding:8px 14px;border-radius:8px;border:1px solid var(--line);background:var(--card);color:var(--fg);cursor:pointer}
button:hover{border-color:var(--acc)}textarea{font:inherit;width:100%;max-width:640px;display:block;margin:8px 0;padding:8px 10px;
background:var(--card);color:var(--fg);border:1px solid var(--line);border-radius:8px}
.bar{height:10px;border-radius:0 4px 4px 0;background:var(--info);min-width:3px}.strip{margin:0 0 20px;max-width:900px}
.strip b{font-weight:500}svg{display:block;width:100%;height:auto}svg a circle:hover{stroke:var(--fg);stroke-width:2}
@media print{:root{color-scheme:light;--bg:#fff;--card:#fff;--line:#ccc;--fg:#000;--mut:#555}header,.noprint{display:none}}h2{font-size:16px;margin:22px 0 8px}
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
                    for n, h in (("Units", "/"), ("Pack", "/pack"), ("Quality", "/quality"), ("Reports (CSV)", "/reports.csv")))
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
    bk = (f'<p class="bad">Backup failed: {esc(BACKUP["error"])}</p>' if BACKUP["error"] else "")
    s = bk + (f'<p class="mut">Snapshot: height {esc(snap.get("height"))}, {snap.get("bytes", 0) / 1e9:.1f} GB, '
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
        elif u["unusual"] and u["state"] == "pass":
            what = '<span class="warn">unusual: ' + esc("; ".join(u["unusual"])) + "</span>"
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
        body += (f'<p class="mut noprint">Last progress: {esc(prog.get("phase"))} · {esc(prog.get("step"))} · '
                 f'{ago(u["last_seen"])} from {esc(u["ip"])}</p>')
    with DB_LOCK, db() as c:
        events = c.execute("SELECT * FROM events WHERE unit=? ORDER BY id", (unit,)).fetchall()
        odd = [] if approved(c, unit) else unusual(latest_reports(c)).get(unit, [])
    if odd:
        body += f'<p class="warn">Stands out from the other units: {esc("; ".join(odd))}</p>'
    if events:
        lines = ""
        for e in events:
            d = json.loads(e["detail"])
            text = d.get("note") or (d.get("result", "") + (": " + ", ".join(d["failed"]) if d.get("failed") else ""))
            lines += (f'<tr><td>{datetime.datetime.fromtimestamp(e["at"]):%Y-%m-%d %H:%M}</td><td>{esc(e["kind"])}</td>'
                      f'<td class="mut">{esc(text)}</td></tr>')
        body += f'<h2>History</h2><div class="scroll"><table>{lines}</table></div>'
    kinds = ["reopened"] if u["shipped"] else ["approved", "note"]
    body += ('<div class="noprint"><textarea id="note" rows="2" placeholder="What you saw or did"></textarea>'
             + " ".join(f'<button data-kind="{k}">{EVENTS[k]}</button>' for k in kinds)
             + f' <span id="err" class="bad"></span></div><script>const UNIT="{unit}";{EVENT_JS}</script>')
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


EVENT_JS = """
document.querySelectorAll('button[data-kind]').forEach(b=>b.onclick=async()=>{
 const r=await fetch('/api/event',{method:'POST',headers:{'Content-Type':'application/json'},
  body:JSON.stringify({unit:UNIT,kind:b.dataset.kind,note:document.getElementById('note').value})});
 if(r.ok)location.reload();else document.getElementById('err').textContent=(await r.json()).error});
"""


def strip(m, vals, odd):
    """One measurement of every unit as a row of dots; the unusual ones are marked and named."""
    label, u, _, _ = METRICS[m]
    lo, hi = min(v for _, v in vals), max(v for _, v in vals)
    span = (hi - lo) or 1
    x = lambda v: 20 + (v - lo) / span * 860
    med = statistics.median(v for _, v in vals)
    used, dots = {}, ""
    for unit, v in sorted(vals, key=lambda t: t[1]):
        col = round(x(v) / 12)
        n = used[col] = used.get(col, -1) + 1                       # equal values stack upwards
        mark = any(w.startswith(label.lower()) for w in odd.get(unit, []))
        cx, cy = x(v), 58 - min(n, 4) * 11
        dots += (f'<a href="/unit/{esc(unit)}"><circle cx="{cx:.1f}" cy="{cy}" r="5" fill="var(--{"warn" if mark else "info"})">'
                 f'<title>{esc(unit)}: {v:g} {u}</title></circle></a>')
        if mark:
            dots += (f'<text x="{cx:.1f}" y="{cy - 9}" font-size="12" fill="var(--fg)" '
                     f'text-anchor="{"end" if cx > 450 else "start"}">⚠ {esc(unit)}</text>')
    return (f'<div class="strip"><b>{esc(label)}</b> <span class="mut">median {med:g} {u} · {len(vals)} units</span>'
            f'<svg viewBox="0 0 900 84" role="img" aria-label="{esc(label)} of every unit">'
            f'<line x1="20" x2="880" y1="66" y2="66" stroke="var(--line)"/>'
            f'<line x1="{x(med):.1f}" x2="{x(med):.1f}" y1="10" y2="66" stroke="var(--mut)" stroke-dasharray="3 3"/>{dots}'
            f'<text x="20" y="81" font-size="12" fill="var(--mut)">{lo:g} {u}</text>'
            f'<text x="880" y="81" font-size="12" fill="var(--mut)" text-anchor="end">{hi:g} {u}</text></svg></div>')


def quality():
    with DB_LOCK, db() as c:
        reps = c.execute("SELECT unit, result, received, report FROM reports ORDER BY id").fetchall()
        last, wrong = latest_reports(c), verify_log(c)
    odd = unusual(last)
    first, why, days = {}, {}, {}
    for r in reps:
        first.setdefault(r["unit"], r["result"])
        for f in json.loads(r["report"]).get("failed") or []:
            why[f] = why.get(f, 0) + 1
        d = days.setdefault(f'{datetime.datetime.fromtimestamp(r["received"]):%Y-%m-%d}', [0, 0])
        d[r["result"] == "fail"] += 1
    n = len(first)
    ok = sum(1 for v in first.values() if v == "pass")
    tiles = [("units tested", n), ("passed first time", f"{ok / n * 100:.0f} %" if n else "–"),
             ("tests run", len(reps)), ("unusual units", len(odd))]
    body = '<div class="tiles">' + "".join(
        f'<div class="tile"><div class="n">{esc(v)}</div><div class="l">{esc(k)}</div></div>' for k, v in tiles) + "</div>"
    body += (f'<p class="bad">Records have been changed: {esc(wrong)}</p>' if wrong else
             '<p class="mut">Records checked: nothing has been changed since it was written. '
             + (f'Last backup {ago(BACKUP["at"])}.' if BACKUP["at"] else "No backup yet since the station started.") + "</p>")
    if BACKUP["error"]:
        body += f'<p class="bad">Backup failed: {esc(BACKUP["error"])}</p>'
    if why:
        top = max(why.values())
        body += '<h2>What fails</h2><table style="max-width:640px">' + "".join(
            f'<tr><td>{esc(k)}</td><td style="width:60%"><div class="bar" style="width:{v / top * 100:.0f}%"></div></td><td>{v}</td></tr>'
            for k, v in sorted(why.items(), key=lambda t: -t[1])) + "</table>"
    strips = ""
    for m in METRICS:
        vals = [(u, r["metrics"][m]) for u, r in last.items() if isinstance((r.get("metrics") or {}).get(m), (int, float))]
        if len(vals) > 1:
            strips += strip(m, vals, odd)
    if strips:
        body += ('<h2>Every unit, side by side</h2><p class="mut">One dot per unit (its latest test), dashed line = median. '
                 f'⚠ = far from the others. Marking starts at {MIN_SIBLINGS + 1} units.</p>' + strips)
    if days:
        body += '<h2>Tests per day</h2><table style="max-width:640px"><tr><th>Day</th><th>Passed</th><th>Failed</th></tr>' + "".join(
            f"<tr><td>{d}</td><td>{a}</td><td>{b}</td></tr>" for d, (a, b) in sorted(days.items(), reverse=True)[:60]) + "</table>"
    return page("Quality", body, "Quality", refresh=60)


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
                "max_temp", "card", "download", "link", "shipped", *METRICS])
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
                        if shipped.get(r["unit"]) else "",
                        *[(rep.get("metrics") or {}).get(m, "") for m in METRICS]])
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
        if "application/json" not in (self.headers.get("Content-Type") or ""):   # no posts from other web pages
            self.close_connection = True
            self.json(415, {"error": "send application/json"})
            return None
        if n > MAX_BODY:
            self.close_connection = True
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
        if path == "/quality":
            return self.send(200, quality())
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
                gone = is_shipped(c, unit)
                if not gone:
                    touch_unit(c, unit, ip, keep)
            return self.json(403, {"error": "shipped"}) if gone else self.json(200, {"ok": True})
        if path == "/api/report":
            d = self.body_json()
            if d is None:
                return
            unit = d.get("unit")
            if not isinstance(unit, str) or not UNIT_RE.fullmatch(unit):
                return self.json(400, {"error": "no valid unit"})
            if d.get("result") not in ("pass", "fail") or not isinstance(d.get("checks"), list):
                return self.json(400, {"error": "result must be pass or fail, with checks"})
            text = json.dumps(d, sort_keys=True)
            digest = hashlib.sha256(text.encode()).hexdigest()
            with DB_LOCK, db() as c:
                if is_shipped(c, unit):
                    return self.json(403, {"error": "shipped"})
                touch_unit(c, unit, ip)
                # a node that missed our answer sends the same report again: stored once
                if not c.execute("SELECT 1 FROM reports WHERE digest=?", (digest,)).fetchone():
                    c.execute("INSERT INTO reports(unit, received, ip, result, report, digest) VALUES(?,?,?,?,?,?)",
                              (unit, int(time.time()), ip, d["result"], text, digest))
                    log_event(c, unit, "tested", result=d["result"], failed=d.get("failed") or [], digest=digest)
            self.log_message("report %s %s", unit, d["result"])
            return self.json(200, {"ok": True})
        if path == "/api/ship":
            d = self.body_json()
            if d is None:
                return
            return self.json(200, ship(str(d.get("scan") or d.get("unit") or "")))
        if path == "/api/event":
            d = self.body_json()
            if d is None:
                return
            unit, kind, note = str(d.get("unit")), d.get("kind"), str(d.get("note") or "").strip()[:1000]
            with DB_LOCK, db() as c:
                u = c.execute("SELECT * FROM units WHERE unit=?", (unit,)).fetchone()
                if not u or kind not in EVENTS:
                    return self.json(400, {"error": "unknown unit or event"})
                if bool(u["shipped"]) != (kind == "reopened"):
                    return self.json(409, {"error": "the unit is shipped: take it back for testing first" if u["shipped"]
                                           else "the unit is not shipped"})
                if kind in ("approved", "note") and not note:
                    return self.json(400, {"error": "write a few words first"})
                if kind == "reopened":
                    c.execute("UPDATE units SET shipped=NULL WHERE unit=?", (unit,))
                log_event(c, unit, kind, note=note)
            return self.json(200, {"ok": True})
        self.json(404, {"error": "not found"})


def is_shipped(c, unit):
    u = c.execute("SELECT shipped FROM units WHERE unit=?", (unit,)).fetchone()
    return bool(u and u["shipped"])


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
        e = c.execute("SELECT kind FROM events WHERE unit=? AND kind IN ('tested','reopened') ORDER BY id DESC LIMIT 1",
                      (unit,)).fetchone()
        if e and e["kind"] == "reopened":
            return {"ok": False, "unit": unit, "message": f"{unit} was taken back: test it again first"}
        odd = [] if approved(c, unit) else unusual(latest_reports(c)).get(unit, [])
        if odd:
            return {"ok": False, "unit": unit, "message": f"{unit} passed but stands out: {'; '.join(odd)}. "
                                                          "Look at it, then approve it on its page."}
        c.execute("UPDATE units SET shipped=? WHERE unit=?", (int(time.time()), unit))
        log_event(c, unit, "shipped")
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
    ap.add_argument("--snapshot", type=Path, help="folder with snapshot.json + chain.redb")
    ap.add_argument("--data", type=Path, default=Path.home() / ".xkr-station", help="live database; not a synced folder")
    ap.add_argument("--backup", type=Path,
                    default=Path(__file__).resolve().parent.parent / "production" / "station-backup",
                    help="where checked copies go: another disk or a synced folder")
    ap.add_argument("--backup-every", type=int, default=60, help=argparse.SUPPRESS)
    ap.add_argument("--verify", action="store_true", help="check that no record was changed, then exit")
    ap.add_argument("--port", type=int, default=8100)
    ap.add_argument("--bind", default="0.0.0.0")
    ap.add_argument("--burn-minutes", type=int, default=60, help="for the FACTORY_TEST file it hands out")
    ap.add_argument("--sync-minutes", type=int, default=90)
    ap.add_argument("--quiet", action="store_true")
    A = ap.parse_args()
    init_db()
    if A.verify:
        with db() as c:
            wrong = verify_log(c)
        sys.exit(f"CHANGED: {wrong}" if wrong else print("records are as they were written"))
    if not A.snapshot:
        ap.error("--snapshot is needed")
    threading.Thread(target=backup_loop, daemon=True).start()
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
