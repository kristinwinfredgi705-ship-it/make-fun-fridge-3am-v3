#!/usr/bin/env python3
"""One Image: The Fridge at 3 A.M.

Entry program for the make.fun bounty "One Image: The Fridge at
3 A.M.". A flat cartoon illustration drawn entirely with the Python
standard library: a supersampled framebuffer, hand-written shape
primitives and a hand-written PNG encoder (zlib + struct). No PIL,
no numpy, no network, no randomness -- fully deterministic, the
same picture every run. Writes the finished 1600x1600 image to
/output/entry.png.

Story: at 3 a.m. inside the fridge, an expired little yogurt cup,
smelling green and carrying its suitcase, is being shouted out of the
fridge by an angry milk carton and an angry cheese wedge, while the
eggs, broccoli, pickles and ketchup watch from the top shelf.
"""

import math
import os
import struct
import zlib

# ---------------------------------------------------------------- canvas

OUTPUT_PATH = "/output/entry.png"

SIZE = 1600          # final image is SIZE x SIZE
SS = 2               # supersampling factor for anti-aliasing
W = SIZE * SS
H = SIZE * SS

INK = (20, 33, 61)           # deep blue-black outline
WHITE = (255, 255, 255)


class Canvas:
    """RGB framebuffer with scanline shape primitives.

    All public coordinates are in final-image space (1600x1600);
    internally everything is scaled by SS.
    """

    def __init__(self):
        self.buf = bytearray(W * H * 3)
        self._blend_tables = {}

    def _tables(self, color, alpha):
        key = (color, alpha)
        tables = self._blend_tables.get(key)
        if tables is None:
            inv = 255 - alpha
            tables = tuple(
                bytes((color[ch] * alpha + v * inv) // 255
                      for v in range(256))
                for ch in range(3))
            self._blend_tables[key] = tables
        return tables

    # -- low level -----------------------------------------------------
    def _span(self, y, x0, x1, color, alpha=255):
        """Fill one horizontal run on scaled row y, x in [x0, x1)."""
        if y < 0 or y >= H:
            return
        if x0 < 0:
            x0 = 0
        if x1 > W:
            x1 = W
        if x1 <= x0:
            return
        base = (y * W + x0) * 3
        n = x1 - x0
        if alpha >= 255:
            self.buf[base:base + n * 3] = bytes(color) * n
        else:
            # per-channel lookup tables keep alpha blending in C speed
            tables = self._tables(color, alpha)
            buf = self.buf
            end = base + n * 3
            for ch in range(3):
                buf[base + ch:end:3] = bytes(
                    buf[base + ch:end:3]).translate(tables[ch])

    @staticmethod
    def _s(v):
        return int(round(v * SS))

    # -- shapes --------------------------------------------------------
    def rect(self, x, y, w, h, color, alpha=255):
        x0, y0 = self._s(x), self._s(y)
        x1, y1 = self._s(x + w), self._s(y + h)
        for yy in range(y0, y1):
            self._span(yy, x0, x1, color, alpha)

    def vgradient(self, x, y, w, h, top, bottom):
        x0, y0 = self._s(x), self._s(y)
        x1, y1 = self._s(x + w), self._s(y + h)
        span = max(1, y1 - y0 - 1)
        for yy in range(y0, y1):
            t = (yy - y0) / span
            color = tuple(int(top[i] + (bottom[i] - top[i]) * t)
                          for i in range(3))
            self._span(yy, x0, x1, color)

    def ellipse(self, cx, cy, rx, ry, color, alpha=255):
        cx, cy, rx, ry = self._s(cx), self._s(cy), self._s(rx), self._s(ry)
        if rx <= 0 or ry <= 0:
            return
        for yy in range(cy - ry, cy + ry + 1):
            t = (yy - cy) / ry
            half = int(rx * math.sqrt(max(0.0, 1.0 - t * t)))
            self._span(yy, cx - half, cx + half + 1, color, alpha)

    def circle(self, cx, cy, r, color, alpha=255):
        self.ellipse(cx, cy, r, r, color, alpha)

    def ellipse_outline(self, cx, cy, rx, ry, color, fill, bw=6):
        self.ellipse(cx, cy, rx, ry, color)
        self.ellipse(cx, cy, rx - bw, ry - bw, fill)

    def circle_outline(self, cx, cy, r, color, fill, bw=6):
        self.ellipse_outline(cx, cy, r, r, color, fill, bw)

    def rrect(self, x, y, w, h, r, color, alpha=255):
        x0, y0 = self._s(x), self._s(y)
        x1, y1 = self._s(x + w), self._s(y + h)
        rr = min(self._s(r), (x1 - x0) // 2, (y1 - y0) // 2)
        for yy in range(y0, y1):
            if yy < y0 + rr:
                dy = (y0 + rr) - yy
            elif yy >= y1 - rr:
                dy = yy - (y1 - rr - 1)
            else:
                dy = 0
            if dy:
                inset = rr - int(math.sqrt(max(0, rr * rr - dy * dy)))
            else:
                inset = 0
            self._span(yy, x0 + inset, x1 - inset, color, alpha)

    def rrect_outline(self, x, y, w, h, r, color, fill, bw=6):
        self.rrect(x, y, w, h, r, color)
        self.rrect(x + bw, y + bw, w - 2 * bw, h - 2 * bw,
                   max(1, r - bw), fill)

    def polygon(self, points, color, alpha=255):
        pts = [(self._s(px), self._s(py)) for px, py in points]
        ys = [p[1] for p in pts]
        y0, y1 = max(0, min(ys)), min(H - 1, max(ys))
        n = len(pts)
        for yy in range(y0, y1 + 1):
            nodes = []
            for i in range(n):
                ax, ay = pts[i]
                bx, by = pts[(i + 1) % n]
                if ay == by:
                    continue
                if (ay <= yy < by) or (by <= yy < ay):
                    nodes.append(ax + (yy - ay) * (bx - ax) / (by - ay))
            nodes.sort()
            for i in range(0, len(nodes) - 1, 2):
                self._span(yy, int(nodes[i]), int(nodes[i + 1]) + 1,
                           color, alpha)

    def line(self, p1, p2, width, color, alpha=255):
        """Thick line with round caps, drawn as a capsule polygon."""
        x1, y1 = p1
        x2, y2 = p2
        dx, dy = x2 - x1, y2 - y1
        length = math.hypot(dx, dy) or 1.0
        nx, ny = -dy / length * width / 2.0, dx / length * width / 2.0
        self.polygon([(x1 + nx, y1 + ny), (x2 + nx, y2 + ny),
                      (x2 - nx, y2 - ny), (x1 - nx, y1 - ny)],
                     color, alpha)
        self.circle(x1, y1, width / 2.0, color, alpha)
        self.circle(x2, y2, width / 2.0, color, alpha)

    def polyline(self, points, width, color, alpha=255):
        for a, b in zip(points, points[1:]):
            self.line(a, b, width, color, alpha)

    def arc(self, cx, cy, r, start_deg, end_deg, width, color):
        steps = max(8, int(abs(end_deg - start_deg) / 6))
        pts = []
        for i in range(steps + 1):
            a = math.radians(start_deg + (end_deg - start_deg) * i / steps)
            pts.append((cx + r * math.cos(a), cy + r * math.sin(a)))
        self.polyline(pts, width, color)

    def wave(self, x, y_top, height, amp, width, color):
        """Vertical wavy line (smell lines)."""
        pts = []
        steps = 28
        for i in range(steps + 1):
            t = i / steps
            pts.append((x + amp * math.sin(t * math.pi * 3),
                        y_top + height * t))
        self.polyline(pts, width, color)

    def sparkle(self, cx, cy, r, color, alpha=255):
        pts = []
        for i in range(8):
            ang = math.pi / 4 * i - math.pi / 2
            rad = r if i % 2 == 0 else r * 0.32
            pts.append((cx + rad * math.cos(ang), cy + rad * math.sin(ang)))
        self.polygon(pts, color, alpha)

    # -- output --------------------------------------------------------
    def downsample(self):
        """Box-average down to SIZE x SIZE, with a smooth vignette."""
        src = self.buf
        out = bytearray(SIZE * SIZE * 3)
        row = W * 3
        half = SIZE / 2.0
        dx2 = [((x - half) / half) ** 2 for x in range(SIZE)]
        for y in range(SIZE):
            srow = (2 * y) * row
            drow = y * SIZE * 3
            dy2 = ((y - half) / half) ** 2
            for x in range(SIZE):
                si = srow + 6 * x
                di = drow + 3 * x
                # vignette: full brightness inside r^2<0.45, easing to
                # ~78% at the corners
                d2 = dx2[x] + dy2
                f = 1.0 if d2 < 0.45 else 1.0 - 0.14 * (d2 - 0.45)
                out[di] = int(((src[si] + src[si + 3] + src[si + row]
                                + src[si + row + 3]) >> 2) * f)
                out[di + 1] = int(((src[si + 1] + src[si + 4]
                                    + src[si + row + 1]
                                    + src[si + row + 4]) >> 2) * f)
                out[di + 2] = int(((src[si + 2] + src[si + 5]
                                    + src[si + row + 2]
                                    + src[si + row + 5]) >> 2) * f)
        return out


def write_png(path, pixels):
    raw = bytearray()
    stride = SIZE * 3
    for y in range(SIZE):
        raw.append(0)  # filter: none
        raw += pixels[y * stride:(y + 1) * stride]

    def chunk(tag, data):
        return (struct.pack(">I", len(data)) + tag + data
                + struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF))

    png = (b"\x89PNG\r\n\x1a\n"
           + chunk(b"IHDR", struct.pack(">IIBBBBB", SIZE, SIZE,
                                         8, 2, 0, 0, 0))
           + chunk(b"IDAT", zlib.compress(bytes(raw), 6))
           + chunk(b"IEND", b""))
    with open(path, "wb") as fh:
        fh.write(png)


# ---------------------------------------------------------------- helpers

def legs(c, cx, top_y, foot_y, spread=42):
    """Two short legs with oval feet, feet resting at foot_y."""
    for side in (-1, 1):
        hip = (cx + side * spread * 0.55, top_y)
        ankle = (cx + side * spread, foot_y - 14)
        c.line(hip, ankle, 17, INK)
        c.ellipse_outline(cx + side * (spread + 8), foot_y - 12,
                          34, 15, INK, INK, bw=4)


def glove_pointing_left(c, palm_x, palm_y, finger=78):
    """White cartoon glove, index finger stretched out to the left."""
    # finger: ink capsule under a white capsule leaves an ink outline
    c.line((palm_x - 8, palm_y - 6), (palm_x - finger, palm_y - 6), 36, INK)
    c.line((palm_x - 8, palm_y - 6), (palm_x - finger, palm_y - 6), 23, WHITE)
    # thumb nub below the finger
    c.line((palm_x - 16, palm_y + 18), (palm_x - 44, palm_y + 34), 30, INK)
    c.line((palm_x - 16, palm_y + 18), (palm_x - 44, palm_y + 34), 18, WHITE)
    # round palm with two curled-finger bumps
    c.circle_outline(palm_x, palm_y, 40, INK, WHITE, bw=6)
    c.circle_outline(palm_x - 6, palm_y + 30, 17, INK, WHITE, bw=5)
    c.circle_outline(palm_x + 22, palm_y + 26, 16, INK, WHITE, bw=5)


def angry_face(c, cx, cy, s=1.0):
    """Slanted thick brows, glaring eyes, downturned mouth."""
    bw = 13 * s
    # brows slanting down toward the nose
    c.line((cx - 62 * s, cy - 58 * s), (cx - 14 * s, cy - 30 * s), bw, INK)
    c.line((cx + 62 * s, cy - 58 * s), (cx + 14 * s, cy - 30 * s), bw, INK)
    # glaring eyes: white ovals, pupils locked toward the yogurt (left)
    for side in (-1, 1):
        ex = cx + side * 40 * s
        c.ellipse_outline(ex, cy, 24 * s, 27 * s, INK, WHITE, bw=5 * s)
        c.circle(ex - 8 * s, cy + 3 * s, 10 * s, INK)
        c.circle(ex - 11 * s, cy - 2 * s, 3.5 * s, WHITE)
    # frown: arc bulging upward, corners pulled down
    c.arc(cx, cy + 78 * s, 38 * s, 205, 335, 11 * s, INK)


def sad_face(c, cx, cy, s=1.0, tear_side=1):
    """Raised inner brows, big watery eyes, small wobbly mouth, a tear."""
    bw = 10 * s
    # brows slanting up toward the nose (worried / sad)
    c.line((cx - 58 * s, cy - 34 * s), (cx - 16 * s, cy - 56 * s), bw, INK)
    c.line((cx + 58 * s, cy - 34 * s), (cx + 16 * s, cy - 56 * s), bw, INK)
    for side in (-1, 1):
        ex = cx + side * 38 * s
        c.ellipse_outline(ex, cy, 23 * s, 28 * s, INK, WHITE, bw=5 * s)
        c.circle(ex, cy + 8 * s, 11 * s, INK)
        c.circle(ex - 4 * s, cy + 2 * s, 4 * s, WHITE)
    # small downturned wobbly mouth
    c.arc(cx, cy + 72 * s, 26 * s, 215, 325, 9 * s, INK)
    # one big blue tear sliding down a cheek
    tx = cx + tear_side * 66 * s
    ty = cy + 34 * s
    c.polygon([(tx, ty - 30 * s), (tx + 17 * s, ty + 8 * s),
               (tx - 17 * s, ty + 8 * s)], (84, 172, 235))
    c.circle(tx, ty + 10 * s, 17 * s, (84, 172, 235))
    c.circle(tx - 6 * s, ty + 4 * s, 5 * s, (205, 238, 255))


def small_eyes(c, cx, cy, gap=17, r=6, look_down=4):
    for side in (-1, 1):
        c.circle(cx + side * gap, cy, r + 3, WHITE)
        c.circle(cx + side * gap, cy + look_down, r, INK)


# ---------------------------------------------------------------- scene

def draw():
    c = Canvas()

    # ---- night background -------------------------------------------
    c.vgradient(0, 0, SIZE, SIZE, (10, 18, 46), (30, 44, 86))
    stars = [(90, 320), (150, 560), (80, 860), (130, 1180), (95, 1420),
             (1460, 300), (1510, 620), (1455, 930), (1505, 1240),
             (1440, 1480), (330, 90), (620, 70), (980, 80), (1280, 95),
             (1180, 150), (430, 140), (760, 120), (1500, 110),
             (210, 1520), (1390, 1540), (700, 1545), (1050, 1530)]
    for i, (sx, sy) in enumerate(stars):
        c.sparkle(sx, sy, 15 if i % 3 else 22, (255, 240, 190),
                  alpha=215)
    # crescent moon, top left
    c.circle(175, 165, 72, (255, 236, 170))
    c.circle(212, 142, 62, (13, 22, 54))

    # ---- fridge body --------------------------------------------------
    c.rrect_outline(225, 165, 1150, 1290, 78, INK, (176, 198, 216), bw=8)
    c.rrect(255, 195, 1090, 1230, 58, (148, 174, 198))          # door seal
    c.rrect_outline(282, 222, 1036, 1176, 44, INK, (255, 243, 214), bw=6)
    # warm side shading inside the walls
    c.rect(288, 228, 46, 1164, (240, 222, 182))
    c.rect(1266, 228, 46, 1164, (240, 222, 182))
    # little feet of the fridge
    c.rrect_outline(330, 1448, 90, 44, 14, INK, (120, 144, 170), bw=6)
    c.rrect_outline(1180, 1448, 90, 44, 14, INK, (120, 144, 170), bw=6)

    # ---- fridge light (soft pale glow, bulb redrawn later) ---------
    # wide, flat ellipses kept inside the cabinet: no dark rim
    for rx, ry, a in ((165, 82, 30), (122, 64, 42), (82, 48, 54)):
        c.ellipse(800, 300, rx, ry, (255, 228, 152), alpha=a)

    shelf_top = 540
    shelf_mid = 1150

    # ================= top shelf onlookers ============================
    # -- eggs in a carton (left) --
    egg_xs = [382, 452, 522, 592]
    for ex in egg_xs:
        c.ellipse_outline(ex, 432, 40, 56, INK, (255, 252, 240), bw=6)
        small_eyes(c, ex, 424, gap=15, r=5.5, look_down=5)
        c.arc(ex, 460, 11, 200, 340, 5, INK)   # tiny worried mouth
    # low paper-tray front: small scallops, egg faces fully visible
    c.polygon([(322, 540), (330, 502), (644, 502), (652, 540)],
              (176, 124, 78))
    for ex in egg_xs:
        c.circle(ex, 504, 19, (196, 142, 92))
    c.polyline([(330, 502), (322, 540), (652, 540), (644, 502)], 7, INK)
    for ex in (417, 487, 557):
        c.line((ex, 518), (ex, 536), 6, (146, 100, 60))

    # -- broccoli (kept low and compact so it clears the bulb) --
    bx = 755
    c.polygon([(bx - 32, 540), (bx - 21, 462), (bx + 21, 462),
               (bx + 32, 540)], (168, 216, 140))
    c.polyline([(bx - 32, 540), (bx - 21, 462)], 6, INK)
    c.polyline([(bx + 32, 540), (bx + 21, 462)], 6, INK)
    small_eyes(c, bx, 494, gap=15, r=6, look_down=4)
    c.arc(bx, 526, 12, 205, 335, 6, INK)
    for (fx, fy, fr, col) in [
            (bx - 52, 464, 40, (62, 160, 74)), (bx + 52, 464, 40,
                                                (62, 160, 74)),
            (bx - 32, 424, 45, (76, 178, 86)), (bx + 33, 424, 45,
                                                (76, 178, 86)),
            (bx, 390, 48, (92, 196, 100)), (bx - 58, 498, 29,
                                            (52, 144, 66)),
            (bx + 58, 498, 29, (52, 144, 66))]:
        c.circle_outline(fx, fy, fr, INK, col, bw=6)
    for (fx, fy) in [(bx - 27, 396), (bx + 25, 408), (bx - 50, 452),
                     (bx + 50, 450), (bx, 368)]:
        c.circle(fx, fy, 8, (140, 224, 140))

    # -- pickle jar --
    jx = 965
    c.rrect_outline(jx - 82, 330, 164, 210, 26, INK, (205, 238, 240), bw=6)
    for i, px in enumerate((jx - 46, jx, jx + 46)):
        c.rrect_outline(px - 21, 368, 42, 158, 20, INK,
                        (96, 178, 84) if i != 1 else (110, 194, 94), bw=5)
        for by in (404, 452, 496):
            c.circle(px - 6, by, 5, (150, 220, 130))
    small_eyes(c, jx, 438, gap=13, r=5, look_down=4)
    c.arc(jx, 470, 10, 205, 335, 5, INK)
    c.rect(jx - 70, 344, 20, 176, WHITE, alpha=110)     # glass shine
    c.rrect_outline(jx - 88, 288, 176, 48, 14, INK, (242, 184, 64), bw=6)
    for gx in range(jx - 64, jx + 70, 24):
        c.line((gx, 296), (gx, 328), 6, (205, 148, 40))

    # -- ketchup bottle (right) --
    kx = 1195
    c.rrect_outline(kx - 34, 292, 68, 46, 12, INK, WHITE, bw=6)   # cap
    c.polygon([(kx - 26, 338), (kx + 26, 338), (kx + 66, 402),
               (kx - 66, 402)], (214, 52, 48))
    c.polyline([(kx - 26, 338), (kx - 66, 402)], 6, INK)
    c.polyline([(kx + 26, 338), (kx + 66, 402)], 6, INK)
    c.rrect_outline(kx - 68, 396, 136, 144, 30, INK, (224, 60, 52), bw=6)
    c.rrect_outline(kx - 50, 418, 100, 100, 22, INK, (255, 244, 214), bw=5)
    sad_face(c, kx, 458, s=0.52, tear_side=1)
    c.rect(kx - 56, 406, 16, 116, WHITE, alpha=90)

    # top glass shelf
    c.rrect_outline(300, shelf_top, 1000, 20, 9, INK, (178, 222, 238),
                    bw=5)
    c.rect(312, shelf_top + 5, 976, 5, WHITE, alpha=150)

    # ceiling bulb, drawn over the glow so it stays visible
    c.rrect_outline(774, 226, 52, 32, 10, INK, (150, 160, 175), bw=5)
    c.circle_outline(800, 292, 38, INK, (255, 238, 170), bw=6)
    c.circle(787, 279, 10, WHITE)
    for ang in (180, 222, 318, 0):      # short rays, clear of broccoli
        a = math.radians(ang)
        c.line((800 + 56 * math.cos(a), 292 + 56 * math.sin(a)),
               (800 + 78 * math.cos(a), 292 + 78 * math.sin(a)),
               9, (255, 196, 84))

    # ================= middle shelf: the drama ========================
    # soft shadows under the three leads
    for (sx, sr) in [(445, 120), (800, 185), (1185, 150)]:
        c.ellipse(sx, shelf_mid - 4, sr, 20, (120, 96, 60), alpha=90)

    # ---- yogurt cup (left, small, sad, leaving) ----
    yx = 445
    # suitcase in its left hand
    c.line((yx - 78, 972), (yx - 128, 1012), 15, INK)          # arm
    c.arc(yx - 128, 1032, 26, 180, 360, 9, INK)                 # handle
    c.rrect_outline(yx - 196, 1030, 136, 104, 18, INK, (150, 96, 58),
                    bw=6)
    c.rect(yx - 196, 1072, 136, 12, (118, 72, 42))
    c.rrect_outline(yx - 142, 1062, 28, 30, 6, INK, (242, 184, 64), bw=4)
    c.circle_outline(yx - 128, 1014, 17, INK, WHITE, bw=5)      # hand
    # legs first so the cup overlaps the hips
    legs(c, yx, 1072, shelf_mid, spread=46)
    # cup body: trapezoid, wider at the top
    cup = [(yx - 108, 884), (yx + 108, 884), (yx + 84, 1092),
           (yx - 84, 1092)]
    c.polygon(cup, WHITE)
    # pink waistband clipped by drawing inside the trapezoid width
    c.polygon([(yx - 99, 968), (yx + 99, 968), (yx + 94, 1026),
               (yx - 94, 1026)], (244, 138, 168))
    c.polyline(cup + [cup[0]], 7, INK)
    c.line((yx - 99, 968), (yx + 99, 968), 5, INK)
    c.line((yx - 94, 1026), (yx + 94, 1026), 5, INK)
    # small peeled foil lid curled back over the left side of the rim
    c.ellipse_outline(yx, 884, 108, 24, INK, (255, 250, 238), bw=6)
    c.polygon([(yx - 28, 872), (yx - 90, 842), (yx - 106, 866),
               (yx - 64, 884)], (196, 206, 218))
    c.polyline([(yx - 28, 872), (yx - 90, 842), (yx - 106, 866),
                (yx - 64, 884)], 6, INK)
    c.circle_outline(yx - 96, 856, 15, INK, (216, 226, 238), bw=5)
    # green expired smell waves
    for wx in (yx - 66, yx, yx + 66):
        c.wave(wx, 726, 104, 17, 11, (86, 184, 92))
    # face on the upper cup
    sad_face(c, yx, 934, s=0.92, tear_side=-1)
    # right arm drooping
    c.line((yx + 92, 986), (yx + 132, 1052), 15, INK)
    c.circle_outline(yx + 136, 1062, 17, INK, WHITE, bw=5)

    # ---- milk carton (middle, big, furious) ----
    mx = 800
    legs(c, mx, 1078, shelf_mid, spread=72)
    # right arm bent, glove on hip (behind body edge drawn later)
    c.line((mx + 138, 902), (mx + 188, 978), 19, INK)
    c.line((mx + 188, 978), (mx + 152, 1046), 19, INK)
    # body
    c.rrect_outline(mx - 150, 706, 300, 392, 26, INK, WHITE, bw=7)
    c.rect(mx - 143, 722, 286, 52, (64, 132, 214))              # top stripe
    c.rect(mx - 143, 1016, 286, 66, (64, 132, 214))             # bottom
    c.line((mx - 143, 774), (mx + 143, 774), 6, INK)
    c.line((mx - 143, 1016), (mx + 143, 1016), 6, INK)
    # droplet emblem on the top stripe
    c.polygon([(mx, 728), (mx + 17, 752), (mx - 17, 752)], WHITE)
    c.circle(mx, 754, 17, WHITE)
    # gabled roof with a side face for perspective
    c.polygon([(mx - 150, 712), (mx - 96, 622), (mx + 96, 622),
               (mx + 150, 712)], (84, 156, 228))
    c.polygon([(mx + 96, 622), (mx + 168, 662), (mx + 168, 736),
               (mx + 150, 712)], (52, 110, 188))
    c.polyline([(mx - 150, 712), (mx - 96, 622), (mx + 96, 622),
                (mx + 150, 712)], 7, INK)
    c.polyline([(mx + 96, 622), (mx + 168, 662), (mx + 168, 736)], 7, INK)
    c.line((mx - 96, 622), (mx + 96, 622), 10, INK)             # ridge
    angry_face(c, mx, 886, s=1.18)
    # short left arm: glove stops at the yogurt's upper right, clear of
    # its lid and face, index finger still accusing it
    c.line((mx - 142, 864), (mx - 160, 852), 19, INK)
    glove_pointing_left(c, mx - 175, 848, finger=64)
    # right glove planted on the hip
    c.circle_outline(mx + 150, 1048, 34, INK, WHITE, bw=6)
    c.circle_outline(mx + 126, 1024, 15, INK, WHITE, bw=5)

    # ---- cheese wedge (right, furious) ----
    chx = 1185
    legs(c, chx, 1078, shelf_mid, spread=64)
    wedge = [(chx - 148, 1092), (chx + 142, 1092), (chx + 142, 806)]
    c.polygon(wedge, (255, 198, 64))
    # orange rind along the bottom and the tall side
    c.polygon([(chx - 148, 1092), (chx + 142, 1092), (chx + 142, 1052),
               (chx - 104, 1052)], (244, 140, 44))
    c.polygon([(chx + 142, 1092), (chx + 142, 806), (chx + 104, 842),
               (chx + 104, 1092)], (244, 140, 44))
    c.polyline(wedge + [wedge[0]], 7, INK)
    # holes
    for (hx, hy, hr) in [(chx + 52, 920, 30), (chx - 58, 1030, 24),
                         (chx + 66, 1018, 20), (chx + 6, 992, 15),
                         (chx + 88, 866, 17)]:
        c.circle_outline(hx, hy, hr, (214, 138, 32), (244, 168, 52), bw=5)
    angry_face(c, chx - 6, 952, s=0.95)
    # left arm out of the wedge's sloped side, glove finger accusing
    # the milk/yogurt -- well below the milk's pointing arm, no tangle
    c.line((chx - 42, 1048), (chx - 98, 1020), 18, INK)
    glove_pointing_left(c, chx - 130, 1010, finger=60)

    # middle glass shelf
    c.rrect_outline(300, shelf_mid, 1000, 20, 9, INK, (178, 222, 238),
                    bw=5)
    c.rect(312, shelf_mid + 5, 976, 5, WHITE, alpha=150)

    # ---- thin cold fog: a few horizontal wavy bands, mostly see-through
    def fog_band(y_mid, thick, amp, phase, color, alpha):
        top, bottom = [], []
        for i in range(41):
            x = 292 + i * (1016 / 40)
            wave = amp * math.sin(i * 0.85 + phase)
            top.append((x, y_mid - thick / 2 + wave))
            bottom.append((x, y_mid + thick / 2 - wave))
        c.polygon(top + bottom[::-1], color, alpha=alpha)

    fog_band(1212, 42, 13, 0.0, (226, 242, 252), 88)
    fog_band(1286, 54, 16, 2.1, (206, 232, 250), 72)
    fog_band(1362, 60, 18, 4.0, (226, 242, 252), 62)
    # a few faint wisps between the bands
    for (fx, fy, frx, fry) in [(470, 1248, 130, 26), (820, 1324, 160, 28),
                               (1130, 1250, 120, 24)]:
        c.ellipse(fx, fy, frx, fry, WHITE, alpha=42)
    # a few cold sparkles in the fog
    for (sx, sy) in [(430, 1276), (690, 1318), (950, 1284), (1170, 1326)]:
        c.sparkle(sx, sy, 15, WHITE, alpha=150)

    # (the gentle vignette is applied during downsampling)
    return c


def main():
    canvas = draw()
    pixels = canvas.downsample()
    os.makedirs(os.path.dirname(OUTPUT_PATH), exist_ok=True)
    write_png(OUTPUT_PATH, pixels)
    print("wrote %s (%dx%d)" % (OUTPUT_PATH, SIZE, SIZE))


if __name__ == "__main__":
    main()
