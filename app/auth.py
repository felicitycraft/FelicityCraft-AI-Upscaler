# -*- coding: utf-8 -*-
"""Login check for Felicity Craft Upscaler.

Accounts live in users.json as salted PBKDF2-SHA256 hashes (passwords are never stored).
The file is delivered with the normal auto-update, so the owner can add, disable or remove
accounts for every PC by publishing a new build (see _admin/MANAGE_USERS.bat).
"""
import hashlib
import hmac
import json
import os
import secrets
import time

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
USERS_FILE = os.path.join(BASE_DIR, 'users.json')
STATE_FILE = os.path.join(BASE_DIR, 'login_state.json')
ITERS = 600_000
MAX_FAILS = 5
LOCK_SECONDS = 30


def hash_password(password, salt=None, iters=ITERS):
    salt = salt if salt is not None else secrets.token_bytes(16)
    dk = hashlib.pbkdf2_hmac('sha256', password.encode('utf-8'), salt, iters)
    return {'salt': salt.hex(), 'iters': iters, 'hash': dk.hex()}


def norm(username):
    return (username or '').strip().lower()


def load_users(path=None):
    try:
        with open(path or USERS_FILE, 'r', encoding='utf-8') as f:
            data = json.load(f)
        return {norm(k): v for k, v in data.get('users', {}).items()}
    except Exception:  # noqa: BLE001 - missing or damaged file: nobody can log in
        return {}


def _state():
    try:
        with open(STATE_FILE, 'r', encoding='utf-8') as f:
            d = json.load(f)
        return {'fails': int(d.get('fails', 0)), 'until': float(d.get('until', 0))}
    except Exception:  # noqa: BLE001
        return {'fails': 0, 'until': 0.0}


def _save_state(st):
    try:
        with open(STATE_FILE, 'w', encoding='utf-8') as f:
            json.dump(st, f)
    except OSError:
        pass


def seconds_locked():
    return max(0, int(_state()['until'] - time.time() + 0.999))


def check(username, password, users_path=None):
    """Returns (record_or_None, message). record has: username, name, role."""
    wait = seconds_locked()
    if wait:
        return None, f'Too many attempts. Try again in {wait} seconds.'
    users = load_users(users_path)
    if not users:
        return None, 'No accounts found. Please contact the owner.'
    u = norm(username)
    rec = users.get(u)
    salt = bytes.fromhex(rec['salt']) if rec and rec.get('salt') else b'\x00' * 16
    iters = int(rec.get('iters', ITERS)) if rec else ITERS
    got = hashlib.pbkdf2_hmac('sha256', (password or '').encode('utf-8'), salt, iters).hex()
    ok = bool(rec) and not rec.get('disabled') and hmac.compare_digest(got, rec.get('hash', ''))
    st = _state()
    if ok:
        _save_state({'fails': 0, 'until': 0.0})
        return {'username': u, 'name': rec.get('name') or u, 'role': rec.get('role', 'user')}, ''
    st['fails'] += 1
    if st['fails'] >= MAX_FAILS:
        st = {'fails': 0, 'until': time.time() + LOCK_SECONDS}
        _save_state(st)
        return None, f'Too many attempts. Try again in {LOCK_SECONDS} seconds.'
    _save_state(st)
    if rec and rec.get('disabled'):
        return None, 'This account is disabled. Please contact the owner.'
    return None, 'Wrong username or password.'
