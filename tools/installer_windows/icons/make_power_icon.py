"""Generate power.ico: a big, conspicuous red power button (white power symbol on a red disc) for the shutdown
shortcut. Pure Python (zlib, struct), no image library needed. Output: power.ico next to this script, with PNG images
in 16, 24, 32, 48, 64, 128 and 256 px.

Usage: python make_power_icon.py
"""

import math
import os
import struct
import zlib

SIZES = [16, 24, 32, 48, 64, 128, 256]
SUPERSAMPLE = 4
RED_OUTER = (198, 24, 24)
RED_INNER = (239, 62, 54)
WHITE = (255, 255, 255)


def render(size):
    """RGBA bytes of the icon in ``size`` x ``size`` (anti-aliased by supersampling)."""
    n = size * SUPERSAMPLE
    c = n / 2.0
    r_disc = n * 0.48            # red disc
    r_ring = n * 0.25            # radius of the white ring (centre line)
    w_ring = n * 0.075           # thickness of ring and bar
    gap = math.radians(40)       # half opening of the ring at the top
    bar_top, bar_bottom = c - n * 0.33, c - n * 0.02
    rows = []
    for y in range(size):
        row = bytearray()
        for x in range(size):
            acc = [0.0, 0.0, 0.0, 0.0]
            for sy in range(SUPERSAMPLE):
                for sx in range(SUPERSAMPLE):
                    px = x * SUPERSAMPLE + sx + 0.5
                    py = y * SUPERSAMPLE + sy + 0.5
                    dx, dy = px - c, py - c
                    d = math.hypot(dx, dy)
                    if d > r_disc:
                        continue
                    # radial gradient from inner to outer red, darker edge for depth
                    t = min(1.0, d / r_disc)
                    col = [RED_INNER[i] * (1 - t) + RED_OUTER[i] * t for i in range(3)]
                    if d > r_disc - n * 0.025:
                        col = [v * 0.75 for v in col]
                    angle = math.atan2(dx, -dy)  # 0 = straight up
                    on_ring = abs(d - r_ring) <= w_ring / 2 and abs(angle) >= gap
                    on_bar = abs(dx) <= w_ring / 2 and bar_top <= py <= bar_bottom
                    if on_ring or on_bar:
                        col = list(WHITE)
                    acc[0] += col[0]; acc[1] += col[1]; acc[2] += col[2]; acc[3] += 255
            k = SUPERSAMPLE * SUPERSAMPLE
            alpha = acc[3] / k
            if alpha > 0:
                row += bytes([int(acc[0] / (acc[3] / 255)), int(acc[1] / (acc[3] / 255)),
                              int(acc[2] / (acc[3] / 255)), int(alpha)])
            else:
                row += b"\x00\x00\x00\x00"
        rows.append(bytes(row))
    return rows


def png(size, rows):
    def chunk(kind, data):
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data) & 0xFFFFFFFF)
    raw = b"".join(b"\x00" + r for r in rows)
    header = struct.pack(">IIBBBBB", size, size, 8, 6, 0, 0, 0)
    return b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", header) + chunk(b"IDAT", zlib.compress(raw, 9)) + chunk(b"IEND", b"")


def main():
    images = [png(s, render(s)) for s in SIZES]
    header = struct.pack("<HHH", 0, 1, len(images))
    offset = 6 + 16 * len(images)
    entries = b""
    for s, data in zip(SIZES, images):
        entries += struct.pack("<BBBBHHII", s % 256, s % 256, 0, 0, 1, 32, len(data), offset)
        offset += len(data)
    out = os.path.join(os.path.dirname(os.path.abspath(__file__)), "power.ico")
    with open(out, "wb") as f:
        f.write(header + entries + b"".join(images))
    with open(out.replace(".ico", "-256.png"), "wb") as f:  # preview
        f.write(images[-1])
    print("written", out)


if __name__ == "__main__":
    main()
