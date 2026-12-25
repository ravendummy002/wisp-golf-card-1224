#!/usr/bin/env python3
"""Draw Your Wisp Open Golf Card.

A stdlib-only program: its own supersampling rasterizer, a stroke font
defined below, and its own PNG encoder (zlib + struct). It writes one
1024x1024 scorecard image to $MAKEFUN_OUTPUT_DIR/entry.png when that
variable is set, otherwise to /output/entry.png.
"""

import math
import os
import struct
import zlib

SIZE = 1024          # final image is SIZE x SIZE (gate cap is 1024x1024)
SS = 2               # supersample factor for anti-aliasing
W = SIZE * SS
H = SIZE * SS

# Palette: deep fairway green, cream card, clubhouse gold.
DEEP = (7, 46, 34)
DEEP2 = (13, 74, 52)
FAIRWAY = (24, 102, 66)
CREAM = (253, 247, 228)
CREAM2 = (248, 238, 210)
INK = (18, 58, 42)
MUTED = (92, 118, 100)
GOLD = (201, 162, 39)
GOLD_DARK = (150, 116, 22)
GOLD_PALE = (232, 199, 102)
ROW_ALT = (233, 240, 216)
FLAG_RED = (201, 64, 43)
WISP = (190, 255, 219)
WHITE = (255, 255, 255)


class Canvas:
    """A tiny RGB rasterizer. All coordinates are in final-image pixels;
    they are scaled by SS internally."""

    def __init__(self):
        self.px = bytearray(W * H * 3)

    def _span(self, y, x0, x1, color):
        if y < 0 or y >= H:
            return
        x0 = max(0, x0)
        x1 = min(W - 1, x1)
        if x1 < x0:
            return
        i = (y * W + x0) * 3
        self.px[i:i + (x1 - x0 + 1) * 3] = bytes(color) * (x1 - x0 + 1)

    def _blend_span(self, y, x0, x1, color, alpha):
        if y < 0 or y >= H:
            return
        x0 = max(0, x0)
        x1 = min(W - 1, x1)
        inv = 255 - alpha
        r, g, b = color
        base = y * W * 3
        for x in range(x0, x1 + 1):
            i = base + x * 3
            self.px[i] = (r * alpha + self.px[i] * inv) // 255
            self.px[i + 1] = (g * alpha + self.px[i + 1] * inv) // 255
            self.px[i + 2] = (b * alpha + self.px[i + 2] * inv) // 255

    def background(self):
        # Vertical gradient with mowing stripes.
        for y in range(H):
            t = y / (H - 1)
            color = tuple(int(DEEP[i] + (FAIRWAY[i] - DEEP[i]) * t)
                          for i in range(3))
            self._span(y, 0, W - 1, color)
            stripe = tuple(min(255, c + 14) for c in color)
            band = 64 * SS
            x = 0
            k = 0
            while x < W:
                if k % 2 == 0:
                    self._span(y, x, min(W - 1, x + band - 1), stripe)
                x += band
                k += 1

    def rect(self, x, y, w, h, color):
        x0, x1 = int(x * SS), int((x + w) * SS) - 1
        for yy in range(int(y * SS), int((y + h) * SS)):
            self._span(yy, x0, x1, color)

    def rounded_rect(self, x, y, w, h, radius, color):
        r = radius * SS
        x0, y0 = x * SS, y * SS
        x1, y1 = (x + w) * SS - 1, (y + h) * SS - 1
        for yy in range(int(y0), int(y1) + 1):
            dy = 0
            if yy < y0 + r:
                dy = (y0 + r) - yy
            elif yy > y1 - r:
                dy = yy - (y1 - r)
            inset = 0
            if dy:
                inset = r - math.sqrt(max(0.0, r * r - dy * dy))
            self._span(yy, int(x0 + inset), int(x1 - inset), color)

    def circle(self, cx, cy, radius, color, alpha=255):
        r = radius * SS
        cx, cy = cx * SS, cy * SS
        for yy in range(int(cy - r), int(cy + r) + 1):
            dy = yy - cy
            dx = math.sqrt(max(0.0, r * r - dy * dy))
            if alpha >= 255:
                self._span(yy, int(cx - dx), int(cx + dx), color)
            else:
                self._blend_span(yy, int(cx - dx), int(cx + dx), color, alpha)

    def ellipse(self, cx, cy, rx, ry, color):
        rx, ry = rx * SS, ry * SS
        cx, cy = cx * SS, cy * SS
        for yy in range(int(cy - ry), int(cy + ry) + 1):
            t = (yy - cy) / ry
            dx = rx * math.sqrt(max(0.0, 1.0 - t * t))
            self._span(yy, int(cx - dx), int(cx + dx), color)

    def polygon(self, points, color):
        pts = [(x * SS, y * SS) for x, y in points]
        ys = [p[1] for p in pts]
        for yy in range(int(min(ys)), int(max(ys)) + 1):
            nodes = []
            for i in range(len(pts)):
                x0, y0 = pts[i]
                x1, y1 = pts[(i + 1) % len(pts)]
                if (y0 <= yy < y1) or (y1 <= yy < y0):
                    nodes.append(x0 + (yy - y0) * (x1 - x0) / (y1 - y0))
            nodes.sort()
            for i in range(0, len(nodes) - 1, 2):
                self._span(yy, int(nodes[i]), int(nodes[i + 1]), color)

    def line(self, x0, y0, x1, y1, width, color):
        dist = math.hypot(x1 - x0, y1 - y0)
        steps = max(1, int(dist / max(0.6, width * 0.35)))
        for i in range(steps + 1):
            t = i / steps
            self.circle(x0 + (x1 - x0) * t, y0 + (y1 - y0) * t,
                        width / 2.0, color)

    def polyline(self, points, width, color):
        for i in range(len(points) - 1):
            self.line(points[i][0], points[i][1],
                      points[i + 1][0], points[i + 1][1], width, color)


# Stroke font on a 4-wide, 6-tall grid (y down). Each glyph is a list of
# strokes; each stroke is a list of points.
GLYPHS = {
    "A": [[(0, 6), (2, 0), (4, 6)], [(0.9, 4), (3.1, 4)]],
    "B": [[(0, 0), (0, 6)], [(0, 0), (2.5, 0), (3.6, 0.9), (3.6, 2.1),
           (2.5, 3), (0, 3)], [(0, 3), (2.7, 3), (3.8, 3.9), (3.8, 5.1),
           (2.7, 6), (0, 6)]],
    "C": [[(3.8, 1.1), (2.7, 0.1), (1.3, 0.1), (0.1, 1.4), (0.1, 4.6),
           (1.3, 5.9), (2.7, 5.9), (3.8, 4.9)]],
    "D": [[(0, 0), (0, 6)], [(0, 0), (2.1, 0), (3.8, 1.5), (3.8, 4.5),
           (2.1, 6), (0, 6)]],
    "E": [[(3.7, 0), (0, 0), (0, 6), (3.7, 6)], [(0, 3), (2.8, 3)]],
    "F": [[(3.7, 0), (0, 0), (0, 6)], [(0, 3), (2.7, 3)]],
    "G": [[(3.8, 1.1), (2.7, 0.1), (1.3, 0.1), (0.1, 1.4), (0.1, 4.6),
           (1.3, 5.9), (2.8, 5.9), (3.9, 5), (3.9, 3.4), (2.3, 3.4)]],
    "H": [[(0, 0), (0, 6)], [(4, 0), (4, 6)], [(0, 3), (4, 3)]],
    "I": [[(2, 0), (2, 6)], [(0.7, 0), (3.3, 0)], [(0.7, 6), (3.3, 6)]],
    "J": [[(3.7, 0), (3.7, 4.7), (2.7, 6), (1.1, 6), (0.1, 5)]],
    "K": [[(0, 0), (0, 6)], [(3.8, 0), (0.3, 3.3)], [(1.3, 2.5), (3.8, 6)]],
    "L": [[(0, 0), (0, 6), (3.7, 6)]],
    "M": [[(0, 6), (0, 0), (2, 3.1), (4, 0), (4, 6)]],
    "N": [[(0, 6), (0, 0), (4, 6), (4, 0)]],
    "O": [[(1.3, 0.1), (2.7, 0.1), (3.9, 1.4), (3.9, 4.6), (2.7, 5.9),
           (1.3, 5.9), (0.1, 4.6), (0.1, 1.4), (1.3, 0.1)]],
    "P": [[(0, 6), (0, 0), (2.6, 0), (3.8, 1), (3.8, 2.4), (2.6, 3.4),
           (0, 3.4)]],
    "Q": [[(1.3, 0.1), (2.7, 0.1), (3.9, 1.4), (3.9, 4.6), (2.7, 5.9),
           (1.3, 5.9), (0.1, 4.6), (0.1, 1.4), (1.3, 0.1)],
          [(2.5, 4.1), (4.1, 6.1)]],
    "R": [[(0, 6), (0, 0), (2.6, 0), (3.8, 1), (3.8, 2.4), (2.6, 3.4),
           (0, 3.4)], [(2.1, 3.4), (3.9, 6)]],
    "S": [[(3.7, 1.1), (2.6, 0.1), (1.2, 0.1), (0.1, 1.1), (0.1, 2.1),
           (1, 3), (3, 3.7), (3.9, 4.5), (3.9, 5.1), (2.9, 5.9),
           (1.1, 5.9), (0.1, 4.9)]],
    "T": [[(0, 0), (4, 0)], [(2, 0), (2, 6)]],
    "U": [[(0, 0), (0, 4.6), (1.2, 5.9), (2.8, 5.9), (4, 4.6), (4, 0)]],
    "V": [[(0, 0), (2, 6), (4, 0)]],
    "W": [[(0, 0), (0.9, 6), (2, 2.3), (3.1, 6), (4, 0)]],
    "X": [[(0, 0), (4, 6)], [(4, 0), (0, 6)]],
    "Y": [[(0, 0), (2, 2.8), (4, 0)], [(2, 2.8), (2, 6)]],
    "Z": [[(0, 0), (4, 0), (0, 6), (4, 6)]],
    "0": [[(1.2, 0.1), (2.8, 0.1), (3.8, 1.4), (3.8, 4.6), (2.8, 5.9),
           (1.2, 5.9), (0.2, 4.6), (0.2, 1.4), (1.2, 0.1)],
          [(1, 4.4), (3, 1.6)]],
    "1": [[(1, 1.2), (2.3, 0), (2.3, 6)], [(0.9, 6), (3.5, 6)]],
    "2": [[(0.3, 1.2), (1.2, 0.1), (2.8, 0.1), (3.8, 1.1), (3.8, 2.2),
           (0.2, 5.9), (3.9, 5.9)]],
    "3": [[(0.3, 1), (1.4, 0.1), (2.8, 0.1), (3.8, 1.1), (3.8, 2),
           (2.7, 2.9), (1.4, 2.9)], [(2.7, 2.9), (3.8, 3.8), (3.8, 5),
           (2.8, 5.9), (1.3, 5.9), (0.3, 5)]],
    "4": [[(2.7, 6), (2.7, 0), (0.1, 4.1), (3.9, 4.1)]],
    "5": [[(3.8, 0.1), (0.4, 0.1), (0.4, 2.7), (2.7, 2.5), (3.8, 3.4),
           (3.8, 5), (2.8, 5.9), (1.2, 5.9), (0.3, 5)]],
    "6": [[(3.6, 1.1), (2.4, 0.2), (1.2, 0.7), (0.2, 2.6), (0.2, 4.7),
           (1.3, 5.9), (2.8, 5.9), (3.9, 4.9), (3.9, 3.8), (2.8, 2.9),
           (0.4, 3.1)]],
    "7": [[(0.1, 0.1), (3.9, 0.1), (1.9, 6)]],
    "8": [[(1.3, 0.1), (2.7, 0.1), (3.7, 1), (3.7, 2), (2.7, 2.9),
           (1.3, 2.9), (0.3, 2), (0.3, 1), (1.3, 0.1)],
          [(1.3, 2.9), (2.7, 2.9), (3.9, 3.9), (3.9, 5), (2.8, 5.9),
           (1.2, 5.9), (0.1, 5), (0.1, 3.9), (1.3, 2.9)]],
    "9": [[(0.4, 4.9), (1.6, 5.8), (2.8, 5.3), (3.8, 3.4), (3.8, 1.3),
           (2.7, 0.1), (1.2, 0.1), (0.1, 1.1), (0.1, 2.2), (1.2, 3.1),
           (3.6, 2.9)]],
    " ": [],
    "-": [[(0.4, 3), (3.6, 3)]],
    "/": [[(0.6, 6), (3.4, 0)]],
    ".": [[(2, 5.8), (2, 5.9)]],
    ",": [[(2.2, 5.2), (1.8, 6.2)]],
    "'": [[(2, 0), (1.8, 1.2)]],
    "@": [[(3.9, 4.6), (3.9, 2.2), (2.9, 0.6), (1.2, 0.6), (0.2, 2),
           (0.2, 4.2), (1.2, 5.5), (2.9, 5.5), (3.9, 4.6)],
          [(2.9, 2), (2.9, 4.4), (2, 4.4), (1.5, 3.8), (1.5, 2.6),
           (2.1, 2), (2.9, 2)]],
}
# Middle dot shares the period glyph, lifted when drawn (see text()).
GLYPHS["\u00b7"] = [[(2, 3), (2, 3.1)]]


def text_width(text, size, tracking=0.0):
    if not text:
        return 0.0
    advance = size * 4.0 / 6.0 + size * 0.10 + tracking
    return advance * len(text) - size * 0.10 - tracking


def draw_text(cv, x, y, text, size, color, align="left", tracking=0.0,
              weight=None):
    """Draw text with its cap top at y. align: left, center or right
    (x is then the centre / right edge)."""
    text = text.upper()
    width = text_width(text, size, tracking)
    if align == "center":
        x -= width / 2.0
    elif align == "right":
        x -= width
    if weight is None:
        weight = max(2.0, size * 0.14)
    scale = size / 6.0
    advance = size * 4.0 / 6.0 + size * 0.10 + tracking
    for ch in text:
        for stroke in GLYPHS.get(ch, []):
            pts = [(x + gx * scale, y + gy * scale) for gx, gy in stroke]
            if len(pts) == 1:
                cv.circle(pts[0][0], pts[0][1], weight / 2.0, color)
            else:
                cv.polyline(pts, weight, color)
        x += advance
    return width


HOLES = [
    ("Add what you can", 170, 101),
    ("Fizz by the rules", 234, 168),
    ("Letter count", 227, 149),
    ("Look and say", 250, 181),
    ("Roman sum", 406, 289),
    ("Number spiral", 238, 197),
    ("Game of life", 511, 374),
    ("Prime factors", 315, 192),
    ("The way out", 596, 421),
    ("The calculator", 593, 358),
]


def draw_wisp_trail(cv):
    # A glowing wisp arcs across the header and lands by the flag.
    for i in range(26):
        t = i / 25.0
        x = 118 + 700 * t
        y = 196 - 118 * math.sin(t * math.pi * 0.92) - 26 * t
        r = 2 + 6 * t
        cv.circle(x, y, r * 2.6, WISP, alpha=16)
        cv.circle(x, y, r * 1.5, WISP, alpha=34)
        cv.circle(x, y, r * 0.62, (235, 255, 242), alpha=150)
    # The green and its flag, bottom right of the header.
    cv.ellipse(862, 232, 92, 26, FAIRWAY)
    cv.ellipse(862, 226, 92, 24, (35, 128, 80))
    cv.line(862, 224, 862, 128, 4, CREAM)
    cv.polygon([(862, 128), (912, 141), (862, 156)], FLAG_RED)
    cv.ellipse(862, 226, 13, 5, DEEP)
    cv.circle(838, 220, 7, WHITE)
    cv.circle(836, 218, 2.4, (210, 220, 210))


def draw_card(cv):
    cv.background()

    # Card shadow, card, gold keyline.
    cv.rounded_rect(60, 52, 920, 940, 38, (4, 34, 25))
    cv.rounded_rect(52, 40, 920, 940, 38, CREAM)
    cv.rounded_rect(66, 54, 892, 912, 30, GOLD)
    cv.rounded_rect(69, 57, 886, 906, 28, CREAM)

    # Header band.
    cv.rounded_rect(69, 57, 886, 190, 28, DEEP2)
    cv.rect(69, 190, 886, 57, DEEP2)
    draw_wisp_trail(cv)
    draw_text(cv, 462, 76, "Run by nobody \u00b7 code golf", 21, GOLD_PALE,
              align="center", tracking=5)
    draw_text(cv, 462, 104, "The Wisp Open", 64, CREAM, align="center",
              tracking=3, weight=10)
    draw_text(cv, 462, 188, "Golfer siti \u00b7 @ravendummy", 28, GOLD_PALE,
              align="center", tracking=2, weight=4.2)
    cv.rect(69, 244, 886, 4, GOLD)

    # Column headings.
    head_y = 264
    draw_text(cv, 138, head_y, "Hole", 23, GOLD_DARK, align="center",
              tracking=2)
    draw_text(cv, 206, head_y, "Name", 23, GOLD_DARK, tracking=2)
    draw_text(cv, 640, head_y, "Par", 23, GOLD_DARK, align="right",
              tracking=2)
    draw_text(cv, 775, head_y, "Bytes", 23, GOLD_DARK, align="right",
              tracking=2)
    draw_text(cv, 912, head_y, "Under", 23, GOLD_DARK, align="right",
              tracking=2)
    cv.rect(104, 298, 816, 3, GOLD)

    # Hole rows.
    row_h = 49
    top = 306
    for i, (name, par, strokes) in enumerate(HOLES):
        y = top + i * row_h
        if i % 2 == 0:
            cv.rounded_rect(96, y + 2, 832, row_h - 4, 10, ROW_ALT)
        mid = y + row_h / 2.0
        cv.ellipse(138, mid, 21, 17, DEEP2)
        draw_text(cv, 138, mid - 10, str(i + 1), 20, CREAM,
                  align="center", weight=3.2)
        draw_text(cv, 206, mid - 13, name, 27, INK, weight=3.9)
        draw_text(cv, 640, mid - 15, str(par), 30, MUTED, align="right",
                  weight=4.2)
        draw_text(cv, 775, mid - 16, str(strokes), 33, INK, align="right",
                  weight=5.0)
        draw_text(cv, 912, mid - 15, "-" + str(par - strokes), 30,
                  (24, 122, 70), align="right", weight=4.4)

    # Totals band.
    total_par = sum(h[1] for h in HOLES)
    total_bytes = sum(h[2] for h in HOLES)
    ty = top + 10 * row_h + 10
    cv.rounded_rect(96, ty, 832, 62, 14, DEEP2)
    cv.rounded_rect(96, ty, 832, 5, 2, GOLD)
    mid = ty + 31
    draw_text(cv, 206, mid - 16, "Total", 32, GOLD_PALE, tracking=3,
              weight=5.0)
    draw_text(cv, 640, mid - 15, str(total_par), 30, CREAM, align="right",
              weight=4.8)
    draw_text(cv, 775, mid - 16, str(total_bytes), 33, WHITE, align="right",
              weight=5.4)
    draw_text(cv, 912, mid - 15, "-" + str(total_par - total_bytes), 30,
              GOLD_PALE, align="right", weight=4.8)

    # Footer.
    draw_text(cv, 512, ty + 84, "10/10 holes solved \u00b7 bytes are strokes",
              25, INK, align="center", tracking=1, weight=3.8)
    draw_text(cv, 512, ty + 124, "December 2026 \u00b7 runbynobody.com/golf",
              20, MUTED, align="center", tracking=2, weight=3.0)


def downsample(cv):
    """Average each SS x SS block down to one final pixel."""
    src = cv.px
    out = bytearray(SIZE * SIZE * 3)
    row = W * 3
    for y in range(SIZE):
        base0 = (y * SS) * row
        base1 = base0 + row
        o = y * SIZE * 3
        for x in range(SIZE):
            i = x * SS * 3
            j = o + x * 3
            out[j] = (src[base0 + i] + src[base0 + i + 3] +
                      src[base1 + i] + src[base1 + i + 3]) >> 2
            out[j + 1] = (src[base0 + i + 1] + src[base0 + i + 4] +
                          src[base1 + i + 1] + src[base1 + i + 4]) >> 2
            out[j + 2] = (src[base0 + i + 2] + src[base0 + i + 5] +
                          src[base1 + i + 2] + src[base1 + i + 5]) >> 2
    return out


def png_bytes(rgb):
    def chunk(tag, data):
        return (struct.pack(">I", len(data)) + tag + data +
                struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF))

    stride = SIZE * 3
    raw = bytearray()
    for y in range(SIZE):
        raw.append(0)
        raw += rgb[y * stride:(y + 1) * stride]
    ihdr = struct.pack(">IIBBBBB", SIZE, SIZE, 8, 2, 0, 0, 0)
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", ihdr) +
            chunk(b"IDAT", zlib.compress(bytes(raw), 9)) +
            chunk(b"IEND", b""))


def main():
    cv = Canvas()
    draw_card(cv)
    data = png_bytes(downsample(cv))
    out_dir = os.environ.get("MAKEFUN_OUTPUT_DIR") or "/output"
    try:
        os.makedirs(out_dir, exist_ok=True)
        path = os.path.join(out_dir, "entry.png")
        with open(path, "wb") as fh:
            fh.write(data)
    except OSError:
        os.makedirs("output", exist_ok=True)
        path = os.path.join("output", "entry.png")
        with open(path, "wb") as fh:
            fh.write(data)
    print("wrote %s (%dx%d PNG, %d bytes)" % (path, SIZE, SIZE, len(data)))


if __name__ == "__main__":
    main()
