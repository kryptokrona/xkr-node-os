#!/usr/bin/env python3
"""The panel's sync estimate, on a made-up chain whose second half is ten times heavier."""
import json, os, sys, tempfile
from pathlib import Path

d = Path(tempfile.mkdtemp())
(d / "work.json").write_text(json.dumps([[0, 0], [1000, 1000], [2000, 11000]]))
os.environ.update(XKR_STATE_DIR=str(d), XKR_HISTORY_RUN=str(d / "history.json"), XKR_SYNC_WORK=str(d / "work.json"))
sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).parent.parent / "rootfs/usr/local/lib/xkr-node/panel"))
import server

now = [1000.0]
server.time.monotonic = lambda: now[0]


def node(height, synced=False):
    return {"height": height, "network_height": 2000, "synced": synced}


def feed(*heights):
    for h in heights:
        server.sync_sample(node(h))
        now[0] += 60


feed(100, 200, 300)
assert server.sync_left(node(300)) is None, "too little to go by"
feed(400)
assert server.sync_left(node(400)) == (11000 - 400) / 100 * 60, "the heavy half counts"
assert server.sync_work(2100) == 12000, "past the table: as its last part"
feed(*[400] * 20)
assert server.sync_left(node(400)) is None, "standing still"
feed(50)
assert len(server.SYNC) == 1, "a chain started again starts the average again"
server.sync_sample(node(2000, True))
assert server.sync_left(node(2000, True)) is None and not server.SYNC, "synced"
print("ok")
