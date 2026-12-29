"""Animated-film style pet renderer.

Every animal is built from soft 3-D shapes on an anatomical skeleton, lit per
pixel, given markings, then covered in thousands of hairs or feathers. Frames are
RGBA images in "pet units": x grows forward, y grows downward, (0, 0) is between
the feet (or at the scruff when the pet is being carried).
"""
import math
import random

import numpy as np
from PIL import Image, ImageDraw, ImageEnhance, ImageFilter

SS = 2                                     # supersampling for smooth edges
LIGHT = np.array((-0.35, -0.65, 0.68), np.float32)
LIGHT /= np.linalg.norm(LIGHT)


def rgb(h):
    return np.array([int(h[i:i + 2], 16) for i in (1, 3, 5)], np.float32)


def mix(a, b, t):
    return "#%02x%02x%02x" % tuple(int(v) for v in rgb(a) * (1 - t) + rgb(b) * t)


# ------------------------------------------------------------------ canvas
class Frame:
    def __init__(self, box, scale):
        self.x0, self.y0, x1, y1 = box
        self.k = scale * SS
        self.w = int((x1 - self.x0) * self.k) // SS * SS + SS
        self.h = int((y1 - self.y0) * self.k) // SS * SS + SS
        self.rgb = np.zeros((self.h, self.w, 3), np.float32)
        self.a = np.zeros((self.h, self.w), np.float32)

    def px(self, x, y):
        return (x - self.x0) * self.k, (y - self.y0) * self.k

    def window(self, x1, y1, x2, y2, pad=3):
        """Pixel slice and unit coordinate grids for a unit-space rectangle."""
        ax, ay = self.px(x1 - pad, y1 - pad)
        bx, by = self.px(x2 + pad, y2 + pad)
        ax, ay = max(0, int(ax)), max(0, int(ay))
        bx, by = min(self.w, int(bx) + 1), min(self.h, int(by) + 1)
        if bx - ax < 3 or by - ay < 3:
            return None
        xs = self.x0 + (np.arange(ax, bx, dtype=np.float32) + 0.5) / self.k
        ys = self.y0 + (np.arange(ay, by, dtype=np.float32) + 0.5) / self.k
        gx, gy = np.meshgrid(xs, ys)
        return (slice(ay, by), slice(ax, bx)), gx, gy

    def over(self, sl, color, alpha):
        a0 = self.a[sl]
        out = alpha + a0 * (1 - alpha)
        safe = np.maximum(out, 1e-6)
        self.rgb[sl] = (color * alpha[..., None]
                        + self.rgb[sl] * (a0 * (1 - alpha))[..., None]) / safe[..., None]
        self.a[sl] = out

    def image(self):
        arr = np.dstack((np.clip(self.rgb, 0, 255), np.clip(self.a, 0, 1) * 255))
        return Image.fromarray(arr.astype(np.uint8), "RGBA")


def ball(x, y, r, color, ry=None, ang=0.0):
    """An ellipsoid."""
    return ("ball", x, y, r, ry if ry is not None else r, math.radians(ang), color)


def bone(p1, r1, p2, r2, color):
    """A tapered, rounded limb segment."""
    return ("bone", p1, r1, p2, r2, color)


def chain(points, radii, color):
    return [bone(points[i], radii[i], points[i + 1], radii[i + 1], color)
            for i in range(len(points) - 1)]


def _shape(p, gx, gy):
    """Signed distance (negative inside) and bulge height of one primitive."""
    if p[0] == "ball":
        _, x, y, rx, ry, ang, _c = p
        dx, dy = gx - x, gy - y
        if ang:
            c, s = math.cos(ang), math.sin(ang)
            dx, dy = dx * c + dy * s, -dx * s + dy * c
        q = np.sqrt((dx / rx) ** 2 + (dy / ry) ** 2)
        r = min(rx, ry)
        return (q - 1) * r, r * np.sqrt(np.clip(1 - q * q, 0, 1))
    _, (x1, y1), r1, (x2, y2), r2, _c = p
    vx, vy = x2 - x1, y2 - y1
    t = np.clip(((gx - x1) * vx + (gy - y1) * vy) / max(vx * vx + vy * vy, 1e-6), 0, 1)
    d = np.hypot(gx - x1 - vx * t, gy - y1 - vy * t)
    r = r1 + (r2 - r1) * t
    return d - r, np.sqrt(np.clip(r * r - d * d, 0, None))


def _bounds(p):
    if p[0] == "ball":
        r = max(p[3], p[4])
        return p[1] - r, p[2] - r, p[1] + r, p[2] + r
    (x1, y1), r1, (x2, y2), r2 = p[1], p[2], p[3], p[4]
    return min(x1 - r1, x2 - r2), min(y1 - r1, y2 - r2), max(x1 + r1, x2 + r2), max(y1 + r1, y2 + r2)


def volume(fr, prims, paint=(), blend=2.2, shade=1.0, cast=0.30, gloss=0.06, fade=None):
    """Melt the primitives into one smooth body part and light it.

    paint: markings as (kind, ...) tuples, painted only inside this part."""
    boxes = [_bounds(p) for p in prims]
    win = fr.window(min(b[0] for b in boxes), min(b[1] for b in boxes),
                    max(b[2] for b in boxes), max(b[3] for b in boxes), pad=4)
    if win is None:
        return
    sl, gx, gy = win
    dist = np.full(gx.shape, 1e3, np.float32)
    height = np.zeros(gx.shape, np.float32)
    col = np.zeros(gx.shape + (3,), np.float32)
    weight = np.zeros(gx.shape, np.float32)
    for p in prims:
        d, h = _shape(p, gx, gy)
        k = blend
        t = np.clip(0.5 + 0.5 * (dist - d) / k, 0, 1)
        dist = dist * (1 - t) + d * t - k * t * (1 - t)
        height = np.maximum(height, h) + np.clip(1 - np.abs(height - h) / k, 0, 1) ** 2 * k * 0.25
        w = np.exp(-np.clip(d, -8, 8) / 0.9)
        col += rgb(p[-1])[None, None, :] * w[..., None]
        weight += w
    col /= np.maximum(weight, 1e-6)[..., None]
    for mark in paint:
        col = _paint(col, gx, gy, mark)
    alpha = np.clip(0.5 - dist * fr.k / SS, 0, 1).astype(np.float32)
    # soften the height field so joints do not crease, then take its slope
    hm = Image.fromarray((np.clip(height, 0, 60) * 4).astype(np.uint8), "L")
    height = np.asarray(hm.filter(ImageFilter.GaussianBlur(fr.k * 1.1)), np.float32) / 4
    dy, dx = np.gradient(height)
    nx, ny = -dx * fr.k, -dy * fr.k
    nz = np.ones_like(nx)
    n = np.sqrt(nx * nx + ny * ny + 1)
    nx, ny, nz = nx / n, ny / n, nz / n
    lam = np.clip(nx * LIGHT[0] + ny * LIGHT[1] + nz * LIGHT[2], 0, 1)
    lit = (0.66 + 0.50 * lam) * shade
    rim = np.clip(1 - nz, 0, 1) ** 2 * np.clip(-ny, 0, 1)
    warm = np.array((1.03, 1.0, 0.96), np.float32)
    col = (col * lit[..., None] * warm + rim[..., None] * 105 * shade
           + (lam ** 10)[..., None] * 255 * gloss)
    if fade:                                # (x, y, inner, outer)
        fx, fy, r0, r1 = fade
        ramp = np.clip((np.hypot(gx - fx, gy - fy) - r0) / (r1 - r0), 0, 1).astype(np.float32)
        alpha = alpha * ramp * ramp * (3 - 2 * ramp)
    if cast:                                # contact shadow on whatever lies behind
        m = Image.fromarray((alpha * 255).astype(np.uint8), "L")
        m = np.asarray(m.filter(ImageFilter.GaussianBlur(fr.k * 2.0)), np.float32) / 255
        off = int(fr.k * 1.2)
        m = np.roll(m, (off, off // 2), (0, 1))
        fr.rgb[sl] *= 1 - (m * cast * (1 - alpha))[..., None]
    fr.over(sl, col.astype(np.float32), alpha)


def _paint(col, gx, gy, mark):
    kind = mark[0]
    if kind == "spot":                      # soft ellipse of another colour
        _, x, y, rx, ry, ang, color, soft = mark
        c, s = math.cos(math.radians(ang)), math.sin(math.radians(ang))
        dx, dy = gx - x, gy - y
        dx, dy = dx * c + dy * s, -dx * s + dy * c
        q = np.sqrt((dx / rx) ** 2 + (dy / ry) ** 2)
        wob = 0.07 * np.sin(dx * 1.7 + dy * 0.9) + 0.05 * np.sin(dy * 2.3 - dx)
        t = np.clip((1 - q + wob) / soft + 0.5, 0, 1)
    elif kind == "stripes":                 # tabby / tiger stripes around an origin
        _, x, y, period, width, color, strength, reach = mark
        u, v = gx - x, gy - y
        wave = u + 2.2 * np.sin(v * 0.23) + 0.8 * np.sin(v * 0.71 + u * 0.19) + v * v * 0.006
        band = np.abs(((wave / period) % 1.0) - 0.5) * 2
        broken = np.clip(0.75 + 0.5 * np.sin(v * 0.42 + np.floor(wave / period) * 2.4), 0, 1)
        t = np.clip((width - band) / 0.22 + 0.5, 0, 1) * broken * strength
        t *= np.clip((reach - v) / 6.0, 0, 1)
    else:                                   # speckles / barring on feathers
        _, period, color, strength = mark
        wave = gy + 1.3 * np.sin(gx * 0.9)
        t = np.clip(np.sin(wave * 2 * math.pi / period) * 2 - 0.8, 0, 1) * strength
    return col * (1 - t[..., None]) + rgb(color)[None, None, :] * t[..., None]


# ------------------------------------------------------------------ details
def _stamp(fr, layer):
    """Composite a drawing layer, only where something was drawn."""
    box = layer.getbbox()
    if box:
        x1, y1, x2, y2 = box
        arr = np.asarray(layer.crop(box), np.float32)
        fr.over((slice(y1, y2), slice(x1, x2)), arr[..., :3], arr[..., 3] / 255.0)


def hairs(fr, prims, flow, density, length, seed, width=0.22, contrast=0.22):
    """Short strokes that follow the body, coloured from what is under them.

    Positions are fixed relative to each body part, so fur does not crawl."""
    layer = Image.new("RGBA", (fr.w, fr.h), (0, 0, 0, 0))
    d = ImageDraw.Draw(layer)
    src = fr.rgb
    solid = fr.a
    rnd = random.Random(seed)
    for p in prims:
        if p[0] == "ball":
            _, cx, cy, rx, ry, ang, _c = p
            area = math.pi * rx * ry
            axis, across = None, None
        else:
            (x1, y1), r1, (x2, y2), r2 = p[1], p[2], p[3], p[4]
            seg = math.hypot(x2 - x1, y2 - y1)
            area = (seg + r1 + r2) * (r1 + r2)
            axis = ((x2 - x1) / max(seg, 1e-6), (y2 - y1) / max(seg, 1e-6))
            across = (-axis[1], axis[0])
        for _ in range(int(area * density)):
            u, v = rnd.random(), rnd.random()
            jit, tone = rnd.uniform(-0.35, 0.35), rnd.uniform(-contrast, contrast)
            ln = length * rnd.uniform(0.6, 1.35)
            if axis is None:
                rr, th = math.sqrt(u), v * 2 * math.pi
                ex, ey = rx * rr * math.cos(th), ry * rr * math.sin(th)
                c, s = math.cos(ang), math.sin(ang)
                x, y = cx + ex * c - ey * s, cy + ex * s + ey * c
                edge = rr
                out = (x - cx, y - cy)
            else:
                r = r1 + (r2 - r1) * u
                off = (v * 2 - 1) * r
                x = x1 + (x2 - x1) * u + across[0] * off
                y = y1 + (y2 - y1) * u + across[1] * off
                edge = abs(v * 2 - 1)
                sign = 1 if v > 0.5 else -1
                out = (across[0] * sign, across[1] * sign)
            fx, fy = flow(x, y) if axis is None else axis
            a = math.atan2(fy, fx) + jit
            if edge > 0.82:                 # fringe: hairs stick out of the outline
                n = math.hypot(*out) or 1.0
                a = math.atan2(math.sin(a) + out[1] / n * 0.7, math.cos(a) + out[0] / n * 0.7)
            sx, sy = fr.px(x, y)
            ix, iy = int(sx), int(sy)
            if not (0 <= ix < fr.w and 0 <= iy < fr.h) or solid.item(iy, ix) < 0.5:
                continue
            k, lift = 1 + tone, 26 if tone > contrast * 0.55 else 0
            col = (min(255, int(src.item(iy, ix, 0) * k + lift)),
                   min(255, int(src.item(iy, ix, 1) * k + lift)),
                   min(255, int(src.item(iy, ix, 2) * k + lift)))
            d.line([(sx, sy), (sx + math.cos(a) * ln * fr.k, sy + math.sin(a) * ln * fr.k)],
                   fill=col + (215,), width=max(1, int(width * fr.k)))
    _stamp(fr, layer)


def overlay(fr, draw_fn):
    """Draw crisp details (eyes, nose, whiskers) with PIL in unit coordinates."""
    layer = Image.new("RGBA", (fr.w, fr.h), (0, 0, 0, 0))
    draw_fn(Pen(fr, ImageDraw.Draw(layer)))
    _stamp(fr, layer)


class Pen:
    def __init__(self, fr, d):
        self.fr, self.d = fr, d

    def _c(self, color, alpha):
        return tuple(int(v) for v in rgb(color)) + (int(alpha),)

    def poly(self, pts, color, alpha=255):
        self.d.polygon([self.fr.px(*p) for p in pts], fill=self._c(color, alpha))

    def oval(self, x, y, rx, ry, color, alpha=255, ang=0.0):
        c, s = math.cos(math.radians(ang)), math.sin(math.radians(ang))
        pts = []
        for i in range(28):
            t = i * math.pi / 14
            ex, ey = rx * math.cos(t), ry * math.sin(t)
            pts.append((x + ex * c - ey * s, y + ex * s + ey * c))
        self.poly(pts, color, alpha)

    def line(self, pts, color, w=0.5, alpha=255):
        self.d.line([self.fr.px(*p) for p in pts], fill=self._c(color, alpha),
                    width=max(1, int(round(w * self.fr.k))), joint="curve")


def eye(pen, x, y, r, iris, pupil="round", state="open", lid="#3a2a22", white="#fbf8f4",
        skin=None):
    """A large animated-film eye. state: open, half, closed, wide, sad, x."""
    white = white or "#fbf8f4"
    if state == "x":
        pen.line([(x - r * 0.7, y - r * 0.7), (x + r * 0.7, y + r * 0.7)], lid, r * 0.28)
        pen.line([(x - r * 0.7, y + r * 0.7), (x + r * 0.7, y - r * 0.7)], lid, r * 0.28)
        return
    if state == "closed":                    # a contented smiling curve
        pen.line([(x + r * 1.05 * math.cos(a / 10), y - r * 0.25 + r * 0.7 * math.sin(a / 10))
                  for a in range(4, 28)], lid, r * 0.24)
        return
    k = 1.08 if state == "wide" else 1.0
    rx, ry = r * k, r * 1.14 * k
    pen.oval(x, y, rx + r * 0.13, ry + r * 0.13, mix(lid, "#000000", 0.2), 255)
    pen.oval(x, y, rx, ry, white)
    ix, iy, ir = x + r * 0.10, y + r * 0.08, r * (0.70 if state == "wide" else 0.80)
    for scale, col, drop in ((1.0, mix(iris, "#000000", 0.55), 0), (0.88, iris, 0.03),
                             (0.66, mix(iris, "#ffd98a", 0.30), 0.18)):
        pen.oval(ix, iy + ir * drop, ir * scale, ir * 1.08 * scale, col)
    if pupil == "slit" and state != "wide":
        pen.oval(ix, iy, ir * 0.34, ir * 0.74, "#0a0710")
    else:
        pen.oval(ix, iy, ir * 0.56, ir * 0.60, "#0a0710")
    pen.oval(x, y - ry * 0.70, rx * 0.86, ry * 0.22, "#241a2a", 55)          # lid shadow
    pen.oval(ix + ir * 0.34, iy - ir * 0.44, ir * 0.30, ir * 0.34, "#ffffff")
    pen.oval(ix - ir * 0.36, iy + ir * 0.42, ir * 0.14, ir * 0.14, "#ffffff", 215)
    if state in ("half", "sad"):
        cover = -0.05 if state == "half" else -0.35
        edge = [(x + (rx + r * 0.14) * math.cos(math.pi + a * math.pi / 14),
                 y + (ry + r * 0.14) * math.sin(math.pi + a * math.pi / 14)) for a in range(15)]
        left = y + ry * cover
        right = y + ry * (cover - 0.3 if state == "sad" else cover)
        top = [q for q in edge if q[1] < min(left, right)]
        pen.poly(top + [(x + rx, right), (x - rx, left)], skin or lid)
        pen.line([(x - rx, left), (x + rx, right)], lid, r * 0.16)
    pen.line([(x + (rx + r * 0.05) * math.cos(a / 10), y + (ry + r * 0.05) * math.sin(a / 10))
              for a in range(34, 60)], lid, r * 0.17)


# ------------------------------------------------------------------ quadrupeds
def _lerp(a, b, t):
    return a + (b - a) * t


def gait(u, amp, lift):
    u %= 1.0
    if u < 0.62:
        return amp * (1 - 2 * u / 0.62), 0.0
    k = (u - 0.62) / 0.38
    return -amp + 2 * amp * (k * k * (3 - 2 * k)), lift * math.sin(math.pi * k)


def quad_pose(sp, pose, ph):
    """Joint positions of a four-legged animal. ph runs 0..1 through the cycle."""
    L, G = sp["len"], sp["leg"]
    wave = math.sin(ph * 2 * math.pi)
    breathe = 0.35 * wave
    hip_y, sh_y = -30.0 * G, -31.0 * G
    bx, fx = -17.0 * L, 14.0 * L
    j = {}

    def front(x, foot_dx, lift, top_y):
        paw = (x + 2.5 + foot_dx, -2.6 - lift)
        wrist = (paw[0] - 1.6 - lift * 0.25, paw[1] - 4.6 + lift * 0.5)
        elbow = (_lerp(x, wrist[0], 0.45) - 2.4, _lerp(top_y, wrist[1], 0.48))
        return [(x - 1, top_y), elbow, wrist, paw]

    def hind(x, foot_dx, lift, top_y):
        paw = (x + 0.5 + foot_dx, -2.6 - lift)
        hock = (paw[0] - 5.0 - lift * 0.2, paw[1] - 7.6 * G + lift * 0.4)
        knee = (x + 5.5 + foot_dx * 0.35, _lerp(top_y, hock[1], 0.56))
        return [(x, top_y), knee, hock, paw]

    if pose in ("walk", "run", "stand", "panic"):
        amp = {"walk": 8.5, "run": 14.0, "panic": 6.0, "stand": 0.0}[pose]
        lift = {"walk": 3.6, "run": 6.5, "panic": 3.0, "stand": 0.0}[pose]
        bob = abs(math.sin(ph * 2 * math.pi)) * (1.3 if pose != "stand" else 0.0)
        offs = (0.0, 0.5, 0.25, 0.75) if pose == "walk" else (0.0, 0.12, 0.5, 0.62)
        steps = [gait(ph + o, amp, lift) if amp else (0.0, 0.0) for o in offs]
        hip_y -= bob
        sh_y -= bob * 0.7 + (0 if amp else breathe * 0.5)
        j["near_f"] = front(fx, *steps[0], sh_y + 5)
        j["far_f"] = front(fx - 4, *steps[1], sh_y + 5)
        j["near_h"] = hind(bx, *steps[2], hip_y + 3)
        j["far_h"] = hind(bx + 5, *steps[3], hip_y + 3)
        j["hip"], j["chest"] = (bx, hip_y), (fx - 1, sh_y)
        j["head"] = (fx + 16 * sp["neck"], sh_y - 14 * sp["neck"] + (6 if pose == "run" else 0))
        j["tail_base"], j["tail_ang"] = (bx - 11 * L, hip_y - 5), -2.55 if pose != "panic" else -1.7
        j["tilt"] = 4 * wave if pose == "stand" else 0
    elif pose == "spread":
        j["hip"], j["chest"] = (bx, hip_y - 4), (fx, sh_y - 6)
        j["near_f"] = [(fx, sh_y), (fx + 11, sh_y + 6), (fx + 20, sh_y + 9), (fx + 26, sh_y + 9)]
        j["far_f"] = [(fx - 4, sh_y), (fx + 5, sh_y + 8), (fx + 13, sh_y + 13), (fx + 19, sh_y + 15)]
        j["near_h"] = [(bx, hip_y), (bx - 6, hip_y + 11), (bx - 17, hip_y + 11), (bx - 23, hip_y + 15)]
        j["far_h"] = [(bx + 5, hip_y), (bx + 2, hip_y + 12), (bx - 9, hip_y + 15), (bx - 14, hip_y + 19)]
        j["head"] = (fx + 18 * sp["neck"], sh_y - 14 * sp["neck"])
        j["tail_base"], j["tail_ang"], j["tilt"] = (bx - 11 * L, hip_y - 7), -2.95, 0
    elif pose in ("sit", "eat", "type"):
        chest = (8 * L, -31 * G - breathe * 0.6)
        hip = (-10 * L, -14.0)
        tap = max(0.0, wave) * 3 if pose == "type" else 0.0
        reach = 8.0 if pose == "type" else 0.0
        j["hip"], j["chest"] = hip, chest
        j["near_f"] = front(10 * L, reach, tap, chest[1] + 5)
        j["far_f"] = front(6 * L, reach, max(0.0, -wave) * 3 if pose == "type" else 0.0, chest[1] + 5)
        j["near_h"] = [(hip[0] - 1, hip[1] - 1), (hip[0] + 13, -10), (hip[0] - 1, -4.2), (hip[0] + 9, -2.6)]
        j["far_h"] = [(hip[0] + 3, hip[1] - 1), (hip[0] + 16, -10), (hip[0] + 5, -4.2), (hip[0] + 15, -2.6)]
        if pose == "eat":
            j["head"] = (chest[0] + 17 * sp["neck"], -20 + wave * 1.2)
            j["tilt"] = 26
        else:
            j["head"] = (chest[0] + 9 * sp["neck"], chest[1] - 20 * sp["neck"] - breathe)
            j["tilt"] = 2.0 * math.sin(ph * 2 * math.pi + 1)
        j["tail_base"], j["tail_ang"] = (hip[0] - 10, -7.0), 3.05
    elif pose == "sleep":
        br = wave * 0.9
        j["hip"], j["chest"] = (-12 * L, -12 - br * 0.4), (9 * L, -13 - br)
        j["near_f"] = [(10, -10), (6, -4), (17, -3.4), (25 * L, -2.8)]
        j["far_f"] = [(8, -10), (4, -5), (14, -4.5), (20 * L, -4)]
        j["near_h"] = [(-14, -10), (-2, -7), (-17, -3.4), (-7, -2.6)]
        j["far_h"] = [(-10, -10), (2, -7), (-12, -4), (-2, -3.4)]
        j["head"] = (25 * L * max(0.9, sp["neck"]), -13.0 - br * 0.3)
        j["tail_base"], j["tail_ang"], j["tilt"] = (-23 * L, -8), 2.5, 16
    else:                                   # hang: held by the scruff at (0, 0)
        sw = wave * 2.0
        j["chest"], j["hip"] = (-2, 15), (-3 + sw * 0.4, 38 * L)
        j["near_f"] = [(2, 17), (8, 27), (9 + sw, 37), (11 + sw, 42)]
        j["far_f"] = [(-3, 17), (2, 28), (3 + sw, 39), (5 + sw, 44)]
        hy = 38 * L
        j["near_h"] = [(-2, hy), (7, hy + 9), (0 - sw, hy + 17), (3 - sw, hy + 23)]
        j["far_h"] = [(-7, hy), (0, hy + 11), (-7 - sw, hy + 19), (-5 - sw, hy + 25)]
        j["head"] = (9 * sp["neck"], 2)
        j["tail_base"], j["tail_ang"], j["tilt"] = (-7, hy + 8), 1.75, 10
    return j


def _tail(sp, j, pose, ph):
    base, a = j["tail_base"], j["tail_ang"]
    n, total = 6, sp["tail_len"]
    pts = [base]
    x, y = base
    for i in range(n):
        if pose == "sleep":
            a -= 0.52
        elif pose in ("sit", "eat", "type"):
            a += (0.0 if i < 2 else 0.2) + math.sin(ph * 2 * math.pi + i * 0.6) * 0.04 * i
        elif pose == "hang":
            a += math.sin(ph * 2 * math.pi + i * 0.5) * 0.07
        else:
            a += sp["tail_curl"] + math.sin(ph * 2 * math.pi + i * 0.7) * 0.07
        x += total / n * math.cos(a)
        y += total / n * math.sin(a)
        if pose in ("sit", "eat", "type", "sleep"):
            y = min(y, -sp["tail_r"])
        pts.append((x, y))
    if sp["tail"] == "bushy":
        radii = [sp["tail_r"] * k for k in (0.5, 0.82, 1.05, 1.15, 1.0, 0.72, 0.25)]
    elif sp["tail"] == "plume":
        radii = [sp["tail_r"] * k for k in (1.15, 1.05, 0.95, 0.82, 0.66, 0.48, 0.25)]
    else:
        radii = [sp["tail_r"] * k for k in (1.15, 1.0, 0.92, 0.86, 0.84, 0.82, 0.7)]
    return pts, radii


def _leg(sp, pts, color, paw_color, front, thigh=None):
    g = sp["girth"]
    r = ([5.8, 3.7, 2.55, 2.5] if front else [8.6, 4.6, 2.7, 2.5])
    r = [v * (g if i < 2 else sp["paw"]) for i, v in enumerate(r)]
    top, mid, low, paw = pts
    parts = [bone(top, r[0], mid, r[1], thigh or color), bone(mid, r[1], low, r[2], color),
             bone(low, r[2], (paw[0] - 0.5, paw[1] - 0.8), r[3], paw_color),
             ball(paw[0] + 0.9, paw[1], 4.1 * sp["paw"], paw_color, 2.7 * sp["paw"])]
    return parts


def draw_quad(fr, sp, pose, ph, eyes, mouth):
    j = quad_pose(sp, pose, ph)
    c = sp["col"]
    g, hs = sp["girth"], sp["head"]
    hip, chest = j["hip"], j["chest"]
    hx, hy = j["head"]
    tilt = math.radians(j["tilt"] * 0.6)
    ca, sa = math.cos(tilt), math.sin(tilt)
    deg = math.degrees(tilt)

    def H(x, y):                            # head space -> pet space
        x, y = x * hs, y * hs
        return hx + x * ca - y * sa, hy + x * sa + y * ca

    def flow(x, y):
        if math.hypot(x - hx, y - hy) < 17 * hs:
            cx_, cy_ = H(3, 4)
            n = math.hypot(x - cx_, y - cy_) or 1.0
            return (x - cx_) / n, (y - cy_) / n + 0.3
        return -1.0, 0.35

    dens, ln = sp["fur"][0] * 0.9, sp["fur"][1] * 0.72

    def fuzz(prims, seed, length=1.0):
        hairs(fr, prims, flow, dens, ln * length, seed, width=0.26, contrast=0.09)

    tail_pts, tail_r = _tail(sp, j, pose, ph)
    tail = chain(tail_pts, tail_r, c["tail"])
    tail_paint = []
    if sp.get("tip"):
        tx, ty = tail_pts[-1]
        tail_paint.append(("spot", tx, ty, sp["tail_r"] * 2.0, sp["tail_r"] * 1.7, 0, c["tip"], 0.4))
    if sp.get("stripes"):
        tail_paint.append(("stripes", tail_pts[0][0], tail_pts[0][1], 7.5, 0.32, c["stripe"], 0.85, 60))

    far = [_leg(sp, j["far_f"], c["leg"], c["paw"], True),
           _leg(sp, j["far_h"], c["leg"], c["paw"], False, c.get("thigh"))]
    near_f = _leg(sp, j["near_f"], c["leg"], c["paw"], True)
    near_h = _leg(sp, j["near_h"], c["leg"], c["paw"], False, c.get("thigh"))

    # ---- body, back to front ----
    for i, leg in enumerate(far):
        volume(fr, leg, shade=0.70, blend=2.0, cast=0.0)
        fuzz(leg[:2], 11 + i)
    tail_front = pose == "sleep"
    if not tail_front:
        volume(fr, tail, paint=tail_paint, shade=0.95)
        fuzz(tail, 13, sp["tail_fur"])

    mx, my = (hip[0] + chest[0]) / 2, (hip[1] + chest[1]) / 2
    slope = math.degrees(math.atan2(chest[1] - hip[1], chest[0] - hip[0]))
    span = math.hypot(chest[0] - hip[0], chest[1] - hip[1])
    torso = [ball(hip[0], hip[1], 12.8 * g, c["body"], 12.6 * g, slope),
             ball(mx, my + 1.0, span * 0.62, c["body"], 11.8 * g, slope),
             ball(chest[0], chest[1] + 1, 12.4 * g, c["body"], 13.2 * g, slope),
             bone((chest[0] + 2, chest[1] - 3), 9.0 * g, H(-1, 6), 7.4 * hs, c["neck"])]
    paint = []
    if pose in ("sit", "eat", "type", "hang"):
        paint.append(("spot", chest[0] + 7, chest[1] + 3, 8.5 * g, 16 * g,
                      8 if pose != "hang" else -10, c["belly"], 0.45))
    else:
        paint += [("spot", mx + 2, my + 10.6 * g, span * 0.75, 6.5 * g, slope, c["belly"], 0.55),
                  ("spot", chest[0] + 10, chest[1] + 5, 7 * g, 12 * g, -30, c["belly"], 0.55)]
    if sp.get("stripes"):
        paint.append(("stripes", hip[0], hip[1] - 12 * g, sp["stripes"] * 1.1, 0.30, c["stripe"],
                      0.8, 16 * g if pose != "hang" else 70))
    if sp.get("saddle"):
        paint.append(("spot", mx - 3, my - 9 * g, span * 0.7, 8 * g, slope, c["saddle"], 0.5))
    if sp.get("band"):
        paint.append(("spot", chest[0] - 1, chest[1] - 2, 7.5, 21, slope - 14, c["leg"], 0.18))
    for sp_x, sp_y, sp_rx, sp_ry in sp.get("spots", ()):
        paint.append(("spot", mx + sp_x, my + sp_y, sp_rx, sp_ry, 0, c["spot"], 0.25))
    volume(fr, torso, paint=paint, blend=5.0)
    fuzz(torso, 17)

    for i, leg in enumerate((near_h, near_f)):
        leg_paint = []
        top = (j["near_h"] if i == 0 else j["near_f"])[0]
        if sp.get("stripes"):
            leg_paint.append(("stripes", top[0], top[1], 6.4, 0.22, c["stripe"], 0.7, 22))
        soft = (3.0, 13.5) if i == 0 else (2.0, 11.0)
        if pose in ("sit", "eat", "type") and i == 0:
            soft = (1.0, 8.0)
        volume(fr, leg, paint=leg_paint, blend=2.8, cast=0.20,
               fade=None if sp.get("band") else (top[0], top[1] - 2) + soft)
        fuzz(leg[:3], 19 + i, 0.8)

    # ---- the head turns toward the viewer ----
    kind = sp["ear"]

    def upright_ear(side):
        bx_, by_ = H(side * 8.0 - 0.5, -6.0)
        if kind == "round":
            x, y = H(side * 9.6, -9.6)
            part = [ball(x, y, 5.4 * hs, c["ear"])]
            volume(fr, part, cast=0.15)
            fuzz(part, 61 + side)
            overlay(fr, lambda q: q.oval(x + 0.3, y + 0.8, 2.9 * hs, 2.9 * hs, c["inner"], 190))
            return
        tall, wide, lean = {"point": (11.5, 6.0, 3.2), "fox": (15.5, 6.4, 3.6),
                            "long": (27.0, 4.3, 2.6)}[kind]
        tip = H(side * (8.0 + lean) - 1.0, -6.0 - tall)
        m2 = (_lerp(bx_, tip[0], 0.55), _lerp(by_, tip[1], 0.55))
        k2 = 0.92 if kind == "long" else 0.56
        part = [bone((bx_, by_), wide * hs, m2, wide * hs * k2, c["ear"]),
                bone(m2, wide * hs * k2, tip, 0.9 * hs, c["ear"])]
        marks = []
        if kind == "fox":
            marks.append(("spot", tip[0], tip[1], 5.0 * hs, 6.0 * hs, 0, c["ear_tip"], 0.4))
        volume(fr, part, paint=marks, blend=1.6, cast=0.18)
        fuzz(part, 63 + side, 0.7)
        a_ = (_lerp(bx_, tip[0], 0.10) - 2.4 * hs, _lerp(by_, tip[1], 0.10))
        b_ = (_lerp(bx_, tip[0], 0.10) + 2.4 * hs, _lerp(by_, tip[1], 0.10))
        t_ = (_lerp(bx_, tip[0], 0.74), _lerp(by_, tip[1], 0.74))
        overlay(fr, lambda q: (q.poly([a_, t_, b_], c["inner"], 215),
                               q.line([a_, t_], mix(c["inner"], "#000000", 0.25), 0.35, 120)))

    if kind != "floppy":
        upright_ear(-1)
        upright_ear(1)

    sn = sp["snout"]
    head = [ball(*H(0.5, -1.0), 13.0 * hs, c["face"], 11.8 * hs, deg),
            ball(*H(-5.0, 3.6), 7.6 * hs, c["face"], 6.4 * hs),
            ball(*H(7.0, 3.6), 7.2 * hs, c["face"], 6.2 * hs)]
    mzx, mzy = 2.9 + sn * 0.12, 5.6 + sn * 0.45
    muzzle = [ball(*H(mzx, mzy), (5.8 + sn * 0.55) * hs, c["muzzle"], (4.3 + sn * 0.22) * hs, deg)]
    marks = [("spot", *H(mzx, 7.4), (9.5 + sn * 0.3) * hs, 5.2 * hs, deg, c["cheek"], 0.6)]
    if sp.get("patch"):
        for dx, rot in ((-4.4, 36), (7.8, -36)):
            marks.append(("spot", *H(dx, -0.2), 4.3 * hs, 6.0 * hs, deg + rot, c["patch"], 0.16))
    if sp.get("stripes"):
        for dx, rot, lnx in ((-3.0, -18, 4.6), (1.2, 0, 5.4), (5.4, 18, 4.6)):
            marks.append(("spot", *H(dx, -10.0), 1.0 * hs, lnx * hs, deg + rot, c["stripe"], 0.6))
        for dx, dy, rot in ((-11.5, 0.5, 70), (-11.0, 4.6, 98), (13.0, 0.5, -70), (12.6, 4.4, -98)):
            marks.append(("spot", *H(dx, dy), 0.9 * hs, 3.8 * hs, deg + rot, c["stripe"], 0.6))
    if sp.get("blaze"):
        marks.append(("spot", *H(1.8, -6.0), 2.2 * hs, 7.0 * hs, deg, c["muzzle"], 0.5))
    volume(fr, head, paint=marks, blend=4.0, cast=0.30)
    fuzz(head, 23, 0.7)
    volume(fr, muzzle, cast=0.16, blend=2.0)
    fuzz(muzzle, 29, 0.4)

    if kind == "floppy":
        for side, shade in ((-1, 0.92), (1, 1.0)):
            a, b, d = H(side * 9.5 + 0.5, -8), H(side * 14.5 + 0.5, 1), H(side * 13.0 + 0.5, 10)
            part = [bone(a, 3.6 * hs, b, 5.4 * hs, c["ear"]), bone(b, 5.4 * hs, d, 3.2 * hs, c["ear"])]
            volume(fr, part, shade=shade, cast=0.32)
            fuzz(part, 65 + side, 1.1)

    eye_r = sp["eye"] * 1.62 * hs
    nose_x, nose_y = H(mzx - 0.2, mzy - 2.8 - sn * 0.06)

    def face(q):
        for dx, k in ((-4.4, 1.0), (7.8, 0.94)):
            ex, ey = H(dx, -0.8)
            eye(q, ex, ey, eye_r * k, c["iris"], sp["pupil"], eyes, c["lid"], c.get("sclera"),
                c["patch"] if sp.get("patch") else c["face"])
            if eyes not in ("closed", "x"):     # eyebrows carry the expression
                lift = {"wide": -1.4, "sad": 0.4, "half": 1.6}.get(eyes, 0.0)
                slant = 1.5 if eyes == "sad" else 0.0
                sign = 1 if dx < 0 else -1
                by_ = ey - eye_r * 1.45 + lift * hs
                q.line([(ex - eye_r * 0.65, by_ + slant * sign * hs * 0.5),
                        (ex, by_ - 0.7 * hs),
                        (ex + eye_r * 0.65, by_ - slant * sign * hs * 0.5)],
                       mix(c["face"], "#2a1a12", 0.55), 0.85 * hs, 190)
        nr = sp["nose_r"] * hs * 1.12
        q.oval(nose_x, nose_y, nr * 1.15, nr * 0.80, c["nose"], 255, deg)
        q.poly([(nose_x - nr * 0.95, nose_y + nr * 0.1), (nose_x + nr * 0.95, nose_y + nr * 0.1),
                (nose_x, nose_y + nr * 1.05)], c["nose"])
        q.oval(nose_x - nr * 0.25, nose_y - nr * 0.36, nr * 0.48, nr * 0.22, "#ffffff", 150)
        top = (nose_x, nose_y + nr * 1.0)
        mid = (top[0], top[1] + 1.3 * hs)
        left, right = (mid[0] - 3.4 * hs, mid[1] + 0.5 * hs), (mid[0] + 3.4 * hs, mid[1] + 0.3 * hs)
        line = mix(c["lid"], c["muzzle"], 0.15)
        if mouth > 0.1:
            deep = (2.8 + mouth * 2.6) * hs
            q.poly([left, mid, right, (mid[0] + 2.2 * hs, mid[1] + deep * 0.75),
                    (mid[0], mid[1] + deep), (mid[0] - 2.2 * hs, mid[1] + deep * 0.75)], "#541a24")
            q.oval(mid[0], mid[1] + deep * 0.66, 2.3 * hs, 1.3 * hs, "#e8707e")
        elif sp.get("tongue") and pose in ("stand", "sit", "walk", "run"):
            q.oval(mid[0], mid[1] + 2.6 * hs, 2.1 * hs, 2.4 * hs, "#ea7884")
            q.line([(mid[0], mid[1] + 1.2 * hs), (mid[0], mid[1] + 3.8 * hs)], "#c4525f", 0.3)
        q.line([top, mid], line, 0.5 * hs, 220)
        for end, s in ((left, -1), (right, 1)):
            q.line([mid, (mid[0] + s * 1.7 * hs, mid[1] + 1.3 * hs), end], line, 0.55 * hs, 220)
        for dx in (-8.6, 12.0):                  # just a touch of blush
            q.oval(*H(dx, 4.8), 2.6 * hs, 1.4 * hs, "#ff7f8a", 46)
        if sp["whisker"]:
            for side in (-1, 1):
                for k in range(3):
                    sx_, sy_ = H(mzx + side * (3.6 + sn * 0.3), mzy - 0.4 + k * 1.3)
                    ex_, ey_ = H(mzx + side * (15.0 + sn * 0.4), mzy - 2.6 + k * 3.0)
                    q.line([(sx_, sy_), ((sx_ + ex_) / 2, (sy_ + ey_) / 2 - 1.0), (ex_, ey_)],
                           c["whisker"], 0.24, 205)

    overlay(fr, face)
    if tail_front:
        volume(fr, tail, paint=tail_paint, cast=0.3)
        fuzz(tail, 13, sp["tail_fur"])

    def toes(q):
        for key in ("near_f", "near_h"):
            x, y = j[key][3]
            k = sp["paw"]
            for dx in (1.4, 3.6):
                q.line([(x + dx * k, y - 0.4), (x + (dx + 0.3) * k, y + 2.0 * k)], c["lid"], 0.35, 100)

    if pose != "spread":
        overlay(fr, toes)
    return H(0, -2)


# ------------------------------------------------------------------ species
def _species(**kw):
    base = dict(len=1.0, leg=1.0, girth=1.0, head=1.0, neck=1.0, snout=0.0, paw=1.0, ear="point",
                tail="thin", tail_len=34.0, tail_r=3.2, tail_curl=0.2, tail_fur=1.0,
                eye=2.35, pupil="round", nose_r=1.7, whisker=True, fur=(2.0, 2.0))
    base.update(kw)
    return base


def _cols(body, belly, **kw):
    c = dict(body=body, neck=body, face=body, muzzle=belly, cheek=belly, belly=belly, leg=body,
             paw=body, tail=body, ear=body, tip=belly, inner="#c98b86", ear_tuft="#f4ead8",
             ear_tip="#241a16", stripe="#4b3222", saddle=body, spot=body, patch="#1d191a",
             iris="#8a5a22", nose="#2a201e", lid="#2b1c17", whisker="#f2ece2")
    c.update(kw)
    return c


CAT = dict(ear="point", eye=2.5, pupil="slit", nose_r=1.45, tail_len=40, tail_r=3.0,
           girth=0.93, stripes=7.5)
DOG = dict(ear="floppy", snout=5.5, girth=1.06, head=1.02, paw=1.15, tail="plume", tail_len=30,
           tail_r=4.0, tail_curl=0.12, tail_fur=2.2, eye=2.25, nose_r=2.3, whisker=False,
           tongue=True, fur=(1.9, 2.3))
PANDA = dict(len=0.92, leg=0.86, girth=1.38, head=1.22, neck=0.9, snout=1.0, paw=1.5,
             ear="round", tail="bushy", tail_len=9, tail_r=4.5, eye=1.85, nose_r=2.3,
             whisker=False, patch=True, band=True, fur=(1.7, 1.9))
FOX = dict(ear="fox", snout=4.2, girth=0.86, head=0.98, tail="bushy", tail_len=38, tail_r=7.2,
           tail_curl=0.08, tail_fur=2.0, eye=2.3, pupil="round", nose_r=1.6, tip=True, paw=0.92,
           fur=(2.1, 2.4))
TIGER = dict(len=1.12, girth=1.2, head=1.2, neck=0.95, snout=1.8, paw=1.45, ear="round",
             tail_len=42, tail_r=3.8, eye=2.05, nose_r=2.2, stripes=8.5, fur=(1.9, 2.0))
RABBIT = dict(len=0.68, leg=0.62, girth=1.12, head=0.95, neck=0.72, snout=0.0, paw=0.95,
              ear="long", tail="bushy", tail_len=8, tail_r=5.2, eye=2.45, nose_r=1.15,
              fur=(2.4, 2.0))

QUADS = {
    "Cat": (CAT, {
        "Ginger": _cols("#c8843f", "#f1dcbc", stripe="#8a4a1e", iris="#b8a02c", nose="#b86a66"),
        "Grey": _cols("#8a8883", "#dedad2", stripe="#3c3a38", iris="#8fa83a", nose="#9a6a6a"),
        "Black": _cols("#2e2b2c", "#46403f", stripe="#141213", iris="#d8a519", nose="#171314",
                       lid="#0c0a0a", inner="#6a4a4a"),
        "Cream": _cols("#dcc09a", "#f6ead6", stripe="#b58a5c", iris="#4f92b8", nose="#c98580"),
    }),
    "Dog": (DOG, {
        "Golden": _cols("#c2853c", "#e8c68e", ear="#a5682a", tail="#cf9750", iris="#5a3315"),
        "Chocolate": _cols("#5c3822", "#7d5236", ear="#43281a", iris="#8a5a22", nose="#2c1a12",
                           lid="#1a0e08"),
        "Husky": _cols("#6f747c", "#efede8", ear="#4a4e57", leg="#e4e2dd", paw="#efede8",
                       iris="#6fb3dc", stripe="#444"),
        "Snowy": _cols("#e9e4da", "#f8f5ee", ear="#2d2827", spot="#2d2827", iris="#4a2c18"),
    }),
    "Panda": (PANDA, {
        "Classic": _cols("#e9e4d8", "#e4ded0", leg="#211d1e", paw="#1c1819", ear="#211d1e",
                         neck="#e9e4d8", muzzle="#efebe1", iris="#3a2416", lid="#0d0a0b"),
        "Qinling": _cols("#d8c4a2", "#e6d6ba", leg="#5d3f2c", paw="#4c3222", ear="#5d3f2c",
                         patch="#6b4630", iris="#2a180e", nose="#4a2e20"),
        "Sakura": _cols("#f1e6e6", "#f6eeee", leg="#b9707e", paw="#a96270", ear="#b9707e",
                        patch="#b56a78", iris="#3a2230", nose="#8a4a58"),
        "Frosty": _cols("#e8edf2", "#f2f5f8", leg="#4c6180", paw="#40536e", ear="#4c6180",
                        patch="#465a78", iris="#1c2c44", nose="#2c3a52"),
    }),
    "Fox": (FOX, {
        "Red": _cols("#b9581f", "#f0e6da", leg="#33211a", paw="#2a1b15", tip="#f4eee4",
                     iris="#c08a1c"),
        "Arctic": _cols("#e6e4df", "#f7f6f2", leg="#d4d1ca", paw="#dedbd4", tip="#ffffff",
                        iris="#8a6a2a", ear_tip="#8d8a84"),
        "Silver": _cols("#3d3f45", "#a9a9a8", leg="#1f2024", paw="#1a1b1e", tip="#e9e9e6",
                        iris="#c89a20", lid="#0e0e10"),
        "Fennec": _cols("#d9b577", "#f5ead2", tip="#4a3424", iris="#3a2412", ear_tip="#b58a55"),
    }),
    "Tiger": (TIGER, {
        "Bengal": _cols("#c46a1c", "#f2e8d8", stripe="#1d120c", iris="#c79b1e", nose="#b06458",
                        ear="#2a1a10", leg="#c46a1c"),
        "White": _cols("#e4e1da", "#f6f4f0", stripe="#2b2522", iris="#66b0d8", nose="#bd8582",
                       ear="#35302d"),
        "Golden": _cols("#d99c52", "#f7ecd8", stripe="#8a4c22", iris="#b08a22", nose="#b86e62",
                        ear="#7a4a26"),
    }),
    "Rabbit": (RABBIT, {
        "Brown": _cols("#8d6a4a", "#e3d3bd", iris="#2e1a0e", nose="#a86a66", tail="#ddd0bc"),
        "White": _cols("#e7e2da", "#f8f5f0", iris="#3a1c1c", nose="#cf8a8c", inner="#dd9a9c"),
        "Grey": _cols("#83807c", "#d6d2cb", iris="#201512", nose="#8a6666", tail="#d6d2cb"),
    }),
}


def quad_spec(pet, variant):
    shape, variants = QUADS[pet]
    col = variants[variant]
    kw = dict(shape)
    if pet == "Dog" and variant == "Husky":
        kw.update(ear="point", tongue=False, saddle=True, blaze=True, tail="bushy", tail_r=5.0,
                  tail_curl=0.3, snout=4.5)
    if pet == "Dog" and variant == "Snowy":
        kw.update(spots=((-9, -5, 7, 5), (6, 4, 5, 4)))
    if pet == "Cat" and variant in ("Black", "Cream"):
        kw["stripes"] = 7.5 if variant == "Cream" else None
    if pet == "Fox" and variant == "Fennec":
        kw.update(ear="long", len=0.9, head=0.95, tail_r=5.2)
    sp = _species(**kw)
    sp["len"] *= 0.86
    sp["head"] *= 1.16
    sp["paw"] *= 1.18
    sp["girth"] *= 1.05
    if pet in ("Fox", "Dog"):
        col = dict(col, thigh=col["body"])
    if pet == "Panda":
        col = dict(col, inner=col["ear"])
    if pet == "Tiger":
        col = dict(col, ear=col["body"], inner="#a8765c")
    sp["col"] = col
    return sp


# ------------------------------------------------------------------ birds
BIRDS = {
    "Parrot": {
        "Scarlet": dict(body="#c32a22", wing="#c32a22", mid="#e8b21e", tip="#1f4fa8", tail="#b9251f",
                        face="#eee6da", belly="#d0352a", beak="#e6dccb", iris="#e8d9a0"),
        "Sky": dict(body="#1f6fc4", wing="#1c5fb0", mid="#2b86d8", tip="#173b7a", tail="#1c5aa6",
                    face="#eee6da", belly="#e6a81e", beak="#2e2a2a", iris="#d8cfae"),
        "Emerald": dict(body="#2f9448", wing="#278040", mid="#c8c32a", tip="#1f5aa0", tail="#267a3c",
                        face="#d8e2a8", belly="#55a84a", beak="#d9cfb8", iris="#d98a1e"),
        "Sunny": dict(body="#e8b41c", wing="#dfa414", mid="#4aa83e", tip="#1f6f9a", tail="#d99a12",
                      face="#f1ead6", belly="#f0c43a", beak="#3a3230", iris="#3a2410"),
    },
    "Owl": {
        "Barn": dict(body="#c08a4e", wing="#a9763f", mid="#b98a55", tip="#7a5a3c", tail="#b0814c",
                     face="#f3ece0", belly="#efe5d4", beak="#e0cda8", iris="#140c08"),
        "Snowy": dict(body="#e9e8e4", wing="#dcdbd6", mid="#cfcec8", tip="#a9a8a2", tail="#e2e1dc",
                      face="#f8f8f5", belly="#f3f2ee", beak="#35312e", iris="#e8b419"),
        "Tawny": dict(body="#7c5434", wing="#66442a", mid="#8c6640", tip="#46301f", tail="#6e4a2e",
                      face="#c9a67c", belly="#b8966c", beak="#d8c48a", iris="#2a170c"),
    },
}


def _feather(pen, bx, by, ang, length, width, color, rib=True):
    c, s = math.cos(ang), math.sin(ang)

    def P(u, v):
        return bx + c * u * length - s * v * width, by + s * u * length + c * v * width

    outline = [P(0, 0.3), P(0.25, 0.55), P(0.7, 0.45), P(0.95, 0.2), P(1.0, 0),
               P(0.95, -0.2), P(0.7, -0.45), P(0.25, -0.55), P(0, -0.3)]
    pen.poly(outline, mix(color, "#000000", 0.35))
    pen.poly([P(0.04 + (p - 0.04) * 0.96, q * 0.82) for p, q in
              ((0, 0.3), (0.25, 0.55), (0.7, 0.45), (0.95, 0.15), (0.95, -0.15), (0.7, -0.45),
               (0.25, -0.55), (0, -0.3))], color)
    pen.poly([P(0.1, 0.05), P(0.6, 0.34), P(0.9, 0.08), P(0.6, 0.02)], mix(color, "#ffffff", 0.22), 110)
    if rib:
        pen.line([P(0.02, 0), P(0.9, 0)], mix(color, "#ffffff", 0.35), 0.3, 150)


def draw_bird(fr, pet, variant, pose, ph, eyes, mouth):
    c = BIRDS[pet][variant]
    owl = pet == "Owl"
    wave = math.sin(ph * 2 * math.pi)
    flying = pose in ("fly", "flap", "panic", "spread")
    hang = pose == "hang"
    sleep = pose == "sleep"
    ox, oy = (0.0, 0.0)
    if hang:
        oy = 56.0
    bob = wave * 0.6
    tilt_body = -12 if flying else (-72 if owl else -58)
    by = -30 + (bob if not flying else wave * 2.5)
    bcx, bcy = ox - 1, oy + by
    head = (bcx + (19 if flying else (3 if owl else 8)), bcy - (7 if flying else (23 if owl else 22)))
    if pose == "peck":
        head = (bcx + 19, bcy + 4 + wave * 4)
    if sleep:
        head = (bcx + (1 if owl else 5), bcy - (17 if owl else 15))
    if pose == "preen":
        head = (bcx - 2 + wave, bcy - 12)
    hx, hy = head

    def flow(x, y):
        return (-0.45, 0.9) if not flying else (-1.0, 0.15)

    def flight_wing(far):
        a = wave * 0.95 - 0.15
        sx, sy = bcx + 2 - (4 if far else 0), bcy - 6 - (2 if far else 0)

        def draw(p):
            for i in range(10):
                u = i / 9
                ang = math.pi + (0.95 - 1.7 * u) * a - u * 0.55 + 0.25
                px_, py_ = sx - u * 13, sy + u * 2 - math.sin(a) * 3 * (1 - u)
                ang2 = math.atan2(-math.sin(a) * (1.3 - u), -0.55 - u * 0.4)
                col = c["tip"] if i < 5 else c["wing"]
                _feather(p, px_, py_, ang2, 34 - 16 * u if not owl else 30 - 10 * u, 5.6, col)
            for i in range(8):
                u = i / 7
                ang2 = math.atan2(-math.sin(a) * (1.2 - u), -0.6 - u * 0.4)
                _feather(p, sx - u * 12, sy + u * 3, ang2, 17 - 5 * u, 4.8, c["mid"])
            for i in range(6):
                _feather(p, sx + 2 - i * 2.4, sy + i * 0.5,
                         math.atan2(-math.sin(a) * 0.8, -0.8), 9, 3.6, c["body"], False)

        overlay(fr, draw)
        if far:
            fr.rgb[fr.a > 0] *= 0.78

    if flying:
        flight_wing(True)

    def tail(p):
        n, ln = (5, 17) if owl else (5, 42)
        base = (bcx - (6 if owl else 9), bcy + (9 if not flying else 3))
        if flying:
            direction = math.pi + 0.06
        else:
            direction = math.radians(104 if owl else 140)
        for i in range(n):
            u = (i - (n - 1) / 2) / n
            col = c["tail"] if owl or i % 2 == 0 else c["tip"]
            _feather(p, base[0], base[1], direction + u * 0.36, ln * (1 - abs(u) * 0.45), 4.4, col)

    overlay(fr, tail)

    if not flying:                          # feet
        def feet(p):
            top = bcy + 12
            for dx in (-4, 4):
                fx_ = ox + dx + (math.sin(ph * 2 * math.pi + dx) * 3 if pose == "walk" else 0)
                fy_ = oy - 1.6
                p.line([(ox + dx * 0.7, top), (fx_ - 1, fy_ - 4), (fx_, fy_)], "#7a6254", 2.6)
                for tx, ty in ((6.5, 1.2), (3.5, 2.0), (-4.5, 1.2)):
                    p.line([(fx_, fy_), (fx_ + tx * 0.7, fy_ + ty * 0.2), (fx_ + tx, fy_ + ty)],
                           "#6a5246", 1.6)
                    p.line([(fx_ + tx, fy_ + ty), (fx_ + tx + (1.4 if tx > 0 else -1.4), fy_ + ty + 1)],
                           "#1d1512", 0.8)

        overlay(fr, feet)

    rx, ry = (20.0, 15.5) if owl else (20.5, 12.2)
    body = [ball(bcx, bcy, rx, c["body"], ry, tilt_body),
            bone((bcx + 3, bcy - 6), 11.0 if owl else 8.6, (hx - 1, hy + 4), 9.4 if owl else 7.0,
                 c["body"])]
    paint = [("spot", bcx + 8, bcy + 1, 9 if owl else 7, 17, 10 if not flying else 70, c["belly"], 0.7)]
    if owl:
        paint.append(("bars", 4.6, c["tip"], 0.55))
    volume(fr, body, paint=paint, blend=4.0)
    hairs(fr, body, flow, 1.8, 1.7, 31, width=0.45, contrast=0.09)

    def folded_wing(p):
        sx, sy = bcx + 4, bcy - 7
        down = math.radians(100 if owl else 126)
        for i in range(8):                  # flight feathers
            u = i / 7
            _feather(p, sx - 3 - u * 5, sy + 6 + u * 1.5, down - 0.18 + u * 0.3,
                     (21 if owl else 31) - u * 9, 4.0, c["tip"] if i < 5 else c["wing"])
        for row, (count, ln, col) in enumerate(((7, 14, c["mid"]), (6, 10, c["wing"]),
                                                (5, 7, c["body"]))):
            for i in range(count):
                u = i / max(count - 1, 1)
                _feather(p, sx - u * 8 + row * 0.8, sy + u * 5 - row * 1.6 + 2,
                         down - 0.3 + u * 0.5, ln, 3.3, col, False)

    if flying:
        flight_wing(False)
    else:
        overlay(fr, folded_wing)

    hr = 15.5 if owl else 12.0
    skull = [ball(hx, hy, hr, c["body"], hr * 0.94)]
    face_paint = []
    if owl:
        face_paint.append(("spot", hx + 3.6, hy + 1.2, 12.4, 12.6, 0, c["face"], 0.18))
    else:
        face_paint.append(("spot", hx + 3.6, hy + 0.6, 5.8, 6.2, -20, c["face"], 0.25))
    volume(fr, skull, paint=face_paint, blend=3.0)
    hairs(fr, skull, lambda x, y: ((x - hx - 5) / 9, (y - hy) / 9 + 0.1), 1.8, 1.0, 33,
          width=0.35, contrast=0.08)
    shut = "closed" if sleep else eyes

    def face(p):
        if owl:
            p.line([(hx + 3 + 10.4 * math.cos(t / 10), hy + 1 + 10.8 * math.sin(t / 10))
                    for t in range(8, 57)], mix(c["wing"], "#000000", 0.2), 0.9, 200)
            eye(p, hx - 1.8, hy - 1.6, 4.8, c["iris"], "round", shut, "#3a2a1e")
            eye(p, hx + 9.2, hy - 1.6, 4.4, c["iris"], "round", shut, "#3a2a1e")
            p.poly([(hx + 2.4, hy + 0.6), (hx + 5.6, hy + 0.8), (hx + 4.6, hy + 6.4),
                    (hx + 3.0, hy + 4.6)], c["beak"])
            p.line([(hx + 4.0, hy + 1.2), (hx + 4.5, hy + 5.2)], "#ffffff", 0.45, 120)
            return
        gap = mouth * 3.4
        p.poly([(hx + 6.4, hy + 2.6), (hx + 12.4, hy + 4.6 + gap), (hx + 9.4, hy + 7.0 + gap),
                (hx + 5.8, hy + 5.8 + gap * 0.5)], mix(c["beak"], "#201810", 0.72))
        upper = [(hx + 5.8, hy - 5.4), (hx + 10.6, hy - 6.6), (hx + 14.8, hy - 3.6),
                 (hx + 16.4, hy + 1.6), (hx + 15.2, hy + 7.8), (hx + 13.0, hy + 4.0),
                 (hx + 9.6, hy + 2.8), (hx + 6.0, hy + 3.2)]
        p.poly(upper, c["beak"])
        p.poly([upper[4], upper[3], (hx + 13.8, hy + 2.0), upper[5]], "#000000", 85)
        p.line([(hx + 7.2, hy - 4.4), (hx + 11.4, hy - 4.8), (hx + 14.6, hy - 1.4)], "#ffffff", 0.9, 120)
        p.oval(hx + 7.6, hy - 3.2, 0.7, 0.55, "#3a2e28")
        for k in range(4):
            p.line([(hx + 0.4, hy + 1.8 + k * 1.3), (hx + 5.0, hy + 2.3 + k * 1.2)], c["body"], 0.3, 130)
        eye(p, hx + 2.6, hy - 2.4, 4.0, c["iris"], "round", shut, "#2a1c16")

    overlay(fr, face)
    return hx, hy


# ------------------------------------------------------------------ fish
FISH = {
    "Golden": dict(body="#e87a14", belly="#f8c65a", fin="#f49a30", spot=None),
    "Koi": dict(body="#ece6dc", belly="#f8f4ee", fin="#eee2d4", spot="#d8501c"),
    "Pearl": dict(body="#d9cfd8", belly="#f2ecf0", fin="#e6d8e4", spot=None),
    "Ruby": dict(body="#c32c2a", belly="#ee7a5a", fin="#d8483a", spot=None),
}


def draw_fish(fr, variant, ph, eyes, mouth):
    c = FISH[variant]
    w = [math.sin(ph * 2 * math.pi - i * 0.9) for i in range(3)]

    def fins(p):
        tail = [(-13, -2), (-22, -8 + w[1] * 2), (-31, -14 + w[0] * 3), (-38 + w[2], -14 + w[0] * 4),
                (-33, -5 + w[1] * 2), (-28, 0 + w[1]), (-34, 7 + w[1] * 2), (-39 + w[2], 16 + w[0] * 4),
                (-30, 13 + w[0] * 3), (-21, 8 + w[1] * 2), (-13, 2)]
        p.poly(tail, c["fin"], 185)
        for i in range(13):
            u = i / 12
            p.line([(-14, -1.5 + u * 3), (-24 + w[1], -8 + u * 16 + w[1] * 1.5),
                    (-35 + w[2], -13 + u * 28 + w[0] * 3)], mix(c["fin"], "#ffffff", 0.4), 0.35, 150)
        dorsal = [(7, -9), (3, -17 + w[1]), (-4, -21 + w[0] * 1.5), (-10, -15 + w[1]), (-11, -7)]
        p.poly(dorsal, c["fin"], 190)
        for i in range(8):
            x = 6 - i * 2.3
            p.line([(x, -9), (x - 5, -17 + w[1] + i * 0.3)], mix(c["fin"], "#000000", 0.2), 0.3, 120)

    overlay(fr, fins)
    body = [ball(1, 0, 16.5, c["body"], 10.8), bone((-6, 0), 8.6, (-16, 0), 3.0, c["body"])]
    paint = [("spot", 1, 8, 13, 6, 0, c["belly"], 0.8)]
    if c["spot"]:
        paint += [("spot", -3, -5, 7, 5, -10, c["spot"], 0.3), ("spot", 9, -7, 4.4, 3.4, -20, c["spot"], 0.3),
                  ("spot", -12, 1, 4, 3, 0, c["spot"], 0.3)]
    volume(fr, body, paint=paint, blend=4.0, gloss=0.45, cast=0.2)

    def detail(p):
        for row in range(6):                # overlapping scales
            y = -7.4 + row * 2.9
            for i in range(10):
                x = -13 + i * 2.5 + (row % 2) * 1.25
                if ((x - 1) / 13.5) ** 2 + (y / 9.6) ** 2 > 1 or x > 5.6:
                    continue
                arc = [(x + 1.7 * math.cos(a / 5), y + 1.6 * math.sin(a / 5)) for a in range(9, 23)]
                p.line(arc, "#000000", 0.26, 55)
                p.line([(px_ + 0.45, py_) for px_, py_ in arc], "#ffffff", 0.2, 65)
        p.line([(6.4, -7.6), (4.2, -2.5), (4.4, 2), (7.2, 6.8)], mix(c["body"], "#000000", 0.4), 0.6, 170)
        flap = math.sin(ph * 2 * math.pi * 1.0 + 1.0) * 2
        p.poly([(1, 4), (-6, 9 + flap), (-8, 5 + flap), (-3, 2.4)], c["fin"], 190)
        for k in range(4):
            p.line([(0, 4), (-6.5, 5.4 + k * 1.2 + flap)], mix(c["fin"], "#000000", 0.2), 0.25, 130)
        p.poly([(-4, 9.4), (-9, 15 + w[0]), (-12, 9)], c["fin"], 175)
        eye(p, 9.6, -2.8, 4.4, "#2f8fc4", "round", eyes, mix(c["body"], "#000000", 0.45),
            skin=c["body"])
        if mouth:
            p.oval(16.8, 1.8, 1.3, 2.0, "#4a1418")
        else:
            p.line([(14.4, 2.8), (17.4, 1.6)], mix(c["body"], "#000000", 0.5), 0.55)

    overlay(fr, detail)
    return 10.0, -3.0


# ------------------------------------------------------------------ public
def render(pet, variant, pose, ph, eyes, mouth, scale):
    """Return (RGBA image, origin in pixels, head position in pet units)."""
    if pet == "Fish":
        box = (-42, -24, 22, 24)
    elif pose == "hang":
        box = (-52, -30, 52, 100) if pet not in BIRDS else (-56, -10, 46, 70)
    elif pet in BIRDS:
        box = (-66, -96, 46, 8)
    elif pet == "Panda":
        box = (-64, -108, 66, 8)
    else:
        box = (-78, -100, 66, 8)
    fr = Frame(box, scale)
    if pet == "Fish":
        head = draw_fish(fr, variant, ph, eyes, mouth)
    elif pet in BIRDS:
        head = draw_bird(fr, pet, variant, pose, ph, eyes, mouth)
    else:
        head = draw_quad(fr, quad_spec(pet, variant), pose, ph, eyes, mouth)
    img = ImageEnhance.Color(fr.image()).enhance(1.14)
    img = img.resize((img.width // SS, img.height // SS), Image.LANCZOS)
    img = img.filter(ImageFilter.UnsharpMask(radius=0.8, percent=60, threshold=2))
    return img, (-box[0] * scale, -box[1] * scale), head


def portrait(pet, variant, size):
    """Head-and-shoulders crop, used for the logos."""
    if pet == "Fish":
        img, origin, _ = render(pet, variant, "stand", 0.2, "open", 0, 6.0)
        cx, cy, r = origin[0] - 8 * 6, origin[1], 27 * 6
    else:
        scale = 8.0
        pose = "stand" if pet in BIRDS else "sit"
        img, origin, head = render(pet, variant, pose, 0.0, "open", 0, scale)
        dx, dy, r = 2.0, -3.0, 23.0
        if pet in BIRDS:
            dx, dy, r = (3.5, 1.0, 21.0) if pet == "Owl" else (4.0, 1.0, 19.0)
        elif pet == "Panda":
            dx, dy, r = 1.0, -1.0, 25.0
        elif pet == "Rabbit" or variant == "Fennec":
            dx, dy, r = 0.5, -9.0, 30.0
        elif pet == "Dog":
            r = 24.0
        cx = origin[0] + (head[0] + dx) * scale
        cy = origin[1] + (head[1] + dy) * scale
        r *= scale
    crop = img.crop((int(cx - r), int(cy - r), int(cx + r), int(cy + r)))
    return crop.resize((size, size), Image.LANCZOS)
