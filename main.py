#!/usr/bin/env python3
"""One Image: The Fridge at 3 A.M.

Draws a single 1024x1024 PNG: inside a fridge at 3 a.m., the food is
playing poker. A milk carton deals, a pickle and a cheese wedge hold
their cards, and the leftover container in front is cheating -- an ace
is tucked under its lid while it sweats and looks sideways. An egg in
the carton on the top shelf sits up, annoyed at the noise.

Pure standard library: a tiny scanline rasterizer renders the scene at
2x and box-downsamples, so the output is deterministic anywhere.
"""

import math
import os
import struct
import sys
import zlib

SS = 2            # supersampling factor
SIZE = 1024       # output edge, per the gate
W = SIZE * SS
H = SIZE * SS

# ---------------------------------------------------------------- canvas

class Canvas:
    def __init__(self):
        self.px = bytearray(W * H * 3)

    def _span(self, y, x0, x1, color, alpha):
        if y < 0 or y >= H:
            return
        x0 = max(0, x0)
        x1 = min(W - 1, x1)
        if x1 < x0:
            return
        r, g, b = color
        base = (y * W + x0) * 3
        n = x1 - x0 + 1
        if alpha >= 255:
            self.px[base:base + n * 3] = bytes((r, g, b)) * n
        else:
            inv = 255 - alpha
            px = self.px
            for i in range(base, base + n * 3, 3):
                px[i] = (r * alpha + px[i] * inv) // 255
                px[i + 1] = (g * alpha + px[i + 1] * inv) // 255
                px[i + 2] = (b * alpha + px[i + 2] * inv) // 255

    def poly(self, pts, color, alpha=255):
        """Filled polygon (design coords), even-odd scanline fill."""
        pts = [(x * SS, y * SS) for x, y in pts]
        ys = [p[1] for p in pts]
        y_lo = max(0, int(math.floor(min(ys))))
        y_hi = min(H - 1, int(math.ceil(max(ys))))
        edges = []
        n = len(pts)
        for i in range(n):
            x1, y1 = pts[i]
            x2, y2 = pts[(i + 1) % n]
            if y1 != y2:
                edges.append((x1, y1, x2, y2))
        for y in range(y_lo, y_hi + 1):
            yc = y + 0.5
            xs = []
            for x1, y1, x2, y2 in edges:
                if (y1 <= yc < y2) or (y2 <= yc < y1):
                    xs.append(x1 + (yc - y1) * (x2 - x1) / (y2 - y1))
            xs.sort()
            for i in range(0, len(xs) - 1, 2):
                self._span(y, int(math.ceil(xs[i] - 0.5)),
                           int(math.floor(xs[i + 1] - 0.5)), color, alpha)

    def ellipse(self, cx, cy, rx, ry, color, alpha=255, rot=0.0):
        pts = []
        cr, sr = math.cos(rot), math.sin(rot)
        for i in range(56):
            t = 2 * math.pi * i / 56
            ex, ey = rx * math.cos(t), ry * math.sin(t)
            pts.append((cx + ex * cr - ey * sr, cy + ex * sr + ey * cr))
        self.poly(pts, color, alpha)

    def circle(self, cx, cy, r, color, alpha=255):
        self.ellipse(cx, cy, r, r, color, alpha)

    def rrect(self, x, y, w, h, r, color, alpha=255, rot=0.0, cx=None, cy=None):
        pts = []
        for (ccx, ccy, a0) in ((x + w - r, y + r, -90), (x + w - r, y + h - r, 0),
                               (x + r, y + h - r, 90), (x + r, y + r, 180)):
            for i in range(9):
                t = math.radians(a0 + 90 * i / 8)
                pts.append((ccx + r * math.cos(t), ccy + r * math.sin(t)))
        if rot:
            cx = x + w / 2 if cx is None else cx
            cy = y + h / 2 if cy is None else cy
            cr, sr = math.cos(rot), math.sin(rot)
            pts = [(cx + (px - cx) * cr - (py - cy) * sr,
                    cy + (px - cx) * sr + (py - cy) * cr) for px, py in pts]
        self.poly(pts, color, alpha)

    def line(self, x1, y1, x2, y2, width, color, alpha=255):
        dx, dy = x2 - x1, y2 - y1
        ln = math.hypot(dx, dy) or 1.0
        nx, ny = -dy / ln * width / 2, dx / ln * width / 2
        self.poly([(x1 + nx, y1 + ny), (x2 + nx, y2 + ny),
                   (x2 - nx, y2 - ny), (x1 - nx, y1 - ny)], color, alpha)
        self.circle(x1, y1, width / 2, color, alpha)
        self.circle(x2, y2, width / 2, color, alpha)

    def polyline(self, pts, width, color, alpha=255, closed=False):
        seq = list(pts) + ([pts[0]] if closed else [])
        for (x1, y1), (x2, y2) in zip(seq, seq[1:]):
            self.line(x1, y1, x2, y2, width, color, alpha)

    def arc(self, cx, cy, r, a0, a1, width, color, alpha=255):
        steps = max(6, int(abs(a1 - a0) / 8))
        pts = [(cx + r * math.cos(math.radians(a0 + (a1 - a0) * i / steps)),
                cy + r * math.sin(math.radians(a0 + (a1 - a0) * i / steps)))
               for i in range(steps + 1)]
        self.polyline(pts, width, color, alpha)

    def vgrad(self, x, y, w, h, top, bottom):
        for j in range(int(h * SS)):
            t = j / max(1, int(h * SS) - 1)
            c = tuple(int(top[i] + (bottom[i] - top[i]) * t) for i in range(3))
            self._span(int(y * SS) + j, int(x * SS), int((x + w) * SS) - 1, c, 255)

    def save_png(self, path):
        # box-downsample SSxSS -> SIZE x SIZE
        out = bytearray(SIZE * SIZE * 3)
        px = self.px
        for y in range(SIZE):
            for x in range(SIZE):
                r = g = b = 0
                for dy in range(SS):
                    base = ((y * SS + dy) * W + x * SS) * 3
                    for dx in range(SS):
                        i = base + dx * 3
                        r += px[i]
                        g += px[i + 1]
                        b += px[i + 2]
                o = (y * SIZE + x) * 3
                n = SS * SS
                out[o], out[o + 1], out[o + 2] = r // n, g // n, b // n
        raw = bytearray()
        stride = SIZE * 3
        for y in range(SIZE):
            raw.append(0)
            raw += out[y * stride:(y + 1) * stride]

        def chunk(tag, data):
            c = struct.pack(">I", len(data)) + tag + data
            return c + struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF)

        png = (b"\x89PNG\r\n\x1a\n"
               + chunk(b"IHDR", struct.pack(">IIBBBBB", SIZE, SIZE, 8, 2, 0, 0, 0))
               + chunk(b"IDAT", zlib.compress(bytes(raw), 9))
               + chunk(b"IEND", b""))
        with open(path, "wb") as f:
            f.write(png)
        return len(png)

# ---------------------------------------------------------------- palette

INK = (32, 48, 63)
WALL_T, WALL_B = (23, 42, 66), (13, 26, 44)
CAV_T, CAV_B = (214, 240, 250), (146, 200, 230)
SHELF = (238, 249, 253)
SHELF_EDGE = (127, 182, 214)
FELT = (24, 116, 72)
FELT_D = (17, 92, 56)
PLATE = (246, 250, 252)
PLATE_RIM = (196, 218, 230)
PICKLE = (62, 158, 77)
PICKLE_D = (42, 122, 56)
PICKLE_L = (124, 196, 127)
CHEESE = (246, 201, 69)
CHEESE_D = (224, 169, 46)
MILK_BLUE = (58, 123, 213)
MILK_D = (43, 95, 170)
LID_RED = (226, 87, 76)
LID_D = (192, 62, 52)
TUB = (242, 227, 201)
TUB_D = (222, 200, 164)
LEFTOVER = (238, 150, 70)
EGG = (255, 246, 232)
CARTON = (201, 168, 119)
CARTON_D = (171, 138, 92)
PEA = (88, 179, 104)
PEA_D = (58, 143, 78)
CARD = (255, 255, 255)
CARD_EDGE = (176, 192, 204)
RED = (214, 69, 69)
WARM = (255, 214, 130)
DROP = (110, 190, 235)

# ---------------------------------------------------------------- helpers

def eye(cv, cx, cy, r, look_x=0.0, look_y=0.0, lid=0.0):
    cv.circle(cx, cy, r, (255, 255, 255))
    cv.circle(cx + look_x * r * 0.45, cy + look_y * r * 0.45, r * 0.48, INK)
    if lid > 0:  # heavy eyelid: skin-coloured cap over the top of the eye
        chord_y = cy - r + 2 * r * lid
        half = math.sqrt(max(0.0, r * r - (chord_y - cy) ** 2))
        a0 = math.atan2(chord_y - cy, -half)
        a1 = math.atan2(chord_y - cy, half)
        pts = []
        steps = 20
        for i in range(steps + 1):
            t = a0 + (a1 - a0 - 2 * math.pi) * i / steps  # sweep over the top
            pts.append((cx + r * 1.02 * math.cos(t), cy + r * 1.02 * math.sin(t)))
        cv.poly(pts, lid_color[0])
        cv.line(cx - half, chord_y, cx + half, chord_y, max(3.0, r * 0.22), INK)


lid_color = [(62, 158, 77)]


def card(cv, cx, cy, w, h, rot, suit):
    """A playing card centred at cx,cy, rotated; suit in {spade,heart,diamond,club}."""
    cv.rrect(cx - w / 2, cy - h / 2, w, h, 9, CARD_EDGE, rot=rot)
    cv.rrect(cx - w / 2 + 3, cy - h / 2 + 3, w - 6, h - 6, 7, CARD, rot=rot)
    cr, sr = math.cos(rot), math.sin(rot)

    def at(dx, dy):
        return cx + dx * cr - dy * sr, cy + dx * sr + dy * cr

    col = RED if suit in ("heart", "diamond") else INK
    s = w * 0.30
    if suit == "diamond":
        cv.poly([at(0, -s), at(s * 0.72, 0), at(0, s), at(-s * 0.72, 0)], col)
    elif suit == "heart":
        for dx in (-s * 0.42, s * 0.42):
            px, py = at(dx, -s * 0.32)
            cv.circle(px, py, s * 0.46, col)
        cv.poly([at(-s * 0.85, -s * 0.1), at(s * 0.85, -s * 0.1), at(0, s)], col)
    elif suit == "club":
        for dx, dy in ((0, -s * 0.5), (-s * 0.5, s * 0.18), (s * 0.5, s * 0.18)):
            px, py = at(dx, dy)
            cv.circle(px, py, s * 0.48, col)
        cv.poly([at(-s * 0.22, s), at(s * 0.22, s), at(0, s * 0.1)], col)
    else:  # spade
        for dx in (-s * 0.42, s * 0.42):
            px, py = at(dx, s * 0.28)
            cv.circle(px, py, s * 0.46, col)
        cv.poly([at(-s * 0.85, s * 0.15), at(s * 0.85, s * 0.15), at(0, -s)], col)
        cv.poly([at(-s * 0.24, s), at(s * 0.24, s), at(0, s * 0.35)], col)
    # corner pip
    px, py = at(-w / 2 + 13, -h / 2 + 15)
    cv.circle(px, py, 5.5, col)


def pea_stack(cv, cx, cy, n):
    for i in range(n):
        cv.ellipse(cx, cy - i * 11, 17, 9, PEA_D)
        cv.ellipse(cx, cy - i * 11 - 3, 17, 9, PEA)
        cv.ellipse(cx - 5, cy - i * 11 - 6, 6, 3.5, (150, 220, 160))


def sweat(cv, cx, cy, s=1.0):
    cv.poly([(cx, cy - 16 * s), (cx + 10 * s, cy + 6 * s), (cx - 10 * s, cy + 6 * s)], DROP)
    cv.circle(cx, cy + 6 * s, 10 * s, DROP)
    cv.circle(cx - 3 * s, cy + 3 * s, 3.5 * s, (220, 245, 255))

# ---------------------------------------------------------------- scene

def draw(cv):
    # room darkness + fridge cavity
    cv.vgrad(0, 0, SIZE, SIZE, WALL_T, WALL_B)
    cv.rrect(34, 30, 956, 964, 46, (90, 140, 175))
    cv.rrect(52, 48, 920, 928, 38, CAV_B)
    cv.vgrad(52, 48, 920, 928, CAV_T, CAV_B)
    # back-wall panel seams
    for x in (300, 512, 724):
        cv.line(x, 70, x, 950, 3, (170, 212, 236), alpha=120)
    # vent slits, top left
    for i in range(4):
        cv.rrect(96, 92 + i * 22, 110, 10, 5, (150, 196, 224))
    # condensation dots
    for (x, y, r) in ((120, 420, 5), (150, 560, 4), (905, 470, 5), (880, 640, 4),
                      (200, 300, 4), (835, 300, 4), (110, 760, 5), (920, 800, 4)):
        cv.circle(x, y, r, (255, 255, 255), alpha=90)

    # fridge bulb glow, top centre (many faint steps, no visible banding)
    for i in range(14):
        r = 360 - i * 22
        cv.ellipse(512, 96, r, r * 0.62, WARM, alpha=13)
    cv.rrect(468, 52, 88, 26, 12, (240, 248, 252))
    cv.ellipse(512, 84, 34, 20, (255, 236, 180))
    cv.ellipse(512, 82, 20, 12, (255, 250, 220))

    # clock on the back wall: 3:00 sharp
    cv.circle(862, 168, 56, (255, 255, 255))
    cv.circle(862, 168, 56, INK, alpha=0)
    cv.arc(862, 168, 52, 0, 360, 7, INK)
    for k in range(12):
        t = math.radians(k * 30)
        cv.line(862 + 42 * math.sin(t), 168 - 42 * math.cos(t),
                862 + 48 * math.sin(t), 168 - 48 * math.cos(t), 4, INK)
    cv.line(862, 168, 862, 130, 8, INK)          # minute hand up
    cv.line(862, 168, 896, 168, 10, RED)         # hour hand on 3
    cv.circle(862, 168, 8, INK)

    # ---- top shelf: jars left, egg carton right
    cv.rrect(70, 352, 884, 20, 8, SHELF)
    cv.rrect(70, 368, 884, 10, 5, SHELF_EDGE)
    # jam jar
    cv.rrect(120, 238, 92, 116, 16, (196, 60, 80))
    cv.rrect(112, 216, 108, 30, 10, (150, 44, 62))
    cv.ellipse(146, 286, 12, 30, (255, 255, 255), alpha=70)
    # pickle jar (the family photo, asleep)
    cv.rrect(238, 222, 104, 132, 18, (170, 220, 200))
    cv.rrect(230, 200, 120, 30, 10, (110, 160, 140))
    for dx in (262, 292, 320):
        cv.ellipse(dx, 292, 15, 52, PICKLE_D)
        cv.ellipse(dx - 4, 282, 6, 34, PICKLE_L, alpha=160)
    cv.rrect(238, 222, 104, 132, 18, (255, 255, 255), alpha=38)
    # ketchup bottle
    cv.poly([(392, 354), (392, 268), (408, 232), (408, 208), (436, 208),
             (436, 232), (452, 268), (452, 354)], (214, 69, 69))
    cv.rrect(404, 188, 36, 24, 6, (255, 255, 255))
    cv.ellipse(410, 300, 9, 34, (255, 255, 255), alpha=80)

    # egg carton with one annoyed egg
    ex, ey = 742, 300
    for i, dx in enumerate((-78, 0, 78)):
        cv.ellipse(ex + dx, ey - 34, 40, 50, EGG)
    cv.poly([(ex - 132, ey + 54), (ex - 118, ey - 6), (ex + 118, ey - 6),
             (ex + 132, ey + 54)], CARTON)
    for dx in (-78, 0, 78):
        cv.ellipse(ex + dx, ey + 22, 34, 26, CARTON_D)
    cv.rrect(ex - 132, ey + 44, 264, 14, 6, CARTON_D)
    # sleeping eggs: closed eyes; middle egg awake and furious
    lid_color[0] = EGG
    for dx in (-78, 78):
        cv.arc(ex + dx - 15, ey - 44, 10, 15, 165, 4.5, INK)
        cv.arc(ex + dx + 15, ey - 44, 10, 15, 165, 4.5, INK)
    eye(cv, ex - 16, ey - 48, 11, look_x=-0.4, look_y=0.7)
    eye(cv, ex + 16, ey - 48, 11, look_x=-0.4, look_y=0.7)
    cv.line(ex - 30, ey - 68, ex - 4, ey - 58, 6, INK)   # angry brows
    cv.line(ex + 30, ey - 68, ex + 4, ey - 58, 6, INK)
    cv.arc(ex, ey - 8, 13, 205, 335, 5, INK)             # frown
    # Zzz over the sleepers (drawn, not typed)
    for (zx, zy, s) in ((ex - 126, ey - 110, 14), (ex - 92, ey - 146, 18)):
        cv.polyline([(zx - s, zy - s), (zx + s, zy - s), (zx - s, zy + s),
                     (zx + s, zy + s)], 6, (90, 130, 170))

    # ---- the poker table: a dinner plate with green felt
    cv.ellipse(512, 726, 392, 168, (70, 110, 140), alpha=110)   # shadow
    cv.ellipse(512, 712, 388, 166, PLATE_RIM)
    cv.ellipse(512, 704, 388, 166, PLATE)
    cv.ellipse(512, 704, 330, 132, FELT_D)
    cv.ellipse(512, 698, 330, 132, FELT)
    cv.ellipse(512, 660, 250, 84, WARM, alpha=40)               # lamplight pool

    # ---- milk carton dealer, back centre
    mx, my = 512, 470
    cv.poly([(mx - 78, my + 150), (mx - 78, my - 40), (mx, my - 118),
             (mx + 78, my - 40), (mx + 78, my + 150)], (255, 255, 255))
    cv.poly([(mx - 78, my - 40), (mx, my - 118), (mx + 78, my - 40)], MILK_BLUE)
    cv.poly([(mx, my - 118), (mx + 78, my - 40), (mx + 78, my + 150),
             (mx + 30, my + 150), (mx + 30, my - 70)], (226, 238, 248))
    cv.rrect(mx - 78, my + 66, 156, 34, 6, MILK_BLUE)
    cv.circle(mx, my + 83, 13, (255, 255, 255))
    cv.circle(mx, my + 83, 7, MILK_D)
    lid_color[0] = (255, 255, 255)
    eye(cv, mx - 30, my + 6, 14, look_y=0.55, lid=0.55)         # deadpan lids
    eye(cv, mx + 30, my + 6, 14, look_y=0.55, lid=0.55)
    cv.line(mx - 16, my + 44, mx + 16, my + 44, 6, INK)         # flat mouth
    # dealing arm reaching to the felt, card in hand (ink underlay so the
    # white arm reads against the white plate)
    cv.line(mx + 74, my + 96, mx + 150, my + 176, 27, INK, alpha=70)
    cv.line(mx + 74, my + 96, mx + 150, my + 176, 20, (255, 255, 255))
    card(cv, mx + 178, my + 198, 60, 86, 0.5, "diamond")
    cv.circle(mx + 150, my + 176, 15, (255, 255, 255))
    # other arm resting
    cv.line(mx - 74, my + 96, mx - 128, my + 158, 27, INK, alpha=70)
    cv.line(mx - 74, my + 96, mx - 128, my + 158, 20, (255, 255, 255))
    cv.circle(mx - 128, my + 158, 15, (255, 255, 255))

    # ---- pickle player, left, smug, carrot cigar
    px, py = 196, 560
    cv.ellipse(px, py + 190, 86, 22, (70, 110, 140), alpha=100)
    cv.ellipse(px, py, 84, 196, PICKLE_D)
    cv.ellipse(px - 6, py - 6, 78, 190, PICKLE)
    for (bx, by) in ((-38, -120), (30, -150), (-48, -30), (42, -60),
                     (-30, 60), (36, 30), (0, -196)):
        cv.circle(px + bx, py + by, 9, PICKLE_L)
    lid_color[0] = PICKLE
    eye(cv, px - 30, py - 96, 17, look_x=0.8, look_y=0.2, lid=0.2)
    eye(cv, px + 30, py - 96, 17, look_x=0.8, look_y=0.2, lid=0.2)
    cv.arc(px + 6, py - 40, 30, 25, 130, 7, INK)                # smirk
    # carrot cigar + smoke curl
    cv.poly([(px + 30, py - 34), (px + 96, py - 52), (px + 100, py - 36),
             (px + 34, py - 20)], (240, 130, 50))
    cv.circle(px + 100, py - 44, 7, (255, 170, 90))
    for i, (sx, sy, sr) in enumerate(((110, -72, 9), (124, -102, 12), (118, -134, 15))):
        cv.circle(px + sx, py + sy, sr, (150, 175, 200), alpha=120 - i * 30)
    # arms + cards
    cv.line(px + 66, py + 40, px + 138, py + 92, 22, PICKLE_D)
    card(cv, px + 168, py + 84, 66, 94, -0.28, "heart")
    card(cv, px + 196, py + 96, 66, 94, 0.18, "club")
    cv.circle(px + 142, py + 96, 16, PICKLE_D)
    pea_stack(cv, 356, 726, 6)
    pea_stack(cv, 398, 744, 4)

    # ---- cheese wedge player, right, nervous
    cx, cy = 838, 576
    cv.ellipse(cx, cy + 176, 96, 22, (70, 110, 140), alpha=100)
    cv.poly([(cx - 104, cy + 168), (cx + 104, cy + 168), (cx + 30, cy - 178),
             (cx - 58, cy - 120)], CHEESE_D)
    cv.poly([(cx - 96, cy + 160), (cx + 96, cy + 160), (cx + 26, cy - 168),
             (cx - 52, cy - 112)], CHEESE)
    for (hx, hy, hr) in ((-40, 96, 26), (38, 60, 19), (-6, -6, 15), (52, 126, 15)):
        cv.circle(cx + hx, cy + hy, hr, CHEESE_D)
        cv.circle(cx + hx - 4, cy + hy - 4, hr * 0.72, (250, 216, 110))
    lid_color[0] = CHEESE
    eye(cv, cx - 26, cy - 66, 16, look_x=-0.7, look_y=0.35)
    eye(cv, cx + 30, cy - 66, 16, look_x=-0.7, look_y=0.35)
    cv.line(cx - 44, cy - 96, cx - 12, cy - 104, 6, INK)        # worried brows
    cv.line(cx + 48, cy - 104, cx + 16, cy - 96, 6, INK)
    cv.polyline([(cx - 22, cy - 16), (cx - 8, cy - 26), (cx + 6, cy - 16),
                 (cx + 20, cy - 26)], 6, INK)                  # wavy mouth
    sweat(cv, cx + 84, cy - 96, 0.9)
    cv.line(cx - 78, cy + 66, cx - 146, cy + 108, 22, CHEESE_D)
    card(cv, cx - 176, cy + 100, 66, 94, 0.3, "diamond")
    card(cv, cx - 202, cy + 116, 66, 94, -0.14, "spade")
    cv.circle(cx - 150, cy + 112, 16, CHEESE_D)
    pea_stack(cv, 676, 730, 3)
    pea_stack(cv, 640, 752, 2)

    # cards face-up on the felt + the pot of peas
    card(cv, 458, 650, 52, 74, -0.12, "heart")
    card(cv, 512, 644, 52, 74, 0.04, "spade")
    card(cv, 566, 650, 52, 74, 0.16, "club")
    for (gx, gy) in ((512, 776), (478, 788), (546, 788), (496, 762), (530, 764),
                     (462, 772), (562, 774)):
        cv.circle(gx, gy, 15, PEA_D)
        cv.circle(gx - 2, gy - 3, 13, PEA)
        cv.circle(gx - 6, gy - 8, 4.5, (170, 230, 180))

    # ---- leftover container, front centre: THE CHEAT
    tx, ty = 512, 806
    cv.ellipse(tx, ty + 128, 190, 30, (50, 85, 115), alpha=130)
    # tub body (trapezoid), leftovers peeking over the rim
    cv.poly([(tx - 168, ty - 40), (tx + 168, ty - 40), (tx + 140, ty + 128),
             (tx - 140, ty + 128)], TUB_D)
    cv.poly([(tx - 160, ty - 34), (tx + 160, ty - 34), (tx + 134, ty + 120),
             (tx - 134, ty + 120)], TUB)
    cv.ellipse(tx, ty - 38, 162, 34, LEFTOVER)                  # stew surface
    for (ox, oy, orr) in ((-90, -46, 20), (-30, -56, 24), (44, -50, 21), (104, -42, 17)):
        cv.circle(tx + ox, ty + oy, orr, (246, 176, 96))
        cv.circle(tx + ox - 6, ty + oy - 7, orr * 0.4, (252, 205, 140))
    # the hidden ace first, then the red lid ajar over its top corner,
    # so the card reads as tucked under the lid
    card(cv, tx + 62, ty - 66, 74, 104, 0.42, "spade")
    cv.ellipse(tx - 96, ty - 84, 150, 40, LID_D, rot=-0.16)
    cv.ellipse(tx - 96, ty - 92, 150, 40, LID_RED, rot=-0.16)
    cv.ellipse(tx - 96, ty - 100, 96, 24, (238, 120, 108), rot=-0.16)
    # shifty face on the tub
    lid_color[0] = TUB
    eye(cv, tx - 52, ty + 34, 21, look_x=1.0, look_y=-0.25)
    eye(cv, tx + 52, ty + 34, 21, look_x=1.0, look_y=-0.25)
    cv.line(tx - 82, ty + 2, tx - 26, ty - 6, 7, INK)           # sly brows
    cv.line(tx + 82, ty - 6, tx + 26, ty + 2, 7, INK)
    cv.arc(tx + 8, ty + 66, 34, 20, 120, 7, INK)                # guilty grin
    sweat(cv, tx - 176, ty - 6, 1.15)
    sweat(cv, tx + 182, ty + 18, 0.95)
    sweat(cv, tx + 158, ty - 52, 0.8)
    # little arms: one guarding the lid, one on its pea stack
    cv.line(tx - 150, ty + 60, tx - 196, ty - 30, 22, TUB_D)
    cv.circle(tx - 196, ty - 34, 17, TUB_D)
    cv.line(tx + 150, ty + 64, tx + 208, ty + 104, 22, TUB_D)
    cv.circle(tx + 208, ty + 104, 17, TUB_D)
    pea_stack(cv, tx + 236, ty + 128, 7)
    pea_stack(cv, tx - 232, ty + 132, 5)

    # foreground shelf edge + soft vignette (centres pushed out of frame
    # so no ellipse edge shows)
    cv.rrect(52, 950, 920, 26, 10, SHELF_EDGE)
    for (vx, vy) in ((-160, -160), (1184, -160), (-160, 1184), (1184, 1184)):
        for i in range(6):
            cv.ellipse(vx, vy, 560 - i * 55, 560 - i * 55, (8, 18, 32), alpha=7)


def main():
    cv = Canvas()
    draw(cv)
    out = sys.argv[1] if len(sys.argv) > 1 else None
    if out is None:
        try:
            os.makedirs("/output", exist_ok=True)
            out = "/output/entry.png"
        except OSError:
            out = "entry.png"
    n = cv.save_png(out)
    print(f"wrote {out} ({n} bytes, {SIZE}x{SIZE})")


if __name__ == "__main__":
    main()
