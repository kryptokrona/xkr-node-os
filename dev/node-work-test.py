#!/usr/bin/env python3
"""node_work() (panel/server.py): what xkrd's log says it is busy with while it gives no figures."""
import json, os, sys, time
from pathlib import Path

os.environ.setdefault("XKR_STATE_DIR", "/tmp")
sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).parent.parent / "rootfs/usr/local/lib/xkr-node/panel"))
import server

now = time.time()


def ask(packing, *events):
    lines = [json.dumps({"timestamp": time.strftime("%Y-%m-%dT%H:%M:%S.5Z", time.gmtime(now - ago)), "fields": f}) for ago, f in events]
    server.JOURNAL = [sys.executable, "-c", "import sys; print(sys.argv[1])", "\n".join(lines)]
    server._work.update(polled=0.0, kind=None, since=None, part=None, percent=None)
    return server.node_work(packing)


def storage(**f):
    return {"message": "startup step", "step": "Storage", **f}


STOP = {"message": "shutdown step", "step": "RPC server", "outcome": "done"}
START, UP = {"message": "starting xkrd"}, {"message": "xkrd running"}
CHECK, MORE = storage(status="checking the database · ~38 % read"), storage(status="checking the database · 22.10 GB read")
RESUME, OPENED = storage(status="finishing an interrupted repack of outputs"), storage(outcome="done")
QUEUED = {"message": "initial sync complete: database maintenance (repack + compact) queued"}
REPACK = {"message": "database maintenance: repacking outputs: 900 rows, 812.0 MB, 61 % full"}
COMPACT = {"message": "database maintenance: compacting: 21474.8 MB file, 14 % free or fragmented"}
DONE = {"message": "database maintenance done"}


def check(got, kind, **want):
    assert got["kind"] == kind, got
    for k, v in want.items():
        assert got[k] == v or (k == "seconds" and abs(got[k] - v) <= 2), (k, got)


server.UPTIME = Path("/nonexistent")
check(ask(False), None)
check(ask(False, (900, UP), (20, STOP), (18, STOP)), "restarting", seconds=20)
check(ask(False, (20, STOP), (5, START)), "starting", seconds=5)
check(ask(False, (200, START), (190, CHECK)), "checking", percent=38, seconds=190)
check(ask(False, (200, START), (190, CHECK), (10, MORE)), "checking", percent=99, seconds=190)
check(ask(False, (200, START), (190, CHECK), (40, RESUME)), "packing", part=2, seconds=40)
check(ask(False, (200, START), (190, CHECK), (10, OPENED)), "starting", seconds=10)
check(ask(False, (200, START), (190, OPENED), (180, UP)), "running", seconds=180)
check(ask(True, (900, UP), (300, QUEUED)), "packing", part=1, seconds=300)
check(ask(True, (900, UP), (300, QUEUED), (200, REPACK)), "packing", part=2, seconds=300)
check(ask(True, (900, UP), (300, QUEUED), (200, REPACK), (60, COMPACT)), "packing", part=3, seconds=300)
check(ask(False, (300, QUEUED), (60, COMPACT), (5, DONE)), "running", seconds=5)
check(ask(True), "packing", part=None, seconds=None)
print("ok")
