# -*- coding: utf-8 -*-
"""Shakil AI Image Upscaler - glass-effect purple UI, single + batch mode, AI runs on your PC (CPU).

Created by Shakil Ahmed  |  Owner: Shakil Ahmed  |  Brand: Felicity Craft
"""
import json
import os
import queue
import threading
import time
import traceback
import tkinter as tk
from tkinter import filedialog, messagebox

import numpy as np
from PIL import Image, ImageTk

import glass_ui as gu
from smooth import smooth_finish, NAMES as SMOOTH_NAMES
from upscale_engine import load_session, upscale, Cancelled

try:
    import brand_assets
except Exception:  # noqa: BLE001 - the app still works without the brand images
    brand_assets = None

# ---------------- theme / identity ----------------
APP_NAME = 'Shakil AI Image Upscaler'
VERSION = 'v3.0'
OWNER = 'Shakil Ahmed'
BRAND = 'Felicity Craft'
FONT = 'Segoe UI'
W0, H0 = 760, 790            # logical design size; the UI scales itself to the window

TEXT = '#ffffff'
MUTED = '#d4c8f7'
DIM = '#9b8bd0'
LABEL = '#c4b5fd'
SUCCESS = '#86efac'
ERROR = '#fda4af'
DISABLED_TXT = '#8478a8'

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
MODELS = {
    'fast': {'title': 'Fast', 'sub': 'General use  \u2022  quick results',
             'file': os.path.join(BASE_DIR, 'models', 'realesr-general-x4v3.onnx'), 'tile': 512},
    'best': {'title': 'Best Quality', 'sub': 'Maximum detail  \u2022  slower',
             'file': os.path.join(BASE_DIR, 'models', 'RealESRGAN_x4plus.onnx'), 'tile': 256},
}
IMG_EXTS = ('.png', '.jpg', '.jpeg', '.webp', '.bmp', '.tiff')
SCALES = (2, 3, 4)

HEADER_CARD = (28, 16, 732, 90)
BRAND_CARD = (28, 712, 732, 772)
CARDS = {
    'single': [HEADER_CARD, (28, 160, 732, 336), (28, 348, 732, 528), (28, 612, 732, 690), BRAND_CARD],
    'batch': [HEADER_CARD, (28, 160, 732, 316), (28, 328, 732, 508), (28, 588, 732, 700), BRAND_CARD],
}
TABS = ('single', 'batch')


# ---------------- misc ----------------
def save_image(img, path):
    ext = os.path.splitext(path)[1].lower()
    if ext in ('.jpg', '.jpeg'):
        img.convert('RGB').save(path, quality=95)
    elif ext == '.webp':
        img.save(path, quality=95, method=6)
    else:
        img.save(path)


def short(text, n):
    return text if len(text) <= n else '\u2026' + text[-(n - 1):]


def read_build():
    try:
        with open(os.path.join(BASE_DIR, 'local_version.json'), 'r', encoding='utf-8') as f:
            return int(json.load(f).get('version', 1))
    except Exception:  # noqa: BLE001
        return 1


def log_error(where):
    try:
        with open(os.path.join(BASE_DIR, 'error.log'), 'a', encoding='utf-8') as f:
            f.write(f'{time.strftime("%Y-%m-%d %H:%M:%S")}  {where}\n{traceback.format_exc()}\n')
    except OSError:
        pass


def run_batch(files, out_dir, sess, in_name, tile, scale, smooth, cb, cancel_event):
    """Headless batch loop. cb(kind, *args)."""
    total = len(files)
    ok = 0
    for i, src in enumerate(files):
        if cancel_event.is_set():
            cb('cancelled', ok, total)
            return
        name = os.path.basename(src)
        cb('progress', i, total, name)
        try:
            img = Image.open(src)
            img.load()
            result = upscale(img, sess, in_name, scale=scale, tile_size=tile, overlap=16,
                             progress_cb=lambda d, t: cb('tile', i, total, name, d, t),
                             cancel_event=cancel_event)
            if smooth:
                cb('smoothing', i, total, name)
                result = smooth_finish(result, smooth, scale, cancel_event)
            base, ext = os.path.splitext(name)
            if ext.lower() not in ('.png', '.jpg', '.jpeg', '.webp'):
                ext = '.png'
            dst = os.path.join(out_dir, f'{base}_Shakil_{scale}x{ext}')
            save_image(result, dst)
            ok += 1
            cb('file_done', i, total, name, dst)
        except Cancelled:
            cb('cancelled', ok, total)
            return
        except Exception as e:  # noqa: BLE001 - per-file errors are logged, batch continues
            log_error(f'batch file {name}')
            cb('error', i, total, name, str(e))
    cb('finished', ok, total)


# ---------------- clickable regions ----------------
class Hit:
    def __init__(self, tab, box, click, enter=None, leave=None, enabled=None):
        self.tab, self.box = tab, box
        self.click, self.enter, self.leave = click, enter, leave
        self.enabled = enabled or (lambda: True)

    def contains(self, x, y):
        x0, y0, x1, y1 = self.box
        return x0 <= x <= x1 and y0 <= y <= y1


# ---------------- canvas widgets (all state lives in the App dicts, so a resize can rebuild them) ----------
class GlassButton:
    def __init__(self, app, tab, key, x, y, w, h, label, command, kind='primary', size=12):
        self.app, self.key, self.cmd, self.kind = app, key, command, kind
        self.hover = False
        self.pw, self.ph, self.pad = app.p(w), app.p(h), app.p(14)
        px, py = app.X(x), app.Y(y)
        self.item = app.cv.create_image(px - self.pad, py - self.pad, image=self._photo(),
                                        anchor='nw', tags=app.tags(tab))
        self.text = app.txt(tab, x + w / 2, y + h / 2, label, size, True, TEXT, 'center')
        app.hits.append(Hit(tab, (px, py, px + self.pw, py + self.ph), self._click,
                            self._enter, self._leave, lambda: self.enabled))
        app.btn[key] = self
        self._refresh()

    @property
    def enabled(self):
        return self.app.en.get(self.key, True)

    def _photo(self):
        state = 'disabled' if not self.enabled else ('hover' if self.hover else 'normal')
        key = ('btn', self.kind, self.pw, self.ph, state)
        return self.app.photo(key, lambda: gu.make_button(self.pw, self.ph, self.kind, state,
                                                          self.app.p(14), self.pad))

    def _refresh(self):
        self.app.cv.itemconfigure(self.item, image=self._photo())
        self.app.cv.itemconfigure(self.text, fill=TEXT if self.enabled else DISABLED_TXT)

    def _click(self):
        if self.enabled and self.cmd:
            self.cmd()

    def _enter(self):
        self.hover = True
        self._refresh()

    def _leave(self):
        self.hover = False
        self._refresh()


class Segmented:
    """Glass pill with N segments; the selected one glows violet."""

    def __init__(self, app, tab, key, x, y, w, h, labels, size=12, on_change=None):
        self.app, self.key, self.labels, self.on_change = app, key, labels, on_change
        self.pw, self.ph = app.p(w), app.p(h)
        px, py = app.X(x), app.Y(y)
        self.item = app.cv.create_image(px, py, image=self._photo(), anchor='nw', tags=app.tags(tab))
        n = len(labels)
        self.texts = []
        for i, lab in enumerate(labels):
            self.texts.append(app.txt(tab, x + w * (i + 0.5) / n, y + h / 2, lab, size, True, TEXT, 'center'))
            seg = (px + int(self.pw * i / n), py, px + int(self.pw * (i + 1) / n), py + self.ph)
            app.hits.append(Hit(tab, seg, lambda i=i: self.select(i)))
        self._colors()

    @property
    def index(self):
        return self.app.sel[self.key]

    def _photo(self):
        n = len(self.labels)
        key = ('seg', self.pw, self.ph, n, self.index)
        return self.app.photo(key, lambda: gu.make_segmented(self.pw, self.ph, n, self.index, self.ph // 3))

    def _colors(self):
        for i, tid in enumerate(self.texts):
            self.app.cv.itemconfigure(tid, fill=TEXT if i == self.index else MUTED)

    def select(self, i):
        if i == self.index:
            return
        self.app.sel[self.key] = i
        self.app.cv.itemconfigure(self.item, image=self._photo())
        self._colors()
        if self.on_change:
            self.on_change(i)


class Tiles:
    """Row of selectable option tiles (radio behaviour)."""

    def __init__(self, app, tab, key, x, y, w, h, options, gap=12):
        self.app, self.key = app, key
        n = len(options)
        tw = (w - gap * (n - 1)) / n
        self.pw, self.ph, self.pad = app.p(tw), app.p(h), app.p(10)
        self.items = []
        for i, (title, sub) in enumerate(options):
            tx = x + i * (tw + gap)
            px, py = app.X(tx), app.Y(y)
            self.items.append(app.cv.create_image(px - self.pad, py - self.pad,
                                                  image=self._photo(i == self.index), anchor='nw',
                                                  tags=app.tags(tab)))
            app.txt(tab, tx + h * 0.45 + 24, y + h * 0.30, title, 12, True, TEXT, 'w')
            app.txt(tab, tx + h * 0.45 + 24, y + h * 0.69, sub, 9, False, MUTED, 'w')
            app.hits.append(Hit(tab, (px, py, px + self.pw, py + self.ph), lambda i=i: self.select(i)))

    @property
    def index(self):
        return self.app.sel[self.key]

    def _photo(self, selected):
        key = ('tile', self.pw, self.ph, selected)
        return self.app.photo(key, lambda: gu.make_tile(self.pw, self.ph, selected, self.app.p(12), self.pad))

    def select(self, i):
        self.app.sel[self.key] = i
        for k, it in enumerate(self.items):
            self.app.cv.itemconfigure(it, image=self._photo(k == i))


class Bar:
    def __init__(self, app, tab, key, x, y, w, h):
        self.app, self.key = app, key
        self.pw, self.ph = app.p(w), app.p(h)
        self.item = app.cv.create_image(app.X(x), app.Y(y), anchor='nw', tags=app.tags(tab))
        app.bars[key] = self
        self.draw()

    def draw(self):
        step = int(max(0.0, min(1.0, self.app.frac[self.key])) * 200)
        key = ('bar', self.pw, self.ph, step)
        self.app.cv.itemconfigure(self.item, image=self.app.photo(
            key, lambda: gu.make_bar(self.pw, self.ph, step / 200.0)))


class Preview:
    def __init__(self, app, tab, x, y, w, h):
        self.app = app
        self.pw, self.ph = app.p(w), app.p(h)
        self.item = app.cv.create_image(app.X(x), app.Y(y), anchor='nw', tags=app.tags(tab))
        self.hint = app.txt(tab, x + w / 2, y + h / 2, 'Preview', 11, False, DIM, 'center')
        self.photo_ref = None
        app.prev = self
        self.show()

    def show(self):
        base = self.app.pil(('inset', self.pw, self.ph),
                            lambda: gu.make_inset(self.pw, self.ph, self.app.p(12)))
        img = self.app.src_thumb
        if img is None:
            self.photo_ref = ImageTk.PhotoImage(base)
            self.app.cv.itemconfigure(self.hint, text='Preview')
        else:
            comp = base.copy()
            pad = self.app.p(8)
            th = img.convert('RGBA')
            th.thumbnail((self.pw - 2 * pad, self.ph - 2 * pad), Image.LANCZOS)
            mask = np.asarray(gu.rr_mask(th.width, th.height, self.app.p(8)))
            th.putalpha(Image.fromarray(np.minimum(np.asarray(th.getchannel('A')), mask)))
            comp.alpha_composite(th, ((self.pw - th.width) // 2, (self.ph - th.height) // 2))
            self.photo_ref = ImageTk.PhotoImage(comp)
            self.app.cv.itemconfigure(self.hint, text='')
        self.app.cv.itemconfigure(self.item, image=self.photo_ref)


class LogBox:
    def __init__(self, app, tab, x, y, w, h, lines=3):
        self.app, self.lines = app, lines
        pw, ph = app.p(w), app.p(h)
        self.photo_ref = app.photo(('inset', pw, ph), lambda: gu.make_inset(pw, ph, app.p(10)))
        app.cv.create_image(app.X(x), app.Y(y), image=self.photo_ref, anchor='nw', tags=app.tags(tab))
        row = (h - 12) / lines
        self.items = [app.txt(tab, x + 12, y + 6 + row * (i + 0.5), '', 9, False, MUTED, 'w')
                      for i in range(lines)]
        app.logbox = self
        self.draw()

    def draw(self):
        shown = self.app.log[-self.lines:]
        for i, it in enumerate(self.items):
            if i < len(shown):
                t, c = shown[i]
                self.app.cv.itemconfigure(it, text=short(t, 92), fill=c)
            else:
                self.app.cv.itemconfigure(it, text='')


# ---------------- application ----------------
class App(tk.Tk):
    def __init__(self):
        super().__init__()
        self.title(APP_NAME)
        sw, sh = self.winfo_screenwidth(), self.winfo_screenheight()
        s0 = max(0.62, min(1.5, (sh - 120) / H0, (sw - 40) / W0))      # fit the screen automatically
        self.WW, self.WH = int(W0 * s0), int(H0 * s0)
        self.geometry(f'{self.WW}x{self.WH}+{max(0, (sw - self.WW) // 2)}+{max(0, (sh - self.WH) // 2 - 20)}')
        self.minsize(int(W0 * 0.55), int(H0 * 0.55))
        self.configure(bg='#12062a')

        self.logo_img = self.photo_img = None
        if brand_assets:
            try:
                self.logo_img, self.photo_img = brand_assets.logo(), brand_assets.photo()
                self._icon = ImageTk.PhotoImage(gu.make_window_icon(self.logo_img, 64))
                self.iconphoto(True, self._icon)
            except Exception:  # noqa: BLE001
                log_error('brand assets')

        # --- UI state (kept here so the screen can be rebuilt at any size) ---
        self.sel = {'tab': 0, 's_model': 1, 's_scale': 2, 's_smooth': 2,
                    'b_model': 0, 'b_scale': 2, 'b_smooth': 2}
        self.tx = {'s_info': ('No image selected', TEXT),
                   's_sub': ('PNG  \u2022  JPG  \u2022  WEBP  \u2022  BMP  \u2022  TIFF', MUTED),
                   's_status': ('', SUCCESS), 'b_status': ('', SUCCESS),
                   'b_in': ('Not selected', MUTED),
                   'b_out': ('Not selected (default: input folder / upscaled)', MUTED)}
        self.en = {'s_go': True, 's_stop': False, 's_save': False, 'b_go': True, 'b_stop': False}
        self.frac = {'s_bar': 0.0, 'b_bar': 0.0}
        self.log = []
        self.src_path = self.src_img = self.src_thumb = self.result_img = None
        self.result_scale = 4
        self.sessions = {}
        self.job_q = queue.Queue()
        self.working = False
        self.cancel_event = threading.Event()
        self.s_cancel = threading.Event()
        self.batch_in = ''
        self.batch_out = ''
        self.items, self.btn, self.bars = {}, {}, {}
        self.prev = self.logbox = None
        self.hits, self._hover, self._pressed = [], None, None
        self._photos, self._pils, self._scenes = {}, {}, {}
        self._last_geo = None
        self._toast_ids, self._toast_job = (), None
        self._resize_job, self._pending = None, (self.WW, self.WH)
        self.S, self.ox, self.oy = 1.0, 0, 0

        self.cv = tk.Canvas(self, width=self.WW, height=self.WH, highlightthickness=0, bd=0, bg='#12062a')
        self.cv.pack(fill='both', expand=True)
        self.cv.bind('<Motion>', self._on_move)
        self.cv.bind('<Leave>', self._on_leave)
        self.cv.bind('<ButtonPress-1>', self._on_press)
        self.cv.bind('<ButtonRelease-1>', self._on_release)
        self.cv.bind('<Configure>', self._on_configure)
        self.bind('<F11>', self._toggle_fullscreen)
        self.bind('<Escape>', lambda e: self.attributes('-fullscreen', False))

        self.build()
        self.after(150, self.poll_queue)

    # ---------- geometry helpers ----------
    @property
    def tab(self):
        return TABS[self.sel['tab']]

    def p(self, v):
        return int(round(v * self.S))

    def X(self, v):
        return int(round(v * self.S)) + self.ox

    def Y(self, v):
        return int(round(v * self.S)) + self.oy

    @staticmethod
    def tags(tab):
        return (f'tab_{tab}',) if tab else ()

    def pil(self, key, builder):
        if key not in self._pils:
            self._pils[key] = builder()
        return self._pils[key]

    def photo(self, key, builder):
        if key not in self._photos:
            self._photos[key] = ImageTk.PhotoImage(self.pil(key, builder))
        return self._photos[key]

    def txt(self, tab, x, y, s, size=10, bold=False, color=TEXT, anchor='nw', width=None):
        font = (FONT, max(7, int(round(size * self.S))), 'bold' if bold else 'normal')
        kw = {'width': self.p(width)} if width else {}
        return self.cv.create_text(self.X(x), self.Y(y), text=s, fill=color, font=font,
                                   anchor=anchor, tags=self.tags(tab), **kw)

    def ntxt(self, tab, key, x, y, size=10, bold=False, anchor='nw', width=None):
        text, color = self.tx[key]
        self.items[key] = self.txt(tab, x, y, text, size, bold, color, anchor, width)

    def settxt(self, key, text, color=None):
        old = self.tx[key]
        self.tx[key] = (text, color or old[1])
        if key in self.items:
            self.cv.itemconfigure(self.items[key], text=text, fill=self.tx[key][1])

    def setbar(self, key, frac):
        self.frac[key] = frac
        if key in self.bars:
            self.bars[key].draw()

    def enable(self, key, on):
        self.en[key] = bool(on)
        b = self.btn.get(key)
        if b:
            if not on:
                b.hover = False
            b._refresh()

    def section(self, tab, x, y, text):
        self.txt(tab, x, y, text, 9, True, LABEL)

    # ---------- (re)build the whole screen for the current window size ----------
    def build(self):
        s = max(0.5, min(self.WW / W0, self.WH / H0, 1.6))
        geo = (self.WW, self.WH)
        if geo != self._last_geo:                      # new size -> old pictures are no longer needed
            self._photos.clear()
            self._pils.clear()
            self._scenes.clear()
            self._last_geo = geo
        self.S = s
        self.ox = (self.WW - int(W0 * s)) // 2
        self.oy = (self.WH - int(H0 * s)) // 2
        self.cv.delete('all')
        self.hits, self._hover = [], None
        self.items, self.btn, self.bars = {}, {}, {}
        self.prev = self.logbox = None
        self._toast_ids = ()
        self.bg_item = self.cv.create_image(0, 0, image=self.scene(self.tab), anchor='nw')
        self._build_header()
        self._build_tabbar()
        self._build_single()
        self._build_batch()
        self._build_brand()
        self.show_tab(self.tab)

    def scene(self, tab):
        key = (tab, self.WW, self.WH)
        if key not in self._scenes:
            boxes = [(self.X(b[0]), self.Y(b[1]), self.X(b[2]), self.Y(b[3])) for b in CARDS[tab]]
            self._scenes[key] = ImageTk.PhotoImage(gu.make_scene(self.WW, self.WH, boxes, self.p(18)))
        return self._scenes[key]

    def _on_configure(self, e):
        if e.widget is not self.cv:
            return
        self._pending = (e.width, e.height)
        if self._resize_job:
            self.after_cancel(self._resize_job)
        self._resize_job = self.after(220, self._apply_resize)

    def _apply_resize(self):
        self._resize_job = None
        w, h = self._pending
        if (w, h) == (self.WW, self.WH) or w < 300 or h < 300:
            return
        self.WW, self.WH = w, h
        try:
            self.build()
        except Exception:  # noqa: BLE001
            log_error('resize rebuild')

    def _toggle_fit(self):
        """Header 'Fit' button: fill the screen, press again to go back to the normal size."""
        try:
            self.state('normal' if self.state() == 'zoomed' else 'zoomed')
        except tk.TclError:
            try:
                self.attributes('-zoomed', not self.attributes('-zoomed'))
            except tk.TclError:
                pass

    def _toggle_fullscreen(self, _e=None):
        self.attributes('-fullscreen', not bool(self.attributes('-fullscreen')))

    # ---------- mouse routing ----------
    def _hit_at(self, x, y):
        for h in reversed(self.hits):
            if (h.tab is None or h.tab == self.tab) and h.contains(x, y) and h.enabled():
                return h
        return None

    def _set_hover(self, hit):
        if hit is self._hover:
            return
        if self._hover and self._hover.leave:
            self._hover.leave()
        self._hover = hit
        if hit and hit.enter:
            hit.enter()
        self.cv.configure(cursor='hand2' if hit else '')

    def _on_move(self, e):
        self._set_hover(self._hit_at(e.x, e.y))

    def _on_leave(self, _e):
        self._set_hover(None)

    def _on_press(self, e):
        self._pressed = self._hit_at(e.x, e.y)

    def _on_release(self, e):
        hit, self._pressed = self._pressed, None
        if hit and hit is self._hit_at(e.x, e.y):
            hit.click()

    # ---------- toast (auto-hiding notice; never needs an OK click) ----------
    def toast(self, msg, kind='ok', ms=3500):
        self._hide_toast()
        w, h, pad = self.p(640), self.p(40), 14
        cx = self.X(W0 / 2)
        top = self.Y(33)
        img = self.photo(('toast', w, h, kind), lambda: gu.make_toast(w, h, kind))
        a = self.cv.create_image(cx - w // 2 - pad, top - pad, image=img, anchor='nw', tags='toast')
        font = (FONT, max(8, int(round(11 * self.S))), 'bold')
        b = self.cv.create_text(cx, top + h // 2, text=short(msg, 78), fill=TEXT, font=font, tags='toast')
        self._toast_ids = (a, b)
        self._toast_job = self.after(ms, self._hide_toast)

    def _hide_toast(self):
        if self._toast_job:
            self.after_cancel(self._toast_job)
            self._toast_job = None
        self.cv.delete('toast')
        self._toast_ids = ()

    # ---------- common chrome ----------
    def _build_header(self):
        if self.logo_img is not None:
            size, pad = self.p(48), self.p(10)
            tile = self.photo(('logo', size), lambda: gu.make_logo_tile(self.logo_img, size, self.p(12), pad))
            self.cv.create_image(self.X(40) - pad, self.Y(29) - pad, image=tile, anchor='nw')
        self.txt(None, 100, 38, APP_NAME, 19, True, TEXT, 'w')
        self.txt(None, 100, 66, 'Enlarge images with real AI detail \u2014 runs on your PC, private',
                 10, False, MUTED, 'w')
        pw, ph = self.p(118), self.p(28)
        pill = self.photo(('pill', pw, ph), lambda: gu.make_pill(pw, ph, gu.ORCHID))
        self.cv.create_image(self.X(530), self.Y(38), image=pill, anchor='nw')
        self.txt(None, 530 + 59, 52, 'ON-DEVICE AI', 9, True, '#f5d0fe', 'center')
        # Fit-to-screen button: maximise / restore (the layout rescales itself to the window)
        GlassButton(self, None, 'fit', 656, 36, 60, 32, 'Fit', self._toggle_fit, 'glass', 10)

    def _build_tabbar(self):
        Segmented(self, None, 'tab', 28, 102, 704, 42,
                  ['\U0001F5BC  Single Image', '\U0001F4C2  Batch Folder'], 11,
                  lambda i: self.show_tab(TABS[i]))

    def _build_brand(self):
        """Bottom brand bar on every screen: owner photo, 'Created by', 'Owner', logo."""
        if self.photo_img is not None:
            size, pad = self.p(44), self.p(8)
            av = self.photo(('avatar', size), lambda: gu.make_avatar(self.photo_img, size, pad))
            self.cv.create_image(self.X(50) - pad, self.Y(720) - pad, image=av, anchor='nw')
        self.txt(None, 108, 733, f'Created by  {OWNER}', 11, True, TEXT, 'w')
        self.txt(None, 108, 754, f'Owner: {OWNER}   \u2022   Brand: {BRAND}', 9, False, LABEL, 'w')
        self.txt(None, 664, 742, f'{VERSION}  \u2022  build {read_build()}', 9, False, DIM, 'e')
        if self.logo_img is not None:
            size, pad = self.p(44), self.p(8)
            tile = self.photo(('logo', size), lambda: gu.make_logo_tile(self.logo_img, size, self.p(11), pad))
            self.cv.create_image(self.X(682) - pad, self.Y(720) - pad, image=tile, anchor='nw')

    def show_tab(self, name):
        self.sel['tab'] = TABS.index(name)
        self.cv.itemconfigure(self.bg_item, image=self.scene(name))
        for t in TABS:
            self.cv.itemconfigure(f'tab_{t}', state='normal' if t == name else 'hidden')
        self.cv.tag_lower(self.bg_item)
        self._set_hover(None)

    def _settings_block(self, tab, pre, y):
        self.section(tab, 52, y, 'MODEL')
        Tiles(self, tab, f'{pre}_model', 52, y + 20, 656, 58, [(m['title'], m['sub']) for m in MODELS.values()])
        self.section(tab, 52, y + 94, 'SCALE')
        Segmented(self, tab, f'{pre}_scale', 52, y + 114, 270, 36, ['2x', '3x', '4x'], 12)
        self.section(tab, 352, y + 94, 'SMOOTH FINISH')
        self.txt(tab, 462, y + 95, 'removes grain & blotchy noise', 8, False, DIM)
        Segmented(self, tab, f'{pre}_smooth', 352, y + 114, 356, 36, SMOOTH_NAMES, 11)

    # ---------- single image tab ----------
    def _build_single(self):
        t = 'single'
        self.section(t, 52, 178, 'IMAGE')
        GlassButton(self, t, 'pick_img', 52, 202, 200, 42, '\U0001F4C1  Choose Image', self.pick_image, 'glass', 11)
        self.ntxt(t, 's_info', 52, 262, 11, True, 'nw', 420)
        self.ntxt(t, 's_sub', 52, 286, 9, False, 'nw', 420)
        Preview(self, t, 500, 186, 208, 134)
        self._settings_block(t, 's', 364)
        GlassButton(self, t, 's_go', 28, 542, 344, 54, '\u2728  Upscale Image', self.start_single, 'primary', 13)
        GlassButton(self, t, 's_stop', 380, 542, 170, 54, '\u23F9  Stop', self.stop_single, 'glass', 12)
        GlassButton(self, t, 's_save', 558, 542, 174, 54, '\U0001F4BE  Save', self.save_single, 'glass', 12)
        Bar(self, t, 's_bar', 52, 636, 656, 14)
        self.ntxt(t, 's_status', 380, 668, 10, False, 'center', 650)

    def pick_image(self):
        p = filedialog.askopenfilename(title='Choose an image',
            filetypes=[('Image', '*.png *.jpg *.jpeg *.webp *.bmp *.tiff'), ('All files', '*.*')])
        if not p:
            return
        try:
            img = Image.open(p)
            img.load()
        except Exception as e:  # noqa: BLE001
            self.toast(f'Could not open the image: {e}', 'error')
            return
        self.src_path, self.src_img, self.result_img = p, img, None
        self.src_thumb = img.copy()
        self.src_thumb.thumbnail((600, 600), Image.LANCZOS)
        self.enable('s_save', False)
        w, h = img.size
        self.settxt('s_info', short(os.path.basename(p), 36), TEXT)
        self.settxt('s_sub', f'{w} \u00D7 {h} px', MUTED)
        self.setbar('s_bar', 0)
        self.settxt('s_status', '', SUCCESS)
        if self.prev:
            self.prev.show()

    @staticmethod
    def _model_key(index):
        return list(MODELS.keys())[index]

    def _get_session(self, key):
        if key not in self.sessions:
            self.sessions[key] = load_session(MODELS[key]['file'])
        return self.sessions[key]

    def start_single(self):
        if self.working:
            return
        if self.src_img is None:
            self.toast('Please choose an image first.', 'warn')
            return
        key = self._model_key(self.sel['s_model'])
        if not os.path.exists(MODELS[key]['file']):
            self.toast('Model file not found. Please check that the models folder is intact.', 'error')
            return
        scale = SCALES[self.sel['s_scale']]
        smooth = self.sel['s_smooth']
        w, h = self.src_img.size
        if w * scale > 12000 or h * scale > 12000:
            if not messagebox.askyesno('Large output',
                    f'The output will be {w*scale}\u00D7{h*scale} px \u2014 this may take a long time.\nContinue?'):
                return
        self.working = True
        self.s_cancel.clear()
        self.enable('s_go', False)
        self.enable('s_stop', True)
        self.enable('s_save', False)
        self.setbar('s_bar', 0)
        threading.Thread(target=self._single_worker, args=(key, scale, smooth), daemon=True).start()

    def stop_single(self):
        self.s_cancel.set()
        self.settxt('s_status', 'Stopping...', MUTED)

    def _single_worker(self, key, scale, smooth):
        q = self.job_q
        try:
            q.put(('s_status', 'Loading model... (the first run takes a little longer)'))
            img = self.src_img.copy()
            sess, in_name, _engine = self._get_session(key)
            q.put(('s_status', 'AI upscaling in progress...'))
            result = upscale(img, sess, in_name, scale=scale, tile_size=MODELS[key]['tile'], overlap=16,
                             progress_cb=lambda d, t: q.put(('s_prog', d / t, f'tile {d}/{t}')),
                             cancel_event=self.s_cancel)
            if smooth:
                q.put(('s_status', 'Smooth finish: cleaning grain and blotchy noise...'))
                result = smooth_finish(result, smooth, scale, self.s_cancel)
            q.put(('s_done', result, scale))
        except Cancelled:
            q.put(('s_cancelled',))
        except Exception as e:  # noqa: BLE001
            log_error('single upscale')
            q.put(('s_error', str(e)))

    def save_single(self):
        if self.result_img is None:
            return
        base = os.path.splitext(os.path.basename(self.src_path))[0]
        p = filedialog.asksaveasfilename(title='Save upscaled image',
            initialfile=f'{base}_Shakil_{self.result_scale}x.png', defaultextension='.png',
            filetypes=[('PNG', '*.png'), ('JPEG', '*.jpg'), ('WebP', '*.webp')])
        if not p:
            return
        try:
            save_image(self.result_img, p)
            self.settxt('s_status', short(f'\U0001F4BE Saved: {p}', 80), SUCCESS)
            self.toast(f'\u2705  Saved: {os.path.basename(p)}', 'ok')          # no OK button to click
        except Exception as e:  # noqa: BLE001
            log_error('save')
            self.toast(f'Could not save the image: {e}', 'error')

    # ---------- batch tab ----------
    def _build_batch(self):
        t = 'batch'
        self.section(t, 52, 178, 'FOLDERS')
        GlassButton(self, t, 'pick_in', 52, 198, 210, 42, '\U0001F4C2  Input Folder', self.pick_in, 'glass', 11)
        self.ntxt(t, 'b_in', 278, 219, 9, False, 'w', 430)
        GlassButton(self, t, 'pick_out', 52, 254, 210, 42, '\U0001F4C2  Output Folder', self.pick_out, 'glass', 11)
        self.ntxt(t, 'b_out', 278, 275, 9, False, 'w', 430)
        self._settings_block(t, 'b', 344)
        GlassButton(self, t, 'b_go', 28, 522, 484, 52, '\u25B6  Upscale All', self.start_batch, 'primary', 13)
        GlassButton(self, t, 'b_stop', 528, 522, 204, 52, '\u23F9  Stop', self.stop_batch, 'glass', 12)
        Bar(self, t, 'b_bar', 52, 606, 656, 14)
        self.ntxt(t, 'b_status', 380, 636, 10, False, 'center', 650)
        LogBox(self, t, 52, 648, 656, 44, 3)

    def pick_in(self):
        d = filedialog.askdirectory(title='Choose the image folder')
        if d:
            self.batch_in = d
            n = len([f for f in os.listdir(d) if f.lower().endswith(IMG_EXTS)])
            self.settxt('b_in', f'{short(d, 60)}   \u2022   {n} image(s) found', TEXT)

    def pick_out(self):
        d = filedialog.askdirectory(title='Choose the output folder')
        if d:
            self.batch_out = d
            self.settxt('b_out', short(d, 70), TEXT)

    def start_batch(self):
        if self.working:
            return
        if not self.batch_in or not os.path.isdir(self.batch_in):
            self.toast('Please choose an input folder.', 'warn')
            return
        if not self.batch_out:
            self.batch_out = os.path.join(self.batch_in, 'upscaled')
        try:
            os.makedirs(self.batch_out, exist_ok=True)
        except OSError as e:
            self.toast(f'Cannot use the output folder: {e}', 'error')
            return
        self.settxt('b_out', short(self.batch_out, 70), TEXT)
        files = sorted(os.path.join(self.batch_in, f) for f in os.listdir(self.batch_in)
                       if f.lower().endswith(IMG_EXTS) and os.path.isfile(os.path.join(self.batch_in, f)))
        if not files:
            self.toast('No images were found in this folder.', 'warn')
            return
        key = self._model_key(self.sel['b_model'])
        if not os.path.exists(MODELS[key]['file']):
            self.toast('Model file not found.', 'error')
            return
        self.working = True
        self.cancel_event.clear()
        self.enable('b_go', False)
        self.enable('b_stop', True)
        self.setbar('b_bar', 0)
        self.log = []
        if self.logbox:
            self.logbox.draw()
        threading.Thread(target=self._batch_worker,
                         args=(files, key, SCALES[self.sel['b_scale']], self.sel['b_smooth']),
                         daemon=True).start()

    def stop_batch(self):
        self.cancel_event.set()
        self.settxt('b_status', 'Stopping...', MUTED)

    def _batch_worker(self, files, key, scale, smooth):
        q = self.job_q
        try:
            q.put(('b_status', 'Loading model...'))

            def cb(kind, *a):
                q.put(('b_' + kind,) + a)

            sess, in_name, _engine = self._get_session(key)
            run_batch(files, self.batch_out, sess, in_name, MODELS[key]['tile'], scale, smooth,
                      cb, self.cancel_event)
        except Cancelled:
            q.put(('b_cancelled', 0, len(files)))
        except Exception as e:  # noqa: BLE001
            log_error('batch')
            q.put(('b_fatal', str(e)))

    # ---------- queue pump ----------
    def poll_queue(self):
        try:
            while True:
                try:
                    self._handle(self.job_q.get_nowait())
                except queue.Empty:
                    break
                except Exception:  # noqa: BLE001 - never let one bad message stop the pump
                    log_error('handle message')
        finally:
            self.after(150, self.poll_queue)

    def _logline(self, text, color):
        self.log = (self.log + [(text, color)])[-50:]
        if self.logbox:
            self.logbox.draw()

    def _handle(self, msg):
        k = msg[0]
        if k == 's_status':
            self.settxt('s_status', msg[1], MUTED)
        elif k == 's_prog':
            self.setbar('s_bar', msg[1] * 0.92)                       # last 8% = smooth finish
            self.settxt('s_status', f'AI upscaling in progress... {msg[2]}  ({int(msg[1] * 100)}%)', MUTED)
        elif k == 's_done':
            _, result, scale = msg
            self.result_img, self.result_scale = result, scale
            self.working = False
            self.enable('s_go', True)
            self.enable('s_stop', False)
            self.enable('s_save', True)
            self.setbar('s_bar', 1)
            w, h = result.size
            self.settxt('s_status', f'\u2705 Done!  Output: {w}\u00D7{h} px ({scale}x AI)  \u2014  press Save', SUCCESS)
            self.toast('\u2705  Upscale finished \u2014 press Save', 'ok')
        elif k == 's_cancelled':
            self.working = False
            self.enable('s_go', True)
            self.enable('s_stop', False)
            self.settxt('s_status', '\u23F9 Stopped', MUTED)
        elif k == 's_error':
            self.working = False
            self.enable('s_go', True)
            self.enable('s_stop', False)
            self.settxt('s_status', 'Upscale failed', ERROR)
            self.toast(f'Upscale failed: {msg[1]}', 'error', 6000)
        elif k == 'b_status':
            self.settxt('b_status', msg[1], MUTED)
        elif k == 'b_progress':
            _, i, total, name = msg
            self.setbar('b_bar', i / total)
            self.settxt('b_status', f'{i + 1}/{total} \u2014 {short(name, 50)}', MUTED)
        elif k == 'b_tile':
            _, i, total, name, d, t = msg
            self.setbar('b_bar', (i + 0.92 * d / t) / total)
            self.settxt('b_status', f'{i + 1}/{total} \u2014 {short(name, 40)} (tile {d}/{t})', MUTED)
        elif k == 'b_smoothing':
            _, i, total, name = msg
            self.settxt('b_status', f'{i + 1}/{total} \u2014 {short(name, 40)} (smooth finish...)', MUTED)
        elif k == 'b_file_done':
            self._logline(f'\u2705 {msg[3]}', SUCCESS)
        elif k == 'b_error':
            _, i, total, name, err = msg
            self._logline(f'\u274C {name}: {err[:60]}', ERROR)
        elif k == 'b_fatal':
            self.working = False
            self.enable('b_go', True)
            self.enable('b_stop', False)
            self.settxt('b_status', 'Batch failed', ERROR)
            self.toast(f'Batch failed: {msg[1]}', 'error', 6000)
        elif k == 'b_cancelled':
            _, ok, total = msg
            self.working = False
            self.enable('b_go', True)
            self.enable('b_stop', False)
            self.settxt('b_status', f'\u23F9 Stopped \u2014 {ok}/{total} completed', MUTED)
        elif k == 'b_finished':
            _, ok, total = msg
            self.working = False
            self.enable('b_go', True)
            self.enable('b_stop', False)
            self.setbar('b_bar', 1)
            self.settxt('b_status', f'\u2705 Done!  {ok}/{total} images \u2192 {short(self.batch_out, 50)}', SUCCESS)
            self.toast(f'\u2705  Batch finished: {ok}/{total} images', 'ok', 5000)


if __name__ == '__main__':
    App().mainloop()
