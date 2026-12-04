#!/usr/bin/env python3
"""Make the table behind the panel's sync estimate, from a node that has the whole chain:

    dev/sync-work.py http://127.0.0.1:11898 > rootfs/usr/local/lib/xkr-node/panel/sync-work.json

Samples block headers along the chain. The work of a block is its bytes plus BLOCK, a fixed cost per
block in the same unit, and it rises with the height (GROWTH per million blocks): the database gets
bigger and slower. Both fit a full sync on a 1 GB machine, where the time left was then off by 7 % on
average, and by 32 % with every block counted the same. It prints [[height, work so far], ...]."""
import concurrent.futures, json, sys, time, urllib.request

STEP, SAMPLES = 25_000, 400
BLOCK, GROWTH = 500, 2


def rpc(url, height):
    body = {"jsonrpc": "2.0", "id": 1, "method": "getblockheaderbyheight", "params": {"height": height}}
    for attempt in range(10):  # a busy node drops a connection now and then
        try:
            with urllib.request.urlopen(url + "/json_rpc", json.dumps(body).encode(), timeout=30) as r:
                return json.load(r)["result"]["block_header"]
        except OSError:
            if attempt == 9:
                raise
            time.sleep(0.5)


def main(url):
    with urllib.request.urlopen(url + "/status", timeout=30) as r:
        top = json.load(r)["height"] // STEP * STEP
    table, work = [[0, 0]], 0
    with concurrent.futures.ThreadPoolExecutor(4) as pool:
        for start in range(0, top, STEP):
            heads = list(pool.map(lambda h: rpc(url, h), range(start + 1, start + STEP, STEP // SAMPLES)))
            size = sum(b["block_size"] for b in heads) / len(heads)
            txs = sum(b["num_txes"] for b in heads) / len(heads)
            work += round((BLOCK + size) * (1 + GROWTH * start / 1e6) * STEP)
            table.append([start + STEP, work])
            print(f"{start:>9}  {size:8.0f} bytes  {txs:5.2f} transactions a block", file=sys.stderr)
    print("[" + ",\n ".join(json.dumps(row) for row in table) + "]")


if __name__ == "__main__":
    main(sys.argv[1].rstrip("/"))
