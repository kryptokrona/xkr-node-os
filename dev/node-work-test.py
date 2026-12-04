#!/usr/bin/env python3
"""node_work() (panel/server.py): what xkrd's log says it is busy with, packing or checking its database."""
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
    server._work["t"] = 0
    return server.node_work(packing)


START = {"message": "starting xkrd"}
PACK = {"message": "database maintenance: repacking outputs: 900 rows, 812.0 MB, 61 % full"}
COMPACT = {"message": "database maintenance: compacting: 21474.8 MB file, 14 % free or fragmented"}
CHECK = {"message": "startup step", "step": "Storage", "status": "checking the database · ~38 % read"}
RESUME = {"message": "startup step", "step": "Storage", "status": "finishing an interrupted repack of outputs"}
OPENED = {"message": "startup step", "step": "Storage", "outcome": "done"}


def check(got, kind, **want):
    assert (got or {}).get("kind") == kind, got
    for k, v in want.items():
        assert got[k] == v or (k == "seconds" and abs(got[k] - v) <= 2), (k, got)


assert ask(False, (9, START)) is None
check(ask(True), "packing", part=None, seconds=None)
check(ask(True, (900, START), (300, PACK)), "packing", part=1, seconds=300)
check(ask(True, (900, START), (300, PACK), (60, COMPACT)), "packing", part=2, seconds=300)
check(ask(False, (900, PACK), (200, START), (190, CHECK)), "checking", percent=38, seconds=190)
check(ask(False, (200, START), (190, CHECK), (40, RESUME)), "packing", part=1, seconds=40)
assert ask(False, (200, START), (190, CHECK), (40, OPENED)) is None
print("ok")
