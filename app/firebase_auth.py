# -*- coding: utf-8 -*-
"""Online accounts for Felicity Craft Upscaler (Firebase Authentication, plain HTTPS - no extra libraries).

* Gmail only. One permanent account per Gmail inbox (dots, +tags and googlemail.com are folded together).
* A new account must confirm its Gmail through a link in a verification email before it can sign in.
* The owner sees every account in the Firebase Console (only the owner's Google login opens it).

The Web API key lives in firebase_config.json. It is not a secret (it only identifies the project).
Until a key is set, configured() is False and the app falls back to the local users.json login.
"""
import json
import os
import re
import socket
import urllib.error
import urllib.parse
import urllib.request

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
CONFIG_FILE = os.path.join(BASE_DIR, 'firebase_config.json')
API = os.environ.get('FC_FIREBASE_URL', 'https://identitytoolkit.googleapis.com/v1').rstrip('/')
TOKEN_API = os.environ.get('FC_SECURETOKEN_URL', 'https://securetoken.googleapis.com/v1').rstrip('/')
TIMEOUT = 12
MIN_PASSWORD = 8

MESSAGES = {
    'EMAIL_EXISTS': 'This Gmail already has an account. Please sign in instead.',
    'INVALID_LOGIN_CREDENTIALS': 'Wrong Gmail or password.',
    'INVALID_PASSWORD': 'Wrong Gmail or password.',
    'EMAIL_NOT_FOUND': 'Wrong Gmail or password.',
    'USER_DISABLED': 'This account has been disabled. Please contact the owner.',
    'TOO_MANY_ATTEMPTS_TRY_LATER': 'Too many attempts. Please wait a few minutes and try again.',
    'WEAK_PASSWORD': f'Password must be at least {MIN_PASSWORD} characters.',
    'INVALID_EMAIL': 'Please enter a valid Gmail address.',
    'OPERATION_NOT_ALLOWED': 'Sign-in is not switched on yet. Please contact the owner.',
    'API_KEY_NOT_VALID': 'The app is not set up correctly (bad API key). Please contact the owner.',
    'INVALID_ID_TOKEN': 'Please sign in again.',
    'TOKEN_EXPIRED': 'Your saved sign-in expired. Please sign in again.',
    'USER_NOT_FOUND': 'This account no longer exists. Please contact the owner.',
    'INVALID_REFRESH_TOKEN': 'Your saved sign-in is no longer valid. Please sign in again.',
    'REFERRER_BLOCKED': 'This API key is limited to websites. The owner must set its application restriction to None in Google Cloud.',
}


class AuthError(Exception):
    def __init__(self, code, message=None):
        super().__init__(message or MESSAGES.get(code, 'Something went wrong. Please try again.'))
        self.code = code


def _key():
    try:
        with open(CONFIG_FILE, 'r', encoding='utf-8') as f:
            return str(json.load(f).get('apiKey', '')).strip()
    except Exception:  # noqa: BLE001
        return ''


def configured():
    k = _key()
    return len(k) >= 20 and not k.upper().startswith('PASTE')


def canon_gmail(email):
    """Return the one canonical form of a Gmail address, or raise AuthError."""
    e = (email or '').strip().lower()
    if e.count('@') != 1:
        raise AuthError('INVALID_EMAIL')
    local, domain = e.split('@')
    if domain not in ('gmail.com', 'googlemail.com'):
        raise AuthError('NOT_GMAIL', 'Only Gmail addresses (@gmail.com) can be used.')
    local = local.split('+', 1)[0].replace('.', '')
    if not re.fullmatch(r'[a-z0-9]{6,30}', local):
        raise AuthError('INVALID_EMAIL')
    return f'{local}@gmail.com'


def _request(url, data, content_type):
    req = urllib.request.Request(url, data=data, headers={'Content-Type': content_type}, method='POST')
    try:
        with urllib.request.urlopen(req, timeout=TIMEOUT) as r:
            return json.loads(r.read().decode('utf-8') or '{}')
    except urllib.error.HTTPError as e:
        try:
            msg = json.loads(e.read().decode('utf-8'))['error']['message']
        except Exception:  # noqa: BLE001
            msg = 'UNKNOWN'
        code = msg.split(' ')[0].split(':')[0]
        if 'referer' in msg.lower():
            code = 'REFERRER_BLOCKED'
        if code == 'API_KEY_INVALID' or 'API key not valid' in msg:
            code = 'API_KEY_NOT_VALID'
        raise AuthError(code)
    except (urllib.error.URLError, socket.timeout, ConnectionError, OSError):
        raise AuthError('NETWORK', 'No internet connection. Please connect and try again.')


def _post(endpoint, body):
    if not configured():
        raise AuthError('NOT_CONFIGURED', 'Online sign-in is not set up yet.')
    return _request(f'{API}/{endpoint}?key={_key()}', json.dumps(body).encode('utf-8'), 'application/json')


def sign_up(email, password):
    """Create the account and send the verification email."""
    email = canon_gmail(email)
    if len(password or '') < MIN_PASSWORD:
        raise AuthError('WEAK_PASSWORD')
    res = _post('accounts:signUp', {'email': email, 'password': password, 'returnSecureToken': True})
    _post('accounts:sendOobCode', {'requestType': 'VERIFY_EMAIL', 'idToken': res['idToken']})
    return {'email': email}


def sign_in(email, password):
    """Returns {'email', 'verified', 'idToken'}. Raises AuthError on wrong details."""
    email = canon_gmail(email)
    if not password:
        raise AuthError('INVALID_LOGIN_CREDENTIALS')
    res = _post('accounts:signInWithPassword', {'email': email, 'password': password, 'returnSecureToken': True})
    info = _post('accounts:lookup', {'idToken': res['idToken']})
    users = info.get('users') or [{}]
    return {'email': email, 'verified': bool(users[0].get('emailVerified')), 'idToken': res['idToken'],
            'refreshToken': res.get('refreshToken', '')}


def restore(refresh_token):
    """Silent sign-in from the saved login. Returns {'email','verified','refreshToken'} or raises AuthError.
    Disabled or deleted accounts are refused here, so the owner can lock someone out from the Firebase Console."""
    if not configured():
        raise AuthError('NOT_CONFIGURED', 'Online sign-in is not set up yet.')
    data = urllib.parse.urlencode({'grant_type': 'refresh_token', 'refresh_token': refresh_token}).encode('utf-8')
    res = _request(f'{TOKEN_API}/token?key={_key()}', data, 'application/x-www-form-urlencoded')
    id_token = res.get('id_token') or res.get('idToken')
    if not id_token:
        raise AuthError('INVALID_REFRESH_TOKEN')
    info = _post('accounts:lookup', {'idToken': id_token})
    users = info.get('users') or []
    if not users:
        raise AuthError('USER_NOT_FOUND')
    if users[0].get('disabled'):
        raise AuthError('USER_DISABLED')
    return {'email': users[0].get('email', ''), 'verified': bool(users[0].get('emailVerified')),
            'refreshToken': res.get('refresh_token') or res.get('refreshToken') or refresh_token}


def resend_verification(email, password):
    r = sign_in(email, password)
    if r['verified']:
        return r
    _post('accounts:sendOobCode', {'requestType': 'VERIFY_EMAIL', 'idToken': r['idToken']})
    return r


def reset_password(email):
    _post('accounts:sendOobCode', {'requestType': 'PASSWORD_RESET', 'email': canon_gmail(email)})


def diagnose():
    """Owner check: is the saved key valid and is Email/Password switched on? Returns (ok, message)."""
    if not configured():
        return False, 'No API key is saved yet.'
    try:
        _post('accounts:signInWithPassword', {'email': 'key-test-user-0000@gmail.com',
                                              'password': 'not-a-real-password-0', 'returnSecureToken': True})
        return True, 'Connected.'
    except AuthError as e:
        if e.code in ('EMAIL_NOT_FOUND', 'INVALID_LOGIN_CREDENTIALS', 'INVALID_PASSWORD'):
            return True, 'The key works and Email/Password sign-in is ON. Gmail sign-up is ready.'
        if e.code == 'OPERATION_NOT_ALLOWED':
            return False, ('The key is valid, but Email/Password sign-in is OFF. Firebase Console > Authentication > '
                           'Sign-in method > Email/Password > Enable > Save.')
        if e.code == 'API_KEY_NOT_VALID':
            return False, 'Firebase says this API key is not valid. Copy it again exactly (watch O vs 0 and l vs I).'
        if e.code == 'REFERRER_BLOCKED':
            return False, str(e)
        if e.code == 'NETWORK':
            return False, str(e)
        return False, f'Firebase answered: {e.code}'
