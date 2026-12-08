"""Admin-only collection helpers, no Streamlit dependency."""
import hashlib
import hmac
import threading
import time
from collections import deque
from contextlib import contextmanager
from collect import CollectionLimit, get_slice, pending_cells

AUTH_SECONDS = 1800
LOGIN_WINDOW = 60
LOGIN_MAX = 20
_login_lock = threading.Lock()
_failures = deque()
_collection_lock = threading.Lock()

def password_configured(secret):
    return isinstance(secret, str) and len(secret) >= 20 and secret != 'DEIN_LANGES_ADMIN_PASSWORT'

def login(secret, candidate):
    if not password_configured(secret):
        return 'disabled', None
    with _login_lock:
        now = time.monotonic()
        while _failures and now - _failures[0] >= LOGIN_WINDOW:
            _failures.popleft()
        if len(_failures) >= LOGIN_MAX:
            return 'limited', None
        if not isinstance(candidate, str) or not hmac.compare_digest(secret.encode(), candidate.encode()):
            _failures.append(now)
            return 'invalid', None
        return 'ok', (hashlib.sha256(secret.encode()).digest(), now + AUTH_SECONDS)

def authorized(secret, grant):
    if not password_configured(secret) or not isinstance(grant, tuple) or len(grant) != 2:
        return False
    digest, expires = grant
    return time.monotonic() < expires and hmac.compare_digest(digest, hashlib.sha256(secret.encode()).digest())

@contextmanager
def collection_lock():
    # Prevent simultaneous collection in this Streamlit server process.
    # Separate server replicas/CLI collectors are not coordinated by this lock.
    if not _collection_lock.acquire(blocking=False):
        raise RuntimeError('Ein anderer Abruf läuft bereits auf diesem Server.')
    try:
        yield
    finally:
        _collection_lock.release()

def run_batch(store, api, dataset, max_cells, progress=None, started=None):
    if max_cells is not None and not 1 <= int(max_cells) <= 30:
        raise ValueError('Maximal 30 Zellen je Etappe oder None für den vollständigen Durchlauf.')
    pending = pending_cells(store, dataset)
    total = len(dataset['institutions']) * (dataset['config']['end'] - dataset['config']['start'] + 1)
    initial = total - len(pending)
    completed = 0
    reason = None
    selected=pending if max_cells is None else pending[:int(max_cells)]
    for inst, year in selected:
        if started: started(inst['name'],year)
        try:
            payload = get_slice(api, dataset['config'], inst['id'], year)
        except CollectionLimit as e:
            reason = str(e)
            break
        # The store commits only after the whole cell has been returned and checked.
        store.put_slice(dataset['id'], inst['id'], year, payload)
        completed += 1
        if progress:
            progress(initial + completed, total, inst['name'], year, api.calls)
    return dict(completed=completed, done=initial+completed, total=total, reason=reason, calls=api.calls, cost_usd=api.cost_usd, cost_reported=api.cost_reported)
