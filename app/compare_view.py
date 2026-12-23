# -*- coding: utf-8 -*-
"""Synchronised Before/After viewing maths for Felicity Craft Upscaler (Pillow only, no Tk).

Both images show the SAME region of the picture. The view is described by three numbers that
do not depend on the image size or the window size:

    mult  zoom multiplier relative to "fit in view"  (1.0 = whole picture visible)
    cx,cy centre of the view as a fraction of the picture (0..1)

so zooming or moving one side moves the other side by exactly the same amount.
"""
from PIL import Image

MAX_ZOOM_PIXELS = 8.0        # at most 800 % of the upscaled picture's real pixels
BG = (14, 6, 32)


def fit_k(size, vw, vh):
    """Screen pixels per picture pixel when the whole picture just fits the view."""
    w, h = size
    return min(vw / float(w), vh / float(h))


def max_mult(size, vw, vh):
    return max(8.0, MAX_ZOOM_PIXELS / fit_k(size, vw, vh))


def clamp(mult, cx, cy, size, vw, vh):
    mult = max(1.0, min(float(mult), max_mult(size, vw, vh)))
    if mult <= 1.0005:
        return 1.0, 0.5, 0.5
    return mult, min(1.0, max(0.0, cx)), min(1.0, max(0.0, cy))


def units(size, vw, vh, mult):
    """Screen pixels per 1.0 of picture width / height (same for Before and After)."""
    k = fit_k(size, vw, vh) * mult
    return k * size[0], k * size[1]


def zoom_at(state, size, vw, vh, factor, rx=0.0, ry=0.0):
    """New (mult, cx, cy) after zooming by `factor` keeping the point at offset (rx, ry) screen
    pixels from the view centre fixed."""
    mult, cx, cy = state
    ux, uy = units(size, vw, vh, mult)
    nx, ny = cx + rx / ux, cy + ry / uy                     # picture point under the cursor
    new_mult = max(1.0, min(mult * factor, max_mult(size, vw, vh)))
    ux2, uy2 = units(size, vw, vh, new_mult)
    return clamp(new_mult, nx - rx / ux2, ny - ry / uy2, size, vw, vh)


def pan(state, size, vw, vh, dx, dy):
    mult, cx, cy = state
    ux, uy = units(size, vw, vh, mult)
    return clamp(mult, cx - dx / ux, cy - dy / uy, size, vw, vh)


def actual_pixels_mult(size, vw, vh):
    """Multiplier that shows the picture at 100 % (one screen pixel per picture pixel)."""
    return max(1.0, 1.0 / fit_k(size, vw, vh))


def render(img, vw, vh, mult, cx, cy, draft=False):
    """Return an RGBA image (vw x vh) showing `img` at the given view; empty areas are transparent."""
    w, h = img.size
    out = Image.new('RGBA', (vw, vh), (0, 0, 0, 0))
    k = fit_k((w, h), vw, vh) * mult
    l = cx * w - vw / (2.0 * k)
    t = cy * h - vh / (2.0 * k)
    r, b = l + vw / k, t + vh / k
    il, it, ir, ib = max(0.0, l), max(0.0, t), min(float(w), r), min(float(h), b)
    if ir - il < 1e-3 or ib - it < 1e-3:
        return out
    x0, y0 = int(round((il - l) * k)), int(round((it - t) * k))
    x1, y1 = int(round((ir - l) * k)), int(round((ib - t) * k))
    dw, dh = max(1, x1 - x0), max(1, y1 - y0)
    src = img if img.mode in ('RGB', 'RGBA') else img.convert('RGBA')
    if k > 1.0:
        resample, gap = Image.NEAREST, None                      # magnified: show the real pixels
    else:
        resample, gap = (Image.BILINEAR if draft else Image.LANCZOS), 2.0
    piece = src.resize((dw, dh), resample, box=(il, it, ir, ib), reducing_gap=gap)
    out.paste(piece.convert('RGBA'), (x0, y0))
    return out
