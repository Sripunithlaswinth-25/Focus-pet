"""Hand-illustrated pets: flat colour, soft cel shading, fluffy outlines.

Every animal is drawn from vector shapes on a small skeleton and walks with the
gait of the real animal. Units are "pet units": x grows forward, y grows down,
(0, 0) is between the feet (or at the scruff while the pet is being carried).
"""
import math

import numpy as np
from PIL import Image, ImageDraw, ImageFilter

SS = 3
PI2 = math.pi * 2


def rgb(h):
    return np.array([int(h[i:i + 2], 16) for i in (1, 3, 5)], np.float32)


def mix(a, b, t):
    return "#%02x%02x%02x" % tuple(int(v) for v in rgb(a) * (1 - t) + rgb(b) * t)


def lerp(a, b, t):
    return a + (b - a) * t


def smooth(t):
    t = max(0.0, min(1.0, t))
    return t * t * (3 - 2 * t)


# ------------------------------------------------------------------ shapes
def E(x, y, rx, ry=None, ang=0.0):
    return ("e", x, y, rx, rx if ry is None else ry, ang)


def L(p1, r1, p2, r2):
    return ("l", p1, r1, p2, r2)


def P(pts):
    return ("p", pts)


def spline(pts, closed=False, n=8):
    """Catmull-Rom curve through the points."""
    out = []
    count = len(pts)
    last = count if closed else count - 1
    for i in range(last):
        p0 = pts[(i - 1) % count] if closed or i > 0 else pts[0]
        p1, p2 = pts[i], pts[(i + 1) % count]
        p3 = pts[(i + 2) % count] if closed or i + 2 < count else pts[-1]
        for j in range(n):
            t = j / n
            out.append(tuple(
                0.5 * (2 * p1[k] + (p2[k] - p0[k]) * t
                       + (2 * p0[k] - 5 * p1[k] + 4 * p2[k] - p3[k]) * t * t
                       + (3 * p1[k] - p0[k] - 3 * p2[k] + p3[k]) * t * t * t) for k in (0, 1)))
    if not closed:
        out.append(pts[-1])
    return out


def tuft(x, y, ang, length, width):
    """A soft pointed lock of fur sticking out of a silhouette."""
    a = math.radians(ang)
    c, s = math.cos(a), math.sin(a)

    def at(u, v):
        return x + c * u - s * v, y + s * u + c * v

    return P([at(-width * 0.3, -width / 2), at(length * 0.45, -width * 0.30), at(length, width * 0.12),
              at(length * 0.40, width * 0.34), at(-width * 0.3, width / 2)])


def _ellipse_points(x, y, rx, ry, ang):
    c, s = math.cos(math.radians(ang)), math.sin(math.radians(ang))
    return [(x + rx * math.cos(i * PI2 / 40) * c - ry * math.sin(i * PI2 / 40) * s,
             y + rx * math.cos(i * PI2 / 40) * s + ry * math.sin(i * PI2 / 40) * c) for i in range(40)]


def _bounds(shape):
    if shape[0] == "e":
        r = max(shape[3], shape[4])
        return shape[1] - r, shape[2] - r, shape[1] + r, shape[2] + r
    if shape[0] == "l":
        (x1, y1), r1, (x2, y2), r2 = shape[1:]
        return min(x1 - r1, x2 - r2), min(y1 - r1, y2 - r2), max(x1 + r1, x2 + r2), max(y1 + r1, y2 + r2)
    xs, ys = [p[0] for p in shape[1]], [p[1] for p in shape[1]]
    return min(xs), min(ys), max(xs), max(ys)


class Pic:
    def __init__(self, box, scale):
        self.x0, self.y0, x1, y1 = box
        self.k = scale * SS
        self.w = int((x1 - self.x0) * self.k) // SS * SS + SS
        self.h = int((y1 - self.y0) * self.k) // SS * SS + SS
        self.rgb = np.zeros((self.h, self.w, 3), np.float32)
        self.a = np.zeros((self.h, self.w), np.float32)

    def window(self, shapes, pad):
        boxes = [_bounds(s) for s in shapes]
        x1 = max(0, int((min(b[0] for b in boxes) - pad - self.x0) * self.k))
        y1 = max(0, int((min(b[1] for b in boxes) - pad - self.y0) * self.k))
        x2 = min(self.w, int((max(b[2] for b in boxes) + pad - self.x0) * self.k) + 1)
        y2 = min(self.h, int((max(b[3] for b in boxes) + pad - self.y0) * self.k) + 1)
        if x2 - x1 < 3 or y2 - y1 < 3:
            return None
        return x1, y1, x2, y2

    def mask(self, win, shapes, soft=0.0, extra=()):
        """Union of the shapes; `soft` melts them together, `extra` stays crisp."""
        x1, y1, x2, y2 = win
        im = Image.new("L", (x2 - x1, y2 - y1), 0)
        d = ImageDraw.Draw(im)
        k = self.k

        def pt(p):
            return (p[0] - self.x0) * k - x1, (p[1] - self.y0) * k - y1

        def draw(s):
            if s[0] == "e":
                d.polygon([pt(p) for p in _ellipse_points(*s[1:])], fill=255)
            elif s[0] == "p":
                d.polygon([pt(p) for p in s[1]], fill=255)
            else:
                (ax, ay), r1, (bx, by), r2 = s[1:]
                n = math.hypot(bx - ax, by - ay) or 1.0
                nx, ny = -(by - ay) / n, (bx - ax) / n
                d.polygon([pt((ax + nx * r1, ay + ny * r1)), pt((bx + nx * r2, by + ny * r2)),
                           pt((bx - nx * r2, by - ny * r2)), pt((ax - nx * r1, ay - ny * r1))], fill=255)
                for (cx, cy), r in (((ax, ay), r1), ((bx, by), r2)):
                    d.polygon([pt(p) for p in _ellipse_points(cx, cy, r, r, 0)], fill=255)

        for s in shapes:
            draw(s)
        if soft:
            im = im.filter(ImageFilter.GaussianBlur(soft * k))
            im = im.point([0 if v < 108 else 255 if v > 148 else (v - 108) * 255 // 40 for v in range(256)])
            d = ImageDraw.Draw(im)
        for s in extra:
            draw(s)
        return im

    def over(self, win, color, alpha):
        x1, y1, x2, y2 = win
        sl = (slice(y1, y2), slice(x1, x2))
        a0 = self.a[sl]
        out = alpha + a0 * (1 - alpha)
        safe = np.maximum(out, 1e-6)
        self.rgb[sl] = (color * alpha[..., None]
                        + self.rgb[sl] * (a0 * (1 - alpha))[..., None]) / safe[..., None]
        self.a[sl] = out

    def image(self):
        arr = np.dstack((np.clip(self.rgb, 0, 255), np.clip(self.a, 0, 1) * 255))
        return Image.fromarray(arr.astype(np.uint8), "RGBA")


INK = "#4a2a1e"
_GROW = [max(0, min(255, (v - 10) * 255 // 26)) for v in range(256)]   # widens a blurred mask


def part(pic, shapes, color, soft=1.0, extra=(), marks=(), line=0.85, shade=1.0, ink=None,
         fade=None, flat=False):
    """Paint one body part: outline, fill, markings, shadow and rim light.

    marks: (shapes, colour, blur) painted inside the part only.
    fade:  (y_from, y_to) - outline and shading appear gradually below y_from,
           which lets a leg melt into the body it grows out of."""
    win = pic.window(list(shapes) + list(extra), line + 3)
    if win is None:
        return
    k = pic.k
    m = pic.mask(win, shapes, soft, extra)
    a = np.asarray(m, np.float32) / 255
    x1, y1, x2, y2 = win
    ramp = None
    if fade:
        ys = pic.y0 + (np.arange(y1, y2, dtype=np.float32) + 0.5) / k
        ramp = np.clip((ys - fade[0]) / max(fade[1] - fade[0], 0.1), 0, 1)[:, None]
    base = rgb(color)
    col = np.empty(a.shape + (3,), np.float32)
    col[:] = base
    for mshapes, mcolor, blur in marks:
        mm = pic.mask(win, mshapes, 0.0)
        if blur:
            mm = mm.filter(ImageFilter.GaussianBlur(blur * k))
        t = (np.asarray(mm, np.float32) / 255)[..., None]
        col = col * (1 - t) + rgb(mcolor) * t
    if not flat:
        d = max(2, int(2.6 * k))
        soft_m = m.filter(ImageFilter.GaussianBlur(0.55 * k))
        sm = np.asarray(soft_m, np.float32) / 255
        dark = np.clip(1 - np.roll(sm, (-d, d), (0, 1)), 0, 1) * a          # lower back edge
        lit = np.clip(1 - np.roll(sm, (d * 2 // 3, -d * 2 // 3), (0, 1)), 0, 1) * a   # upper front
        dark *= shade
        lit *= shade
        if ramp is not None:
            dark, lit = dark * ramp, lit * ramp
        col = col * (1 - dark[..., None] * np.array((0.13, 0.22, 0.20), np.float32))
        col = col + (255 - col) * (lit * 0.28)[..., None]
        ys = np.linspace(1.035, 0.965, a.shape[0], dtype=np.float32)[:, None, None]
        col = col * ys
    if line:
        grown = np.asarray(m.filter(ImageFilter.GaussianBlur(line * k * 0.62)).point(_GROW), np.float32) / 255
        if ramp is not None:
            grown = grown * ramp
        edge = rgb(ink) if ink else base * 0.34 + rgb(INK) * 0.55
        pic.over(win, edge, grown)
    pic.over(win, col, a)


class Pen:
    """Crisp details drawn on their own layer."""

    def __init__(self, pic):
        self.pic = pic
        self.layer = Image.new("RGBA", (pic.w, pic.h), (0, 0, 0, 0))
        self.d = ImageDraw.Draw(self.layer)

    def px(self, p):
        return (p[0] - self.pic.x0) * self.pic.k, (p[1] - self.pic.y0) * self.pic.k

    def c(self, color, alpha):
        return tuple(int(v) for v in rgb(color)) + (int(alpha),)

    def poly(self, pts, color, alpha=255):
        self.d.polygon([self.px(p) for p in pts], fill=self.c(color, alpha))

    def oval(self, x, y, rx, ry, color, alpha=255, ang=0.0):
        self.poly(_ellipse_points(x, y, rx, ry, ang), color, alpha)

    def line(self, pts, color, w=0.6, alpha=255, curve=True):
        if curve and len(pts) > 2:
            pts = spline(pts)
        width = max(1, int(round(w * self.pic.k)))
        xy = [self.px(p) for p in pts]
        fill = self.c(color, alpha)
        self.d.line(xy, fill=fill, width=width, joint="curve")
        r = width / 2
        for x, y in (xy[0], xy[-1]):
            self.d.ellipse((x - r, y - r, x + r, y + r), fill=fill)

    def done(self):
        box = self.layer.getbbox()
        if box:
            x1, y1, x2, y2 = box
            arr = np.asarray(self.layer.crop(box), np.float32)
            self.pic.over((x1, y1, x2, y2), arr[..., :3], arr[..., 3] / 255.0)


# ------------------------------------------------------------------ palettes
def _pal(main, light, dark, **kw):
    c = dict(main=main, light=light, dark=dark, mark=dark, inner="#f0a5a0", nose="#3b2420",
             iris="#6a3418", blush="#ff8d8d", paw=main, leg=main, tail=main, tip=light,
             ear=main, ink=None, extra="#d9452f")
    c.update(kw)
    return c


PALETTES = {
    "Cat": {
        "Ginger": _pal("#eba65c", "#fdf1dc", "#c06f2e", nose="#e2727a", iris="#7a4a12"),
        "Grey": _pal("#b9ada4", "#f7f2ee", "#7d6d66", nose="#e8848c", iris="#7a3f2c"),
        "Black": _pal("#4b4346", "#8d8388", "#2a2427", mark="#37303a", iris="#c8881c",
                      nose="#d77b86", ink="#1b1416"),
        "Cream": _pal("#eed9b6", "#fffaf0", "#c9a677", nose="#e8848c", iris="#3f7fae"),
    },
    "Dog": {
        "Golden": _pal("#ebbd8a", "#fdf3e2", "#c98f5c", iris="#2a1a16"),
        "Chocolate": _pal("#8a5a40", "#e9cdb0", "#63402e", iris="#1d100c"),
        "Husky": _pal("#8c929c", "#fbfaf7", "#565c68", iris="#3f86b8"),
        "Snowy": _pal("#f6efe4", "#ffffff", "#d8c6b0", iris="#2a1a16"),
    },
    "Panda": {
        "Classic": _pal("#fbf8f2", "#ffffff", "#46373c", blush="#ff9aa2"),
        "Qinling": _pal("#f1e2c8", "#fbf2e0", "#7a5540"),
        "Sakura": _pal("#fdf1f3", "#ffffff", "#b4697c", blush="#ff86a0"),
        "Frosty": _pal("#f0f5fb", "#ffffff", "#52688a"),
    },
    "Fox": {
        "Red": _pal("#e8742c", "#fdf0dd", "#a8431a", leg="#8a3a1c", paw="#6a2c18", iris="#e3a41c"),
        "Arctic": _pal("#edeef0", "#ffffff", "#b9bcc4", leg="#d6d8dd", paw="#c6c9cf", iris="#4d7fa8"),
        "Silver": _pal("#63666f", "#e6e4e0", "#3a3c44", leg="#45474f", paw="#34363d", iris="#e0a81c"),
        "Fennec": _pal("#eecb8e", "#fff6e4", "#c2935a", iris="#4a2c14"),
    },
    "Tiger": {
        "Bengal": _pal("#e89332", "#fbf4e8", "#c9701e", mark="#2f1c14", nose="#c86a62", iris="#d9a21e"),
        "White": _pal("#eeebe4", "#ffffff", "#c9c4ba", mark="#3a3230", nose="#d8908c", iris="#5aa8d0"),
        "Golden": _pal("#f0bd72", "#fff6e6", "#d99a4c", mark="#96552a", nose="#c86a62", iris="#b8861c"),
    },
    "Rabbit": {
        "Brown": _pal("#a97e5c", "#fdf3e4", "#7d5a40", nose="#d77b7c"),
        "White": _pal("#fbf7f1", "#ffffff", "#e3d6c8", nose="#e88c94", iris="#4a2028"),
        "Grey": _pal("#8b7a7c", "#fbeedf", "#66575c", nose="#c9787c"),
    },
    "Parrot": {
        "Scarlet": _pal("#d8402f", "#f6c23a", "#9c241e", mark="#2f62b8", extra="#f08030", iris="#4a2a60"),
        "Sky": _pal("#3f8fd6", "#f7c43c", "#22599c", mark="#8fd0f0", extra="#66c0ec", iris="#35245a"),
        "Emerald": _pal("#63a83c", "#d8dc4c", "#3a7430", mark="#9cc64a", extra="#ee9534", iris="#5a2c68"),
        "Sunny": _pal("#f0c33a", "#fde98a", "#c9901c", mark="#8cbc42", extra="#ee7c30", iris="#4a2a3c"),
    },
    "Owl": {
        "Barn": _pal("#a5623a", "#fbeedc", "#74402a", mark="#c98a58", iris="#c0661c", extra="#f0a030"),
        "Snowy": _pal("#eceae6", "#ffffff", "#b4b0aa", mark="#8d8a86", iris="#e0a414", extra="#d0a030"),
        "Tawny": _pal("#77543a", "#e8cfa8", "#523826", mark="#a57c54", iris="#8a3c14", extra="#e09a30"),
    },
}


# ------------------------------------------------------------------ eyes and face
def eye(q, x, y, rx, ry, kind, state, col, ink="#2a1612", side=1):
    """kind: dot, round, big, sharp, tiger."""
    if state == "x":
        q.line([(x - rx, y - rx), (x + rx, y + rx)], ink, 0.9, curve=False)
        q.line([(x - rx, y + rx), (x + rx, y - rx)], ink, 0.9, curve=False)
        return
    if state == "closed":                      # a happy curve
        q.line([(x - rx * 1.15, y + ry * 0.15), (x, y - ry * 0.45), (x + rx * 1.15, y + ry * 0.15)], ink, 0.95)
        return
    if state == "wide":
        rx, ry = rx * 1.12, ry * 1.12
    if kind == "dot":
        q.oval(x, y, rx, ry, ink)
        q.oval(x + rx * 0.3, y - ry * 0.35, rx * 0.34, ry * 0.30, "#ffffff")
    elif kind in ("sharp", "tiger"):
        tilt = -10 * side if kind == "sharp" else -5 * side
        q.oval(x, y, rx * 1.20, ry * 0.92, ink, ang=tilt)
        q.oval(x, y + ry * 0.04, rx * 0.95, ry * 0.70, col["iris"], ang=tilt)
        q.oval(x, y + ry * 0.34, rx * 0.55, ry * 0.30, mix(col["iris"], "#fff2b0", 0.6))
        q.oval(x, y, rx * (0.20 if kind == "sharp" else 0.42), ry * (0.58 if kind == "sharp" else 0.46), ink)
        q.oval(x + rx * 0.34, y - ry * 0.28, rx * 0.26, ry * 0.20, "#ffffff")
        outer = x + side * rx * 1.1
        q.line([(x - side * rx * 1.1, y - ry * 0.45), (x, y - ry * 0.95), (outer, y - ry * 0.75),
                (outer + side * rx * 0.55, y - ry * 1.05)], ink, 0.85)
    else:
        big = kind == "big"
        q.oval(x, y, rx + 0.55, ry + 0.55, ink)
        if big:                                # white of the eye around a large iris
            q.oval(x, y, rx, ry, "#fdf8f2")
            ix, iy, irx, iry = x + rx * 0.05, y + ry * 0.04, rx * 0.86, ry * 0.90
        else:
            ix, iy, irx, iry = x, y, rx, ry
        q.oval(ix, iy, irx, iry, mix(col["iris"], "#140808", 0.55))
        q.oval(ix, iy + iry * 0.22, irx * 0.82, iry * 0.72, col["iris"])
        q.oval(ix, iy + iry * 0.55, irx * 0.56, iry * 0.34, mix(col["iris"], "#ffd9a0", 0.55))
        q.oval(ix, iy - iry * 0.05, irx * 0.50, iry * 0.52, "#170a0a")
        q.oval(ix + irx * 0.34, iy - iry * 0.38, irx * 0.34, iry * 0.30, "#ffffff")
        q.oval(ix - irx * 0.36, iy + iry * 0.36, irx * 0.17, iry * 0.15, "#ffffff")
        q.line([(x - rx - 0.3, y - ry * 0.35), (x, y - ry - 0.5), (x + rx + 0.3, y - ry * 0.35)], ink, 1.1)
    if state in ("half", "sad"):
        drop = -0.05 if state == "half" else -0.3
        tilt = 0.0 if state == "half" else 0.35 * side
        lid = col["lid"]
        q.poly([(x - rx * 1.4, y - ry * 1.5), (x + rx * 1.4, y - ry * 1.5),
                (x + rx * 1.3, y + ry * (drop + tilt)), (x - rx * 1.3, y + ry * (drop - tilt))], lid)
        q.line([(x - rx * 1.25, y + ry * (drop - tilt)), (x + rx * 1.25, y + ry * (drop + tilt))], ink, 0.8, curve=False)


def cat_mouth(q, x, y, s, mouth, ink="#4a2418"):
    """The little w-shaped mouth, open when the pet is making a sound."""
    if mouth > 0.1:
        q.poly(spline([(x - 2.8 * s, y + 0.4 * s), (x, y - 0.2 * s), (x + 2.8 * s, y + 0.4 * s),
                       (x + 1.9 * s, y + 3.6 * s), (x, y + 4.6 * s), (x - 1.9 * s, y + 3.6 * s)], True), "#7a2430")
        q.oval(x, y + 3.2 * s, 1.8 * s, 1.2 * s, "#ff8d95")
    q.line([(x - 3.0 * s, y + 0.3 * s), (x - 1.6 * s, y + 1.4 * s), (x, y)], ink, 0.6)
    q.line([(x, y), (x + 1.6 * s, y + 1.4 * s), (x + 3.0 * s, y + 0.3 * s)], ink, 0.6)


def blush(q, x, y, rx, color):
    q.oval(x, y, rx * 1.25, rx * 0.72, color, 55)
    q.oval(x, y, rx * 0.85, rx * 0.50, color, 75)
    for i in (-1, 0, 1):
        q.line([(x + i * rx * 0.55 + 0.5, y - rx * 0.35), (x + i * rx * 0.55 - 0.5, y + rx * 0.35)],
               "#e8616c", 0.35, 150, curve=False)


# ------------------------------------------------------------------ species shapes
# len: half body length, hip/sh: joint heights, rh/rc: rump and chest size,
# leg: thickness, paw: paw size, head: head size, amp: half a stride, duty: time on the ground
QUADS = {
    "Cat": dict(len=14.5, hip=25, sh=26, rh=11.5, rc=10.5, leg=3.7, paw=(5.0, 3.5), head=17.5,
                amp=8.0, lift=4.0, duty=0.66, gait="walk", neck=(10, -14)),
    "Dog": dict(len=14, hip=24, sh=25, rh=13, rc=14, leg=4.6, paw=(5.6, 3.8), head=18.0,
                amp=7.5, lift=4.2, duty=0.62, gait="walk", neck=(9, -16)),
    "Panda": dict(len=13.5, hip=22, sh=23, rh=17, rc=16.5, leg=7.0, paw=(8.0, 5.0), head=20.0,
                  amp=6.0, lift=3.0, duty=0.72, gait="waddle", neck=(10, -14)),
    "Fox": dict(len=15, hip=28, sh=29, rh=10, rc=11, leg=3.0, paw=(4.2, 3.0), head=16.0,
                amp=9.0, lift=5.0, duty=0.52, gait="trot", neck=(10, -15)),
    "Tiger": dict(len=21, hip=29, sh=31, rh=13.5, rc=16, leg=5.6, paw=(7.2, 4.4), head=17.0,
                  amp=10.5, lift=4.6, duty=0.68, gait="prowl", neck=(14, -9)),
    "Rabbit": dict(len=10, hip=17, sh=15, rh=15, rc=11.5, leg=3.6, paw=(5.0, 3.2), head=15.5,
                   amp=13.0, lift=0.0, duty=0.5, gait="hop", neck=(9, -11)),
}


def stride(pet, pose="walk"):
    """Ground covered by one walk cycle, in pet units, so feet never slide."""
    sp = QUADS.get(pet)
    if sp is None:
        return 22.0
    if sp["gait"] == "hop":
        return 34.0 if pose == "run" else 26.0
    if pose == "run":
        return sp["len"] * 3.6
    return 2 * sp["amp"] / sp["duty"]


def foot(u, amp, lift, duty):
    u %= 1.0
    if u < duty:                              # planted: slides back under the body
        return amp * (1 - 2 * u / duty), 0.0
    k = (u - duty) / (1 - duty)
    return -amp + 2 * amp * smooth(k), lift * math.sin(math.pi * k)


def bend(a, c, l1, l2, back):
    """Elbow or knee between two points; back=1 bends it backwards."""
    dx, dy = c[0] - a[0], c[1] - a[1]
    d = max(abs(l1 - l2) + 0.1, min(l1 + l2 - 0.05, math.hypot(dx, dy)))
    inner = math.acos(max(-1.0, min(1.0, (l1 * l1 + d * d - l2 * l2) / (2 * l1 * d))))
    a1 = math.atan2(dy, dx) + back * inner
    return a[0] + l1 * math.cos(a1), a[1] + l1 * math.sin(a1)


def pose_quad(pet, pose, ph):
    """Where the body, head, paws and tail are at moment ph (0..1) of a pose."""
    sp = QUADS[pet]
    ln, hh, sh = sp["len"], sp["hip"], sp["sh"]
    wave = math.sin(ph * PI2)
    j = dict(hip=(-ln, -hh), chest=(ln, -sh), tilt=0.0, roll=0.0, kind="stand", wave=wave)
    nx, ny = sp["neck"]

    def stand_leg(x, top, fx, lift, front):
        return dict(root=(x, top), paw=(x + fx + (2.0 if front else 0.0), -sp["paw"][1] + 0.6 - lift),
                    front=front, lift=lift)

    if pose in ("walk", "run", "stand", "panic"):
        gait = sp["gait"]
        moving = pose != "stand"
        amp, lift, duty = sp["amp"], sp["lift"], sp["duty"]
        bob = head_bob = lean = squeeze = 0.0
        if gait == "hop" and moving:
            u = ph % 1.0
            air = math.sin(math.pi * (u - 0.22) / 0.56) if 0.22 < u < 0.78 else 0.0
            height = air * (16 if pose == "run" else 12)
            crouch = math.sin(math.pi * u / 0.22) if u < 0.22 else (
                math.sin(math.pi * (u - 0.78) / 0.22) if u > 0.78 else 0.0)
            lean = -24 * math.sin(PI2 * (u - 0.22) / 0.56) * (1 if 0.22 < u < 0.78 else 0)
            reach = smooth((u - 0.45) / 0.33)        # hind legs swing forward before landing
            push = smooth((u - 0.15) / 0.2) * (1 - reach)
            hip = (-ln, -hh - height + crouch * 2.5 + lean * 0.12)
            chest = (ln, -sh - height + crouch * 1.5 - lean * 0.18)
            j.update(hip=hip, chest=chest, kind="hop", height=height)
            hx = -ln + 4 - 16 * push + 9 * reach * (u > 0.45)
            fx = ln + 4 + 9 * air * (1 - smooth((u - 0.6) / 0.2))
            j["near_h"] = dict(root=(hip[0], hip[1] + 3), paw=(hx, -2.6 - height * (0.9 - 0.5 * push)),
                               front=False, lift=height)
            j["far_h"] = dict(root=(hip[0] + 3, hip[1] + 3), paw=(hx + 4, -2.6 - height * (0.9 - 0.5 * push)),
                              front=False, lift=height)
            land = max(0.0, height * (1 - smooth((u - 0.55) / 0.22)))
            j["near_f"] = dict(root=(chest[0], chest[1] + 3), paw=(fx, -2.6 - land), front=True, lift=land)
            j["far_f"] = dict(root=(chest[0] - 3, chest[1] + 3), paw=(fx - 4, -2.6 - land), front=True, lift=land)
        else:
            if pose == "run" or pose == "panic":
                amp, lift, duty = amp * 1.5, lift * 1.5 + 1, 0.40
                offs = dict(near_h=0.0, far_h=0.12, near_f=0.52, far_f=0.64)      # gallop
                bob = 3.2 * abs(math.sin(math.pi * (ph - 0.2)))
                squeeze = 3.4 * math.sin(ph * PI2 + 0.6)                          # spine flexes
                lean = 5 * math.sin(ph * PI2)
                head_bob = -1.6 * math.sin(ph * PI2)
            elif gait == "trot":
                offs = dict(near_h=0.0, far_f=0.0, far_h=0.5, near_f=0.5)
                bob = 1.7 * abs(math.sin(ph * PI2))
                head_bob = 0.5 * math.sin(ph * PI2 * 2)
            else:                                   # four-beat walk: hind, then front, per side
                offs = dict(near_h=0.0, near_f=0.25, far_h=0.5, far_f=0.75)
                bob = (0.9 if gait == "walk" else 1.2) * abs(math.sin(ph * PI2))
                head_bob = {"walk": 1.5 if pet == "Dog" else 0.35, "prowl": 0.5, "waddle": 1.0}.get(gait, 0.0) * math.sin(ph * PI2 * 2)
            if not moving:
                amp = lift = bob = head_bob = lean = squeeze = 0.0
                bob = 0.5 * wave
            roll = sway = 0.0
            if gait == "waddle" and moving:
                roll = 5.5 * math.sin(ph * PI2)
                sway = 1.6 * math.sin(ph * PI2)
            dip_s = dip_h = 0.0
            if gait == "prowl" and moving:          # shoulder blades rise and fall in turn
                dip_s = 2.2 * abs(math.cos(ph * PI2))
                dip_h = 1.4 * abs(math.sin(ph * PI2))
            hip = (-ln + squeeze + sway, -hh - bob - dip_h + lean * 0.3)
            chest = (ln - squeeze + sway, -sh - bob - dip_s - lean * 0.3)
            j.update(hip=hip, chest=chest, roll=roll, kind="walk" if moving else "stand")
            for name, x, top, front in (("near_h", hip[0], hip[1] + 2, False), ("far_h", hip[0] + 4, hip[1] + 2, False),
                                        ("near_f", chest[0], chest[1] + 4, True), ("far_f", chest[0] - 4, chest[1] + 4, True)):
                fx, up = foot(ph + offs[name], amp, lift, duty) if moving else (0.0, 0.0)
                j[name] = stand_leg(x, top, fx, up, front)
        head_low = 6 if gait == "prowl" else (5 if pose == "run" else 0)
        j["head"] = (j["chest"][0] + nx, j["chest"][1] + ny + head_low + (head_bob if j["kind"] != "hop" else 0))
        j["tilt"] = {"waddle": j["roll"] * 0.8}.get(sp["gait"], 0.0)
        if pet == "Cat" and pose == "stand":        # the playful crouch: chin down, rump up
            j.update(hip=(-ln - 1, -26.0), chest=(ln - 3, -15.0), head=(ln + 5, -19.0 - 0.4 * wave), kind="crouch")
            wig = 1.0 * math.sin(ph * PI2 * 2)
            j["hip"] = (j["hip"][0] + wig, j["hip"][1])
            j["near_h"] = stand_leg(j["hip"][0] + 1, -22, 1, 0, False)
            j["far_h"] = stand_leg(j["hip"][0] + 5, -22, 2, 0, False)
            j["near_f"] = dict(root=(ln - 5, -12), paw=(ln + 16, -2.6), front=True, lift=0)
            j["far_f"] = dict(root=(ln - 9, -12), paw=(ln + 6, -2.8), front=True, lift=0)
    elif pose in ("sit", "eat", "type"):
        br = 0.6 * wave
        chest = (ln * 0.35, -sh + 1 - br)
        hip = (-ln * 0.55, -sp["rh"] - 0.5)
        head = (ln * 0.35 + nx * 0.62, chest[1] + ny - 2 - br * 0.6)
        j.update(hip=hip, chest=chest, kind="sit", head=head, tilt=2.5 * math.sin(ph * PI2 + 1))
        fx = ln * 0.35 + 5
        tap = max(0.0, wave) * 3.5 if pose == "type" else 0.0
        reach = 8 if pose == "type" else 0
        j["near_f"] = dict(root=(chest[0] + 2, chest[1] + 4), paw=(fx + 3 + reach, -sp["paw"][1] + 0.6 - tap),
                           front=True, lift=tap)
        j["far_f"] = dict(root=(chest[0] - 3, chest[1] + 4),
                          paw=(fx - 4 + reach, -sp["paw"][1] + 0.4 - (max(0.0, -wave) * 3.5 if pose == "type" else 0)),
                          front=True, lift=0)
        j["near_h"] = dict(root=hip, paw=(hip[0] + sp["rh"] * 0.75, -sp["paw"][1] + 0.8), front=False, lift=0)
        j["far_h"] = dict(root=(hip[0] + 4, hip[1]), paw=(hip[0] + sp["rh"] * 1.25, -sp["paw"][1] + 0.4), front=False, lift=0)
        if pet == "Tiger":                          # lounges with its paws stretched out
            chest, hip = (ln * 0.25, -20.0 - br), (-ln * 0.75, -15.0)
            j.update(hip=hip, chest=chest, head=(ln * 0.25 + 9, -39.0 - br), kind="lounge")
            j["near_f"] = dict(root=(chest[0], chest[1] + 6), paw=(ln + 16 + reach * 0.5, -4.0 - tap), front=True, lift=tap)
            j["far_f"] = dict(root=(chest[0] - 4, chest[1] + 6), paw=(ln + 8, -4.4), front=True, lift=0)
            j["near_h"] = dict(root=hip, paw=(hip[0] + 15, -4), front=False, lift=0)
            j["far_h"] = dict(root=(hip[0] + 4, hip[1]), paw=(hip[0] + 21, -4.4), front=False, lift=0)
        if pet == "Rabbit" and pose != "type":      # the loaf
            chest, hip = (7.0, -13.5 - br * 0.6), (-9.0, -14.5 - br * 0.4)
            j.update(hip=hip, chest=chest, head=(12.0, -25.0 - br), kind="loaf")
        if pose == "eat" and pet == "Panda":      # nibbling the bamboo, head just bowed
            j["head"] = (j["head"][0] + 2, j["head"][1] + 4 + wave * 1.4)
            j["tilt"] = 8
        elif pose == "eat":
            j["head"] = (j["chest"][0] + nx + 6, -sp["head"] * 0.95 + wave * 1.4)
            j["tilt"] = 16
    elif pose == "sleep":
        br = wave
        chest, hip = (7.0, -12.5 - br * 0.8), (-ln * 0.8, -13.5 - br * 0.4)
        j.update(hip=hip, chest=chest, kind="sleep", head=(ln * 0.6 + 7, -sp["head"] * 0.82 - br * 0.3), tilt=12)
        j["near_f"] = dict(root=(8, -8), paw=(ln + 12, -3.0), front=True, lift=0)
        j["far_f"] = dict(root=(6, -8), paw=(ln + 7, -3.4), front=True, lift=0)
        j["near_h"] = dict(root=hip, paw=(hip[0] + 8, -3.0), front=False, lift=0)
        j["far_h"] = dict(root=hip, paw=(hip[0] + 13, -3.4), front=False, lift=0)
    elif pose == "spread":
        hip, chest = (-ln, -hh - 6), (ln, -sh - 8)
        j.update(hip=hip, chest=chest, kind="spread", head=(chest[0] + nx, chest[1] + ny + 2))
        j["near_f"] = dict(root=(chest[0], chest[1] + 3), paw=(chest[0] + 17, chest[1] + 17), front=True, lift=0)
        j["far_f"] = dict(root=(chest[0] - 4, chest[1] + 3), paw=(chest[0] + 8, chest[1] + 22), front=True, lift=0)
        j["near_h"] = dict(root=(hip[0], hip[1] + 3), paw=(hip[0] - 16, hip[1] + 18), front=False, lift=0)
        j["far_h"] = dict(root=(hip[0] + 4, hip[1] + 3), paw=(hip[0] - 7, hip[1] + 23), front=False, lift=0)
    else:                                           # hang, held by the scruff
        sw = wave * 2.2
        chest, hip = (-3, 18), (-4 + sw * 0.4, 18 + ln * 1.7)
        j.update(hip=hip, chest=chest, kind="hang", head=(5, 0), tilt=8)
        j["near_f"] = dict(root=(1, 20), paw=(9 + sw, 40), front=True, lift=0)
        j["far_f"] = dict(root=(-6, 20), paw=(1 + sw, 43), front=True, lift=0)
        j["near_h"] = dict(root=(-1, hip[1]), paw=(3 - sw, hip[1] + 21), front=False, lift=0)
        j["far_h"] = dict(root=(-8, hip[1]), paw=(-6 - sw, hip[1] + 23), front=False, lift=0)
    return j


# ------------------------------------------------------------------ quadruped parts
def draw_leg(pic, pet, col, leg, far, kind):
    sp = QUADS[pet]
    r = sp["leg"]
    prx, pry = sp["paw"]
    root, paw = leg["root"], leg["paw"]
    color = col["leg"] if pet not in ("Panda",) else col["dark"]
    pcolor = col["paw"] if pet != "Panda" else col["dark"]
    if pet == "Dog":
        pcolor = col["light"]
    if far:
        color, pcolor = mix(color, "#5a2c28", 0.22), mix(pcolor, "#5a2c28", 0.20)
    straight = kind in ("sit", "lounge", "sleep", "loaf", "crouch")
    if leg["front"]:
        wrist = (paw[0] - 1.6 - leg["lift"] * 0.2, paw[1] - 2.4 + leg["lift"] * 0.25)
        dist = math.hypot(wrist[0] - root[0], wrist[1] - root[1])
        total = max(dist * 1.03, sp["sh"] * 0.80 if not straight else dist * 1.01)
        elbow = bend(root, wrist, total * 0.52, total * 0.50, 1)
        shapes = [L(root, r * 1.55, elbow, r * 1.05), L(elbow, r * 1.05, wrist, r * 0.92)]
    else:
        hock = (paw[0] - (4.2 if not straight else 3.0), paw[1] - (6.0 if not straight else 1.6))
        dist = math.hypot(hock[0] - root[0], hock[1] - root[1])
        total = max(dist * 1.03, sp["hip"] * 0.78 if not straight else dist * 1.12)
        knee = bend(root, hock, total * 0.52, total * 0.50, -1)
        shapes = [L(root, r * 2.2, knee, r * 1.25), L(knee, r * 1.25, hock, r * 0.9), L(hock, r * 0.9, (paw[0] - 1, paw[1] - 0.6), r * 0.86)]
    toe = 26 * min(1.0, leg["lift"] / 4.0)          # toes point down while the paw is in the air
    paw_shape = E(paw[0] + 1.2, paw[1], prx, pry, toe)
    marks = [([paw_shape], pcolor, 0.6)] if pcolor != color else []
    if pet == "Fox":                               # orange leg in a dark sock
        sock = color if col["leg"] != col["main"] else col["paw"]
        color = mix(col["main"], "#5a2c28", 0.22) if far else col["main"]
        marks = [([P([(paw[0] - 30, paw[1] - 9), (paw[0] + 30, paw[1] - 12), (paw[0] + 30, 130), (paw[0] - 30, 130)])], sock, 1.5)]
    if pet == "Tiger":
        marks += [([L((paw[0] - 9, paw[1] - 9), 0.3, (paw[0] - 1, paw[1] - 10.5), 1.7)], col["mark"], 0.2),
                  ([L((paw[0] - 10, paw[1] - 14), 0.3, (paw[0] - 2, paw[1] - 16), 1.5)], col["mark"], 0.2)]
    fade = None if far or kind in ("spread", "hang") or pet == "Panda" else (root[1] + 1, root[1] + 9)
    part(pic, shapes + [paw_shape], color, soft=0.8, marks=marks, fade=fade, shade=0.8, ink=col["ink"])
    q = Pen(pic)
    for dx in (0.15, 0.55):                          # toes
        q.line([(paw[0] + 1.2 + prx * dx, paw[1] + pry * 0.15), (paw[0] + 1.2 + prx * (dx + 0.08), paw[1] + pry * 0.78)],
               col["ink"] or "#5a2c22", 0.45, 170, curve=False)
    q.done()


def tail_path(pet, j, ph):
    """Centre line and thickness of the tail."""
    hx, hy = j["hip"]
    kind = j["kind"]
    s = math.sin(ph * PI2)
    s2 = math.sin(ph * PI2 - 1.2)
    sp = QUADS[pet]
    bx, by = hx - sp["rh"] * 0.72, hy - sp["rh"] * 0.35
    if pet == "Cat":
        if kind == "sit":
            return [(bx + 2, -8), (bx - 9, -5), (bx - 18, -7), (bx - 23, -15 + s * 2), (bx - 19 + s2 * 2, -23 + s * 2)], [4.2, 4.8, 5.2, 5.0, 3.8]
        if kind == "sleep":
            return [(bx + 2, -7), (bx - 4, -4), (bx + 8, -3.6), (bx + 22, -3.8), (bx + 32, -5)], [4.6, 5.2, 5.2, 4.8, 3.4]
        if kind == "hang":
            return [(bx + 3, hy + 9), (bx - 2, hy + 20), (bx - 3 + s * 3, hy + 29), (bx + s2 * 5, hy + 37)], [4.2, 4.6, 4.8, 3.6]
        amp = 5.0 if kind == "crouch" else 3.0
        return [(bx + 2, by), (bx - 8, by - 8), (bx - 9 + s * amp * 0.4, by - 20), (bx - 2 + s * amp, by - 30),
                (bx + 7 + s2 * amp * 1.5, by - 33 + s * 1.5)], [4.0, 5.0, 6.2, 6.4, 4.4]
    if pet == "Dog":                                  # the curled tail
        if kind in ("sit", "sleep", "loaf"):
            y = -11.0
            return [(bx + 1, y + 2), (bx - 9, y + 3), (bx - 16, y - 4 + s), (bx - 12, y - 12 + s), (bx - 5 + s, y - 9)], [5.0, 7.0, 7.8, 6.2, 3.4]
        if kind == "hang":
            return [(bx + 3, hy + 9), (bx - 3, hy + 18), (bx - 2 + s * 4, hy + 26), (bx + 6 + s * 4, hy + 24)], [5.0, 6.6, 5.8, 3.4]
        wag = s * 3.2
        return [(bx + 3, by - 1), (bx - 6, by - 7), (bx - 6 + wag * 0.5, by - 17), (bx + 3 + wag, by - 19), (bx + 7 + wag, by - 12)], [4.6, 6.6, 7.0, 5.6, 3.2]
    if pet == "Tiger":
        if kind in ("lounge", "sit"):
            return [(bx + 2, -9), (bx - 11, -5), (bx - 21, -8), (bx - 24, -18 + s * 2), (bx - 19 + s2 * 2, -26)], [4.4, 3.9, 3.6, 3.5, 3.4]
        if kind == "sleep":
            return [(bx, -7), (bx - 6, -4), (bx + 8, -3.6), (bx + 24, -3.8), (bx + 36, -4.5)], [4.4, 4.0, 3.7, 3.5, 3.2]
        if kind == "hang":
            return [(bx + 4, hy + 10), (bx - 1, hy + 23), (bx - 2 + s * 3, hy + 34), (bx + 3 + s2 * 5, hy + 43)], [4.4, 3.8, 3.5, 3.3]
        return [(bx + 2, by), (bx - 11, by + 4), (bx - 19, by + 12 + s), (bx - 27 + s * 2, by + 13 + s2 * 2), (bx - 33 + s * 3, by + 4 + s2 * 3)], [4.4, 3.8, 3.6, 3.5, 3.4]
    if pet == "Rabbit":
        x, y = hx - sp["rh"] * 0.98, hy + (1 if kind != "hop" else 0)
        return [(x, y), (x - 1, y - 0.5)], [5.6, 5.4]
    x, y = hx - sp["rh"] * 0.95, hy - 3                # panda
    return [(x, y), (x - 2, y - 0.5 + s)], [5.6, 5.0]


def draw_tail(pic, pet, col, j, ph):
    if pet == "Fox":
        return draw_fox_tails(pic, col, j, ph)
    pts, radii = tail_path(pet, j, ph)
    line = spline(pts, n=6)
    n = len(line) - 1
    rad = [radii[min(len(radii) - 1, int(i / n * (len(radii) - 1)))] * (1 - (i / n * (len(radii) - 1)) % 1)
           + radii[min(len(radii) - 1, int(i / n * (len(radii) - 1)) + 1)] * ((i / n * (len(radii) - 1)) % 1)
           for i in range(n + 1)]
    shapes = [L(line[i], rad[i], line[i + 1], rad[i + 1]) for i in range(n)]
    color = col["dark"] if pet == "Panda" else col["tail"]
    extra, marks = [], []
    tx, ty = line[-1]
    ang = math.degrees(math.atan2(ty - line[-4][1] if n > 3 else 0, tx - line[-4][0] if n > 3 else -1))
    if pet in ("Cat", "Dog"):
        for i in range(3, n, 4):                      # fluffy edge
            a = math.degrees(math.atan2(line[i][1] - line[i - 1][1], line[i][0] - line[i - 1][0]))
            for turn in (-62, 62):
                c, s = math.cos(math.radians(a + turn * 1.4)), math.sin(math.radians(a + turn * 1.4))
                extra.append(tuft(line[i][0] + c * rad[i] * 0.6, line[i][1] + s * rad[i] * 0.6, a + turn * 0.6, rad[i] * 0.95, rad[i] * 0.9))
        extra.append(tuft(tx, ty, ang, rad[-1] * 1.6, rad[-1] * 1.4))
    if pet == "Cat":
        for i in range(6, n - 2, 6):
            marks.append(([E(line[i][0], line[i][1], 2.2, rad[i] * 1.5,
                             math.degrees(math.atan2(line[i + 1][1] - line[i - 1][1], line[i + 1][0] - line[i - 1][0])))], col["mark"], 0.3))
        marks.append(([E(tx, ty, rad[-1] * 2.4)], col["mark"] if col["main"] != col["light"] else col["light"], 0.8))
    if pet == "Dog":
        marks.append(([L(line[n // 3], rad[n // 3] * 0.45, line[-1], rad[-1])], col["light"], 1.6))
    if pet == "Tiger":
        for i in range(5, n, 5):
            marks.append(([E(line[i][0], line[i][1], 1.5, rad[i] * 1.6,
                             math.degrees(math.atan2(line[i][1] - line[i - 1][1], line[i][0] - line[i - 1][0])))], col["mark"], 0.2))
        marks.append(([E(tx, ty, rad[-1] * 1.8)], col["mark"], 0.5))
    if pet == "Rabbit":
        color = col["light"]
        for a in (130, 180, 230):
            extra.append(tuft(tx - 2, ty, a, 6.0, 4.0))
    part(pic, shapes, color, soft=0.9, extra=extra, marks=marks, ink=col["ink"])


def draw_fox_tails(pic, col, j, ph):
    """A fan of flowing tails, each swaying a little after the one before."""
    hx, hy = j["hip"]
    kind = j["kind"]
    bx, by = hx - 5, hy - 2
    if kind == "hang":
        fan = [(62, 26), (84, 32), (106, 28), (128, 22)]
        bx, by = hx - 2, hy + 6
    elif kind == "sleep":
        fan = [(150, 22), (172, 27), (196, 25), (8, 30)]
        bx, by = hx - 2, -12
    elif kind in ("sit", "lounge"):
        fan = [(262, 36), (240, 41), (218, 44), (196, 43), (174, 40), (284, 30), (154, 34)]
        bx, by = hx - 3, -14
    else:
        fan = [(248, 30), (226, 36), (205, 40), (184, 38), (164, 30)]
    for i, (ang, length) in enumerate(fan):
        sway = math.sin(ph * PI2 - i * 0.9)
        a = math.radians(ang + sway * 7)
        bend_ = 0.34 * (1 if ang < 270 and ang > 90 else -1)
        mid = (bx + math.cos(a - bend_) * length * 0.55, by + math.sin(a - bend_) * length * 0.55)
        end = (bx + math.cos(a + bend_ * 0.5) * length, by + math.sin(a + bend_ * 0.5) * length)
        if kind == "sleep":
            mid, end = (mid[0], min(mid[1], -6)), (end[0], min(end[1], -5))
        line = spline([(bx, by), mid, end], n=8)
        n = len(line) - 1
        rad = [2.4 + 5.6 * math.sin(math.pi * min(1.0, k / n * 0.86 + 0.06)) for k in range(n + 1)]
        rad[-1], rad[-2] = 0.8, 2.6
        shapes = [L(line[k], rad[k], line[k + 1], rad[k + 1]) for k in range(n)]
        tx, ty = line[-1]
        back = math.degrees(math.atan2(ty - line[-4][1], tx - line[-4][0]))
        extra = [tuft(line[-3][0], line[-3][1], back + 14, 9, 5), tuft(line[-4][0], line[-4][1], back - 18, 8, 4.4)]
        shade_col = mix(col["tail"], col["dark"], 0.30 if i % 2 else 0.0)
        part(pic, shapes, shade_col, soft=0.6, extra=extra,
             marks=[([E(tx, ty, length * 0.30)], col["tip"], 1.6)], ink=col["ink"], shade=0.8)


def draw_body(pic, pet, col, j, ph):
    sp = QUADS[pet]
    hx, hy = j["hip"]
    cx, cy = j["chest"]
    rh, rc = sp["rh"], sp["rc"]
    kind = j["kind"]
    headx, heady = j["head"]
    ang = math.degrees(math.atan2(cy - hy, cx - hx)) if kind != "hang" else 0.0
    mx, my = (hx + cx) / 2, (hy + cy) / 2
    roll = j.get("roll", 0.0)
    shapes = [E(hx, hy, rh * 1.02, rh * 0.98, ang + roll), E(cx, cy, rc * 0.95, rc * 1.02, ang + roll),
              L((hx, hy), rh * 0.84, (cx, cy), rc * 0.88)]
    if kind not in ("loaf", "sleep"):
        shapes.append(L((cx + 1, cy - 2), rc * 0.66, (headx - 2, heady + sp["head"] * 0.55), sp["head"] * 0.40))
    if kind in ("loaf", "sleep"):
        shapes.append(P([(hx - 2, hy), (cx + 2, cy), (cx + rc * 0.7, -1.5), (hx - rh * 0.6, -1.5)]))
    if kind == "sit" and pet == "Panda":
        shapes.append(E((hx + cx) / 2 + 1, -16, 17, 16))
    color = col["main"]
    marks, extra = [], []
    belly = [E(mx + 3, my + rc * 0.95, abs(cx - hx) * 0.55 + 4, rc * 0.62, ang)]
    if kind in ("sit", "hang", "lounge"):
        belly = [E(cx + rc * 0.45, cy + rc * 0.45, rc * 0.62, rc * 1.3, -12 if kind == "hang" else 14)]
    if pet == "Cat":
        marks.append((belly, col["light"], 1.2))
        for i, t in enumerate((0.12, 0.36, 0.6)):
            x, y = lerp(hx, cx, t), lerp(hy, cy, t) - lerp(rh, rc, t)
            marks.append(([P([(x - 2.4, y - 3), (x + 2.6, y - 3), (x + 0.2 - i, y + 9.5)])], col["mark"], 0.25))
        for t, d, a in (((-0.55, -0.1, 25)), ((-0.62, 0.35, 5))):
            marks.append(([E(hx + rh * t, hy + rh * d, 6.0, 1.3, a)], col["mark"], 0.25))
    elif pet == "Dog":
        marks.append((belly + [E(cx + rc * 0.55, cy, rc * 0.62, rc * 1.15, 24)], col["light"], 1.4))
        if col["main"].startswith("#8c"):             # husky saddle
            marks.append(([E(mx - 3, my - rh * 0.8, abs(cx - hx) * 0.6, rh * 0.55, ang)], col["dark"], 2.0))
        if kind != "loaf":
            for dy, a, ln in ((-3, 40, 9), (2, 62, 10), (6, 88, 8)):       # fluffy chest
                extra.append(tuft(cx + rc * 0.62, cy + dy, a, ln * 0.8, 6.0))
    elif pet == "Panda":
        band = E(cx - 1.5, cy + 2, 8.0, rc * 1.35, ang - 16)
        marks.append(([band], col["dark"], 0.3))
    elif pet == "Fox":
        marks.append((belly, col["light"], 0.8))
        for dy, a, ln in ((-5, 30, 10), (0, 55, 11), (5, 78, 10), (9, 100, 8)):
            extra.append(tuft(cx + rc * 0.55, cy + dy, a, ln * 0.85, 6.0))
        marks.append(([E(cx + rc * 0.75, cy + 2, rc * 0.62, rc * 1.2, 20)] + extra, col["light"], 0.7))
    elif pet == "Tiger":
        marks.append((belly, col["light"], 1.0))
        for i in range(6):
            t = 0.02 + i * 0.17
            x, y = lerp(hx, cx, t), lerp(hy, cy, t) - lerp(rh, rc, t) - 1
            low = lerp(hy, cy, t) + (2 if i % 2 else -3)
            marks.append(([P(spline([(x - 1.8, y - 3), (x + 2.0, y - 3), (x + 1.2 - 2 * (i % 3), (y + low) / 2), (x - 3.2, low)], True))], col["mark"], 0.2))
        for t, d, a in ((-0.7, 0.0, 28), (-0.72, 0.45, 12)):
            marks.append(([E(hx + rh * t, hy + rh * d, 6.5, 1.2, a)], col["mark"], 0.2))
    elif pet == "Rabbit":
        marks.append(([E(mx + 1, my + 6.0, 17, rc * 0.8, 0), E(cx + 3, cy + 1, 7.5, 12, 6)], col["light"], 0.5))
    for x, y, a in ((hx - rh * 0.55, hy + rh * 0.78, 130), (hx - rh * 0.95, hy + rh * 0.25, 165)):
        if pet in ("Cat", "Dog", "Fox", "Tiger"):
            extra.append(tuft(x, y, a, 5.0, 4.0))
    part(pic, shapes, color, soft=1.6, extra=extra, marks=marks, ink=col["ink"])
    if kind in ("walk", "stand", "sit", "crouch", "lounge", "hop", "loaf", "sleep"):
        q = Pen(pic)
        ink = col["ink"] or mix(color, INK, 0.62)
        if pet != "Panda":                            # the curve of the haunch
            r = rh * (0.86 if kind in ("sit", "loaf", "lounge", "sleep") else 0.66)
            q.line([(hx + r * math.cos(math.radians(a)), hy + 1 + r * math.sin(math.radians(a))) for a in range(-105, 66, 17)], ink, 0.62, 200)
        # short strokes of fur, the way an illustrator suggests texture
        for t, d in ((0.22, -0.15), (0.34, 0.12), (0.62, -0.28), (0.72, 0.05)):
            x, y = lerp(hx, cx, t), lerp(hy, cy, t) + rh * d
            q.line([(x - 2.2, y - 0.6), (x - 0.4, y + 0.5), (x + 1.8, y + 0.2)],
                   mix(color, "#ffffff", 0.45) if pet != "Panda" else "#d8d2cc", 0.55, 170)
        q.done()


def draw_head(pic, pet, col, j, ph, eyes, mouth):
    sp = QUADS[pet]
    hx, hy = j["head"]
    R = sp["head"]
    tilt = math.radians(j["tilt"])
    ca, sa = math.cos(tilt), math.sin(tilt)
    deg = j["tilt"]
    k = R / 18.0

    def H(x, y):
        x, y = x * k, y * k
        return hx + x * ca - y * sa, hy + x * sa + y * ca

    def e(x, y, rx, ry=None, a=0.0):
        px_, py_ = H(x, y)
        return E(px_, py_, rx * k, (rx if ry is None else ry) * k, a + deg)

    def tf(x, y, a, ln, w):
        px_, py_ = H(x, y)
        return tuft(px_, py_, a + deg, ln * k, w * k)

    def poly(pts, curve=True):
        pts = [H(*p) for p in pts]
        return P(spline(pts, True) if curve else pts)

    col = dict(col, lid=col["main"])
    ink = col["ink"]
    twitch = math.sin(ph * PI2 * 2) * 0.6

    # ---- ears ----
    def pointed_ear(side, base, tip, width, curve=2.0):
        bx, by = base
        tx, ty = tip[0] + twitch * side * 0.5, tip[1]
        outer = poly([(bx - width / 2 * 1.0, by + 4), (lerp(bx - width / 2, tx, 0.55) - curve * (side < 0), lerp(by, ty, 0.62)),
                      (tx, ty), (lerp(bx + width / 2, tx, 0.55) + curve * (side > 0), lerp(by, ty, 0.55)), (bx + width / 2, by + 5)])
        marks = [([poly([(bx - width * 0.24, by + 1), (lerp(bx, tx, 0.72), lerp(by, ty, 0.72)), (bx + width * 0.24, by + 2)])], col["inner"], 0.5)]
        if pet == "Fox":
            marks.append(([e(tx, ty, width * 0.36, width * 0.42)], col["paw"], 0.6))
        part(pic, [outer], col["ear"], soft=0.5, marks=marks, ink=ink, shade=0.6)

    def round_ear(x, y, r, inner=None):
        part(pic, [e(x, y, r)], col["dark"] if pet == "Panda" else col["main"], soft=0.4,
             marks=[([e(x + 0.3, y + 0.8, r * 0.52)], inner, 0.6)] if inner else [], ink=ink, shade=0.7)

    if pet == "Cat":
        pointed_ear(-1, (-10.5, -10), (-17, -26), 14)
        pointed_ear(1, (10.5, -10), (16, -27), 14)
    elif pet == "Dog":
        pointed_ear(-1, (-10.5, -11), (-13.5, -24.5), 13, 2.6)
        pointed_ear(1, (10.0, -11), (13.0, -25), 13, 2.6)
    elif pet == "Fox":
        pointed_ear(-1, (-10, -10), (-18, -31), 14.5, 1.0)
        pointed_ear(1, (10, -10), (16, -32), 14.5, 1.0)
    elif pet == "Panda":
        round_ear(-13.5, -13.5, 7.2)
        round_ear(13.0, -14.5, 7.2)
    elif pet == "Tiger":
        round_ear(-12.5, -12.5, 6.8, col["light"])
        round_ear(12.0, -13.5, 6.8, col["light"])
    elif pet == "Rabbit":
        flop = {"sleep": 46, "eat": 24}.get("sleep" if j["kind"] == "sleep" else "", 0)
        if j["kind"] == "hop":
            flop = 30
        for side, x, a, shade in ((-1, -7.0, -104, 0.16), (1, 3.5, -82, 0.0)):
            a2 = math.radians(a - flop + twitch * 3)
            tip = (x + math.cos(a2) * 27, -10 + math.sin(a2) * 27)
            mid = (x + math.cos(a2) * 15, -10 + math.sin(a2) * 15)
            part(pic, [L(H(x, -8), 4.6 * k, H(*mid), 6.4 * k), L(H(*mid), 6.4 * k, H(*tip), 3.8 * k)],
                 mix(col["main"], col["dark"], shade * 2), soft=0.5,
                 marks=[([L(H(x + math.cos(a2) * 6, -10 + math.sin(a2) * 6), 1.6 * k, H(*mid), 3.0 * k),
                          L(H(*mid), 3.0 * k, H(x + math.cos(a2) * 23, -10 + math.sin(a2) * 23), 1.4 * k)], col["inner"], 0.6)],
                 ink=ink, shade=0.6)

    # ---- the head itself ----
    marks, extra, color = [], [], col["main"]
    if pet == "Cat":
        core = [e(0, -1, 18.5, 15.5), e(1, 4, 19, 11.5)]
        for side in (-1, 1):
            for dy, a, ln in ((2, 6, 8.5), (7, 30, 7.5), (10.5, 52, 5.5)):
                extra.append(tf(side * 16.5 + 1, dy, a if side > 0 else 180 - a, ln, 6))
        for dx, a in ((-1.5, -100), (2.5, -84), (5.5, -68)):
            extra.append(tf(dx, -15.5, a, 4.5, 4))
        marks.append(([e(3.5, 8.5, 9.5, 6.8), e(3.5, 4.5, 4.2, 5)] + [e(-12, 9, 6, 3.6, 20), e(17, 9, 5, 3.6, -20)], col["light"], 0.8))
        for dx, a, ln in ((-3, -14, 5.5), (2.5, 0, 6.5), (8, 14, 5.5)):
            marks.append(([e(dx, -13.5, 1.15, ln, a)], col["mark"], 0.25))
        for x, y, a in ((-15, 0, 14), (-15, 4.5, -2), (18, -0.5, -14), (18, 4, 2)):
            marks.append(([e(x, y, 4.6, 0.95, a)], col["mark"], 0.2))
    elif pet == "Dog":
        core = [e(0, -1.5, 17.5, 15.5), e(1.5, 5, 18.5, 11)]
        for side in (-1, 1):
            for dy, a, ln in ((4, 14, 6.5), (8.5, 40, 6.5), (11.5, 66, 4.5)):
                extra.append(tf(side * 16 + 1.5, dy, a if side > 0 else 180 - a, ln, 6.5))
        marks.append(([e(3, 8, 14, 8.6), e(3, 3.5, 6.2, 6), e(-8, 7.5, 9, 6.5, 14), e(13, 7.5, 8, 6.5, -14),
                       e(-5.5, -7.5, 2.7, 1.9, -12), e(10.5, -8, 2.7, 1.9, 12)], col["light"], 0.7))
    elif pet == "Panda":
        core = [e(0, -1, 19.5, 17), e(1.5, 4, 20, 13)]
        marks.append(([e(-6.5, 0.5, 5.4, 7.2, 38), e(11.0, 0.0, 5.0, 7.0, -38)], col["dark"], 0.3))
    elif pet == "Fox":
        core = [e(0, -2, 16.5, 14.5), poly([(-17, -1), (0, -8), (19, -2), (11, 10), (4, 13.5), (-5, 11)])]
        for side in (-1, 1):
            for dy, a, ln in ((0, -4, 10), (4.5, 18, 9.5), (8.5, 40, 7)):
                extra.append(tf(side * 13.5 + 1, dy, a if side > 0 else 180 - a, ln, 6))
        marks.append(([poly([(-24, 0), (-11, 1.5), (-3, 3.5), (3, -1), (9, 3.5), (16, 1), (26, -1), (20, 16), (3, 18), (-16, 16)])]
                      + [t for t in extra[1:3]] + [t for t in extra[4:6]], col["light"], 0.4))
    elif pet == "Tiger":
        core = [e(0, -2.5, 16.5, 15), e(3, 4.5, 16.5, 11.5)]
        for side in (-1, 1):
            for dy, a, ln in ((1, 10, 8), (6, 32, 8.5), (10, 58, 6.5)):
                extra.append(tf(side * 14 + 1.5, dy, a if side > 0 else 180 - a, ln, 7))
        marks.append(([e(5.5, 8.5, 10, 7.5), e(-3, -7.5, 3.6, 2.4, -16), e(11.5, -8, 3.6, 2.4, 16),
                       e(-11, 8, 6, 5), e(18, 7, 5, 5)] + extra[1:3] + extra[4:6], col["light"], 0.6))
        for pts in ([(-1, -18), (1.6, -18), (1.2, -9)], [(-7.5, -17), (-5, -17.5), (-3.2, -10.5)], [(6, -17.5), (8.8, -17), (4.8, -10.5)],
                    [(-20, -4), (-19, -7), (-10, -3)], [(-21, 3), (-20, 0), (-11, 3)], [(24, -5), (23, -8), (13.5, -4)], [(24, 2), (23.5, -1), (15, 2)],
                    [(-1, -7), (3.6, -7.6), (1.4, -5.6)]):
            marks.append(([poly(pts, False)], col["mark"], 0.2))
    else:                                             # rabbit
        core = [e(0, -1, 15.5, 14.5), e(2.5, 4.5, 15, 10)]
        marks.append(([poly([(2.5, -14), (5, -14), (7.5, -2), (15, 8), (6, 16), (-4, 14), (-6, 7), (1, -2)])], col["light"], 0.35))
        for side, y in ((-1, 7), (1, 6)):
            extra.append(tf(side * 14 + 2, y, 10 if side > 0 else 170, 4.5, 4))
    part(pic, core, color, soft=1.4, extra=extra, marks=marks, ink=ink, shade=0.9)

    # ---- face ----
    q = Pen(pic)
    line = ink or "#4a2418"
    lid_patch = col["dark"] if pet == "Panda" else col["main"]

    def at(x, y):
        return H(x, y)

    def both(kind, rx, ry, y, dx=(-6.0, 10.0), far=0.94, lid=None):
        for x, side, sc in ((dx[0], -1, 1.0), (dx[1], 1, far)):
            px_, py_ = at(x, y)
            eye(q, px_, py_, rx * k * sc, ry * k * sc, kind, eyes, dict(col, lid=lid or lid_patch), line, side)

    nose = col["nose"]
    if pet == "Cat":
        both("big", 4.9, 5.4, 0.2, (-6.8, 10.8))
        q.poly(spline([at(0.6, 6.0), at(3.0, 5.6), at(5.4, 6.0), at(3.0, 8.4)], True), nose)
        cat_mouth(q, *at(3.0, 9.3), k, mouth)
        for side, x0 in ((-1, -9), (1, 15)):
            for dy, rise in ((6.5, -1.5), (9.0, 0.5), (11.5, 2.5)):
                q.line([at(x0, dy), at(x0 + side * 7, dy + rise * 0.5), at(x0 + side * 14, dy + rise)], "#fffaf2", 0.42, 235)
                q.line([at(x0, dy + 0.5), at(x0 + side * 7, dy + rise * 0.5 + 0.5), at(x0 + side * 14, dy + rise + 0.5)], line, 0.22, 110)
        blush(q, *at(-12, 7.5), 3.2 * k, col["blush"])
        blush(q, *at(16.5, 7.0), 2.8 * k, col["blush"])
    elif pet == "Dog":
        both("dot", 2.3, 2.9 if eyes != "wide" else 3.1, -0.8, (-6.2, 10.2))
        q.poly(spline([at(-0.2, 3.6), at(3.0, 3.0), at(6.2, 3.6), at(4.6, 6.0), at(3.0, 6.8), at(1.4, 6.0)], True), nose)
        q.oval(*at(1.9, 4.0), 1.1 * k, 0.55 * k, "#ffffff", 170)
        q.line([at(3.0, 6.6), at(3.0, 8.6)], line, 0.6, curve=False)
        cat_mouth(q, *at(3.0, 8.6), 1.12 * k, mouth)
        blush(q, *at(-10.5, 6.0), 3.0 * k, col["blush"])
        blush(q, *at(15.5, 5.6), 2.7 * k, col["blush"])
    elif pet == "Panda":
        if eyes == "open" and j["kind"] in ("sit", "sleep"):
            for x, side in ((-5.5, -1), (10.5, 1)):
                px_, py_ = at(x, 0.8)
                q.line([(px_ - 3.0 * k, py_ + 0.9), (px_, py_ - 1.7), (px_ + 3.0 * k, py_ + 0.9)], "#fffaf4", 1.05)
        else:
            for x in (-5.5, 10.3):
                q.oval(*at(x, 0.5), 3.1 * k, 3.4 * k, "#fffaf4")
            both("round", 2.5, 2.8, 0.6, (-5.3, 10.1))
        q.poly(spline([at(0.4, 6.0), at(3.0, 5.4), at(5.6, 6.0), at(3.0, 8.4)], True), nose)
        q.oval(*at(2.0, 6.2), 0.9 * k, 0.45 * k, "#ffffff", 170)
        cat_mouth(q, *at(3.0, 9.4), k, mouth)
        blush(q, *at(-12, 8), 3.8 * k, col["blush"])
        blush(q, *at(16.8, 7.4), 3.3 * k, col["blush"])
    elif pet == "Fox":
        both("sharp", 3.7, 3.3, -1.2, (-6.2, 9.8))
        q.poly(spline([at(1.4, 7.6), at(4.4, 7.0), at(7.4, 7.6), at(4.4, 10.2)], True), nose)
        q.oval(*at(3.4, 7.8), 1.0 * k, 0.5 * k, "#ffffff", 160)
        cat_mouth(q, *at(4.4, 11.0), 0.9 * k, mouth)
        for side, x0 in ((-1, -2), (1, 11)):
            for dy, rise in ((8.5, -0.5), (10.5, 1.8)):
                q.line([at(x0, dy), at(x0 + side * 8, dy + rise * 0.4), at(x0 + side * 15, dy + rise)], "#fffaf2", 0.35, 210)
    elif pet == "Tiger":
        both("tiger", 3.4, 2.9, -1.0, (-5.4, 9.4), lid=col["main"])
        q.line([at(1.0, -2), at(1.6, 3.6)], mix(col["main"], INK, 0.45), 0.55, 150, curve=False)
        q.line([at(6.0, -2), at(6.0, 3.6)], mix(col["main"], INK, 0.45), 0.55, 150, curve=False)
        q.poly(spline([at(0.4, 4.0), at(3.8, 3.2), at(7.4, 4.0), at(5.4, 6.6), at(3.8, 7.4), at(2.2, 6.6)], True), nose)
        q.line([at(3.8, 7.2), at(3.8, 9.6)], line, 0.65, curve=False)
        cat_mouth(q, *at(3.8, 9.6), 1.2 * k, mouth)
        for side, x0 in ((-1, -1), (1, 10)):
            for dy, rise in ((8, -1.5), (10, 1.0), (12, 3.5)):
                q.line([at(x0, dy), at(x0 + side * 8, dy + rise * 0.3), at(x0 + side * 16, dy + rise)], "#fffdf8", 0.35, 220)
            for dot in ((2.0, 7.8), (3.6, 9.4), (4.4, 7.4)):
                q.oval(*at(x0 + side * dot[0], dot[1]), 0.45, 0.45, line, 170)
    else:
        both("dot", 2.5, 3.0, 1.0, (-5.0, 9.6))
        q.poly(spline([at(1.8, 6.2), at(3.6, 5.8), at(5.4, 6.2), at(3.6, 8.0)], True), nose)
        cat_mouth(q, *at(3.6, 8.8), 0.75 * k, mouth)
        blush(q, *at(-9.5, 7), 3.4 * k, col["blush"])
        blush(q, *at(13.0, 6.6), 2.9 * k, col["blush"])
        for side, x0 in ((-1, -4), (1, 10)):
            for dy, rise in ((7.5, -0.8), (9.0, 1.4)):
                q.line([at(x0, dy), at(x0 + side * 9, dy + rise)], line, 0.22, 110, curve=False)
    q.done()

    if pet == "Panda" and j["kind"] not in ("hang", "spread"):    # a leaf for a hat
        base, tip = H(-10, -15), H(12, -27)
        leaf = [base, H(-6, -23.5), H(3, -28), tip, H(6, -19.5), H(-3, -15.5)]
        part(pic, [P(spline(leaf, True))], "#9bbf57", soft=0.3, marks=[([P([base, H(3, -28), tip])], "#b8d670", 0.5)], ink="#3f5a22")
        q = Pen(pic)
        q.line([base, H(1, -21.5), tip], "#4f7a2c", 0.6)
        for t in (0.3, 0.55, 0.75):
            x, y = lerp(-10, 12, t), lerp(-15, -27, t) - 1.5
            q.line([H(x, y), H(x + 4.5, y - 2.5)], "#4f7a2c", 0.35, 180, curve=False)
            q.line([H(x, y), H(x + 4.0, y + 3.0)], "#4f7a2c", 0.35, 180, curve=False)
        q.done()
    return H(2, -3)


def draw_bamboo(pic, x, y, ph):
    sway = math.sin(ph * PI2) * 1.2
    top, bottom = (x + 8 + sway, y - 22), (x - 5, min(y + 9, -2.5))
    part(pic, [L(bottom, 1.7, top, 1.5)], "#8fb24a", soft=0.0, ink="#3f5a22")
    for t, a, ln in ((0.55, -150, 13), (0.72, -40, 14), (0.88, -120, 12), (0.99, -65, 13), (0.99, -15, 11)):
        bx, by = lerp(bottom[0], top[0], t), lerp(bottom[1], top[1], t)
        part(pic, [tuft(bx, by, a + sway * 3, ln, 4.6)], "#86ad44" if a < -90 else "#9cc356", soft=0.0, line=0.6, ink="#3f5a22")
    q = Pen(pic)
    for t in (0.25, 0.5, 0.75):
        bx, by = lerp(bottom[0], top[0], t), lerp(bottom[1], top[1], t)
        q.line([(bx - 1.6, by - 0.6), (bx + 1.6, by + 0.8)], "#5a7a2a", 0.5, curve=False)
    q.done()


def draw_quad(pic, pet, variant, pose, ph, eyes, mouth):
    col = PALETTES[pet][variant]
    j = pose_quad(pet, pose, ph)
    if pet == "Panda" and pose == "panic":
        eyes = "wide"
    kind = j["kind"]
    front_tail = kind == "sleep" or (pet == "Cat" and kind == "sit") or (pet == "Dog" and kind == "sit")
    for name in ("far_h", "far_f"):
        draw_leg(pic, pet, col, j[name], True, kind)
    if not front_tail or pet == "Dog":
        draw_tail(pic, pet, col, j, ph)
    draw_body(pic, pet, col, j, ph)
    holding = pet == "Panda" and pose in ("sit", "eat")
    near = ["near_h", "near_f"]
    for name in near:
        if holding and name == "near_f":
            continue
        draw_leg(pic, pet, col, j[name], False, kind)
    if front_tail and pet != "Dog":
        draw_tail(pic, pet, col, j, ph)
    if pet == "Dog" and kind not in ("sleep", "spread", "hang"):     # red collar with its tag
        hx, hy = j["head"]
        y = hy + 14.5
        part(pic, [L((hx - 9, y - 1.5), 1.5, (hx + 1.5, y + 3.2), 1.6), L((hx + 1.5, y + 3.2), 1.6, (hx + 11, y - 1.0), 1.5)],
             col["extra"], soft=0.4, ink=col["ink"], line=0.6)
    head = draw_head(pic, pet, col, j, ph, eyes, mouth)
    if pet == "Dog" and kind not in ("sleep", "spread", "hang"):
        hx, hy = j["head"]
        part(pic, [E(hx + 1.5, hy + 19.5, 3.2)], "#e8663a", soft=0.0, ink="#7a2a18", line=0.6)
    if holding:                                       # arms around a sprig of bamboo
        hx, hy = j["head"]
        cx, cy = j["chest"]
        draw_bamboo(pic, hx + 5, hy + 23, ph)
        part(pic, [L((cx - 2, cy - 1), 7.0, (hx + 3, hy + 25), 5.4)], col["dark"], soft=0.8, ink=col["ink"])
    return head


# ------------------------------------------------------------------ birds
def feather(pic, x, y, ang, length, width, color, ink=None, shaft=True, line=0.55):
    a = math.radians(ang)
    c, s = math.cos(a), math.sin(a)

    def at(u, v):
        return x + c * u * length - s * v * width, y + s * u * length + c * v * width

    pts = [at(0, 0.34), at(0.34, 0.52), at(0.74, 0.42), at(1.0, 0.0), at(0.74, -0.42), at(0.34, -0.52), at(0, -0.34)]
    part(pic, [P(spline(pts, True, 5))], color, soft=0.0, line=line, ink=ink, shade=0.5)
    if shaft:
        q = Pen(pic)
        q.line([at(0.08, 0), at(0.82, 0)], mix(color, "#ffffff", 0.45), 0.35, 160, curve=False)
        q.done()


def scales(q, cx, cy, rx, ry, color, rows=5, step=4.2):
    """Rows of little rounded feather edges."""
    for row in range(rows):
        y = cy - ry * 0.6 + row * (ry * 1.3 / rows)
        for i in range(-3, 4):
            x = cx + i * step + (row % 2) * step / 2
            if ((x - cx) / (rx * 0.82)) ** 2 + ((y - cy) / (ry * 0.82)) ** 2 > 1:
                continue
            q.line([(x - 1.7, y), (x, y + 1.7), (x + 1.7, y)], color, 0.45, 150)


def bird_feet(pic, ph, moving, lifts, x0=0.0, color="#e8a5a0", ink="#6a3a36", base=0.0):
    q = Pen(pic)
    for i, dx in enumerate((-4.5, 5.0)):
        fx, up = x0 + dx + moving[i], -lifts[i]
        y = base - 2.0 + up
        top = (x0 + dx * 0.7, base - 13 + up * 0.3)
        q.line([top, (fx - 0.5, y - 3), (fx, y)], ink, 3.6, curve=False)
        q.line([top, (fx - 0.5, y - 3), (fx, y)], color, 2.4, curve=False)
        for tx, ty in ((6.0, 1.0), (3.6, 1.8), (-4.2, 1.2)):
            pts = [(fx, y), (fx + tx * 0.65, y + ty * 0.1), (fx + tx, y + ty)]
            q.line(pts, ink, 2.6)
            q.line(pts, color, 1.5)
            q.line([pts[-1], (fx + tx + (1.2 if tx > 0 else -1.2), y + ty + 1.0)], "#3a2420", 0.8, curve=False)
    q.done()


def bird_pose(pet, pose, ph):
    """Body centre, head, lean and feet for a bird."""
    wave = math.sin(ph * PI2)
    owl = pet == "Owl"
    s = dict(x=0.0, y=-31.0 if not owl else -30.0, lean=0.0, head=None, steps=(0.0, 0.0), lifts=(0.0, 0.0),
             flying=pose in ("fly", "flap", "panic", "spread"), hang=pose == "hang", wave=wave)
    if pose == "walk":
        if owl:                                        # owls hop, both feet together
            up = max(0.0, math.sin(ph * PI2)) * 7
            s["y"] -= up - (1.6 if up == 0 else 0)
            s["lifts"] = (up, up)
            s["lean"] = 5 * math.cos(ph * PI2)
        else:                                          # parrots waddle, one foot then the other
            a, b = foot(ph, 4.5, 4.0, 0.62), foot(ph + 0.5, 4.5, 4.0, 0.62)
            s["steps"], s["lifts"] = (a[0], b[0]), (a[1], b[1])
            s["lean"] = 8 * math.sin(ph * PI2)
            s["y"] -= abs(math.cos(ph * PI2)) * 1.8
            s["x"] += 1.4 * math.sin(ph * PI2)
    else:
        s["y"] += 0.5 * wave
    if s["flying"]:
        s["y"] = -34 + 3.2 * math.sin(ph * PI2 + 0.8)
    if s["hang"]:
        s["y"] += 62
    bx, by = s["x"], s["y"]
    if owl:
        s["head"] = (bx + 2, by - 14)
        if pose == "peck":
            s["head"] = (bx + 10, by - 2 + wave * 3)
        if pose == "preen":
            s["head"] = (bx - 4 + wave, by - 10)
        if s["flying"]:
            s["head"] = (bx + 13, by - 8)
    else:
        nod = math.sin(ph * PI2 * 2) * 1.6 if pose == "walk" else wave * 0.5
        s["head"] = (bx + 6 + nod, by - 19)
        if pose == "peck":
            s["head"] = (bx + 17, by + 2 + wave * 4)
        if pose == "preen":
            s["head"] = (bx - 4 + wave, by - 11)
        if pose == "sleep":
            s["head"] = (bx + 3, by - 14)
        if s["flying"]:
            s["head"] = (bx + 18, by - 9)
    return s


def wing_up(pic, col, sx, sy, ph, far, owl):
    """A spread, beating wing."""
    a = math.sin(ph * PI2)                             # +1 up, -1 down
    base = 182 + 62 * a
    fade = 0.22 if far else 0.0
    for row, (count, length, color) in enumerate(((7, 34, col["mark"] if not owl else col["dark"]),
                                                  (6, 24, col["light"] if not owl else col["mark"]),
                                                  (5, 14, col["main"]))):
        for i in range(count):
            u = i / (count - 1)
            ang = base + (u - 0.5) * 66
            x, y = sx - 4 * u + row, sy + row
            feather(pic, x, y, ang, length * (1 - 0.28 * abs(u - 0.35)), 6.4 - row, mix(color, "#3a1a20", fade),
                    col["ink"], row == 0)


def draw_parrot(pic, variant, pose, ph, eyes, mouth):
    col = PALETTES["Parrot"][variant]
    s = bird_pose("Parrot", pose, ph)
    bx, by = s["x"], s["y"]
    hx, hy = s["head"]
    flying = s["flying"]
    lean = s["lean"]
    ink = col["ink"]
    if flying:
        wing_up(pic, col, bx + 1, by - 6, ph + 0.04, True, False)
    for i, (ang, ln, color) in enumerate(((150, 30, col["dark"]), (138, 36, col["mark"]), (127, 30, col["main"]))):
        a = ang + lean + (40 if flying else 0) + math.sin(ph * PI2 + i) * 3
        feather(pic, bx - 7, by + (10 if not flying else 3), a, ln, 8.0, color, ink)
    if not flying:
        bird_feet(pic, ph, s["steps"], s["lifts"] if not s["hang"] else (-8, -10), 0.0, "#eab0a4", "#7a453c", 62 if s["hang"] else 0)
    tilt = -18 if flying else -58 + lean
    body = [E(bx, by, 20, 13.5 if not flying else 12.5, tilt), L((bx + 3, by - 6), 11.0, (hx - 1, hy + 5), 9.0)]
    part(pic, body, col["main"], soft=1.6, marks=[([E(bx + 8, by + 3, 8.5, 17, 24 if not flying else 74)], col["light"], 1.8)],
         extra=[tuft(bx + 9, by + 6, 62, 6, 5), tuft(bx + 6, by + 11, 88, 6, 5)], ink=ink)
    q = Pen(pic)
    scales(q, bx + 6, by + 1, 11, 14, mix(col["light"], col["dark"], 0.35))
    q.done()
    if flying:
        wing_up(pic, col, bx + 3, by - 5, ph, False, False)
    else:                                              # folded wing: layers of feathers
        sx, sy = bx + 1, by - 8
        down = 122 + lean
        for i in range(5):
            feather(pic, sx - 2 - i * 1.9, sy + 8 + i * 0.6, down - 8 + i * 6, 27 - i * 2.4, 6.6,
                    col["mark"] if i % 2 else col["dark"], ink)
        for row, (count, ln, color) in enumerate(((5, 15, col["light"]), (4, 12, col["main"]), (3, 9, col["mark"]))):
            for i in range(count):
                feather(pic, sx + 3 - i * 3.6 + row, sy + 2 + i * 1.6 + (2 - row) * 2.6, down - 14 + i * 7, ln, 6.0, color, ink, False)
    # ---- head ----
    crest = [tuft(hx - 6 - i * 2.4, hy - 9 + i * 3.0, 222 - i * 14 + math.sin(ph * PI2 + i) * 5, 12 - i * 2, 6) for i in range(3)]
    for c_ in crest:
        part(pic, [c_], col["extra"], soft=0.0, ink=ink, line=0.6)
    part(pic, [E(hx, hy, 15.2, 14.4)], col["main"], soft=0.8, ink=ink,
         marks=[([E(hx - 3, hy - 9, 12, 7, -20)], col["extra"], 2.0), ([E(hx + 6, hy + 8, 9, 6, -15)], col["light"], 2.0),
                ([E(hx + 2.6, hy - 0.5, 8.6, 8.8)], "#fbf3e6", 0.4)])
    q = Pen(pic)
    for dx, dy in ((-10, -1), (-8, 5), (-4, -10), (2, -11), (-11, -7)):
        q.line([(hx + dx - 1.6, hy + dy), (hx + dx, hy + dy + 1.5), (hx + dx + 1.6, hy + dy)], mix(col["main"], "#ffffff", 0.45), 0.45, 190)
    shut = "closed" if pose == "sleep" else eyes
    eye(q, hx + 2.4, hy - 0.6, 5.4, 5.8, "round", shut, dict(col, lid=col["main"]), "#2a1420", 1)
    q.done()
    gap = mouth * 3.6
    part(pic, [P(spline([(hx + 9, hy + 5.6), (hx + 14.6, hy + 7.6 + gap), (hx + 11.4, hy + 10.4 + gap), (hx + 7.6, hy + 8.6 + gap * 0.4)], True))],
         "#57505a", soft=0.0, ink="#221a20", line=0.6)
    part(pic, [P(spline([(hx + 8.0, hy - 4.6), (hx + 13.6, hy - 6.0), (hx + 18.6, hy - 2.4), (hx + 19.8, hy + 3.2),
                         (hx + 17.6, hy + 10.4), (hx + 15.4, hy + 5.6), (hx + 11.6, hy + 4.4), (hx + 8.4, hy + 4.4)], True))],
         "#6d6672", soft=0.0, ink="#221a20", line=0.7, marks=[([E(hx + 14, hy - 2.6, 4.6, 2.2, 20)], "#a49cac", 0.8)])
    q = Pen(pic)
    q.oval(hx + 11.4, hy - 2.2, 0.9, 0.7, "#2a2028")
    blush(q, hx - 3.6, hy + 7.2, 2.8, "#ff7a6a")
    q.done()
    return hx, hy


def draw_owl(pic, variant, pose, ph, eyes, mouth):
    col = PALETTES["Owl"][variant]
    s = bird_pose("Owl", pose, ph)
    bx, by = s["x"], s["y"]
    hx, hy = s["head"]
    flying = s["flying"]
    lean = s["lean"]
    ink = col["ink"]
    if flying:
        wing_up(pic, col, bx - 4, by - 7, ph + 0.04, True, True)
    for i in range(3):
        feather(pic, bx - 9, by + 11, 118 + i * 14 + lean + (50 if flying else 0), 15, 7.0, col["dark"], ink)
    if not flying:
        bird_feet(pic, ph, s["steps"], s["lifts"] if not s["hang"] else (-8, -10), bx, col["extra"], "#8a4a18", 62 if s["hang"] else 0)
    cream, ear = col["light"], []
    for side in (-1, 1):                               # ear tufts
        a = (-132 if side < 0 else -46) + math.sin(ph * PI2 + side) * 2
        ear.append(tuft(hx + side * 11, hy - 11, a + lean, 14, 10))
    body = [E(bx, by, 19.5 if not flying else 22, 18.5 if not flying else 13, lean * 0.6), E(hx, hy, 21.5, 18.0, lean * 0.5),
            L((bx, by), 15, (hx, hy), 17)]
    face = [E(hx - 5.6, hy + 0.6, 10.6, 11.6, -14), E(hx + 10.2, hy + 0.2, 10.0, 11.4, 14), E(hx + 2.4, hy + 5.0, 9, 7.5)]
    part(pic, body, col["main"], soft=1.6, extra=ear, ink=ink,
         marks=[([E(bx + 3, by + 5, 13.5, 14.0)], cream, 0.8), (face, cream, 0.5),
                ([E(hx + 2.2, hy - 12, 3.0, 8.0)], col["dark"], 1.6)])
    q = Pen(pic)
    for row, y in enumerate((2, 7, 12)):              # speckled chest
        for i in range(-2 + (row > 1), 3 - (row > 1)):
            x = bx + 3 + i * 5.2 + (row % 2) * 2.6
            q.line([(x - 1.5, by + y), (x, by + y + 1.8), (x + 1.5, by + y)], col["mark"], 0.6, 220)
    for dx, dy in ((-16, -6), (19, -7), (-14, -11), (16, -12), (-6, -14), (10, -14.5)):
        q.oval(hx + dx, hy + dy, 0.9, 0.7, cream, 200)
    q.done()
    if flying:
        wing_up(pic, col, bx + 2, by - 4, ph, False, True)
    else:
        for side in (-1, 1):
            lift = math.sin(ph * PI2) * (10 if pose == "preen" else 0)
            for i in range(4):
                a = (96 + i * 8 + lift if side < 0 else 84 - i * 8 - lift) + lean
                feather(pic, bx + side * (15.5 - i * 1.6), by - 9 + i * 1.4, a, 25 - i * 3.4, 9.0 - i, mix(col["main"], col["dark"], 0.55 - i * 0.14), ink, i < 2, 0.6)
    q = Pen(pic)
    shut = "closed" if pose == "sleep" else eyes
    look = dict(col, lid=col["mark"])
    eye(q, hx - 5.2, hy + 0.4, 6.2, 6.6, "round", shut, look, "#2a140c", -1)
    eye(q, hx + 10.2, hy + 0.2, 5.8, 6.3, "round", shut, look, "#2a140c", 1)
    blush(q, hx - 11.5, hy + 9.0, 3.2, "#ff8a7a")
    blush(q, hx + 15.5, hy + 8.4, 2.9, "#ff8a7a")
    q.done()
    gap = mouth * 2.6
    if gap:
        part(pic, [P([(hx + 0.6, hy + 7), (hx + 4.6, hy + 7), (hx + 2.6, hy + 12 + gap)])], "#7a2430", soft=0.0, line=0.5)
    part(pic, [P(spline([(hx - 0.4, hy + 5.4), (hx + 2.6, hy + 4.4), (hx + 5.6, hy + 5.4), (hx + 2.8, hy + 11.0)], True))],
         col["extra"], soft=0.0, ink="#8a4a18", line=0.6)
    return hx + 2, hy - 3


# ------------------------------------------------------------------ public
def render(pet, variant, pose, ph, eyes, mouth, scale):
    """Return (RGBA image, origin in pixels, head position in pet units)."""
    if pose == "hang":
        box = (-62, -34, 58, 104)
    elif pet in ("Parrot", "Owl"):
        box = (-70, -98, 58, 8)
    else:
        box = (-84, -108, 72, 8)
    pic = Pic(box, scale)
    if pet == "Parrot":
        head = draw_parrot(pic, variant, pose, ph, eyes, mouth)
    elif pet == "Owl":
        head = draw_owl(pic, variant, pose, ph, eyes, mouth)
    else:
        head = draw_quad(pic, pet, variant, pose, ph, eyes, mouth)
    img = pic.image()
    img = img.resize((img.width // SS, img.height // SS), Image.LANCZOS)
    if pet in ("Panda", "Owl"):                        # a sticker's white edge
        grown = img.getchannel("A").filter(ImageFilter.GaussianBlur(scale * 0.7)).point(_GROW)
        edge = Image.new("RGBA", img.size, (255, 251, 244, 0))
        edge.putalpha(grown.point([v * 235 // 255 for v in range(256)]))
        img = Image.alpha_composite(edge, img)
    return img, (-box[0] * scale, -box[1] * scale), head


def portrait(pet, variant, size):
    """Head and shoulders, for the logos."""
    scale = 8.0
    pose = "stand" if pet in ("Parrot", "Owl") else "sit"
    img, origin, head = render(pet, variant, pose, 0.0, "open", 0, scale)
    dx, dy, r = {"Cat": (-1.0, -1.0, 26), "Dog": (0, 0, 25), "Panda": (0, -2, 27), "Fox": (-1, -3, 27),
                 "Tiger": (0, 0, 24), "Rabbit": (-2, -9, 29), "Parrot": (2, 3, 23), "Owl": (0, 5, 29)}[pet]
    cx, cy, r = origin[0] + (head[0] + dx) * scale, origin[1] + (head[1] + dy) * scale, r * scale
    return img.crop((int(cx - r), int(cy - r), int(cx + r), int(cy + r))).resize((size, size), Image.LANCZOS)
