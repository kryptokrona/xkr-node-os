#!/usr/bin/env python3
"""A made-up last 24 hours for the Node page's graphs (dev/run-dev.sh): fake_history.py out.json"""
import json, math, random, sys, time

random.seed(7)
now, pts, height = int(time.time()), [], 2_631_400 - 960   # ends at the height mock_xkrd catches up to
for i in range(1440):
    t = now - (1440 - i) * 60
    height += 1 if random.random() < 0.667 else 0            # ~40 blocks an hour (90 s blocks)
    if 600 < i < 660:                                       # an hour with a slow patch on the network
        height -= 1 if random.random() < 0.5 else 0
    day = math.sin((i / 1440) * 2 * math.pi - 1.2)         # warmer in the afternoon
    pts.append({"t": t, "height": height,
                "peers": max(4, round(24 + 5 * math.sin(i / 97) + random.gauss(0, 1.5))),
                "hugin": max(0, round(3 + 2 * math.sin(i / 180) + random.gauss(0, 0.6))),
                "temp": round(49 + 5 * day + random.gauss(0, 0.6), 1),
                "mem": round(0.41 + 0.04 * math.sin(i / 300) + random.gauss(0, 0.005), 4)})
json.dump(pts, open(sys.argv[1], "w"))
