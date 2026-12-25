# -*- coding: utf-8 -*-
"""Remember who is signed in on THIS device (so nobody has to sign in again at every start).

The saved Firebase refresh token is encrypted with Windows DPAPI: it can only be opened by the same
Windows user on the same PC, so copying the app folder (or the file) to another PC does not copy the
login. On a new PC the person signs in once. 'Logout' deletes the saved login.
Stored in %APPDATA%\\FelicityCraftUpscaler\\session.dat (outside the app folder, so updates and
re-extracting the ZIP never remove it).
"""
import base64
import ctypes
import hashlib
import json
import os
import time

DIR = os.path.join(os.environ.get('APPDATA') or os.path.expanduser('~'), 'FelicityCraftUpscaler')
FILE = os.path.join(DIR, 'session.dat')
ENTROPY = b'FelicityCraftUpscaler.session.v1'
OFFLINE_GRACE_DAYS = 30          # no internet: stay signed in for up to 30 days since the last online check


# ---------- encryption ----------
def _machine_key():
    """Fallback only (if DPAPI is unavailable): a key tied to this PC and Windows user."""
    seed = '|'.join([os.environ.get('COMPUTERNAME', ''), os.environ.get('USERNAME', ''),
                     os.environ.get('USERDOMAIN', ''), 'FelicityCraft'])
    return hashlib.sha256(seed.encode('utf-8')).digest()


def _xor(data, key):
    return bytes(b ^ key[i % len(key)] for i, b in enumerate(data))


def _dpapi(data, protect):
    from ctypes import wintypes

    class Blob(ctypes.Structure):
        _fields_ = [('cbData', wintypes.DWORD), ('pbData', ctypes.POINTER(ctypes.c_char))]

    def make(b):
        buf = ctypes.create_string_buffer(b, len(b))
        return Blob(len(b), ctypes.cast(buf, ctypes.POINTER(ctypes.c_char))), buf

    inb, keep1 = make(data)
    ent, keep2 = make(ENTROPY)
    out = Blob()
    crypt32, kernel32 = ctypes.windll.crypt32, ctypes.windll.kernel32
    fn = crypt32.CryptProtectData if protect else crypt32.CryptUnprotectData
    if not fn(ctypes.byref(inb), None, ctypes.byref(ent), None, None, 0, ctypes.byref(out)):
        raise OSError('DPAPI call failed')
    try:
        return ctypes.string_at(out.pbData, out.cbData)
    finally:
        kernel32.LocalFree(out.pbData)


def _seal(data):
    if os.name == 'nt':
        try:
            return b'D1' + _dpapi(data, True)
        except Exception:  # noqa: BLE001
            pass
    return b'X1' + _xor(data, _machine_key())


def _open(blob):
    tag, body = blob[:2], blob[2:]
    if tag == b'D1':
        return _dpapi(body, False)
    if tag == b'X1':
        return _xor(body, _machine_key())
    raise ValueError('unknown format')


# ---------- public API ----------
def save(email, refresh_token, verified_at=None):
    rec = {'email': email, 'refresh': refresh_token, 'verified_at': verified_at or time.time()}
    os.makedirs(DIR, exist_ok=True)
    tmp = FILE + '.tmp'
    with open(tmp, 'wb') as f:
        f.write(base64.b64encode(_seal(json.dumps(rec).encode('utf-8'))))
    os.replace(tmp, FILE)


def load():
    """Returns {'email','refresh','verified_at'} or None (missing, damaged, or from another PC/user)."""
    try:
        with open(FILE, 'rb') as f:
            rec = json.loads(_open(base64.b64decode(f.read())).decode('utf-8'))
        if rec.get('email') and rec.get('refresh'):
            return rec
    except Exception:  # noqa: BLE001
        pass
    return None


def clear():
    try:
        os.remove(FILE)
    except OSError:
        pass


def within_grace(rec):
    return (time.time() - float(rec.get('verified_at', 0))) <= OFFLINE_GRACE_DAYS * 86400
