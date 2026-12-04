#!/usr/bin/env python3
"""localhost:8443 -> the test node's panel (dev/run-image.sh), until the machine stops.

QEMU's port forwarding holds only one waiting connection, and a browser opens several at once: some
of the page's files would fail. So QEMU forwards eight ports and this spreads the connections over them."""
import asyncio
import itertools
import os
import sys

PORTS = itertools.cycle(range(18443, 18451))


async def pump(r, w):
    try:
        while data := await r.read(65536):
            w.write(data)
            await w.drain()
        w.write_eof()
    except (OSError, RuntimeError):
        w.close()


async def client(r, w):
    try:
        r2, w2 = await asyncio.open_connection("127.0.0.1", next(PORTS))
    except OSError:
        return w.close()
    await asyncio.gather(pump(r, w2), pump(r2, w))
    w.close()
    w2.close()


async def main():
    for attempt in range(10):           # the last machine's relay takes a moment to notice it is gone
        try:
            await asyncio.start_server(client, ["127.0.0.1", "::1"], 8443, backlog=128)
            break
        except OSError:
            await asyncio.sleep(1)
    else:
        sys.exit("port 8443 is taken")
    while True:
        await asyncio.sleep(2)
        os.kill(int(sys.argv[1]), 0)        # the machine is gone: so are we


try:
    os.setsid()         # so it does not close with the shell that started it
except PermissionError:
    pass
try:
    asyncio.run(main())
except ProcessLookupError:
    pass
