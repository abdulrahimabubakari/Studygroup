"""Draws the app icons (chat bubble on sky blue) with only the standard library."""
import struct
import zlib

SKY = (28, 176, 246)
WHITE = (255, 255, 255)
DOTS = {0.40: (255, 75, 75), 0.50: (255, 200, 0), 0.60: (88, 204, 2)}


def inside_round_rect(x, y, cx, cy, hw, hh, r):
    dx = max(abs(x - cx) - (hw - r), 0)
    dy = max(abs(y - cy) - (hh - r), 0)
    return dx * dx + dy * dy <= r * r


def inside_triangle(px, py, a, b, c):
    def sign(p1, p2, p3):
        return (p1[0] - p3[0]) * (p2[1] - p3[1]) - (p2[0] - p3[0]) * (p1[1] - p3[1])
    p = (px, py)
    d1, d2, d3 = sign(p, a, b), sign(p, b, c), sign(p, c, a)
    neg = d1 < 0 or d2 < 0 or d3 < 0
    pos = d1 > 0 or d2 > 0 or d3 > 0
    return not (neg and pos)


def color_at(x, y):
    # Everything lives inside the central 60% so maskable crops never cut it.
    for cx, colour in DOTS.items():
        if (x - cx) ** 2 + (y - 0.45) ** 2 <= 0.038 ** 2:
            return colour
    bubble = inside_round_rect(x, y, 0.5, 0.45, 0.27, 0.19, 0.09)
    tail = inside_triangle(x, y, (0.34, 0.60), (0.34, 0.74), (0.48, 0.60))
    return WHITE if bubble or tail else SKY


def render(size, ss=2):
    rows = []
    for j in range(size):
        row = bytearray([0])  # PNG filter type 0
        for i in range(size):
            r = g = b = 0
            for sj in range(ss):
                for si in range(ss):
                    c = color_at((i + (si + 0.5) / ss) / size, (j + (sj + 0.5) / ss) / size)
                    r += c[0]; g += c[1]; b += c[2]
            n = ss * ss
            row += bytes((r // n, g // n, b // n))
        rows.append(bytes(row))
    return b"".join(rows)


def png(size):
    def chunk(tag, data):
        body = tag + data
        return struct.pack(">I", len(data)) + body + struct.pack(">I", zlib.crc32(body) & 0xFFFFFFFF)
    header = struct.pack(">IIBBBBB", size, size, 8, 2, 0, 0, 0)
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", header)
            + chunk(b"IDAT", zlib.compress(render(size), 9)) + chunk(b"IEND", b""))


if __name__ == "__main__":
    for s in (192, 512):
        with open(f"static/icon-{s}.png", "wb") as f:
            f.write(png(s))
        print("wrote", f"static/icon-{s}.png")
