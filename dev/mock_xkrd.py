#!/usr/bin/env python3
"""Stand-in for xkrd's RPC (/status only) so the panel and LED daemon run on a laptop.
Starts 2 000 blocks behind and catches up in about a minute, like a card fresh from the box."""
import http.server, json, os, sys, time

PORT = int(sys.argv[1]) if len(sys.argv) > 1 else 11898
T0 = time.time()
NET = 2_631_400


class H(http.server.BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def do_GET(self):
        if self.path.split("?")[0] != "/status":
            self.send_response(404); self.end_headers(); return
        t = time.time() - T0
        net = NET + int(t / 90)
        height = min(net, NET - 2000 + int(t * 35))
        body = json.dumps({
            "version": "1.0.0-alpha", "network": "mainnet", "height": height,
            "top_block_hash": "ab" * 32, "top_block_timestamp": int(time.time()) - (40 if height == net else 3 * 86400),
            "network_height": net, "synced": height >= net, "sync_progress": height / net,
            "peers": {"legacy_outgoing": 8, "legacy_incoming": 3, "hyper": 12, "total": 23},
            "hugin": {"messages": 120, "clients": 3, "nodes": 20}, "uptime": int(t) + 93600, "db_size": 20_265_332_736, "download": {"active": height < net, "blocks_per_second": 35 if height < net else 0, "bytes_per_second": 90000},
            "state": {"mismatch": False}, "pruning": None,
            # MOCK_P2POOL=off: p2pool switched off (null, as xkrd reports it)
            "p2pool": None if os.environ.get("MOCK_P2POOL") == "off" else {
                "state": "running" if height >= net else "waiting", "sidechain": "default", "synced": True,
                "stratum": "127.0.0.1:3333", "stratum_miners": int(os.environ.get("MOCK_STRATUM_MINERS", "1")),
                "stratum_hashrate": 154, "shares_found": 0, "blocks_found": 0, "hashrate": 412000,
                "miners": 23, "peers_out": 6, "peers_in": 2, "peers_hyper": 4},
        }).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)


http.server.ThreadingHTTPServer(("127.0.0.1", PORT), H).serve_forever()
