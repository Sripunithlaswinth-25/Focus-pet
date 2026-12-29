"""Shows rendered pets on the desktop.

FrameCache renders animation frames on a background thread and keeps them.
SpriteWindow is a per-pixel transparent window, so fur has soft edges.
"""
import collections
import ctypes
import math
import threading
import traceback
from ctypes import wintypes

from PIL import Image

import realistic


class FrameCache:
    def __init__(self, limit=260, on_error=None):
        self.frames = collections.OrderedDict()
        self.limit = limit
        self.wanted = collections.OrderedDict()
        self.later = collections.deque()
        self.lock = threading.Lock()
        self.wake = threading.Event()
        self.on_error = on_error
        self.failed = set()
        threading.Thread(target=self._work, daemon=True).start()

    @staticmethod
    def make(key):
        pet, variant, pose, idx, count, eyes, mouth, scale = key
        img, origin, head = realistic.render(pet, variant, pose, idx / count, eyes, mouth, scale)
        box = img.getbbox() or (0, 0, 1, 1)
        return img.crop(box), (origin[0] - box[0], origin[1] - box[1]), head

    def _store(self, key, frame):
        with self.lock:
            self.frames[key] = frame
            while len(self.frames) > self.limit:
                self.frames.popitem(last=False)

    def get(self, key, fallback=None):
        """The frame for key, or `fallback` while it is still being drawn."""
        with self.lock:
            frame = self.frames.get(key)
            if frame is not None:
                self.frames.move_to_end(key)
                return frame
            if fallback is not None:
                self.wanted[key] = True
                while len(self.wanted) > 8:          # drop stale requests
                    self.wanted.popitem(last=False)
                self.wake.set()
                return fallback
        frame = self.make(key)                       # nothing to show yet: draw now
        self._store(key, frame)
        return frame

    def prewarm(self, keys):
        with self.lock:
            self.later = collections.deque(keys)
        self.wake.set()

    def _work(self):
        while True:
            with self.lock:
                if self.wanted:
                    key = self.wanted.popitem()[0]   # newest first
                elif self.later:
                    key = self.later.popleft()
                else:
                    key = None
                    self.wake.clear()
                have = key in self.frames or key in self.failed
            if key is None:
                self.wake.wait()
                continue
            if have:
                continue
            try:
                self._store(key, self.make(key))
            except Exception:
                self.failed.add(key)
                if self.on_error:
                    self.on_error(traceback.format_exc())


def transform(img, origin, matrix, scale):
    """Place a frame using the app's pet-space matrix (a, b, c, d, x, y).

    Returns the image to show and the canvas position of its top-left corner."""
    a, b, c, d, e, f = matrix
    a, b, c, d = a / scale, b / scale, c / scale, d / scale      # frame pixels -> screen
    ox, oy = origin
    w, h = img.size
    if abs(b) < 1e-3 and abs(c) < 1e-3 and abs(abs(a) - 1) < 1e-3 and abs(d - 1) < 1e-3:
        if a > 0:
            return img, e - ox, f - oy
        return img.transpose(Image.Transpose.FLIP_LEFT_RIGHT), e - (w - ox), f - oy
    xs, ys = [], []
    for u, v in ((0, 0), (w, 0), (0, h), (w, h)):
        xs.append(a * (u - ox) + b * (v - oy) + e)
        ys.append(c * (u - ox) + d * (v - oy) + f)
    left, top = math.floor(min(xs)), math.floor(min(ys))
    size = (max(1, math.ceil(max(xs)) - left), max(1, math.ceil(max(ys)) - top))
    det = a * d - b * c
    if abs(det) < 1e-6:
        det = 1e-6
    ia, ib, ic, idd = d / det, -b / det, -c / det, a / det       # screen -> frame pixels
    dx, dy = left - e, top - f
    data = (ia, ib, ia * dx + ib * dy + ox, ic, idd, ic * dx + idd * dy + oy)
    out = img.convert("RGBa").transform(size, Image.Transform.AFFINE, data,
                                        Image.Resampling.BILINEAR)
    return out.convert("RGBA"), left, top


class _BITMAPINFO(ctypes.Structure):
    _fields_ = [("size", wintypes.DWORD), ("width", wintypes.LONG), ("height", wintypes.LONG),
                ("planes", wintypes.WORD), ("bits", wintypes.WORD), ("rest", wintypes.DWORD * 8)]


class _BLEND(ctypes.Structure):
    _fields_ = [("op", ctypes.c_byte), ("flags", ctypes.c_byte), ("alpha", ctypes.c_ubyte),
                ("format", ctypes.c_byte)]


def _api():
    u, g = ctypes.WinDLL("user32"), ctypes.WinDLL("gdi32")
    u.GetParent.restype = wintypes.HWND
    u.GetParent.argtypes = (wintypes.HWND,)
    u.GetDC.restype = wintypes.HDC
    u.GetDC.argtypes = (wintypes.HWND,)
    u.ReleaseDC.argtypes = (wintypes.HWND, wintypes.HDC)
    u.GetWindowLongW.argtypes = (wintypes.HWND, ctypes.c_int)
    u.SetWindowLongW.argtypes = (wintypes.HWND, ctypes.c_int, wintypes.LONG)
    u.UpdateLayeredWindow.argtypes = (wintypes.HWND, wintypes.HDC, ctypes.c_void_p, ctypes.c_void_p,
                                      wintypes.HDC, ctypes.c_void_p, wintypes.DWORD,
                                      ctypes.c_void_p, wintypes.DWORD)
    u.WindowFromPoint.restype = wintypes.HWND
    u.WindowFromPoint.argtypes = (wintypes.POINT,)
    u.GetAncestor.restype = wintypes.HWND
    u.GetAncestor.argtypes = (wintypes.HWND, wintypes.UINT)
    g.CreateCompatibleDC.restype = wintypes.HDC
    g.CreateCompatibleDC.argtypes = (wintypes.HDC,)
    g.CreateDIBSection.restype = wintypes.HBITMAP
    g.CreateDIBSection.argtypes = (wintypes.HDC, ctypes.c_void_p, wintypes.UINT,
                                   ctypes.POINTER(ctypes.c_void_p), wintypes.HANDLE, wintypes.DWORD)
    g.SelectObject.restype = wintypes.HGDIOBJ
    g.SelectObject.argtypes = (wintypes.HDC, wintypes.HGDIOBJ)
    g.DeleteObject.argtypes = (wintypes.HGDIOBJ,)
    g.DeleteDC.argtypes = (wintypes.HDC,)
    return u, g


class SpriteWindow:
    def __init__(self, root):
        import tkinter as tk
        self.u, self.g = _api()
        self.win = tk.Toplevel(root)
        self.win.overrideredirect(True)
        self.win.geometry("10x10+-100+-100")
        self.win.attributes("-topmost", True)
        self.win.update_idletasks()
        self.hwnd = self.u.GetParent(self.win.winfo_id())
        ex = self.u.GetWindowLongW(self.hwnd, -20)
        # layered, no taskbar button, never steals the keyboard focus
        self.u.SetWindowLongW(self.hwnd, -20, ex | 0x00080000 | 0x00000080 | 0x08000000)
        self.shown = True
        self.last = None

    def show(self, img, x, y):
        """Put an RGBA image at screen position (x, y)."""
        if not self.shown:
            self.win.deiconify()
            self.shown = True
        x, y = int(round(x)), int(round(y))
        stamp = (id(img), x, y)
        if stamp == self.last:
            return
        w, h = img.size
        data = img.convert("RGBa").tobytes("raw", "BGRa")
        u, g = self.u, self.g
        screen = u.GetDC(None)
        mem = g.CreateCompatibleDC(screen)
        info = _BITMAPINFO(40, w, -h, 1, 32)
        bits = ctypes.c_void_p()
        bmp = g.CreateDIBSection(screen, ctypes.byref(info), 0, ctypes.byref(bits), None, 0)
        try:
            if bmp:
                ctypes.memmove(bits, data, len(data))
                old = g.SelectObject(mem, bmp)
                pos, size, src = wintypes.POINT(x, y), wintypes.SIZE(w, h), wintypes.POINT(0, 0)
                blend = _BLEND(0, 0, 255, 1)
                if u.UpdateLayeredWindow(self.hwnd, screen, ctypes.byref(pos), ctypes.byref(size),
                                         mem, ctypes.byref(src), 0, ctypes.byref(blend), 2):
                    self.last = stamp
                    self.img = img
                g.SelectObject(mem, old)
        finally:
            if bmp:
                g.DeleteObject(bmp)
            g.DeleteDC(mem)
            u.ReleaseDC(None, screen)

    def hide(self):
        if self.shown:
            self.win.withdraw()
            self.shown = False
            self.last = None

    def raise_(self):
        if self.shown:
            self.win.attributes("-topmost", True)
            self.win.lift()

    def under(self, x, y):
        """Is the pet itself (not its transparent surroundings) under this screen point?"""
        if not self.shown:
            return False
        hwnd = self.u.WindowFromPoint(wintypes.POINT(int(x), int(y)))
        return bool(hwnd) and self.u.GetAncestor(hwnd, 2) == self.hwnd
