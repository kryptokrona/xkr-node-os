#!/usr/bin/env python3
"""XKR Node underglow: drives the NeoPixel LEDs (WS2812B, or SK6812 RGBW on the Nano's LED board).
Two drivers, picked per board:

  spi      (Nano, Orange Pi Zero 3) standard library only. Only MOSI is wired: each LED bit becomes 4
           SPI bits at 3 MHz (1 -> 1100, 0 -> 1000), so the timing comes from the SPI hardware.
           3 MHz is 24 MHz / 8, exact on the Zero 3's SPI1 clock.
  pi5-pio  (Raspberry Pi 5) Adafruit's Pi 5 NeoPixel driver: the RP1 chip's PIO clocks the
           bits out with exact timing on any GPIO. Package Adafruit-Blinka-Raspberry-Pi5-Neopixel,
           installed in /opt/xkr-led (see build/chroot-setup.sh); it needs /dev/pio0.

What the light shows (colour setting "auto"):
  white, slow breathing     waiting for setup (no password yet)
  blue arc + moving spark   catching up; the arc is the sync progress
  amber arc + moving spark  checking its database after an unclean stop (the arc is the progress), or packing it
  teal, slow breathing      in sync with peers
  amber pulse               node not answering / no peers
  red pulse                 database check failed (state hash mismatch)
A fixed colour replaces teal; amber and red still show problems. "off" is always dark.

During the factory test (/run/xkr-factory-test.json), whatever the settings:
  red, green, blue, white, 1 s each   test running (check every LED shows every colour)
  solid green                         passed and reported to the station
  green, slow blink                   passed, but the station did not get the report
  red, fast blink                     failed

Environment (board.env): XKR_LED_DRIVER=spi|pi5-pio  XKR_LED_COUNT=16  XKR_LED_ORDER=GRB
  XKR_LED_ORDER=GRBW for RGBW LEDs (SK6812 RGBW): 4 bytes per LED, and the white part of every
    colour goes to the white LED (warm white on the Nano board) instead of mixing red, green and blue.
  XKR_LED_MAX=1.0 caps the brightness (0-1) for a power supply that cannot carry the full ring.
    The timing (0.33 / 0.67 µs high, 1.33 µs a bit) is inside both the SK6812 and the WS2812B
    datasheets; the 128 µs reset covers the SK6812's 80 µs.
  spi:     XKR_LED_SPI=/dev/spidev1.0
  pi5-pio: XKR_LED_GPIO=10 (header pin 19)
  XKR_LED_SPI=- prints the colours to the terminal instead (development).
"""

import fcntl
import json
import math
import os
import struct
import sys
import threading
import time
import urllib.request
from pathlib import Path

DRIVER = os.environ.get("XKR_LED_DRIVER", "spi")
SPI = os.environ.get("XKR_LED_SPI", "/dev/spidev0.0")
GPIO = int(os.environ.get("XKR_LED_GPIO", "10"))
COUNT = int(os.environ.get("XKR_LED_COUNT", "16"))
ORDER = os.environ.get("XKR_LED_ORDER", "GRB").upper()
if sorted(ORDER) not in (sorted("RGB"), sorted("RGBW")):
    sys.exit(f"xkr-led: XKR_LED_ORDER {ORDER!r} must be an order of RGB or RGBW")
MAX = max(0.0, min(1.0, float(os.environ.get("XKR_LED_MAX", "1"))))
RPC = os.environ.get("XKR_RPC", "http://127.0.0.1:11898")
STATE = Path(os.environ.get("XKR_STATE_DIR", "/var/lib/xkr-node"))
WORK = Path(os.environ.get("XKR_WORK", "/run/xkr-panel/work.json"))  # written by the panel once a minute
FACTORY = Path(os.environ.get("XKR_FACTORY_STATE", "/run/xkr-factory-test.json"))
HZ = 3_000_000
FPS = 30
RESET = bytes(48)  # >50 µs low before and after a frame

COLOURS = {
    "teal": (20, 220, 190), "green": (40, 230, 80), "blue": (40, 90, 255),
    "purple": (150, 60, 255), "white": (255, 230, 200),
}
AMBER, RED, BLUE, WHITE = (255, 120, 0), (255, 20, 10), (40, 90, 255), (255, 230, 200)
GREEN = (0, 255, 0)
TEST_CYCLE = [(255, 0, 0), (0, 255, 0), (0, 0, 255), (255, 255, 255)]

# spidev ioctls (linux/spi/spidev.h)
SPI_IOC_WR_MODE = 0x40016B01
SPI_IOC_WR_BITS_PER_WORD = 0x40016B03
SPI_IOC_WR_MAX_SPEED_HZ = 0x40046B04

_ENC = []  # byte value -> 4 SPI bytes
for v in range(256):
    bits = 0
    for i in range(7, -1, -1):
        bits = (bits << 4) | (0b1100 if v >> i & 1 else 0b1000)
    _ENC.append(bits.to_bytes(4, "big"))


def wire_bytes(pixels):
    """(r, g, b) pixels -> bytes in the LEDs' order, capped at MAX. With a W channel the grey
    part of a colour, min(r, g, b), moves to the white LED."""
    out = bytearray()
    for r, g, b in pixels:
        r, g, b = (int(v * MAX) for v in (r, g, b))
        w = 0
        if "W" in ORDER:
            w = min(r, g, b)
            r, g, b = r - w, g - w, b - w
        ch = {"R": r, "G": g, "B": b, "W": w}
        out += bytes(ch[c] for c in ORDER)
    return bytes(out)


class Strip:
    def __init__(self):
        self.fd = None
        self.pio = None
        if DRIVER == "pi5-pio" and SPI != "-":
            try:
                from adafruit_raspberry_pi5_neopixel_write import neopixel_write, free_pio
            except ImportError as e:
                sys.exit(f"xkr-led: Pi 5 NeoPixel driver missing ({e}); install Adafruit-Blinka-Raspberry-Pi5-Neopixel")
            if not os.path.exists("/dev/pio0"):
                sys.exit("xkr-led: /dev/pio0 is missing; update the Pi 5 firmware and kernel (PIO support)")
            # the driver only reads pin.id, so no Blinka `board` module is needed
            self.pio = (neopixel_write, free_pio, type("Pin", (), {"id": GPIO})())
            return
        if DRIVER != "spi" and SPI != "-":
            sys.exit(f"xkr-led: unknown XKR_LED_DRIVER {DRIVER!r} (spi or pi5-pio)")
        if SPI != "-":
            self.fd = os.open(SPI, os.O_WRONLY)
            fcntl.ioctl(self.fd, SPI_IOC_WR_MODE, struct.pack("B", 0))
            fcntl.ioctl(self.fd, SPI_IOC_WR_BITS_PER_WORD, struct.pack("B", 8))
            fcntl.ioctl(self.fd, SPI_IOC_WR_MAX_SPEED_HZ, struct.pack("I", HZ))

    def show(self, pixels):
        if self.pio is not None:
            write, _, pin = self.pio
            write(pin, wire_bytes(pixels))
            return
        if self.fd is None:
            line = "".join(f"\x1b[48;2;{r};{g};{b}m " for r, g, b in pixels)
            sys.stdout.write("\r" + line + "\x1b[0m")
            sys.stdout.flush()
            return
        out = bytearray(RESET)
        for v in wire_bytes(pixels):
            out += _ENC[v]
        out += RESET
        os.write(self.fd, out)

    def close(self):
        if self.pio is not None:
            time.sleep(0.002)          # let the last frame clock out before the PIO is released
            self.pio[1]()


class Status:
    """Polled in the background so a slow RPC never stalls the animation."""

    def __init__(self):
        self.node, self.settings, self.setup_needed, self.factory, self.work = None, {}, False, None, {}
        threading.Thread(target=self.loop, daemon=True).start()

    def loop(self):
        while True:
            try:
                with urllib.request.urlopen(RPC + "/status", timeout=3) as r:
                    self.node = json.loads(r.read())
            except Exception:
                self.node = None
            try:
                self.work = json.loads(WORK.read_text()) if self.node is None else {}
            except (OSError, ValueError):
                self.work = {}
            try:
                self.settings = json.loads((STATE / "settings.json").read_text())
            except (OSError, ValueError):
                self.settings = {}
            self.setup_needed = not (STATE / "auth.json").exists()
            try:
                self.factory = json.loads(FACTORY.read_text())
            except (OSError, ValueError):
                self.factory = None
            time.sleep(2 if self.factory else 4)


def scale(c, k):
    return tuple(max(0, min(255, int(v * k))) for v in c)


def gamma(k):  # perceived brightness -> PWM
    return k ** 2.2


def factory_frame(t, f):
    on = gamma(0.6)
    phase = f.get("phase")
    if phase == "pass":
        if f.get("reported"):
            return [scale(GREEN, on)] * COUNT
        return [scale(GREEN, on if t % 2 < 1 else 0)] * COUNT
    if phase == "fail":
        return [scale(RED, on if t % 0.5 < 0.25 else 0)] * COUNT
    return [scale(TEST_CYCLE[int(t) % len(TEST_CYCLE)], on)] * COUNT


def progress_frame(t, colour, bright, p):
    """A ring filled to p (0-1), with a spark that runs round it."""
    lit = max(0.0, min(1.0, p)) * COUNT
    spark = (t * COUNT / 3.0) % COUNT  # one lap every 3 s
    px = []
    for i in range(COUNT):
        k = 0.35 if i < lit else 0.05
        d = min(abs(i - spark), COUNT - abs(i - spark))
        k += max(0.0, 1 - d / 1.5) * 0.65
        px.append(scale(colour, bright * min(1.0, k)))
    return px


def frame(t, st):
    if st.factory:
        return factory_frame(t, st.factory)
    s = st.settings
    bright = gamma(max(0, min(100, int(s.get("led_brightness", 40)))) / 100)
    colour = s.get("led_colour", "auto")
    if colour == "off" or bright == 0:
        return [(0, 0, 0)] * COUNT
    node = st.node
    breathe = lambda period, lo=0.25: lo + (1 - lo) * (0.5 - 0.5 * math.cos(2 * math.pi * t / period))

    if node is None and st.work.get("kind") in ("checking", "packing"):
        return progress_frame(t, AMBER, bright, (st.work.get("percent") or 0) / 100)
    if node is None:
        return [scale(AMBER, bright * breathe(2.0, 0.1))] * COUNT
    if (node.get("state") or {}).get("mismatch"):
        return [scale(RED, bright * breathe(1.2, 0.1))] * COUNT
    if st.setup_needed and colour == "auto":
        return [scale(WHITE, bright * breathe(5.0, 0.15))] * COUNT
    if not node.get("synced"):
        return progress_frame(t, BLUE, bright, node.get("sync_progress") or 0)
    peers = (node.get("peers") or {}).get("total", 0)
    if not peers:
        return [scale(AMBER, bright * breathe(4.0, 0.3))] * COUNT
    base = COLOURS.get(colour, COLOURS["teal"])
    return [scale(base, bright * breathe(8.0, 0.55))] * COUNT


def main():
    strip = Strip()
    if "--off" in sys.argv:
        strip.show([(0, 0, 0)] * COUNT)
        strip.close()
        return
    st = Status()
    t0 = time.monotonic()
    try:
        while True:
            t = time.monotonic() - t0
            strip.show(frame(t, st))
            time.sleep(max(0.0, 1 / FPS - ((time.monotonic() - t0) - t)))
    except KeyboardInterrupt:
        strip.show([(0, 0, 0)] * COUNT)
    finally:
        strip.close()


if __name__ == "__main__":
    main()
