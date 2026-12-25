# -*- coding: utf-8 -*-
"""Felicity Craft Upscaler - glass-effect purple UI, login, Before/After preview, AI runs on your PC (CPU).

Created by Shakil Ahmed  |  Owner: Shakil Ahmed  |  Brand: Felicity Craft
"""
import json
import os
import queue
import subprocess
import threading
import time
import traceback
import tkinter as tk
from tkinter import filedialog, messagebox

from PIL import Image, ImageTk

import auth
import firebase_auth as fba
import session_store
import compare_view as cvw
import glass_ui as gu
from smooth import smooth_finish, NAMES as SMOOTH_NAMES
from upscale_engine import load_session, upscale, Cancelled

try:
    import brand_assets
except Exception:  # noqa: BLE001 - the app still works without the brand images
    brand_assets = None

# ---------------- theme / identity ----------------
APP_NAME = 'Felicity Craft Upscaler'
VERSION = 'v4.1'
OWNER = 'Shakil Ahmed'
BRAND = 'Felicity Craft'
FONT = 'Segoe UI'
W0, H0 = 1120, 800           # smallest logical layout; the UI scales and stretches to any window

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
TABS = ('single', 'batch')
OUT_TAG = 'FelicityCraft'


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


def run_batch(files, out_dir, sess, in_name, tile, scale, smooth, cb, cancel_event, holder=None):
    """Headless batch loop. cb(kind, *args). holder (dict) keeps only the latest Before/After pair."""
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
            dst = os.path.join(out_dir, f'{base}_{OUT_TAG}_{scale}x{ext}')
            save_image(result, dst)
            ok += 1
            if holder is not None:
                holder['pair'] = (name, img, result, scale)
                cb('preview')
            cb('file_done', i, total, name, dst)
        except Cancelled:
            cb('cancelled', ok, total)
            return
        except Exception as e:  # noqa: BLE001 - per-file errors are logged, batch continues
            log_error(f'batch file {name}')
            cb('error', i, total, name, str(e))
    cb('finished', ok, total)


def ensure_shortcut():
    """Windows, once per folder: put a 'Felicity Craft Upscaler' shortcut on the Desktop and remove the
    'downloaded from the internet' mark from the start files, so Windows stops showing the security popup."""
    if os.name != 'nt':
        return
    flag = os.path.join(session_store.DIR, 'shortcut.json')
    try:
        with open(flag, 'r', encoding='utf-8') as f:
            if json.load(f).get('dir') == BASE_DIR:
                return
    except Exception:  # noqa: BLE001
        pass
    try:
        ico = os.path.join(BASE_DIR, 'app_icon.ico')
        if brand_assets and not os.path.exists(ico):
            brand_assets.logo().convert('RGBA').resize((256, 256), Image.LANCZOS).save(
                ico, format='ICO', sizes=[(256, 256), (128, 128), (64, 64), (48, 48), (32, 32), (16, 16)])
        script = (
            "$ErrorActionPreference='SilentlyContinue';"
            "Get-ChildItem -LiteralPath $env:FC_DIR -File | Unblock-File;"
            "Get-ChildItem -LiteralPath (Join-Path $env:FC_DIR '_admin') -File | Unblock-File;"
            "$ErrorActionPreference='Stop';"
            "$ws=New-Object -ComObject WScript.Shell;"
            "$lnk=$ws.CreateShortcut((Join-Path ([Environment]::GetFolderPath('Desktop')) 'Felicity Craft Upscaler.lnk'));"
            "$lnk.TargetPath=$env:ComSpec;"
            "$lnk.Arguments='/c \"'+$env:FC_BAT+'\"';"
            "$lnk.WorkingDirectory=$env:FC_DIR;"
            "$lnk.WindowStyle=7;"
            "$lnk.IconLocation=$env:FC_ICO;"
            "$lnk.Description='Felicity Craft Upscaler';"
            "$lnk.Save()")
        env = dict(os.environ, FC_DIR=BASE_DIR, FC_BAT=os.path.join(BASE_DIR, 'START.bat'), FC_ICO=ico)
        r = subprocess.run(['powershell.exe', '-NoProfile', '-ExecutionPolicy', 'Bypass', '-Command', script],
                           env=env, creationflags=0x08000000, capture_output=True, timeout=40)
        if r.returncode == 0:
            os.makedirs(session_store.DIR, exist_ok=True)
            with open(flag, 'w', encoding='utf-8') as f:
                json.dump({'dir': BASE_DIR}, f)
    except Exception:  # noqa: BLE001 - a missing shortcut must never stop the app
        log_error('shortcut')


# ---------------- clickable regions & canvas widgets (all state lives in the App dicts so a resize can rebuild them) ----------------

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

    def __init__(self, app, tab, key, x, y, w, h, options, gap=8, vertical=True):
        self.app, self.key = app, key
        n = len(options)
        tw = w if vertical else (w - gap * (n - 1)) / n
        self.pw, self.ph, self.pad = app.p(tw), app.p(h), app.p(10)
        self.items = []
        for i, (title, sub) in enumerate(options):
            tx = x if vertical else x + i * (tw + gap)
            ty = y + i * (h + gap) if vertical else y
            px, py = app.X(tx), app.Y(ty)
            self.items.append(app.cv.create_image(px - self.pad, py - self.pad,
                                                  image=self._photo(i == self.index), anchor='nw',
                                                  tags=app.tags(tab)))
            app.txt(tab, tx + h * 0.45 + 24, ty + h * 0.31, title, 11, True, TEXT, 'w')
            app.txt(tab, tx + h * 0.45 + 24, ty + h * 0.70, sub, 9, False, MUTED, 'w')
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


class Viewer:
    """Right-hand panel: Before and After side by side. Zoom and move happen on both together."""

    PAD, GAP = 16, 12

    def __init__(self, app, box):
        self.app = app
        self.dragging = False
        self._last = (0, 0)
        self._job = None
        self._t = 0.0
        self.photos = {}
        x0, y0, x1, y1 = box
        vw = (x1 - x0 - 2 * self.PAD - self.GAP) / 2.0
        vh = (y1 - 46) - (y0 + 50)
        xs = (x0 + self.PAD, x0 + self.PAD + vw + self.GAP)
        vy = y0 + 50
        self.pvw, self.pvh = max(40, app.p(vw)), max(40, app.p(vh))
        blank = app.photo(('blank',), lambda: Image.new('RGBA', (1, 1), (0, 0, 0, 0)))

        app.txt(None, x0 + self.PAD, y0 + 17, 'PREVIEW', 9, True, LABEL, 'w')
        app.txt(None, x0 + self.PAD + 66, y0 + 17, 'Before vs After  \u2022  zoom and move together',
                8.5, False, DIM, 'w')
        R = x1 - self.PAD
        by = y0 + 6
        GlassButton(app, None, 'z_100', R - 44, by, 44, 28, '1:1', lambda: self.actual(), 'glass', 9)
        GlassButton(app, None, 'z_fit', R - 94, by, 44, 28, 'Fit', lambda: self.fit(), 'glass', 9)
        GlassButton(app, None, 'z_in', R - 134, by, 34, 28, '+', lambda: self.zoom(1.5), 'glass', 13)
        self.readout = app.txt(None, R - 171, by + 14, '\u2014', 9, True, TEXT, 'center')
        GlassButton(app, None, 'z_out', R - 238, by, 34, 28, '\u2212', lambda: self.zoom(1 / 1.5), 'glass', 13)

        self.rects, self.views, self.notes, self.chips = {}, {}, {}, {}
        for side, x, label_col in (('b', xs[0], '#a78bfa'), ('a', xs[1], gu.ORCHID)):
            px, py = app.X(x), app.Y(vy)
            inset = app.photo(('inset', self.pvw, self.pvh), lambda: gu.make_inset(self.pvw, self.pvh, app.p(12)))
            app.cv.create_image(px, py, image=inset, anchor='nw')
            self.views[side] = app.cv.create_image(px, py, image=blank, anchor='nw')
            self.rects[side] = (px, py, px + self.pvw, py + self.pvh)
            self.notes[side] = app.txt(None, x + vw / 2, vy + vh / 2, '', 10, False, DIM, 'center', vw - 40)
            cw, ch = app.p(210), app.p(22)
            chip = app.photo(('pill', cw, ch, label_col), lambda c=label_col: gu.make_pill(cw, ch, c))
            app.cv.create_image(px + app.p(8), py + app.p(8), image=chip, anchor='nw')
            self.chips[side] = app.txt(None, x + 8 + 105 / 1.0, vy + 8 + 11, '', 8.5, True, TEXT, 'center')
        self.caption = app.txt(None, x0 + self.PAD, y1 - 24, '', 10, False, MUTED, 'w', (x1 - x0) * 0.62)
        app.txt(None, x1 - self.PAD, y1 - 24, 'Scroll = zoom   \u2022   Drag = move   \u2022   Double-click = fit',
                8.5, False, DIM, 'e')
        self.refresh()

    # ----- state helpers -----
    def ref(self):
        a, b = self.app.view_after, self.app.view_before
        img = a if a is not None else b
        return img.size if img is not None else None

    def state(self):
        return self.app.vstate

    def _set(self, st):
        self.app.vstate = tuple(st)

    def reset(self):
        self.app.vstate = (1.0, 0.5, 0.5)

    def side_at(self, x, y):
        for side, (x0, y0, x1, y1) in self.rects.items():
            if x0 <= x <= x1 and y0 <= y <= y1:
                return side
        return None

    # ----- actions -----
    def zoom(self, factor, sx=None, sy=None):
        size = self.ref()
        if not size:
            return
        rx = ry = 0.0
        side = self.side_at(sx, sy) if sx is not None else None
        if side:
            x0, y0, x1, y1 = self.rects[side]
            rx, ry = sx - (x0 + x1) / 2.0, sy - (y0 + y1) / 2.0
        self._set(cvw.zoom_at(self.state(), size, self.pvw, self.pvh, factor, rx, ry))
        self.refresh(draft=True)
        self._later()

    def fit(self):
        self.reset()
        self.refresh()

    def actual(self):
        size = self.ref()
        if not size:
            return
        m = cvw.actual_pixels_mult(size, self.pvw, self.pvh)
        self._set(cvw.clamp(m, self.state()[1], self.state()[2], size, self.pvw, self.pvh))
        self.refresh()

    def begin_drag(self, x, y):
        if self.side_at(x, y) and self.ref() and self.state()[0] > 1.0005:
            self.dragging, self._last = True, (x, y)
            self.app.cv.configure(cursor='fleur')
            return True
        return False

    def drag(self, x, y):
        size = self.ref()
        if not size:
            return
        dx, dy = x - self._last[0], y - self._last[1]
        self._last = (x, y)
        self._set(cvw.pan(self.state(), size, self.pvw, self.pvh, dx, dy))
        now = time.time()
        if now - self._t > 0.03:
            self._t = now
            self.refresh(draft=True)
        self._later()

    def end_drag(self):
        self.dragging = False
        self.app.cv.configure(cursor='')
        self.refresh()

    def _later(self):
        if self._job:
            self.app.after_cancel(self._job)
        self._job = self.app.after(180, self._final)

    def _final(self):
        self._job = None
        self.refresh()

    # ----- drawing -----
    def refresh(self, draft=False):
        app = self.app
        size = self.ref()
        mult = cx = cy = None
        if size:
            mult, cx, cy = cvw.clamp(*self.state(), size, self.pvw, self.pvh)
            self._set((mult, cx, cy))
        blank = app.photo(('blank',), lambda: Image.new('RGBA', (1, 1), (0, 0, 0, 0)))
        for side, img in (('b', app.view_before), ('a', app.view_after)):
            if img is None or not size:
                app.cv.itemconfigure(self.views[side], image=blank)
                app.cv.itemconfigure(self.notes[side], text=app.view_notes[side])
                app.cv.itemconfigure(self.chips[side], text='BEFORE' if side == 'b' else 'AFTER')
                continue
            pil = cvw.render(img, self.pvw, self.pvh, mult, cx, cy, draft)
            self.photos[side] = ImageTk.PhotoImage(pil)
            app.cv.itemconfigure(self.views[side], image=self.photos[side])
            app.cv.itemconfigure(self.notes[side], text='')
            w, h = img.size
            extra = f'  ({app.view_scale}\u00D7)' if side == 'a' and app.view_scale else ''
            app.cv.itemconfigure(self.chips[side],
                                 text=f'{"BEFORE" if side == "b" else "AFTER"}  {w}\u00D7{h}{extra}')
        if size:
            k = cvw.fit_k(size, self.pvw, self.pvh) * mult
            app.cv.itemconfigure(self.readout, text=f'{k * 100:.0f}%')
        else:
            app.cv.itemconfigure(self.readout, text='\u2014')
        app.cv.itemconfigure(self.caption, text=self._caption())

    def _caption(self):
        a, b = self.app.view_after, self.app.view_before
        pre = f'{self.app.view_name}  \u2022  ' if self.app.view_name else ''
        if b is None:
            return 'Choose an image to see Before and After here.'
        if a is None:
            return f'{pre}Original: {b.size[0]}\u00D7{b.size[1]} px  \u2022  choose a scale and press Upscale.'
        s = self.app.view_scale or max(1, round(a.size[0] / float(b.size[0])))
        return (f'{pre}Enlarged {s}\u00D7   \u2022   {b.size[0]}\u00D7{b.size[1]} px  \u2192  '
                f'{a.size[0]}\u00D7{a.size[1]} px   \u2022   {s * s}\u00D7 more pixels')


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
        s0 = max(0.62, min(1.5, (sh - 120) / H0, (sw - 40) / 1280.0))      # fit the screen automatically
        self.WW, self.WH = int(1280 * s0), int(H0 * s0)
        self.geometry(f'{self.WW}x{self.WH}+{max(0, (sw - self.WW) // 2)}+{max(0, (sh - self.WH) // 2 - 20)}')
        self.minsize(int(W0 * 0.6), int(H0 * 0.6))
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
        self.screen, self.user = 'login', None
        self.login_vals = {'user': '', 'pw': '', 'pw2': '', 'show': False, 'err': '', 'kind': 'err',
                           'mode': 'signin', 'need_verify': False}
        self.e_user = self.e_pw = self.e_pw2 = None
        self.auth_busy = False
        self.restoring, self.restore_info = False, None
        if fba.configured():                           # signed in before on this PC? then sign in silently
            rec = session_store.load()
            if rec:
                self.restoring, self.restore_info = True, rec
        self.sel = {'tab': 0, 's_model': 1, 's_scale': 2, 's_smooth': 2,
                    'b_model': 0, 'b_scale': 2, 'b_smooth': 2}
        self.tx = {'s_info': ('No image selected', TEXT),
                   's_sub': ('PNG \u2022 JPG \u2022 WEBP \u2022 BMP \u2022 TIFF', MUTED),
                   's_status': ('', SUCCESS), 'b_status': ('', SUCCESS),
                   'b_in': ('Not selected', MUTED),
                   'b_out': ('Not selected (default: input folder / upscaled)', MUTED)}
        self.en = {'s_go': True, 's_stop': False, 's_save': False, 'b_go': True, 'b_stop': False}
        self.frac = {'s_bar': 0.0, 'b_bar': 0.0}
        self.log = []
        self.src_path = self.src_img = self.result_img = None
        self.result_scale = 4
        self.view_before = self.view_after = None
        self.view_scale, self.view_name = 0, ''
        self.view_notes = {'b': 'Your original image appears here', 'a': 'The upscaled result appears here'}
        self.vstate = (1.0, 0.5, 0.5)
        self.sessions = {}
        self.job_q = queue.Queue()
        self.holder = {}
        self.working = False
        self.cancel_event = threading.Event()
        self.s_cancel = threading.Event()
        self.batch_in = ''
        self.batch_out = ''
        self.items, self.btn, self.bars = {}, {}, {}
        self.logbox = self.viewer = None
        self.hits, self._hover, self._pressed = [], None, None
        self._photos, self._pils, self._scenes = {}, {}, {}
        self._last_geo = None
        self._toast_ids, self._toast_job = (), None
        self._resize_job, self._pending = None, (self.WW, self.WH)
        self.S, self.ox, self.oy, self.Wl, self.Hl = 1.0, 0, 0, float(W0), float(H0)

        self.cv = tk.Canvas(self, width=self.WW, height=self.WH, highlightthickness=0, bd=0, bg='#12062a')
        self.cv.pack(fill='both', expand=True)
        self.cv.bind('<Motion>', self._on_move)
        self.cv.bind('<Leave>', self._on_leave)
        self.cv.bind('<ButtonPress-1>', self._on_press)
        self.cv.bind('<ButtonRelease-1>', self._on_release)
        self.cv.bind('<Double-Button-1>', self._on_double)
        self.cv.bind('<MouseWheel>', self._on_wheel)
        self.cv.bind('<Button-4>', self._on_wheel)
        self.cv.bind('<Button-5>', self._on_wheel)
        self.cv.bind('<Configure>', self._on_configure)
        self.bind('<F11>', self._toggle_fullscreen)
        self.bind('<Escape>', lambda e: self.attributes('-fullscreen', False))

        self.build()
        self.after(150, self.poll_queue)
        if self.restoring:
            threading.Thread(target=self._restore_worker, args=(self.restore_info,), daemon=True).start()
        threading.Thread(target=ensure_shortcut, daemon=True).start()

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

    # ---------- layout (logical units; the right panel and header stretch with the window) ----------
    def login_h(self):
        if self.restoring:
            return 330
        return 560 if (self.login_vals['mode'] == 'signup' and fba.configured()) else 510

    def login_top(self):
        return max(30.0, (self.Hl - 66 - self.login_h()) / 2.0)

    def panel_box(self):
        return (464, 90, self.Wl - 24, self.Hl - 78)

    def cards(self, tab):
        W, H = self.Wl, self.Hl
        brand = (24, H - 66, W - 24, H - 14)
        if self.screen == 'login':
            cx, top = W / 2.0, self.login_top()
            return [(cx - 210, top, cx + 210, top + self.login_h()), brand]
        base = [(24, 14, W - 24, 78), self.panel_box(), brand]
        if tab == 'single':
            return base + [(24, 140, 448, 232), (24, 242, 448, 516), (24, 582, 448, 650)]
        return base + [(24, 140, 448, 262), (24, 272, 448, 546), (24, 612, 448, 722)]

    # ---------- (re)build the whole screen for the current window size ----------
    def _drop_entries(self):
        for name, key in (('e_user', 'user'), ('e_pw', 'pw'), ('e_pw2', 'pw2')):
            e = getattr(self, name, None)
            if e is not None:
                try:
                    self.login_vals[key] = e.get()
                except Exception:  # noqa: BLE001
                    pass
                try:
                    e.destroy()
                except Exception:  # noqa: BLE001
                    pass
            setattr(self, name, None)

    def build(self):
        self._drop_entries()
        s = max(0.5, min(self.WW / float(W0), self.WH / float(H0), 2.6))
        geo = (self.WW, self.WH)
        if geo != self._last_geo:                      # new size -> old pictures are no longer needed
            self._photos.clear()
            self._pils.clear()
            self._scenes.clear()
            self._last_geo = geo
        self.S, self.ox, self.oy = s, 0, 0
        self.Wl, self.Hl = self.WW / s, self.WH / s
        self.cv.delete('all')
        self.hits, self._hover = [], None
        self.items, self.btn, self.bars = {}, {}, {}
        self.logbox = self.viewer = None
        self._toast_ids = ()
        self.bg_item = self.cv.create_image(0, 0, image=self.scene(self.tab), anchor='nw')
        if self.screen == 'login':
            self._build_login()
        else:
            self._build_header()
            self._build_tabbar()
            self._build_single()
            self._build_batch()
            self.viewer = Viewer(self, self.panel_box())
            self._build_brand()
            self.show_tab(self.tab)
        self.cv.tag_lower(self.bg_item)

    def scene(self, tab):
        key = (self.screen, tab if self.screen == 'main' else self.login_h(), self.WW, self.WH)
        if key not in self._scenes:
            boxes = [(self.X(b[0]), self.Y(b[1]), self.X(b[2]), self.Y(b[3])) for b in self.cards(tab)]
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
        if not (self.viewer and self.viewer.dragging):
            self.cv.configure(cursor='hand2' if hit else '')

    def _on_move(self, e):
        if self.viewer and self.viewer.dragging:
            self.viewer.drag(e.x, e.y)
            return
        self._set_hover(self._hit_at(e.x, e.y))

    def _on_leave(self, _e):
        self._set_hover(None)

    def _on_press(self, e):
        if self.viewer and self.viewer.begin_drag(e.x, e.y):
            self._pressed = None
            return
        self._pressed = self._hit_at(e.x, e.y)

    def _on_release(self, e):
        if self.viewer and self.viewer.dragging:
            self.viewer.end_drag()
            return
        hit, self._pressed = self._pressed, None
        if hit and hit is self._hit_at(e.x, e.y):
            hit.click()

    def _on_double(self, e):
        if self.viewer and self.viewer.side_at(e.x, e.y):
            self.viewer.fit()

    def _on_wheel(self, e):
        if not self.viewer or not self.viewer.side_at(e.x, e.y):
            return
        up = getattr(e, 'num', 0) == 4 or getattr(e, 'delta', 0) > 0
        self.viewer.zoom(1.25 if up else 0.8, e.x, e.y)

    # ---------- toast (self-closing message, nothing to click) ----------
    def toast(self, msg, kind='ok', ms=3500):
        self._hide_toast()
        w, h, pad = self.p(560), self.p(40), 14
        cx = self.X(self.Wl / 2.0)
        top = self.Y(self.Hl - 128)
        img = self.photo(('toast', w, h, kind), lambda: gu.make_toast(w, h, kind))
        a = self.cv.create_image(cx - w // 2 - pad, top - pad, image=img, anchor='nw', tags='toast')
        font = (FONT, max(8, int(round(11 * self.S))), 'bold')
        b = self.cv.create_text(cx, top + h // 2, text=short(msg, 70), fill=TEXT, font=font, tags='toast')
        self._toast_ids = (a, b)
        self._toast_job = self.after(ms, self._hide_toast)

    def _hide_toast(self):
        if self._toast_job:
            self.after_cancel(self._toast_job)
            self._toast_job = None
        self.cv.delete('toast')
        self._toast_ids = ()

    # ---------- chrome: header, tabs, brand bar ----------
    def _logo_tile(self, x, y, size, r):
        if self.logo_img is None:
            return
        pad = self.p(10)
        sz = self.p(size)
        tile = self.photo(('logo', sz, r), lambda: gu.make_logo_tile(self.logo_img, sz, self.p(r), pad))
        self.cv.create_image(self.X(x) - pad, self.Y(y) - pad, image=tile, anchor='nw')

    def _build_header(self):
        W = self.Wl
        self._logo_tile(36, 24, 44, 11)
        self.txt(None, 92, 37, APP_NAME, 18, True, TEXT, 'w')
        self.txt(None, 92, 60, 'AI image enlarger \u2014 runs on your PC, private', 9.5, False, MUTED, 'w')
        R = W - 36
        GlassButton(self, None, 'logout', R - 84, 31, 84, 30, 'Logout', self._logout, 'glass', 9)
        GlassButton(self, None, 'fit', R - 148, 31, 56, 30, 'Fit', self._toggle_fit, 'glass', 9)
        pw, ph = self.p(118), self.p(28)
        pill = self.photo(('pill', pw, ph), lambda: gu.make_pill(pw, ph, gu.ORCHID))
        self.cv.create_image(self.X(R - 276), self.Y(32), image=pill, anchor='nw')
        self.txt(None, R - 276 + 59, 46, 'ON-DEVICE AI', 9, True, '#f5d0fe', 'center')
        name = (self.user or {}).get('name', '')
        self.txt(None, R - 290, 46, f'\U0001F464  {name}', 9.5, True, LABEL, 'e')

    def _build_tabbar(self):
        Segmented(self, None, 'tab', 24, 90, 424, 40,
                  ['\U0001F5BC  Single Image', '\U0001F4C2  Batch Folder'], 11,
                  lambda i: self.show_tab(TABS[i]))

    def _build_brand(self):
        """Bottom brand bar on every screen: owner photo, 'Created by', 'Owner', logo."""
        W, H = self.Wl, self.Hl
        y0 = H - 66
        if self.photo_img is not None:
            size, pad = self.p(40), self.p(8)
            av = self.photo(('avatar', size), lambda: gu.make_avatar(self.photo_img, size, pad))
            self.cv.create_image(self.X(36) - pad, self.Y(y0 + 6) - pad, image=av, anchor='nw')
        self.txt(None, 88, y0 + 19, f'Created by  {OWNER}', 10.5, True, TEXT, 'w')
        self.txt(None, 88, y0 + 37, f'Owner: {OWNER}   \u2022   Brand: {BRAND}', 9, False, LABEL, 'w')
        self._logo_tile(W - 76, y0 + 6, 40, 10)
        self.txt(None, W - 76 - 14, y0 + 26, f'{VERSION}  \u2022  build {read_build()}', 9, False, DIM, 'e')

    def show_tab(self, name):
        self.sel['tab'] = TABS.index(name)
        self.cv.itemconfigure(self.bg_item, image=self.scene(name))
        for t in TABS:
            self.cv.itemconfigure(f'tab_{t}', state='normal' if t == name else 'hidden')
        self.cv.tag_lower(self.bg_item)
        self._set_hover(None)

    # ---------- login / sign up ----------
    def _entry(self, x, y, w, h, show=''):
        e = tk.Entry(self, font=(FONT, max(9, int(round(11 * self.S)))), bg='#1b0f38', fg='#ffffff',
                     insertbackground='#ffffff', relief='flat', bd=8, highlightthickness=1,
                     highlightbackground='#5b3f99', highlightcolor='#a78bfa', show=show)
        self.cv.create_window(self.X(x), self.Y(y), window=e, anchor='nw', width=self.p(w), height=self.p(h))
        e.bind('<Return>', lambda ev: self._do_login())
        return e

    def _link(self, x, y, text, cb, w=260, color=LABEL):
        """Clickable text (centre anchored)."""
        item = self.txt(None, x, y, text, 9.5, True, color, 'center')
        self.hits.append(Hit(None, (self.X(x - w / 2), self.Y(y - 9), self.X(x + w / 2), self.Y(y + 9)), cb))
        return item

    def _build_login(self):
        if self.restoring:
            self._build_restoring()
            return
        W = self.Wl
        cx, top = W / 2.0, self.login_top()
        x = cx - 170
        v = self.login_vals
        online = fba.configured()
        signup = online and v['mode'] == 'signup'
        self._logo_tile(cx - 36, top + 26, 72, 16)
        self.txt(None, cx, top + 122, APP_NAME, 19, True, TEXT, 'center')
        self.txt(None, cx, top + 150, 'Create your account' if signup else 'Sign in to continue',
                 10, False, MUTED, 'center')
        self.section(None, x, top + 186, 'YOUR GMAIL' if online else 'USERNAME')
        self.e_user = self._entry(x, top + 204, 340, 38)
        self.section(None, x, top + 258, 'PASSWORD  (at least 8 characters)' if signup else 'PASSWORD')
        hide = '' if v['show'] else '\u2022'
        self.e_pw = self._entry(x, top + 276, 340, 38, hide)
        self.e_pw2 = None
        y = top + 326
        if signup:
            self.section(None, x, top + 330, 'CONFIRM PASSWORD')
            self.e_pw2 = self._entry(x, top + 348, 340, 38, hide)
            self.e_pw2.insert(0, v['pw2'])
            y = top + 398
        self.e_user.insert(0, v['user'])
        self.e_pw.insert(0, v['pw'])
        box = '\u2611' if v['show'] else '\u2610'
        self.show_item = self.txt(None, x, y, f'{box}  Show password', 9.5, False, MUTED, 'nw')
        self.hits.append(Hit(None, (self.X(x), self.Y(y - 4), self.X(x + 170), self.Y(y + 20)), self._toggle_show))
        if online and not signup:
            self._link(x + 340 - 60, y + 7, 'Forgot password?', self._forgot, 120)
        self.err_item = self.txt(None, cx, y + 40, v['err'], 9.5, True, ERROR if v['kind'] == 'err' else SUCCESS,
                                 'center', 340)
        label = 'Create account' if signup else 'Sign in'
        GlassButton(self, None, 'login', x, y + 62, 340, 46, label, self._do_login, 'primary', 12)
        if online:
            if signup:
                self._link(cx, y + 128, 'Already have an account?  Sign in', lambda: self._set_mode('signin'))
            else:
                if v['need_verify']:
                    self._link(cx, y + 122, 'Resend verification email', self._resend)
                self._link(cx, y + 146, 'New here?  Create an account', lambda: self._set_mode('signup'))
        else:
            self.txt(None, cx, y + 128, 'Need an account? Please contact the owner.', 9, False, DIM, 'center')
        self._build_brand()
        self.after(120, lambda: self.e_user and (self.e_pw if v['user'] else self.e_user).focus_set())

    def _build_restoring(self):
        cx, top = self.Wl / 2.0, self.login_top()
        self._logo_tile(cx - 36, top + 26, 72, 16)
        self.txt(None, cx, top + 122, APP_NAME, 19, True, TEXT, 'center')
        self.txt(None, cx, top + 164, 'Signing you in\u2026', 11, False, MUTED, 'center')
        self.txt(None, cx, top + 194, (self.restore_info or {}).get('email', ''), 10, True, LABEL, 'center', 340)
        self._link(cx, top + 270, 'Use a different account', self._cancel_restore)
        self._build_brand()

    def _restore_worker(self, rec):
        q = self.job_q
        try:
            r = fba.restore(rec['refresh'])
            if not r['verified']:
                raise fba.AuthError('UNVERIFIED', 'Please verify your Gmail first, then sign in.')
            q.put(('restore', True, {'email': r['email'] or rec['email'], 'refresh': r['refreshToken'],
                                     'offline': False}))
        except fba.AuthError as e:
            if e.code == 'NETWORK':
                if session_store.within_grace(rec):                    # offline: still allowed for up to 30 days
                    q.put(('restore', True, {'email': rec['email'], 'refresh': rec['refresh'], 'offline': True}))
                else:
                    q.put(('restore', False, 'No internet connection. Please connect once to confirm your sign-in.',
                           False))
            else:                                                      # disabled / deleted / expired: sign in again
                q.put(('restore', False, str(e), True))
        except Exception:  # noqa: BLE001
            log_error('restore session')
            q.put(('restore', False, '', False))

    def _restore_result(self, ok, payload, forget=False):
        if not self.restoring:                                         # the person already chose another account
            return
        self.restoring = False
        if ok:
            if not payload['offline']:
                try:
                    session_store.save(payload['email'], payload['refresh'])
                except Exception:  # noqa: BLE001
                    log_error('save session')
            self._enter({'username': payload['email'], 'name': payload['email'], 'role': 'user'},
                        'Offline \u2014 signed in from this PC' if payload['offline'] else 'Welcome back')
        else:
            if forget:
                session_store.clear()
            self.login_vals.update(err=payload or '', kind='err')
            self.build()

    def _cancel_restore(self):
        self.restoring = False
        session_store.clear()
        self.build()

    def _toggle_show(self):
        self.login_vals['show'] = not self.login_vals['show']
        for e in (self.e_pw, self.e_pw2):
            if e is not None:
                e.config(show='' if self.login_vals['show'] else '\u2022')
        box = '\u2611' if self.login_vals['show'] else '\u2610'
        self.cv.itemconfigure(self.show_item, text=f'{box}  Show password')

    def _login_msg(self, msg, kind='err'):
        self.login_vals.update(err=msg, kind=kind)
        self.cv.itemconfigure(self.err_item, text=msg, fill=ERROR if kind == 'err' else SUCCESS)

    def _set_mode(self, mode):
        if self.auth_busy:
            return
        self._drop_entries()
        self.login_vals.update(mode=mode, err='', kind='err', need_verify=False, pw='', pw2='')
        self.build()

    def _busy(self, on, label=None):
        self.auth_busy = on
        b = self.btn.get('login')
        if b:
            default = 'Create account' if self.login_vals['mode'] == 'signup' and fba.configured() else 'Sign in'
            self.cv.itemconfigure(b.text, text=(label or 'Please wait\u2026') if on else default)

    def _auth_start(self, action, *args, label=None):
        self._login_msg('')
        self._busy(True, label)
        threading.Thread(target=self._auth_worker, args=(action,) + args, daemon=True).start()

    def _auth_worker(self, action, *a):
        q = self.job_q
        try:
            fn = {'signin': fba.sign_in, 'signup': fba.sign_up, 'resend': fba.resend_verification,
                  'reset': fba.reset_password}[action]
            q.put(('auth', action, True, fn(*a)))
        except fba.AuthError as e:
            q.put(('auth', action, False, str(e)))
        except Exception:  # noqa: BLE001
            log_error('auth ' + action)
            q.put(('auth', action, False, 'Something went wrong. Please try again.'))

    def _do_login(self):
        if self.screen != 'login' or self.e_user is None or self.auth_busy:
            return
        user, pw = self.e_user.get(), self.e_pw.get()
        if not fba.configured():                                   # local accounts (before online sign-in is set up)
            if not user.strip() or not pw:
                self._login_msg('Enter your username and password.')
                return
            self._login_msg('')
            b = self.btn.get('login')
            if b:
                self.cv.itemconfigure(b.text, text='Checking\u2026')
            self.update_idletasks()
            rec, msg = auth.check(user, pw)
            if rec:
                self._enter(rec)
            else:
                if b:
                    self.cv.itemconfigure(b.text, text='Sign in')
                self.e_pw.delete(0, 'end')
                self._login_msg(msg)
            return
        if not user.strip() or not pw:
            self._login_msg('Enter your Gmail and password.')
            return
        try:
            fba.canon_gmail(user)
        except fba.AuthError as e:
            self._login_msg(str(e))
            return
        if self.login_vals['mode'] == 'signup':
            if len(pw) < fba.MIN_PASSWORD:
                self._login_msg(f'Password must be at least {fba.MIN_PASSWORD} characters.')
                return
            if pw != (self.e_pw2.get() if self.e_pw2 else ''):
                self._login_msg('The two passwords do not match.')
                return
            self._auth_start('signup', user, pw, label='Creating account\u2026')
        else:
            self._auth_start('signin', user, pw, label='Signing in\u2026')

    def _forgot(self):
        user = self.e_user.get() if self.e_user else ''
        try:
            fba.canon_gmail(user)
        except fba.AuthError as e:
            self._login_msg('Type your Gmail above first. ' + str(e))
            return
        self._auth_start('reset', user, label='Sending\u2026')

    def _resend(self):
        user, pw = (self.e_user.get(), self.e_pw.get()) if self.e_user else ('', '')
        if not user.strip() or not pw:
            self._login_msg('Enter your Gmail and password, then press Resend.')
            return
        self._auth_start('resend', user, pw, label='Sending\u2026')

    def _enter(self, rec, note=None):
        self.user = rec
        self.screen = 'main'
        self.login_vals.update(user='', pw='', pw2='', err='', kind='err', need_verify=False, mode='signin')
        self.build()
        self.toast(note or f'Welcome, {rec["name"]}', 'ok', 2500)

    def _auth_result(self, action, ok, payload):
        if self.screen != 'login':
            return
        self._busy(False)
        if not ok:
            self._login_msg(payload)
            if self.e_pw is not None and action == 'signin':
                self.e_pw.delete(0, 'end')
            return
        if action == 'signin':
            if payload['verified']:
                try:
                    if payload.get('refreshToken'):
                        session_store.save(payload['email'], payload['refreshToken'])
                except Exception:  # noqa: BLE001
                    log_error('save session')
                self._enter({'username': payload['email'], 'name': payload['email'], 'role': 'user'})
            else:
                self.login_vals.update(need_verify=True)
                self._drop_entries()
                self.login_vals.update(err='Please verify your Gmail first: open the link we emailed you '
                                           '(check Spam too), then sign in.', kind='err')
                self.build()
        elif action == 'signup':
            email = payload['email']
            self._drop_entries()
            self.login_vals.update(mode='signin', user=email, pw='', pw2='', need_verify=False, kind='ok',
                                   err=f'Account created! We sent a verification link to {email}. '
                                       'Open it (check Spam too), then sign in.')
            self.build()
        elif action == 'resend':
            self._login_msg('Verification email sent again. Check your inbox and Spam.', 'ok')
        elif action == 'reset':
            self._login_msg('If this Gmail has an account, a password reset email is on its way.', 'ok')

    def _logout(self):
        if self.working:
            self.toast('Please wait until the current job finishes (or press Stop).', 'warn')
            return
        session_store.clear()
        self.restoring = False
        self.user, self.screen = None, 'login'
        self.login_vals.update(user='', pw='', pw2='', err='', kind='err', mode='signin', need_verify=False)
        self.view_before = self.view_after = self.result_img = self.src_img = None
        self.view_scale, self.view_name, self.vstate = 0, '', (1.0, 0.5, 0.5)
        self.holder.clear()
        self.tx['s_info'] = ('No image selected', TEXT)
        self.tx['s_sub'] = ('PNG \u2022 JPG \u2022 WEBP \u2022 BMP \u2022 TIFF', MUTED)
        self.tx['s_status'] = ('', SUCCESS)
        self.en.update(s_save=False)
        self.build()

    # ---------- settings block (shared by both tabs) ----------
    def _settings_block(self, tab, pre, y):
        self.section(tab, 40, y, 'MODEL')
        Tiles(self, tab, f'{pre}_model', 40, y + 20, 392, 48, [(m['title'], m['sub']) for m in MODELS.values()])
        self.section(tab, 40, y + 138, 'SCALE')
        Segmented(self, tab, f'{pre}_scale', 40, y + 156, 392, 32, ['2x', '3x', '4x'], 11)
        self.section(tab, 40, y + 202, 'SMOOTH FINISH')
        self.txt(tab, 432, y + 203, 'removes grain & blotchy noise', 8, False, DIM, 'ne')
        Segmented(self, tab, f'{pre}_smooth', 40, y + 220, 392, 32, SMOOTH_NAMES, 10)

    def _set_view(self, before, after=None, scale=0, name='', notes=None):
        self.view_before, self.view_after, self.view_scale, self.view_name = before, after, scale, name
        if notes:
            self.view_notes.update(notes)
        self.vstate = (1.0, 0.5, 0.5)
        if self.viewer:
            self.viewer.refresh()

    # ---------- single image tab ----------
    def _build_single(self):
        t = 'single'
        self.section(t, 40, 152, 'IMAGE')
        GlassButton(self, t, 'pick_img', 40, 172, 150, 40, '\U0001F4C1  Choose Image', self.pick_image, 'glass', 10)
        self.ntxt(t, 's_info', 202, 177, 10, True, 'nw', 236)
        self.ntxt(t, 's_sub', 202, 198, 9, False, 'nw', 236)
        self._settings_block(t, 's', 254)
        GlassButton(self, t, 's_go', 24, 526, 196, 46, '\u2728  Upscale', self.start_single, 'primary', 12)
        GlassButton(self, t, 's_stop', 228, 526, 92, 46, '\u23F9  Stop', self.stop_single, 'glass', 10)
        GlassButton(self, t, 's_save', 328, 526, 120, 46, '\U0001F4BE  Save', self.save_single, 'glass', 11)
        Bar(self, t, 's_bar', 40, 600, 392, 12)
        self.ntxt(t, 's_status', 236, 630, 9.5, False, 'center', 384)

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
        self.enable('s_save', False)
        w, h = img.size
        self.settxt('s_info', short(os.path.basename(p), 26), TEXT)
        self.settxt('s_sub', f'{w} \u00D7 {h} px', MUTED)
        self.setbar('s_bar', 0)
        self.settxt('s_status', '', SUCCESS)
        self._set_view(img, None, 0, '', {'a': 'The upscaled result appears here'})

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
        self._set_view(self.src_img, None, 0, '', {'a': 'Upscaling\u2026 please wait'})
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
            initialfile=f'{base}_{OUT_TAG}_{self.result_scale}x.png', defaultextension='.png',
            filetypes=[('PNG', '*.png'), ('JPEG', '*.jpg'), ('WebP', '*.webp')])
        if not p:
            return
        try:
            save_image(self.result_img, p)
            self.settxt('s_status', short(f'\U0001F4BE Saved: {p}', 54), SUCCESS)
            self.toast(f'\u2705  Saved: {os.path.basename(p)}', 'ok')          # no OK button to click
        except Exception as e:  # noqa: BLE001
            log_error('save')
            self.toast(f'Could not save the image: {e}', 'error')

    # ---------- batch tab ----------
    def _build_batch(self):
        t = 'batch'
        self.section(t, 40, 152, 'FOLDERS')
        GlassButton(self, t, 'pick_in', 40, 172, 140, 34, '\U0001F4C2  Input', self.pick_in, 'glass', 10)
        self.ntxt(t, 'b_in', 192, 189, 9, False, 'w', 248)
        GlassButton(self, t, 'pick_out', 40, 216, 140, 34, '\U0001F4C2  Output', self.pick_out, 'glass', 10)
        self.ntxt(t, 'b_out', 192, 233, 9, False, 'w', 248)
        self._settings_block(t, 'b', 284)
        GlassButton(self, t, 'b_go', 24, 556, 300, 46, '\u25B6  Upscale All', self.start_batch, 'primary', 12)
        GlassButton(self, t, 'b_stop', 332, 556, 116, 46, '\u23F9  Stop', self.stop_batch, 'glass', 10)
        Bar(self, t, 'b_bar', 40, 630, 392, 12)
        self.ntxt(t, 'b_status', 236, 656, 9.5, False, 'center', 384)
        LogBox(self, t, 40, 670, 392, 42, 3)

    def pick_in(self):
        d = filedialog.askdirectory(title='Choose the image folder')
        if d:
            self.batch_in = d
            n = len([f for f in os.listdir(d) if f.lower().endswith(IMG_EXTS)])
            self.settxt('b_in', f'{short(d, 24)}  \u2022  {n} image(s)', TEXT)

    def pick_out(self):
        d = filedialog.askdirectory(title='Choose the output folder')
        if d:
            self.batch_out = d
            self.settxt('b_out', short(d, 38), TEXT)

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
        self.settxt('b_out', short(self.batch_out, 38), TEXT)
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
                      cb, self.cancel_event, self.holder)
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
        if k == 'auth':
            self._auth_result(msg[1], msg[2], msg[3])
        elif k == 'restore':
            self._restore_result(*msg[1:])
        elif k == 's_status':
            self.settxt('s_status', msg[1], MUTED)
        elif k == 's_prog':
            self.setbar('s_bar', msg[1] * 0.92)                       # last 8% = smooth finish
            self.settxt('s_status', f'AI upscaling... {msg[2]}  ({int(msg[1] * 100)}%)', MUTED)
        elif k == 's_done':
            _, result, scale = msg
            self.result_img, self.result_scale = result, scale
            self.working = False
            self.enable('s_go', True)
            self.enable('s_stop', False)
            self.enable('s_save', True)
            self.setbar('s_bar', 1)
            w, h = result.size
            self.settxt('s_status', f'\u2705 Done!  {w}\u00D7{h} px ({scale}x)  \u2014  press Save', SUCCESS)
            self._set_view(self.src_img, result, scale, '')
            self.toast('\u2705  Upscale finished \u2014 press Save', 'ok')
        elif k == 's_cancelled':
            self.working = False
            self.enable('s_go', True)
            self.enable('s_stop', False)
            self.settxt('s_status', '\u23F9 Stopped', MUTED)
            self._set_view(self.src_img, None, 0, '', {'a': 'The upscaled result appears here'})
        elif k == 's_error':
            self.working = False
            self.enable('s_go', True)
            self.enable('s_stop', False)
            self.settxt('s_status', 'Upscale failed', ERROR)
            self._set_view(self.src_img, None, 0, '', {'a': 'The upscaled result appears here'})
            self.toast(f'Upscale failed: {msg[1]}', 'error', 6000)
        elif k == 'b_status':
            self.settxt('b_status', msg[1], MUTED)
        elif k == 'b_progress':
            _, i, total, name = msg
            self.setbar('b_bar', i / total)
            self.settxt('b_status', f'{i + 1}/{total} \u2014 {short(name, 34)}', MUTED)
        elif k == 'b_tile':
            _, i, total, name, d, t = msg
            self.setbar('b_bar', (i + 0.92 * d / t) / total)
            self.settxt('b_status', f'{i + 1}/{total} \u2014 {short(name, 26)} (tile {d}/{t})', MUTED)
        elif k == 'b_smoothing':
            _, i, total, name = msg
            self.settxt('b_status', f'{i + 1}/{total} \u2014 {short(name, 26)} (smooth finish...)', MUTED)
        elif k == 'b_preview':
            pair = self.holder.get('pair')
            if pair:
                name, before, after, scale = pair
                self._set_view(before, after, scale, f'Last finished: {short(name, 28)}')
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
            self.settxt('b_status', f'\u2705 Done!  {ok}/{total} images', SUCCESS)
            self.toast(f'\u2705  Batch finished: {ok}/{total} images \u2192 {short(self.batch_out, 30)}', 'ok', 5000)


if __name__ == '__main__':
    App().mainloop()
