"""Read only the six-digit tick field in the 2560x1440 CS2 demo HUD."""
import ctypes as c
from ctypes import wintypes as w
import time
from PIL import Image


def grab(hwnd):
    user, gdi = c.windll.user32, c.windll.gdi32
    hwnd = w.HWND(hwnd)
    rect = w.RECT()
    if not user.GetClientRect(hwnd, c.byref(rect)) or (rect.right, rect.bottom) != (2560, 1440):
        raise ValueError("Expected a 2560x1440 CS2 client")
    user.GetDC.restype = gdi.CreateCompatibleDC.restype = gdi.CreateCompatibleBitmap.restype = gdi.SelectObject.restype = c.c_void_p
    screen = w.HDC(user.GetDC(hwnd))
    dc = w.HDC(gdi.CreateCompatibleDC(screen))
    bmp = w.HANDLE(gdi.CreateCompatibleBitmap(screen, 2560, 1440))
    old = w.HANDLE(gdi.SelectObject(dc, bmp))
    try:
        if not user.PrintWindow(hwnd, dc, 3):
            raise OSError("CS2 capture unavailable")
        gdi.SelectObject(dc, old)
        info = (c.c_uint32 * 16)(40, 2560, 1440, 32 * 65536 + 1)
        buf = c.create_string_buffer(2560 * 4 * 17)
        if gdi.GetDIBits(dc, bmp, 26, 17, buf, c.byref(info), 0) != 17:
            raise OSError("Tick strip unavailable")
        return Image.frombytes("RGB", (2560, 17), buf.raw, "raw", "BGRX", 0, -1).crop((759, 0, 831, 17)).convert("L")
    finally:
        gdi.SelectObject(dc, old)
        gdi.DeleteObject(bmp)
        gdi.DeleteDC(dc)
        user.ReleaseDC(hwnd, screen)

import numpy as np


def glyphs(image):
    a = np.asarray(image, dtype=float).reshape(17, 6, 12).transpose(1, 0, 2)
    lo = np.percentile(a, 10, axis=(1, 2), keepdims=True)
    hi = np.percentile(a, 95, axis=(1, 2), keepdims=True)
    if (hi - lo).min() < 30:
        raise ValueError("Low contrast tick display")
    return np.clip((a - lo) / (hi - lo), 0, 1)


def decode(image, templates):
    a = glyphs(image)
    # The time label moves the six digits together by one pixel at 40:00.
    # Never choose each digit's alignment independently.
    readings = set()
    for shift in (0, -1, 1):
        aligned = np.roll(a, shift, axis=2)
        distances = np.square(aligned[:, None] - templates[None]).mean(axis=(2, 3))
        match, second = np.sort(distances, axis=1)[:, :2].T
        if match.max() <= .06 and (second - match).min() >= .008:
            readings.add(int("".join(map(str, distances.argmin(axis=1)))))
    if len(readings) != 1:
        raise ValueError("Ambiguous tick")
    return readings.pop()


def calibrate(samples):
    groups = [[] for _ in range(10)]
    for label, image in samples:
        for digit, glyph in zip(str(label).zfill(6), glyphs(image), strict=True):
            groups[int(digit)].append(glyph)
    if not all(groups):
        raise ValueError("Incomplete calibration")
    return np.array([np.median(group, axis=0) for group in groups])

class HudClock:
    """Require consecutive plausible readings. Never interpolate missing samples."""
    def __init__(self, hwnd, templates, start):
        self.hwnd = hwnd
        self.templates = templates
        self.last = start
        self.when = time.monotonic()

    def read(self, speed):
        deadline = time.monotonic() + .4
        while time.monotonic() < deadline:
            try:
                a = decode(grab(self.hwnd), self.templates)
                b = decode(grab(self.hwnd), self.templates)
            except ValueError:
                time.sleep(.03)
                continue
            now = time.monotonic()
            limit = 64 * speed * (now - self.when + .18)
            if self.last < a <= b and b - self.last <= limit and b - a <= 16 * speed:
                self.when, self.last = now, b
                return b
            time.sleep(.03)
        raise RuntimeError("HUD tick unavailable or playback discontinuity")
