#!/usr/bin/env python3
"""XKR Node web panel.

Python standard library only. Runs as the unprivileged user `xkr-panel`; anything that needs
root goes through `sudo -n /usr/local/sbin/xkr-admin <command>`, which accepts a fixed list
of commands.

  first visit   -> setup: the owner chooses a password
  later visits  -> login with that password
  dashboard     -> sync, peers, disk, temperature, node mode, invite QR, updates, reset

There is no default password. Until a password is set, the panel only accepts the setup form,
and the first person to open it on the local network chooses the password. A RESET file on the
XKRCONF drive (or a factory reset) opens setup again.

Environment (production values in xkr-panel.service; dev/run-dev.sh overrides them):
  XKR_STATE_DIR   /var/lib/xkr-node          unit.json, auth.json, settings.json
  XKR_RPC         http://127.0.0.1:11898     xkrd RPC (loopback only)
  XKR_ADMIN       sudo -n /usr/local/sbin/xkr-admin
  XKR_TLS_DIR     /etc/xkr-node/tls          cert.pem / key.pem; empty -> plain HTTP
  XKR_HTTPS_PORT  443    XKR_HTTP_PORT 80    (HTTP only redirects when TLS is on)
  XKR_BIND        ::  (dual-stack)
  XKR_JOURNAL     journalctl -u xkrd -o cat --no-pager -n 4000
"""

import bisect
import calendar
import collections
import hashlib
import hmac
import http.server
import ipaddress
import json
import os
import re
import secrets
import shlex
import signal
import socket
import ssl
import subprocess
import sys
import threading
import time
import urllib.request
from pathlib import Path

STATE_DIR = Path(os.environ.get("XKR_STATE_DIR", "/var/lib/xkr-node"))
RPC = os.environ.get("XKR_RPC", "http://127.0.0.1:11898")
ADMIN = shlex.split(os.environ.get("XKR_ADMIN", "sudo -n /usr/local/sbin/xkr-admin"))
TLS_DIR = os.environ.get("XKR_TLS_DIR", "/etc/xkr-node/tls")
HTTPS_PORT = int(os.environ.get("XKR_HTTPS_PORT", "443"))
HTTP_PORT = int(os.environ.get("XKR_HTTP_PORT", "80"))
BIND = os.environ.get("XKR_BIND", "::")
JOURNAL = shlex.split(os.environ.get("XKR_JOURNAL", "journalctl -u xkrd -o cat --no-pager -n 4000"))
STATIC = Path(__file__).with_name("static")
BOARD_FILE = Path(os.environ.get("XKR_BOARD_FILE", "/etc/xkr-node/board"))
VERSION_FILE = Path(os.environ.get("XKR_VERSION_FILE", "/etc/xkr-node/image-version"))

SESSION_TTL = 12 * 3600
SCRYPT = dict(n=2 ** 14, r=8, p=1, dklen=32)  # ~16 MiB, ~0.1 s on a Cortex-A53
MIN_PASSWORD = 10
HOSTNAME_RE = re.compile(r"^[A-Za-z0-9]([A-Za-z0-9.-]{0,251}[A-Za-z0-9])?$")
ADDRESS_RE = re.compile(r"^(SEKR|Xkr)[1-9A-HJ-NP-Za-km-z]{80,110}$")
LED_COLOURS = {"auto", "teal", "green", "blue", "purple", "white", "off"}

DEFAULT_SETTINGS = {
    "mode": "public",  # public | private
    "hugin": True,  # run the Hugin relay
    "hugin_payout": "",  # empty -> xkrd's default (donation to the Hugin developers)
    "p2pool": None,  # None -> board default (XKR_P2POOL in board.env)
    "public_name": "",  # optional DNS name (dynamic DNS) wallets use to reach a port-forwarded node
    "led_brightness": 40,  # percent
    "led_colour": "auto",
    "auto_update": True,  # install signed xkrd updates by itself (xkr-update.timer, nightly)
    "guide_done": False,  # the panel's first-start guide was finished (or skipped)
    "mining": False,  # spare-power mining into this node's p2pool (xkr-miner.service)
    "mining_threads": 1,  # 1..half the cores
}
REBOOT_FLAG = Path(os.environ.get("XKR_REBOOT_FLAG", "/run/reboot-required"))
MINER_STATE = Path(os.environ.get("XKR_MINER_STATE", "/run/xkr-miner.state"))  # xkr-miner-guard
MINING_MAX_THREADS = max(1, (os.cpu_count() or 2) // 2)

_lock = threading.Lock()
_sessions = {}  # token -> expiry
_failures = {"count": 0, "until": 0.0}  # global login backoff (one owner, so global is fine)


# ---------------------------------------------------------------- state files

def _read_json(name, default=None):
    try:
        return json.loads((STATE_DIR / name).read_text())
    except (FileNotFoundError, ValueError):
        return default


def _write_json(name, data, mode=0o600):
    path = STATE_DIR / name
    tmp = path.with_suffix(".tmp")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, mode)
    with os.fdopen(fd, "w") as f:
        json.dump(data, f, indent=1)
        f.flush()
        os.fsync(f.fileno())
    os.replace(tmp, path)


def _hash(secret, salt_hex, params=None):
    p = dict(SCRYPT, **(params or {}))
    return hashlib.scrypt(secret.encode(), salt=bytes.fromhex(salt_hex),
                          n=p["n"], r=p["r"], p=p["p"], dklen=p["dklen"],
                          maxmem=256 * 1024 * 1024).hex()


def _new_hash(secret):
    salt = secrets.token_hex(16)
    return {"salt": salt, "hash": _hash(secret, salt), "params": SCRYPT}


def _check_hash(secret, rec):
    if not rec:
        return False
    try:
        got = _hash(secret, rec["salt"], rec.get("params"))
    except (KeyError, ValueError):
        return False
    return hmac.compare_digest(got, rec["hash"])


def setup_needed():
    return _read_json("auth.json") is None


def settings():
    s = dict(DEFAULT_SETTINGS)
    s.update(_read_json("settings.json", {}) or {})
    s["p2pool_default"] = board_env().get("XKR_P2POOL") == "1"
    s["mining_max_threads"] = MINING_MAX_THREADS
    return s


def p2pool_on(s):
    return s["p2pool_default"] if s.get("p2pool") is None else bool(s["p2pool"])


def miner_info(s, node):
    """Mining as the panel shows it, or None while mining is off. State, reason and this miner's
    own hashrate and shares come from xkr-miner-guard (/run/xkr-miner.state). xkrd's p2pool
    totals count every miner on its stratum (open to anyone on a public node), so only the
    p2pool-chain shares come from there, as the node's."""
    if not s.get("mining"):
        return None
    try:
        g = json.loads(MINER_STATE.read_text())
    except (OSError, ValueError):
        g = {"state": "starting", "reason": ""}
    else:
        if time.time() - g.get("updated", 0) > 90:  # the guard timer has stopped
            g.update(state="error", reason="the miner guard is not running")
    p = (node or {}).get("p2pool") or {}
    return {
        "state": g.get("state"),
        "reason": g.get("reason", ""),
        "temp_c": g.get("temp_c"),
        "hashrate": g.get("hashrate") if g.get("state") == "mining" else None,
        "accepted": g.get("accepted") or 0,
        "rejected": g.get("rejected") or 0,
        "node_shares": p.get("shares_found", 0),
        "node_blocks": p.get("blocks_found", 0),
    }


def board_env():
    env = {}
    try:
        for line in Path(os.environ.get("XKR_BOARD_ENV", "/etc/xkr-node/board.env")).read_text().splitlines():
            k, _, v = line.partition("=")
            env[k.strip()] = v.strip().strip('"')
    except OSError:
        pass
    return env


def unit_info():
    unit = _read_json("unit.json", {}) or {}
    return {
        "unit": unit.get("unit", "XKR-DEV"),
        "board": BOARD_FILE.read_text().strip() if BOARD_FILE.exists() else "dev",
        "image": VERSION_FILE.read_text().strip() if VERSION_FILE.exists() else "dev",
        "hostname": socket.gethostname(),
    }


# ---------------------------------------------------------------- helpers

def admin(*args, timeout=60):
    try:
        r = subprocess.run(ADMIN + list(args), capture_output=True, text=True, timeout=timeout)
    except (OSError, subprocess.TimeoutExpired) as e:
        return False, str(e)
    return r.returncode == 0, (r.stdout + r.stderr).strip()


def ssh_info():
    """Whether SSH is on and which key it lets in (xkr-admin reads the root-owned parts)."""
    ok, out = admin("ssh-status", timeout=10)
    try:
        return json.loads(out.splitlines()[-1]) if ok else {"error": out}
    except (ValueError, IndexError):
        return {"error": out or "no answer"}


def update_info():
    """Cached update state (xkr-admin writes it on every check, nightly and on "Check now"),
    plus whether an OS update is waiting for a reboot. Never runs a check itself."""
    u = _read_json("update-state.json", {}) or {}
    pick = ("checked", "check_error", "current", "latest", "available", "notes", "failed", "last_result",
            "node_current", "node_latest", "node_available", "node_notes", "node_failed", "node_state", "node_started")
    out = {k: u.get(k) for k in pick}
    out["failed"] = out["failed"] or []
    out["node_failed"] = out["node_failed"] or []
    if not out["node_current"]:
        for f in ("node-version", "image-version"):
            try:
                out["node_current"] = Path("/etc/xkr-node", f).read_text().strip()
                break
            except OSError:
                pass
    # a run that died without writing its result (power cut): not "installing" forever
    if out["node_state"] == "installing" and time.time() - (out["node_started"] or 0) > 900:
        out["node_state"] = None
    out["auto_update"] = bool(settings().get("auto_update", True))
    out["reboot_required"] = REBOOT_FLAG.exists()
    try:
        out["reboot_packages"] = [p for p in Path(str(REBOOT_FLAG) + ".pkgs").read_text().split() if p][:20]
    except OSError:
        out["reboot_packages"] = []
    return out


UPTIME = Path("/proc/uptime")


def rpc_status():
    try:
        with urllib.request.urlopen(RPC + "/status", timeout=3) as r:
            s = json.loads(r.read())
    except urllib.error.HTTPError as e:  # after a long sync xkrd repacks its database and answers 500
        busy = b"maintenance in progress" in e.read(4096)
        return {"error": str(e), "maintenance": busy}
    except Exception as e:  # node down, starting, or busy
        return {"error": str(e)}
    # xkrd counts from the clock time it started at. Without a clock battery that is an old date until
    # the time arrives from the internet, so never longer than the device has been on.
    try:
        s["uptime"] = min(s["uptime"], int(float(UPTIME.read_text().split()[0])))
    except (OSError, KeyError, TypeError, ValueError):
        pass
    return s


# What xkrd is busy with while it gives no figures, followed in its own log. Only the lines that matter:
# it writes hundreds a minute while it packs.
WORK_LINES = 'starting xkrd|xkrd running|shutdown step|"step":"Storage"|initial sync complete|database maintenance(:| done| failed)'
_work = {"polled": 0.0, "kind": None, "since": None, "part": None, "percent": None}
_work_lock = threading.Lock()


def _work_event(f, t):
    """One log line. The kind changes: restarting, starting, checking, packing, or running."""
    msg, status = str(f.get("message", "")), str(f.get("status", ""))

    def now_is(kind, part=None, percent=None):
        if _work["kind"] != kind:
            _work.update(kind=kind, since=t)
        _work.update(part=part, percent=percent)

    if msg == "shutdown step":
        now_is("restarting")
    elif msg == "starting xkrd" or f.get("outcome"):  # the outcome: the database is open
        now_is("starting")
    elif msg == "xkrd running" or msg.startswith(("database maintenance done", "database maintenance failed")):
        now_is("running")
    elif msg.startswith("initial sync complete"):
        now_is("packing", 1)  # reads all of it first
    elif msg.startswith("database maintenance: compacting"):
        now_is("packing", 3)
    elif msg.startswith("database maintenance: ") or status.startswith("finishing an interrupted repack"):
        now_is("packing", 2)
    elif status.startswith("checking the database"):
        pct = re.search(r"~(\d+) % read", status)  # past 100 % it only says how much it has read
        now_is("checking", percent=min(99, int(pct[1])) if pct else 99 if " read" in status else None)


def node_work(packing):
    with _work_lock:
        if time.time() - _work["polled"] >= 4:
            since = _work["polled"] - 5 if _work["polled"] else time.time() - 3 * 3600
            _work["polled"] = time.time()
            try:
                out = subprocess.run(JOURNAL + [f"--since=@{int(since)}", "--case-sensitive=yes", "--grep", WORK_LINES],
                                     capture_output=True, text=True, timeout=20).stdout
            except (OSError, subprocess.TimeoutExpired):
                out = ""
            for line in out.splitlines():
                try:
                    ev = json.loads(line)
                    _work_event(ev.get("fields", ev), calendar.timegm(time.strptime(ev["timestamp"][:19], "%Y-%m-%dT%H:%M:%S")))
                except (ValueError, KeyError, TypeError, AttributeError):
                    continue
        w = {k: _work[k] for k in ("kind", "part", "percent")}
        since = _work["since"]
        if packing and w["kind"] != "packing":
            w, since = {"kind": "packing", "part": None, "percent": None}, None
        if since is not None:
            since = max(0, int(time.time() - since))
            try:  # the clock may have jumped (no clock battery)
                since = min(since, int(float(UPTIME.read_text().split()[0])))
            except (OSError, ValueError):
                pass
        return {**w, "seconds": since}


# The Node page's graphs: one sample a minute, the last 24 hours, in memory only (no SD-card
# writes; a panel restart starts them again). About 1 440 small dicts.
HISTORY_EVERY = max(1, int(os.environ.get("XKR_HISTORY_INTERVAL", "60")))
HISTORY = collections.deque(maxlen=1440)
# The graphs survive a panel restart (updates) and a reboot. Every sample goes to /run (RAM, no
# SD-card wear); the state dir gets a copy every 30 minutes and when the panel stops, so a reboot
# loses at most the last half hour. About 100 KB for a full day.
HISTORY_RUN = Path(os.environ.get("XKR_HISTORY_RUN", "/run/xkr-panel/history.json"))
HISTORY_DISK = STATE_DIR / "history.json"
WORK_RUN = HISTORY_RUN.with_name("work.json")
HISTORY_DISK_EVERY = 1800
_history_disk_t = 0.0


def history_load():
    best = []
    for f in (HISTORY_RUN, HISTORY_DISK):
        try:
            pts = json.loads(f.read_text())
            if isinstance(pts, list) and pts and (not best or pts[-1].get("t", 0) > best[-1].get("t", 0)):
                best = pts
        except (OSError, ValueError, AttributeError):
            pass
    cut = time.time() - 86400
    HISTORY.extend(p for p in best if isinstance(p, dict) and isinstance(p.get("t"), int) and p["t"] > cut)


def history_save(disk=False):
    global _history_disk_t
    data = json.dumps(list(HISTORY), separators=(",", ":"))
    for f in ((HISTORY_RUN, HISTORY_DISK) if disk else (HISTORY_RUN,)):
        try:
            tmp = f.with_name(f.name + ".tmp")
            tmp.write_text(data)
            os.replace(tmp, f)
        except OSError as e:
            print(f"history: cannot save {f}: {e}", file=sys.stderr, flush=True)
    if disk:
        _history_disk_t = time.time()


if os.environ.get("XKR_HISTORY_SEED"):  # dev/run-dev.sh: a made-up day, so the graphs can be checked
    HISTORY.extend(json.loads(Path(os.environ["XKR_HISTORY_SEED"]).read_text()))
else:
    history_load()


BOOTSTRAP_STATE = Path(os.environ.get("XKR_BOOTSTRAP_STATE", "/run/xkr-bootstrap.json"))


def bootstrap_info():
    """xkr-bootstrap's progress while it fetches the chain; a failure stays visible for 6 hours."""
    try:
        b = json.loads(BOOTSTRAP_STATE.read_text())
    except (OSError, ValueError):
        return None
    st = b.get("state")
    if st in ("starting", "downloading", "checking", "verifying"):
        return b
    if st == "failed" and time.time() - (b.get("finished") or 0) < 6 * 3600:
        return b
    return None


# Time left of a sync. Later blocks hold far more data than early ones, so blocks left / blocks a second
# is much too short. sync-work.json says how much work the chain is up to some heights (measured on a
# real sync, dev/sync-work.py); the speed is the average over the last 15 minutes.
try:
    SYNC_WORK = json.loads(Path(os.environ.get("XKR_SYNC_WORK", Path(__file__).with_name("sync-work.json"))).read_text())
except (OSError, ValueError):
    SYNC_WORK = []
if len(SYNC_WORK) < 2:
    SYNC_WORK = [[0, 0], [1, 1]]  # no table: every block counts the same
SYNC = collections.deque(maxlen=16)  # (monotonic time, height): the clock jumps when the time arrives


def sync_work(height):
    i = min(max(1, bisect.bisect_left(SYNC_WORK, [height])), len(SYNC_WORK) - 1)
    (h0, w0), (h1, w1) = SYNC_WORK[i - 1], SYNC_WORK[i]  # past the table: as the last part of it
    return w0 + (height - h0) * (w1 - w0) / (h1 - h0)


def sync_sample(node):
    height = node.get("height")
    if node.get("synced") or height is None or (SYNC and height < SYNC[-1][1]):
        SYNC.clear()
    if height is not None and not node.get("synced"):
        SYNC.append((time.monotonic(), height))


def sync_left(node):
    """Seconds until the node is up to date; None until there are 3 minutes to go by, or while it stands still."""
    pts = list(SYNC)
    height, net = node.get("height"), node.get("network_height")
    if node.get("synced") or not height or not net or len(pts) < 4:
        return None
    done = sync_work(pts[-1][1]) - sync_work(pts[0][1])
    if done <= 0:
        return None
    return round(max(0, sync_work(net) - sync_work(height)) * (pts[-1][0] - pts[0][0]) / done)


def history_sample():
    node, p = rpc_status(), {"t": int(time.time())}
    if not node.get("error"):
        sync_sample(node)
        p["height"] = node.get("height")
        p["peers"] = (node.get("peers") or {}).get("total")
        p["hugin"] = (node.get("hugin") or {}).get("clients") if node.get("hugin") else None
    try:  # for the light (led.py), which shows the progress of a database check
        if node.get("error"):
            WORK_RUN.write_text(json.dumps(node_work(node.get("maintenance", False))))
        else:
            WORK_RUN.unlink(missing_ok=True)
    except OSError:
        pass
    try:
        p["temp"] = round(max(int(x.read_text()) / 1000 for x in Path("/sys/class/thermal").glob("thermal_zone*/temp")), 1)
    except (OSError, ValueError):
        pass
    try:
        mem = dict(l.split(":", 1) for l in Path("/proc/meminfo").read_text().splitlines())
        total, avail = int(mem["MemTotal"].split()[0]), int(mem["MemAvailable"].split()[0])
        p["mem"] = round((total - avail) / total, 4)
    except (OSError, KeyError, ValueError, ZeroDivisionError):
        pass
    HISTORY.append(p)
    history_save(disk=time.time() - _history_disk_t >= HISTORY_DISK_EVERY)


def history_loop():
    while True:
        try:
            history_sample()
        except Exception as e:  # never let the graphs take the panel down
            print(f"history: {e}", file=sys.stderr, flush=True)
        time.sleep(HISTORY_EVERY)


def system_info():
    info = {}
    try:
        info["uptime"] = float(UPTIME.read_text().split()[0])
    except OSError:
        pass
    try:
        temps = [int(p.read_text()) / 1000 for p in Path("/sys/class/thermal").glob("thermal_zone*/temp")]
        if temps:
            info["temp_c"] = round(max(temps), 1)
    except (OSError, ValueError):
        pass
    try:
        mem = dict(l.split(":", 1) for l in Path("/proc/meminfo").read_text().splitlines())
        info["mem_total"] = int(mem["MemTotal"].split()[0]) * 1024
        info["mem_avail"] = int(mem["MemAvailable"].split()[0]) * 1024
    except (OSError, KeyError, ValueError):
        pass
    for key, path in (("disk", "/var/lib/xkr"), ("root", "/")):
        p = path if os.path.exists(path) else str(STATE_DIR)
        st = os.statvfs(p)
        info[key] = {"total": st.f_blocks * st.f_frsize, "free": st.f_bavail * st.f_frsize}
    info["addresses"] = lan_addresses()
    return info


def lan_addresses():
    out = []
    try:
        r = subprocess.run(["ip", "-j", "-4", "addr"], capture_output=True, text=True, timeout=3)
        for link in json.loads(r.stdout or "[]"):
            for a in link.get("addr_info", []):
                if a.get("scope") == "global":
                    out.append(a["local"])
    except (OSError, ValueError, subprocess.TimeoutExpired):
        pass
    return out


_invite_cache = {"t": 0.0, "v": {}}


def invites():
    """The private node's invites, from xkrd's own log (it prints them when the private topics
    are announced; there is no RPC for them). JSON log lines, with or without `fields`."""
    if time.time() - _invite_cache["t"] < 20:
        return _invite_cache["v"]
    found = {}
    try:
        r = subprocess.run(JOURNAL, capture_output=True, text=True, timeout=10)
        lines = r.stdout.splitlines()
    except (OSError, subprocess.TimeoutExpired):
        lines = []
    for line in lines:
        if "invite" not in line:
            continue
        try:
            ev = json.loads(line)
        except ValueError:
            continue
        f = ev.get("fields", ev)
        msg, inv = f.get("message", ""), f.get("invite", "")
        if not inv:
            continue
        if msg.startswith("private node invite"):
            found["node"] = inv  # xkr:… for xkrwallet -r / other xkrd --private-peer
        elif msg.startswith("Hugin app invite"):
            found["hugin"] = inv
    _invite_cache.update(t=time.time(), v=found)
    return found


def qr_svg(text):
    try:
        r = subprocess.run(["qrencode", "-t", "SVG", "-m", "2", "-l", "M", "-o", "-", text],
                           capture_output=True, text=True, timeout=5)
        if r.returncode == 0 and "<svg" in r.stdout:
            return r.stdout[r.stdout.index("<svg"):]
    except OSError:
        pass
    return ""


def recent_log(n=150):
    try:
        r = subprocess.run(JOURNAL, capture_output=True, text=True, timeout=10)
    except (OSError, subprocess.TimeoutExpired):
        return []
    out = []
    for line in r.stdout.splitlines()[-n:]:
        try:
            ev = json.loads(line)
            f = ev.get("fields", ev)
            extra = " ".join(f"{k}={v}" for k, v in f.items() if k not in ("message", "invite"))
            out.append(f'{ev.get("timestamp", "")[:19]} {ev.get("level", "")[:5]} {f.get("message", "")} {extra}'.strip())
        except ValueError:
            out.append(line)
    return out


# ---------------------------------------------------------------- HTTP

class Handler(http.server.BaseHTTPRequestHandler):
    server_version = "xkr-node"
    sys_version = ""

    def log_message(self, fmt, *args):  # keep the journal quiet: no per-request lines
        pass

    # -- plumbing
    def _send(self, code, body=b"", ctype="application/json", headers=None):
        if isinstance(body, (dict, list)):
            body = json.dumps(body).encode()
        elif isinstance(body, str):
            body = body.encode()
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("X-Frame-Options", "DENY")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("Content-Security-Policy",
                         "default-src 'self'; img-src 'self' data:; style-src 'self' 'unsafe-inline'; "
                         "script-src 'self'; frame-ancestors 'none'; form-action 'self'")
        if self.server.tls:
            self.send_header("Strict-Transport-Security", "max-age=31536000")
        for k, v in (headers or {}).items():
            self.send_header(k, v)
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(body)

    def _body(self):
        n = int(self.headers.get("Content-Length") or 0)
        if n > 64 * 1024:
            raise ValueError("too large")
        try:
            return json.loads(self.rfile.read(n) or b"{}")
        except ValueError:
            return {}

    def _token(self):
        for part in (self.headers.get("Cookie") or "").split(";"):
            k, _, v = part.strip().partition("=")
            if k == "xkr_session":
                return v
        return ""

    def _authed(self):
        t = self._token()
        with _lock:
            exp = _sessions.get(t)
            if exp and exp > time.time():
                _sessions[t] = time.time() + SESSION_TTL
                return True
            _sessions.pop(t, None)
        return False

    def _login_cookie(self):
        t = secrets.token_urlsafe(32)
        with _lock:
            now = time.time()
            for k in [k for k, e in _sessions.items() if e < now]:
                del _sessions[k]
            _sessions[t] = now + SESSION_TTL
        secure = "; Secure" if self.server.tls else ""
        return {"Set-Cookie": f"xkr_session={t}; Path=/; HttpOnly; SameSite=Strict{secure}; Max-Age={SESSION_TTL}"}

    def _same_origin(self):
        # Every state-changing request comes from our own fetch() with this header; a form
        # post from another site cannot set it (and the cookie is SameSite=Strict as well).
        return self.headers.get("X-XKR") == "1"

    def _local_client(self):
        try:
            ip = ipaddress.ip_address(self.client_address[0])
        except ValueError:
            return False
        if ip.version == 6 and ip.ipv4_mapped:
            ip = ip.ipv4_mapped
        return ip.is_private or ip.is_loopback or ip.is_link_local

    # -- routes
    def do_HEAD(self):
        self.do_GET()

    def do_GET(self):
        if not self._local_client():
            return self._send(403, {"error": "local network only"})
        path = self.path.split("?", 1)[0]
        if path == "/" or path == "/index.html":
            return self._static("index.html")
        if path.startswith("/static/"):
            return self._static(path[len("/static/"):])
        if path == "/api/state":
            return self._send(200, {"setup_needed": setup_needed(), "logged_in": self._authed(), **unit_info()})
        if not self._authed():
            return self._send(401, {"error": "login required"})
        if path == "/api/status":
            s, node = settings(), rpc_status()
            if not node.get("error"):
                node["sync_left"] = sync_left(node)
            else:
                node["work"] = node_work(node.pop("maintenance", False))
            return self._send(200, {"node": node, "system": system_info(), "settings": s,
                                    "miner": miner_info(s, node), "bootstrap": bootstrap_info(), **unit_info()})
        if path == "/api/history":
            return self._send(200, {"interval": HISTORY_EVERY, "points": list(HISTORY)})
        if path == "/api/invite":
            inv = invites()
            return self._send(200, {k: {"text": v, "qr": qr_svg(v)} for k, v in inv.items()})
        if path == "/api/log":
            return self._send(200, {"lines": recent_log()})
        if path == "/api/update":
            return self._send(200, update_info())
        if path == "/api/ssh":
            return self._send(200, ssh_info())
        return self._send(404, {"error": "not found"})

    def do_POST(self):
        if not self._local_client():
            return self._send(403, {"error": "local network only"})
        if not self._same_origin():
            return self._send(403, {"error": "bad origin"})
        path = self.path.split("?", 1)[0]
        try:
            body = self._body()
        except ValueError:
            return self._send(413, {"error": "too large"})
        if path == "/api/setup":
            return self._setup(body)
        if path == "/api/login":
            return self._login(body)
        if path == "/api/logout":
            with _lock:
                _sessions.pop(self._token(), None)
            return self._send(200, {"ok": True}, headers={"Set-Cookie": "xkr_session=; Path=/; Max-Age=0"})
        if not self._authed():
            return self._send(401, {"error": "login required"})
        if path == "/api/settings":
            return self._settings(body)
        if path == "/api/password":
            return self._password(body)
        if path == "/api/action":
            return self._action(body)
        return self._send(404, {"error": "not found"})

    def _static(self, name):
        p = (STATIC / name).resolve()
        if STATIC.resolve() not in p.parents or not p.is_file():
            return self._send(404, "not found", "text/plain")
        ctype = {".html": "text/html; charset=utf-8", ".js": "text/javascript", ".css": "text/css",
                 ".svg": "image/svg+xml", ".png": "image/png", ".ico": "image/x-icon",
                 ".woff2": "font/woff2", ".json": "application/json", ".webmanifest": "application/manifest+json"}.get(p.suffix, "application/octet-stream")
        return self._send(200, p.read_bytes(), ctype)

    def _throttled(self):
        with _lock:
            return _failures["until"] > time.time()

    def _failed(self):
        with _lock:
            _failures["count"] += 1
            # 3 free tries, then 2 s, 4 s, 8 s ... capped at 5 minutes
            if _failures["count"] > 3:
                _failures["until"] = time.time() + min(300, 2 ** (_failures["count"] - 3))

    def _ok(self):
        with _lock:
            _failures.update(count=0, until=0.0)

    def _setup(self, body):
        if not setup_needed():
            return self._send(409, {"error": "already set up"})
        pw = str(body.get("password", ""))
        if len(pw) < MIN_PASSWORD:
            return self._send(400, {"error": f"use at least {MIN_PASSWORD} characters"})
        _write_json("auth.json", {"password": _new_hash(pw), "set": int(time.time())})
        return self._send(200, {"ok": True}, headers=self._login_cookie())

    def _login(self, body):
        if self._throttled():
            return self._send(429, {"error": "too many attempts, wait a moment"})
        auth = _read_json("auth.json")
        if not auth or not _check_hash(str(body.get("password", "")), auth.get("password")):
            self._failed()
            time.sleep(0.5)
            return self._send(403, {"error": "wrong password"})
        self._ok()
        return self._send(200, {"ok": True}, headers=self._login_cookie())

    def _password(self, body):
        auth = _read_json("auth.json") or {}
        if not _check_hash(str(body.get("old", "")), auth.get("password")):
            self._failed()
            return self._send(403, {"error": "current password is wrong"})
        new = str(body.get("new", ""))
        if len(new) < MIN_PASSWORD:
            return self._send(400, {"error": f"use at least {MIN_PASSWORD} characters"})
        _write_json("auth.json", {"password": _new_hash(new), "set": int(time.time())})
        with _lock:  # log out every other browser
            _sessions.clear()
        return self._send(200, {"ok": True}, headers=self._login_cookie())

    def _settings(self, body):
        s = settings()
        if "mode" in body:
            if body["mode"] not in ("public", "private"):
                return self._send(400, {"error": "mode must be public or private"})
            s["mode"] = body["mode"]
        if "hugin" in body:
            s["hugin"] = bool(body["hugin"])
        if "p2pool" in body:
            s["p2pool"] = bool(body["p2pool"])
        if "hugin_payout" in body:
            a = str(body["hugin_payout"]).strip()
            if a and not ADDRESS_RE.match(a):
                return self._send(400, {"error": "that is not an XKR address"})
            s["hugin_payout"] = a
        if "public_name" in body:
            n = str(body["public_name"]).strip().lower()
            if n and not HOSTNAME_RE.match(n):
                return self._send(400, {"error": "that is not a host name (like mynode.example.com)"})
            s["public_name"] = n
        if "led_brightness" in body:
            try:
                s["led_brightness"] = max(0, min(100, int(body["led_brightness"])))
            except (TypeError, ValueError):
                return self._send(400, {"error": "brightness must be 0-100"})
        if "auto_update" in body:
            if not isinstance(body["auto_update"], bool):
                return self._send(400, {"error": "auto_update must be true or false"})
            s["auto_update"] = body["auto_update"]
        if "guide_done" in body:
            if not isinstance(body["guide_done"], bool):
                return self._send(400, {"error": "guide_done must be true or false"})
            s["guide_done"] = body["guide_done"]
        if "led_colour" in body:
            if body["led_colour"] not in LED_COLOURS:
                return self._send(400, {"error": "unknown colour"})
            s["led_colour"] = body["led_colour"]
        if "mining" in body:
            if not isinstance(body["mining"], bool):
                return self._send(400, {"error": "mining must be true or false"})
            s["mining"] = body["mining"]
        if "mining_threads" in body:
            t = body["mining_threads"]
            if not isinstance(t, int) or isinstance(t, bool) or not 1 <= t <= MINING_MAX_THREADS:
                return self._send(400, {"error": f"threads must be 1-{MINING_MAX_THREADS}"})
            s["mining_threads"] = t
        if s["mining"]:  # p2pool pays its miners to the node's payout address
            if not p2pool_on(s):
                return self._send(400, {"error": "mining needs p2pool on (turn mining off first to turn p2pool off)"})
            if not s["hugin_payout"]:
                return self._send(400, {"error": "mining needs a payout address"})
        s.pop("p2pool_default", None)
        s.pop("mining_max_threads", None)
        _write_json("settings.json", s, mode=0o644)  # the LED daemon reads it too
        node_keys = {"mode", "hugin", "p2pool", "hugin_payout", "public_name"}
        if node_keys & body.keys():
            ok, out = admin("apply-settings")
            if not ok:
                return self._send(502, {"error": out or "could not apply settings"})
            _invite_cache["t"] = 0
        if {"mining", "mining_threads"} & body.keys():
            ok, out = admin("apply-mining")
            if not ok:
                return self._send(502, {"error": out or "could not apply the mining setting"})
        return self._send(200, {"ok": True, "settings": settings()})

    def _action(self, body):
        a = body.get("action")
        simple = {"restart-node": 30, "reboot": 10, "poweroff": 10, "update-apply": 900,
                  "renew-invite": 30, "update-check": 60, "node-update-apply": 30}
        if a in simple:
            ok, out = admin(a, timeout=simple[a])
            _invite_cache["t"] = 0
            if a in ("update-check", "update-apply", "node-update-apply"):  # answer with the fresh state the panel shows
                return self._send(200 if ok else 502, {"ok": ok, "output": out, "update": update_info()})
            return self._send(200 if ok else 502, {"ok": ok, "output": out})
        if a == "ssh":
            key = str(body.get("key", "")).strip()
            if body.get("enable"):
                if not re.match(r"^(ssh-ed25519|ecdsa-sha2-nistp256|ssh-rsa) [A-Za-z0-9+/=]{60,800}( [\w.@+-]{0,64})?$", key):
                    return self._send(400, {"error": "paste one public key (ssh-ed25519 AAAA… name)"})
                ok, out = admin("ssh-enable", key)
            else:
                ok, out = admin("ssh-disable")
            return self._send(200 if ok else 502, {"ok": ok, "output": out, "ssh": ssh_info()})
        if a == "factory-reset":
            auth = _read_json("auth.json") or {}
            if not _check_hash(str(body.get("password", "")), auth.get("password")):
                return self._send(403, {"error": "password is wrong"})
            ok, out = admin("factory-reset", timeout=60)
            with _lock:
                _sessions.clear()
            return self._send(200 if ok else 502, {"ok": ok, "output": out})
        return self._send(400, {"error": "unknown action"})


class Redirect(http.server.BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def do_GET(self):
        host = (self.headers.get("Host") or "xkr-node.local").split(":")[0]
        if not re.match(r"^[A-Za-z0-9.\-\[\]:]+$", host):
            host = "xkr-node.local"
        port = "" if HTTPS_PORT == 443 else f":{HTTPS_PORT}"
        self.send_response(301)
        self.send_header("Location", f"https://{host}{port}{self.path}")
        self.send_header("Content-Length", "0")
        self.end_headers()

    do_HEAD = do_GET
    do_POST = do_GET


class Server(http.server.ThreadingHTTPServer):
    daemon_threads = True
    request_queue_size = 64         # a browser opens several connections at once
    address_family = socket.AF_INET6

    def server_bind(self):
        try:
            self.socket.setsockopt(socket.IPPROTO_IPV6, socket.IPV6_V6ONLY, 0)
        except OSError:
            pass
        super().server_bind()


def main():
    STATE_DIR.mkdir(parents=True, exist_ok=True)
    cert, key = Path(TLS_DIR, "cert.pem"), Path(TLS_DIR, "key.pem")
    tls = bool(TLS_DIR) and cert.exists() and key.exists()
    main_port = HTTPS_PORT if tls else HTTP_PORT
    srv = Server((BIND, main_port), Handler)
    srv.tls = tls
    if tls:
        ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        ctx.minimum_version = ssl.TLSVersion.TLSv1_2
        ctx.load_cert_chain(cert, key)
        # handshake on first read, in the request's own thread (a slow client can't stall accept)
        srv.socket = ctx.wrap_socket(srv.socket, server_side=True, do_handshake_on_connect=False)
        redirect = Server((BIND, HTTP_PORT), Redirect)
        threading.Thread(target=redirect.serve_forever, daemon=True).start()
    threading.Thread(target=history_loop, daemon=True).start()

    def stop(*_):  # systemctl stop/restart, shutdown: keep the graphs on disk
        history_save(disk=True)
        sys.exit(0)
    signal.signal(signal.SIGTERM, stop)
    print(f"xkr-node panel on {'https' if tls else 'http'}://[{BIND}]:{main_port}", file=sys.stderr, flush=True)
    srv.serve_forever()


if __name__ == "__main__":
    main()
