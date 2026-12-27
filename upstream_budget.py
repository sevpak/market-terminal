"""Shared pacing for background calls on the game's per-IP public request budget.

The game allows 1000 requests / 60 s per server IP across every public endpoint
(UPSTREAM_BASE_URL explorer/stocks/gems/terminal/partner, NETWORK_API_BASE names/relay);
PlayFab-authed calls have their own per-account budget. Unpaced sweeps used to
spend the whole minute in ~3 s and get every other caller refused (incl. a
sign-up payment).

BudgetAdapter, mounted on a module's requests.Session, gates *background*
public GETs (outside a Flask request, no x-playfab-session header, upstream host):
a process-wide min gap of 1/UPSTREAM_BUDGET_RPS, a pause while the game reports fewer
than UPSTREAM_BUDGET_RESERVE requests left or after a 429, and one retry of a
429'd GET after the pause. Page-triggered lookups, non-GETs and authed calls
never wait. UPSTREAM_BUDGET_RPS=0 turns all of it off.
"""

import logging
import threading
import time
from urllib.parse import urlsplit

from flask import has_request_context
from requests.adapters import HTTPAdapter

import config

logger = logging.getLogger("upstream_budget")

HOSTS = tuple(urlsplit(u).hostname for u in (config.UPSTREAM_BASE_URL, config.NETWORK_API_BASE))
MAX_PAUSE = 60.0  # one window; caps any upstream-requested wait
# A background caller that must not wait (the cursorless stock trade tape) sets
# this header; it is stripped before sending and the response still observed.
PRIORITY_HEADER = "X-Upstream-Budget-Priority"

_lock = threading.Lock()
_next_slot = 0.0      # monotonic time the next background request may go
_paused_until = 0.0   # monotonic; background requests wait until then
_low_remaining = None  # lowest ratelimit-remaining seen (for ops checks)


def _enabled() -> bool:
    return config.UPSTREAM_BUDGET_RPS > 0


def _is_upstream(url: str) -> bool:
    return urlsplit(url).hostname in HOSTS


def _is_authed(request) -> bool:
    return "x-playfab-session" in request.headers


def _background(request) -> bool:
    priority = request.headers.pop(PRIORITY_HEADER, None) is not None
    return (
        _enabled() and request.method == "GET" and _is_upstream(request.url)
        and not _is_authed(request) and not has_request_context() and not priority
    )


def _wait_for_slot() -> None:
    global _next_slot
    while True:
        with _lock:
            now = time.monotonic()
            start = max(now, _paused_until, _next_slot)
            if start <= now:
                _next_slot = now + 1.0 / config.UPSTREAM_BUDGET_RPS
                return
        time.sleep(min(start - now, MAX_PAUSE))


def _header_secs(resp, name):
    try:
        return min(max(float(resp.headers[name]), 0.0), MAX_PAUSE)
    except (KeyError, TypeError, ValueError):
        return None


def _pause(secs: float, why: str) -> None:
    global _paused_until
    with _lock:
        now = time.monotonic()
        until = now + secs
        if until > _paused_until:
            was_paused = _paused_until > now
            _paused_until = until
            if not was_paused:  # one line per pause, not one per response that extends it
                logger.info("upstream budget: pausing background calls %.0fs (%s)", secs, why)


def observe(resp) -> None:
    """Read the game's rate-limit headers off any public response."""
    global _low_remaining
    if not _enabled():
        return
    if resp.status_code == 429:
        secs = _header_secs(resp, "retry-after")
        if secs is None:
            secs = _header_secs(resp, "ratelimit-reset")
        _pause(MAX_PAUSE if secs is None else secs, "429")
        return
    try:
        remaining = int(resp.headers["ratelimit-remaining"])
    except (KeyError, TypeError, ValueError):
        return
    with _lock:
        if _low_remaining is None or remaining < _low_remaining:
            _low_remaining = remaining
    if remaining < config.UPSTREAM_BUDGET_RESERVE:
        secs = _header_secs(resp, "ratelimit-reset")
        _pause(MAX_PAUSE if secs is None else secs, f"{remaining} left")


def low_remaining_and_reset():
    """Lowest ratelimit-remaining seen since the last call; resets it."""
    global _low_remaining
    with _lock:
        low, _low_remaining = _low_remaining, None
    return low


class BudgetAdapter(HTTPAdapter):
    def send(self, request, **kwargs):
        if _is_authed(request) or not _is_upstream(request.url):
            return super().send(request, **kwargs)
        background = _background(request)
        if background:
            _wait_for_slot()
        resp = super().send(request, **kwargs)
        observe(resp)
        if background and resp.status_code == 429:
            resp.close()
            _wait_for_slot()  # waits out the pause observe() just set
            resp = super().send(request, **kwargs)
            observe(resp)
        return resp


def mount(session, pool_maxsize: int | None = None):
    """Mount BudgetAdapter on a session (keeping a sized pool if given)."""
    adapter = BudgetAdapter(pool_maxsize=pool_maxsize) if pool_maxsize else BudgetAdapter()
    session.mount("https://", adapter)
    session.mount("http://", adapter)
    return adapter
