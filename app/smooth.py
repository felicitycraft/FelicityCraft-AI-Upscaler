# -*- coding: utf-8 -*-
"""Smooth Finish for Shakil AI Image Upscaler (NumPy + Pillow only).

AI upscalers can turn grain, JPEG blocks and colour speckles into grainy or blotchy ("dirty")
patches. This module cleans that up while keeping real edges sharp:

  * Colour blotches: chroma (Cb/Cr) is smoothed much harder than brightness, so colour
    speckles disappear but fine detail stays in the luma channel.
  * Grain / mush: luma is smoothed with an edge-preserving guided filter, so flat areas
    become smooth while edges stay crisp.

Works on big images by processing horizontal bands, so memory stays small.
"""
import numpy as np
from PIL import Image

# level -> (luma radius, luma eps, luma blend, chroma radius, chroma eps)
LEVELS = {
    0: None,                                   # Off
    1: (2, 0.0006, 0.55, 4, 0.004),            # Light
    2: (3, 0.0016, 0.80, 6, 0.010),            # Medium
    3: (4, 0.0040, 0.92, 8, 0.020),            # Strong
}
NAMES = ['Off', 'Light', 'Medium', 'Strong']
BAND = 384


def _box(a, r):
    """Mean over a (2r+1)x(2r+1) window, edge-replicated. a: HxW."""
    k = 2 * r + 1
    p = np.pad(a, ((r, r), (r, r)), mode='edge')
    c = np.cumsum(p, axis=0, dtype=np.float64)
    c = np.concatenate([np.zeros((1, c.shape[1])), c], axis=0)
    s = c[k:] - c[:-k]
    c = np.cumsum(s, axis=1)
    c = np.concatenate([np.zeros((c.shape[0], 1)), c], axis=1)
    s = c[:, k:] - c[:, :-k]
    return (s / float(k * k)).astype(np.float32)


class _Guide:
    """Guided filter with a fixed guide image (so its statistics are computed once per radius)."""

    def __init__(self, guide, r):
        self.g, self.r = guide, r
        self.mean_g = _box(guide, r)
        self.var_g = _box(guide * guide, r) - self.mean_g * self.mean_g

    def apply(self, p, eps):
        r, g = self.r, self.g
        mean_p = _box(p, r)
        cov = _box(g * p, r) - self.mean_g * mean_p
        a = cov / (self.var_g + eps)
        b = mean_p - a * self.mean_g
        return _box(a, r) * g + _box(b, r)


def _rgb_to_ycc(rgb):
    r, g, b = rgb[..., 0], rgb[..., 1], rgb[..., 2]
    y = 0.299 * r + 0.587 * g + 0.114 * b
    cb = (b - y) * 0.564
    cr = (r - y) * 0.713
    return y, cb, cr


def _ycc_to_rgb(y, cb, cr):
    r = y + cr / 0.713
    b = y + cb / 0.564
    g = (y - 0.299 * r - 0.114 * b) / 0.587
    return np.stack([r, g, b], axis=-1)


def _band(rgb01, level, f):
    ry, ey, blend, rc, ec = LEVELS[level]
    ry, rc = max(1, int(round(ry * f))), max(2, int(round(rc * f)))
    y, cb, cr = _rgb_to_ycc(rgb01)
    # colour: strong, guided by brightness edges (no colour bleeding across edges)
    gc = _Guide(y, rc)
    cb2, cr2 = gc.apply(cb, ec), gc.apply(cr, ec)
    # brightness: edge-preserving smoothing, blended with the original to keep some texture
    gy = _Guide(y, ry)
    y2 = y * (1 - blend) + gy.apply(y, ey) * blend
    return np.clip(_ycc_to_rgb(y2, cb2, cr2), 0.0, 1.0)


def smooth_finish(img, level, scale=2, cancel_event=None):
    """img: PIL image (RGB or RGBA). level: 0 Off, 1 Light, 2 Medium, 3 Strong.
    scale: how much the image was enlarged (bigger enlargement -> bigger grain -> bigger radius)."""
    if not level or LEVELS.get(level) is None:
        return img
    alpha = img.getchannel('A') if img.mode == 'RGBA' else None
    arr = np.asarray(img.convert('RGB'))
    h, w = arr.shape[:2]
    f = max(1.0, scale / 2.0)
    halo = int(2 * LEVELS[level][3] * f) + 4
    out = np.empty_like(arr)
    for y0 in range(0, h, BAND):
        if cancel_event is not None and cancel_event.is_set():
            from upscale_engine import Cancelled
            raise Cancelled()
        y1 = min(h, y0 + BAND)
        a0, a1 = max(0, y0 - halo), min(h, y1 + halo)
        band = arr[a0:a1].astype(np.float32) / 255.0
        res = _band(band, level, f)
        out[y0:y1] = (res[y0 - a0:y1 - a0] * 255.0 + 0.5).astype(np.uint8)
    result = Image.fromarray(out)
    if alpha is not None:
        result = result.convert('RGBA')
        result.putalpha(alpha)
    return result
