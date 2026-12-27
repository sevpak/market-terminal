"""One paced HTTP client for the names.elix / relay.elix public APIs.

Upstream allows 1000 requests per 60 s per IP (`ratelimit-*` headers). We stay
far below: >= MIN_INTERVAL between requests, a full pause until
`ratelimit-reset` when `ratelimit-remaining` drops under LOW_WATER, and on a
429 the rest of the cycle is skipped (every job calls reset_cycle() first).
"""

import logging
import threading
import time

import requests

import config
import upstream_budget
from terminal_poller import HEADERS

logger = logging.getLogger("network_client")

MIN_INTERVAL = 0.2  # ~5 req/s
LOW_WATER = 100
MAX_WAIT = 60.0  # cap on any upstream-requested pause
MAX_FAILS = 3  # consecutive 5xx/timeouts that stop a cycle

_session = requests.Session()
upstream_budget.mount(_session)  # paced: shared upstream budget (upstream_budget.py)
_lock = threading.Lock()
_last = 0.0  # monotonic time of the last request
_blocked_until = 0.0  # after a 429: no calls, on any thread, until then
_tls = threading.local()  # per-job (per-thread) stopped flag + failure streak


class RateLimited(Exception):
    pass


def set_session(session):
    global _session
    _session = session


def reset_cycle():
    """Clear this thread's stop flag and failure streak (not a 429 block)."""
    _tls.stopped = False
    _tls.fails = 0


def _wait_secs(resp):
    for h in ("retry-after", "ratelimit-reset"):
        try:
            return min(float(resp.headers[h]), MAX_WAIT)
        except (KeyError, ValueError):
            pass
    return MAX_WAIT


def _fetch(url):
    global _last, _blocked_until
    wait = MIN_INTERVAL - (time.monotonic() - _last)
    if wait > 0:
        time.sleep(wait)
    try:
        resp = _session.get(url, timeout=10, headers=HEADERS)
    finally:
        _last = time.monotonic()
    if resp.status_code == 429:
        _blocked_until = time.monotonic() + _wait_secs(resp)
        raise RateLimited(url)
    try:
        if int(resp.headers.get("ratelimit-remaining", LOW_WATER)) < LOW_WATER:
            time.sleep(min(float(resp.headers.get("ratelimit-reset", 1)), MAX_WAIT))
    except ValueError:
        pass
    if resp.status_code >= 500:
        raise RuntimeError(f"HTTP {resp.status_code}")
    if resp.status_code >= 400:
        logger.warning("network GET %s -> %s", url, resp.status_code)
        return None
    return resp.json()


def is_stopped() -> bool:
    """This thread's cycle is stopped, or a 429 block is active (all threads)."""
    return getattr(_tls, "stopped", False) or time.monotonic() < _blocked_until


def get_json(path):
    """GET config.NETWORK_API_BASE + path. None on 429 (blocks all threads for
    Retry-After/ratelimit-reset, max 60 s), on an HTTP/network error, or when
    this thread's cycle is stopped (429, or 3 failures in a row)."""
    if getattr(_tls, "stopped", False):
        return None
    with _lock:
        if time.monotonic() < _blocked_until:
            return None
        try:
            out = _fetch(config.NETWORK_API_BASE + path)
            _tls.fails = 0
            return out
        except RateLimited:
            _tls.stopped = True
            logger.error("network API 429 on %s; skipping rest of this cycle", path)
        except Exception as exc:  # noqa: BLE001
            _tls.fails = getattr(_tls, "fails", 0) + 1
            if _tls.fails >= MAX_FAILS:
                _tls.stopped = True
            logger.error("network GET %s failed (%d in a row): %s", path, _tls.fails, exc)
        return None
