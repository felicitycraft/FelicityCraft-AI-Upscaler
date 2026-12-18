# -*- coding: utf-8 -*-
"""Glass-effect (glassmorphism) image helpers for Shakil AI Image Upscaler.

Pure Pillow + NumPy. Every function returns a PIL image; nothing here needs Tk.
Colours are a purple family: violet, indigo, fuchsia, orchid and lavender.
"""
import numpy as np
from PIL import Image, ImageDraw, ImageFilter

# ---------------- purple palette ----------------
BG_TOP = '#0c031c'
BG_BOT = '#2b0d5e'
VIOLET = '#8b5cf6'
VIOLET_DEEP = '#6d28d9'
VIOLET_LIGHT = '#a78bfa'
INDIGO = '#6366f1'
FUCHSIA = '#c026d3'
ORCHID = '#e879f9'
LAVENDER = '#c4b5fd'
SMOKE = '#10052a'


def hx(h):
    h = h.lstrip('#')
    return tuple(int(h[i:i + 2], 16) for i in (0, 2, 4))


# ---------------- low-level helpers ----------------
def vgrad(w, h, c1, c2):
    t = np.linspace(0, 1, max(h, 1), dtype=np.float32)[:, None, None]
    a = np.array(hx(c1), np.float32)
    b = np.array(hx(c2), np.float32)
    return np.repeat(a * (1 - t) + b * t, max(w, 1), axis=1)


def hgrad(w, h, c1, c2):
    t = np.linspace(0, 1, max(w, 1), dtype=np.float32)[None, :, None]
    a = np.array(hx(c1), np.float32)
    b = np.array(hx(c2), np.float32)
    return np.repeat(a * (1 - t) + b * t, max(h, 1), axis=0)


def diag_alpha(w, h, a1, a2):
    yy, xx = np.mgrid[0:h, 0:w].astype(np.float32)
    t = (xx / max(w - 1, 1) + yy / max(h - 1, 1)) / 2
    return a1 * (1 - t) + a2 * t


def rr_mask(w, h, r, ss=4):
    m = Image.new('L', (w * ss, h * ss), 0)
    ImageDraw.Draw(m).rounded_rectangle([0, 0, w * ss - 1, h * ss - 1],
                                        radius=max(r, 0) * ss, fill=255)
    return m.resize((w, h), Image.LANCZOS)


def ring_mask(w, h, r, thick=1.4, ss=4):
    big = Image.new('L', (w * ss, h * ss), 0)
    d = ImageDraw.Draw(big)
    d.rounded_rectangle([0, 0, w * ss - 1, h * ss - 1], radius=max(r, 0) * ss, fill=255)
    t = max(1, int(thick * ss))
    d.rounded_rectangle([t, t, w * ss - 1 - t, h * ss - 1 - t],
                        radius=max(r * ss - t, 0), fill=0)
    return big.resize((w, h), Image.LANCZOS)


def ring_img(w, h, r, a1=0.55, a2=0.12, color=(255, 255, 255), thick=1.4):
    m = np.asarray(ring_mask(w, h, r, thick), np.float32) / 255.0
    a = m * diag_alpha(w, h, a1, a2)
    out = np.zeros((h, w, 4), np.uint8)
    out[..., :3] = color
    out[..., 3] = np.clip(a * 255, 0, 255).astype(np.uint8)
    return Image.fromarray(out, 'RGBA')


def _rgba(arr_rgb, alpha_mask):
    """arr_rgb: HxWx3 float, alpha_mask: HxW float 0..1 -> RGBA image."""
    h, w = alpha_mask.shape
    out = np.zeros((h, w, 4), np.uint8)
    out[..., :3] = np.clip(arr_rgb, 0, 255).astype(np.uint8)
    out[..., 3] = np.clip(alpha_mask * 255, 0, 255).astype(np.uint8)
    return Image.fromarray(out, 'RGBA')


def _mask01(img):
    return np.asarray(img, np.float32) / 255.0


def _gloss(rgb, h, strength=0.26, span=0.6):
    """Brighten the upper part of an RGB array to fake a glass reflection."""
    y = np.arange(h, dtype=np.float32)[:, None, None]
    a = strength * np.clip(1 - y / max(h * span, 1), 0, 1)
    return rgb * (1 - a) + 255.0 * a


def _layer(size, img, pos):
    lay = Image.new('RGBA', size, (0, 0, 0, 0))
    lay.paste(img, pos)
    return lay


# ---------------- scene (background + frosted cards) ----------------
def _sphere(img, cx, cy, r, c1, c2):
    d = int(r * 2)
    if d < 2:
        return
    grad = hgrad(d, d, c1, c2) * 0.5 + vgrad(d, d, c1, c2) * 0.5
    ss = 3
    m = Image.new('L', (d * ss, d * ss), 0)
    ImageDraw.Draw(m).ellipse([0, 0, d * ss - 1, d * ss - 1], fill=255)
    m = m.resize((d, d), Image.LANCZOS)
    sp = Image.fromarray(np.clip(grad, 0, 255).astype(np.uint8), 'RGB')
    img.paste(sp, (int(cx - r), int(cy - r)), m)


def make_base(W, H):
    """Deep purple gradient + soft colour glows + crisp spheres (blurred later by the glass)."""
    yy, xx = np.mgrid[0:H, 0:W].astype(np.float32)
    t = (yy / H * 0.75 + xx / W * 0.25)[..., None]
    arr = np.array(hx(BG_TOP), np.float32) * (1 - t) + np.array(hx(BG_BOT), np.float32) * t
    base = Image.fromarray(arr.astype(np.uint8), 'RGB')

    # soft glows rendered at quarter resolution for speed
    gw, gh = max(W // 4, 1), max(H // 4, 1)
    glow = Image.new('RGBA', (gw, gh), (0, 0, 0, 0))
    d = ImageDraw.Draw(glow)
    for fx, fy, fr, col, a in (
        (0.90, 0.08, 0.34, '#a21caf', 175),
        (0.04, 0.46, 0.32, '#6d28d9', 170),
        (0.72, 0.96, 0.38, '#7c3aed', 150),
        (0.22, 0.02, 0.24, '#4f46e5', 120),
    ):
        r = fr * gw
        c = hx(col)
        d.ellipse([fx * gw - r, fy * gh - r, fx * gw + r, fy * gh + r], fill=c + (a,))
    glow = glow.filter(ImageFilter.GaussianBlur(max(gw * 0.07, 2)))
    glow = glow.resize((W, H), Image.BICUBIC)
    base = Image.alpha_composite(base.convert('RGBA'), glow).convert('RGB')

    # crisp spheres: the frosted cards blur them where they overlap
    for fx, fy, fr, c1, c2 in (
        (0.93, 0.10, 0.105, ORCHID, VIOLET_DEEP),
        (0.05, 0.60, 0.095, VIOLET_LIGHT, '#4c1d95'),
        (0.82, 0.90, 0.115, '#c084fc', '#5b21b6'),
        (0.40, 0.50, 0.060, '#f0abfc', '#9333ea'),
        (0.10, 0.06, 0.050, '#818cf8', '#4338ca'),
    ):
        _sphere(base, fx * W, fy * H, fr * W, c1, c2)
    return base


def glass_panel(base, box, r=20):
    """Draw one frosted-glass card (shadow, blur, tint, gloss, bevel border) onto `base` (RGB)."""
    x0, y0, x1, y1 = box
    w, h = x1 - x0, y1 - y0
    pad = max(int(r * 2.2), 24)
    sh = Image.new('RGBA', (w + 2 * pad, h + 2 * pad), (0, 0, 0, 0))
    ImageDraw.Draw(sh).rounded_rectangle([pad, pad + int(r * 0.5), pad + w, pad + h + int(r * 0.5)],
                                         radius=r, fill=(6, 0, 24, 150))
    sh = sh.filter(ImageFilter.GaussianBlur(r * 0.9))
    base.paste(sh, (x0 - pad, y0 - pad), sh)

    crop = base.crop((x0, y0, x1, y1)).filter(ImageFilter.GaussianBlur(max(r * 0.8, 8)))
    arr = np.asarray(crop, np.float32)
    t = np.linspace(0, 1, h, dtype=np.float32)[:, None, None]
    white = 0.15 * (1 - t) + 0.05 * t
    smoke = 0.22
    arr = arr * (1 - smoke) + np.array(hx(SMOKE), np.float32) * smoke
    arr = arr * (1 - white) + np.array((238, 228, 255), np.float32) * white
    glass = Image.fromarray(np.clip(arr, 0, 255).astype(np.uint8), 'RGB')
    base.paste(glass, (x0, y0), rr_mask(w, h, r))
    ring = ring_img(w, h, r, 0.60, 0.10)
    base.paste(ring, (x0, y0), ring)


def make_scene(W, H, boxes, radius):
    base = make_base(W, H)
    for b in boxes:
        glass_panel(base, b, radius)
    return base


# ---------------- widgets ----------------
def make_button(w, h, kind, state, r, pad):
    """kind: 'primary' (violet gradient, glow) or 'glass'. state: normal/hover/disabled."""
    size = (w + 2 * pad, h + 2 * pad)
    img = Image.new('RGBA', size, (0, 0, 0, 0))
    mask = _mask01(rr_mask(w, h, r))
    if kind == 'primary' and state != 'disabled':
        gl = Image.new('RGBA', size, (0, 0, 0, 0))
        ga = 160 if state == 'hover' else 100
        ImageDraw.Draw(gl).rounded_rectangle(
            [pad, pad + pad // 3, pad + w, pad + h + pad // 3], radius=r, fill=(124, 58, 237, ga))
        gl = gl.filter(ImageFilter.GaussianBlur(pad * 0.55))
        img = Image.alpha_composite(img, gl)
        top, bot = (VIOLET_LIGHT, '#7c3aed') if state == 'hover' else (VIOLET, VIOLET_DEEP)
        rgb = _gloss(vgrad(w, h, top, bot), h, 0.28)
        body = _rgba(rgb, mask)
        img = Image.alpha_composite(img, _layer(size, body, (pad, pad)))
        img = Image.alpha_composite(img, _layer(size, ring_img(w, h, r, 0.65, 0.20), (pad, pad)))
    else:
        a = {'normal': 0.13, 'hover': 0.23, 'disabled': 0.05}[state]
        rgb = _gloss(np.full((h, w, 3), 255.0, np.float32), h, 0.0)
        y = np.linspace(0, 1, h, dtype=np.float32)[:, None]
        alpha = mask * (a * (1.3 - 0.6 * y))
        body = _rgba(rgb, alpha)
        img = Image.alpha_composite(img, _layer(size, body, (pad, pad)))
        ra, rb = (0.20, 0.06) if state == 'disabled' else (0.50, 0.14)
        img = Image.alpha_composite(img, _layer(size, ring_img(w, h, r, ra, rb), (pad, pad)))
    return img


def make_segmented(w, h, n, sel, r):
    """Glass trough with n equal segments and a violet pill under segment `sel`."""
    img = Image.new('RGBA', (w, h), (0, 0, 0, 0))
    mask = _mask01(rr_mask(w, h, r))
    trough = _rgba(np.broadcast_to(np.array(hx(SMOKE), np.float32), (h, w, 3)), mask * 0.45)
    img = Image.alpha_composite(img, trough)
    img = Image.alpha_composite(img, ring_img(w, h, r, 0.38, 0.10))
    inset = max(3, h // 12)
    sx0 = int(sel * w / n) + inset
    sx1 = int((sel + 1) * w / n) - inset
    sw, sh = sx1 - sx0, h - 2 * inset
    rr = max(r - inset, 2)
    rgb = _gloss(vgrad(sw, sh, VIOLET, VIOLET_DEEP), sh, 0.30)
    pill = _rgba(rgb, _mask01(rr_mask(sw, sh, rr)))
    img = Image.alpha_composite(img, _layer((w, h), pill, (sx0, inset)))
    img = Image.alpha_composite(img, _layer((w, h), ring_img(sw, sh, rr, 0.65, 0.22), (sx0, inset)))
    return img


def _circle(size, cx, cy, rad, fill=None, outline=None, width=2, ss=4):
    lay = Image.new('RGBA', (size[0] * ss, size[1] * ss), (0, 0, 0, 0))
    d = ImageDraw.Draw(lay)
    box = [(cx - rad) * ss, (cy - rad) * ss, (cx + rad) * ss, (cy + rad) * ss]
    d.ellipse(box, fill=fill, outline=outline, width=int(width * ss))
    return lay.resize(size, Image.LANCZOS)


def make_tile(w, h, selected, r, pad):
    """Selectable option tile with a radio dot on the left."""
    size = (w + 2 * pad, h + 2 * pad)
    img = Image.new('RGBA', size, (0, 0, 0, 0))
    mask = _mask01(rr_mask(w, h, r))
    cy = pad + h / 2
    cx = pad + h * 0.45
    rad = h * 0.17
    if selected:
        gl = Image.new('RGBA', size, (0, 0, 0, 0))
        ImageDraw.Draw(gl).rounded_rectangle([pad, pad + pad // 4, pad + w, pad + h + pad // 4],
                                             radius=r, fill=(139, 92, 246, 85))
        img = Image.alpha_composite(img, gl.filter(ImageFilter.GaussianBlur(pad * 0.5)))
        rgb = vgrad(w, h, VIOLET, '#5b21b6')
        img = Image.alpha_composite(img, _layer(size, _rgba(rgb, mask * 0.50), (pad, pad)))
        img = Image.alpha_composite(
            img, _layer(size, ring_img(w, h, r, 0.95, 0.55, hx(LAVENDER), 1.8), (pad, pad)))
        img = Image.alpha_composite(img, _circle(size, cx, cy, rad, fill=(255, 255, 255, 255)))
        img = Image.alpha_composite(img, _circle(size, cx, cy, rad * 0.5, fill=hx(VIOLET_DEEP) + (255,)))
    else:
        img = Image.alpha_composite(img, _layer(size, _rgba(np.full((h, w, 3), 255.0), mask * 0.07), (pad, pad)))
        img = Image.alpha_composite(img, _layer(size, ring_img(w, h, r, 0.30, 0.08), (pad, pad)))
        img = Image.alpha_composite(img, _circle(size, cx, cy, rad, outline=(255, 255, 255, 120), width=1.6))
    return img


def make_bar(w, h, frac):
    """Progress bar: dark glass trough with a violet->orchid fill."""
    img = Image.new('RGBA', (w, h), (0, 0, 0, 0))
    r = h // 2
    mask = _mask01(rr_mask(w, h, r))
    trough = _rgba(np.broadcast_to(np.array((10, 4, 30), np.float32), (h, w, 3)), mask * 0.60)
    img = Image.alpha_composite(img, trough)
    frac = max(0.0, min(1.0, frac))
    if frac > 0:
        fw = max(h, int(w * frac))
        rgb = _gloss(hgrad(fw, h, VIOLET, ORCHID), h, 0.25, 0.7)
        fill = _rgba(rgb, _mask01(rr_mask(fw, h, r)))
        img = Image.alpha_composite(img, _layer((w, h), fill, (0, 0)))
    img = Image.alpha_composite(img, ring_img(w, h, r, 0.28, 0.08))
    return img


def make_inset(w, h, r):
    """Dark inset glass well (preview box, log box)."""
    img = Image.new('RGBA', (w, h), (0, 0, 0, 0))
    mask = _mask01(rr_mask(w, h, r))
    body = _rgba(np.broadcast_to(np.array((8, 3, 25), np.float32), (h, w, 3)), mask * 0.55)
    img = Image.alpha_composite(img, body)
    return Image.alpha_composite(img, ring_img(w, h, r, 0.25, 0.07))


def make_pill(w, h, color):
    img = Image.new('RGBA', (w, h), (0, 0, 0, 0))
    mask = _mask01(rr_mask(w, h, h // 2))
    c = np.broadcast_to(np.array(hx(color), np.float32), (h, w, 3))
    img = Image.alpha_composite(img, _rgba(c, mask * 0.22))
    return Image.alpha_composite(img, ring_img(w, h, h // 2, 0.85, 0.45, hx(color)))


def make_logo(size, pad):
    """Glowing violet->orchid disc used as the Shakil logo mark."""
    tot = (size + 2 * pad, size + 2 * pad)
    img = Image.new('RGBA', tot, (0, 0, 0, 0))
    gl = _circle(tot, tot[0] / 2, tot[1] / 2 + pad * 0.2, size / 2, fill=(217, 70, 239, 130))
    img = Image.alpha_composite(img, gl.filter(ImageFilter.GaussianBlur(pad * 0.6)))
    grad = (hgrad(size, size, VIOLET, ORCHID) + vgrad(size, size, VIOLET_DEEP, FUCHSIA)) / 2
    disc = _rgba(grad, _mask01(rr_mask(size, size, size // 2)))
    img = Image.alpha_composite(img, _layer(tot, disc, (pad, pad)))
    img = Image.alpha_composite(img, _layer(tot, ring_img(size, size, size // 2, 0.8, 0.25), (pad, pad)))
    return img


def make_window_icon(logo, size=64):
    """Window / taskbar icon from the brand logo."""
    return logo.convert('RGB').resize((size, size), Image.LANCZOS).convert('RGBA')


# ---------------- brand widgets ----------------
def make_avatar(photo, size, pad):
    """Round photo with a glowing violet ring."""
    tot = (size + 2 * pad, size + 2 * pad)
    img = Image.new('RGBA', tot, (0, 0, 0, 0))
    gl = _circle(tot, tot[0] / 2, tot[1] / 2, size / 2, fill=(167, 139, 250, 150))
    img = Image.alpha_composite(img, gl.filter(ImageFilter.GaussianBlur(pad * 0.5)))
    ph = photo.convert('RGB').resize((size, size), Image.LANCZOS)
    layer = Image.new('RGBA', tot, (0, 0, 0, 0))
    layer.paste(ph.convert('RGBA'), (pad, pad), rr_mask(size, size, size // 2))
    img = Image.alpha_composite(img, layer)
    return Image.alpha_composite(img, _layer(tot, ring_img(size, size, size // 2, 0.95, 0.6, hx(LAVENDER), 2.0),
                                             (pad, pad)))


def make_logo_tile(logo, size, r, pad):
    """The brand logo on a light rounded tile (the logo has dark purple parts, so it needs a light plate)."""
    tot = (size + 2 * pad, size + 2 * pad)
    img = Image.new('RGBA', tot, (0, 0, 0, 0))
    sh = Image.new('RGBA', tot, (0, 0, 0, 0))
    ImageDraw.Draw(sh).rounded_rectangle([pad, pad + pad // 3, pad + size, pad + size + pad // 3],
                                         radius=r, fill=(124, 58, 237, 120))
    img = Image.alpha_composite(img, sh.filter(ImageFilter.GaussianBlur(pad * 0.5)))
    lg = logo.convert('RGB').resize((size, size), Image.LANCZOS).convert('RGBA')
    layer = Image.new('RGBA', tot, (0, 0, 0, 0))
    layer.paste(lg, (pad, pad), rr_mask(size, size, r))
    img = Image.alpha_composite(img, layer)
    return Image.alpha_composite(img, _layer(tot, ring_img(size, size, r, 0.9, 0.5, hx(LAVENDER), 1.6), (pad, pad)))


def make_toast(w, h, kind='ok'):
    """Auto-hiding notification banner (replaces blocking OK pop-ups)."""
    pad = 14
    tot = (w + 2 * pad, h + 2 * pad)
    img = Image.new('RGBA', tot, (0, 0, 0, 0))
    top, bot, glow = {'ok': ('#7c3aed', '#4c1d95', (139, 92, 246, 150)),
                      'warn': ('#a855f7', '#6b21a8', (192, 132, 252, 140)),
                      'error': ('#be185d', '#6b0f3a', (244, 63, 94, 140))}[kind]
    gl = Image.new('RGBA', tot, (0, 0, 0, 0))
    ImageDraw.Draw(gl).rounded_rectangle([pad, pad + 4, pad + w, pad + h + 4], radius=h // 2, fill=glow)
    img = Image.alpha_composite(img, gl.filter(ImageFilter.GaussianBlur(pad * 0.55)))
    rgb = _gloss(vgrad(w, h, top, bot), h, 0.22)
    img = Image.alpha_composite(img, _layer(tot, _rgba(rgb, _mask01(rr_mask(w, h, h // 2)) * 0.96), (pad, pad)))
    return Image.alpha_composite(img, _layer(tot, ring_img(w, h, h // 2, 0.7, 0.25), (pad, pad)))
