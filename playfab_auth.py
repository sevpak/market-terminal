"""Generic PlayFab login/session cache used to reach any PlayFab-authed
upstream endpoint server-side (currently just /gems/raw-inventory via
gem_poller.py, but written to be reusable for any future PlayFab-authed
endpoint -- shorts, mining, etc. -- per
the internal design notes).

The CustomId (config.PLAYFAB_CUSTOM_ID) is a standing credential --
never logged, never printed, never included in any exception message
re-raised past this module."""

import threading
from datetime import datetime, timedelta, timezone

import requests

import config

PLAYFAB_TITLE_ID = config.PLAYFAB_TITLE_ID
LOGIN_URL = f"https://{PLAYFAB_TITLE_ID}.playfabapi.com/Client/LoginWithCustomID"

# Refresh this long before the real ~24h expiry, so a slow request never
# races a just-expired ticket.
_REFRESH_MARGIN = timedelta(hours=1)

_session = requests.Session()
_lock = threading.Lock()
# Keyed by CustomId so the cache can hold several accounts. Today the app only
# ever uses the default config.PLAYFAB_CUSTOM_ID (the alt-account field was
# removed); the keying is kept because get_session()/invalidate() still take a
# custom_id. {custom_id: (session_ticket, playfab_id, expires_at)}
_cache: dict[str, tuple[str, str, datetime]] = {}
# One login lock per CustomId, so a slow login for one account never stalls
# callers of another. _lock only guards these two dicts, never a network call.
_login_locks: dict[str, threading.Lock] = {}


def _login(custom_id: str):
    resp = _session.post(
        LOGIN_URL,
        json={
            "CustomTags": {"username": "owner"},
            # Deliberately False, unlike the game client's own login
            # (which uses CreateAccount: true). This is a server-side
            # replay against a known-existing account -- a bad/rotated
            # CustomId should fail loudly, not silently spin up a new
            # phantom PlayFab account.
            "CreateAccount": False,
            "CustomId": custom_id,
            "TitleId": PLAYFAB_TITLE_ID,
            "InfoRequestParameters": {
                "ProfileConstraints": {"ShowDisplayName": True},
                "GetPlayerProfile": True,
            },
        },
        timeout=10,
    )
    if resp.status_code == 400:
        # PlayFab's own error for "no account was ever registered with this
        # CustomId" (CreateAccount is deliberately False -- see above). The
        # single most common cause of this specific status here is passing
        # a PlayFabId (a public account identifier, e.g. one shown in this
        # app's admin/login UI) where a CustomId (the private login
        # credential an account was originally created with -- the same
        # kind of value as config.PLAYFAB_CUSTOM_ID) is required.
        # PlayFab has no way to log into an account from its public ID
        # alone, so this raises a clearer error than the raw 400 would.
        raise RuntimeError(
            "PlayFab rejected this CustomId (400) -- it isn't a registered login credential for any "
            "account on this title. This must be the account's actual login CustomId (the same kind of "
            "value as this app's own PLAYFAB_CUSTOM_ID setting), not its PlayFabId."
        )
    resp.raise_for_status()
    data = resp.json()["data"]
    session_ticket = data["SessionTicket"]
    playfab_id = data["PlayFabId"]
    expires_at = datetime.fromisoformat(data["EntityToken"]["TokenExpiration"])
    if expires_at.tzinfo is None:
        expires_at = expires_at.replace(tzinfo=timezone.utc)
    return session_ticket, playfab_id, expires_at


def get_session(custom_id: str | None = None) -> tuple[str, str]:
    """Returns (session_ticket, playfab_id) for the given CustomId (or
    config.PLAYFAB_CUSTOM_ID if omitted), logging in (and caching the
    result under that CustomId) if there's no cached session for it or the
    cached one is within _REFRESH_MARGIN of expiry. Raises on any login
    failure -- no silent fallback. Raises immediately, before touching the
    cache/network, if no CustomId is available."""
    custom_id = custom_id or config.PLAYFAB_CUSTOM_ID
    if not custom_id:
        raise RuntimeError("PLAYFAB_CUSTOM_ID is not set")
    with _lock:
        login_lock = _login_locks.setdefault(custom_id, threading.Lock())
    with login_lock:
        with _lock:
            cached = _cache.get(custom_id)
        if cached is not None:
            ticket, playfab_id, expires_at = cached
            if datetime.now(timezone.utc) < expires_at - _REFRESH_MARGIN:
                return ticket, playfab_id
        ticket, playfab_id, expires_at = _login(custom_id)
        with _lock:
            _cache[custom_id] = (ticket, playfab_id, expires_at)
        return ticket, playfab_id


def invalidate(custom_id: str | None = None) -> None:
    """Clears the cached session for the given CustomId (or
    config.PLAYFAB_CUSTOM_ID if omitted), so the next get_session() call
    for it re-logs-in. Used by callers that get a 401 from a downstream
    PlayFab-authed call."""
    custom_id = custom_id or config.PLAYFAB_CUSTOM_ID
    with _lock:
        _cache.pop(custom_id, None)


def authed_json(send, *args, headers: dict, retry_on_401: bool = True, **kwargs):
    """Calls send(*args, headers=..., **kwargs) -- a requests method such as
    some module's _session.get -- with the default account's PlayFab session
    headers added, retrying exactly once on a 401 (the ticket may be revoked
    server-side before its tracked expiry) unless retry_on_401 is False
    (a money-moving POST that must never be sent twice). Returns the JSON body; raises on
    any other error status."""
    for attempt in range(2):
        session_ticket, playfab_id = get_session()
        resp = send(*args, headers={**headers, "x-playfab-session": session_ticket, "x-playfab-id": playfab_id}, **kwargs)
        if resp.status_code == 401 and attempt == 0 and retry_on_401:
            invalidate()
            continue
        resp.raise_for_status()
        return resp.json()
    raise AssertionError("unreachable")
