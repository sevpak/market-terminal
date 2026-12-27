"""
Client for the game's Partner API: token price lookups, plus the
transfer-request/payout endpoints used by auth.py's fixed-amount
(0.0001 ELIX) login flow, Pro purchases, and the owner-only manual send
(app.py's /api/admin/payouts). General-purpose payment/casino-style
integration on top of this API is deliberately out of scope -- see
docs/engineering-notes.md.

Credentials (from registering a developer app at the game's developer portal) must be
supplied via environment variables -- never hardcode them, never send them
to the browser/dashboard frontend:

    PARTNER_APP_KEY=app_live_xxxxxxxx
    PARTNER_APP_SECRET=xxxxxxxx

If these aren't set, every function here is a no-op and the rest of the
tracker works exactly as before, just without the extended per-token feed.
"""

import logging
import requests

import config

BASE_URL = config.UPSTREAM_BASE_URL

# Reused across calls for keep-alive connection pooling, same rationale as
# poller.py's _session (issue [perf-2026-08-03-cpu]).
_session = requests.Session()

logger = logging.getLogger("partner_api")


def configured() -> bool:
    return bool(config.PARTNER_APP_KEY) and bool(config.PARTNER_APP_SECRET)


def _headers():
    return {
        "x-app-key": config.PARTNER_APP_KEY,
        "x-app-secret": config.PARTNER_APP_SECRET,
        "Content-Type": "application/json",
    }


def create_transfer_request(
    amount: float, kind: str = "elix", ticker: str | None = None,
    external_ref: str | None = None, memo: str | None = None,
) -> dict | None:
    """POST /api/v1/transfer-requests -- creates a buy-in the player must
    approve in the game app. Returns None on any failure; callers must treat
    that as 'could not start this login attempt,' not retry blindly."""
    if not configured():
        logger.warning("PARTNER_APP_KEY/PARTNER_APP_SECRET not set -- cannot create transfer request")
        return None

    body = {"amount": amount, "kind": kind}
    if kind == "token":
        body["ticker"] = ticker
    if external_ref:
        body["external_ref"] = external_ref
    if memo:
        body["memo"] = memo

    headers = _headers()
    if external_ref:
        headers["Idempotency-Key"] = external_ref

    try:
        resp = _session.post(f"{BASE_URL}/api/v1/transfer-requests", json=body, headers=headers, timeout=10)
        resp.raise_for_status()
        return resp.json()
    except Exception as exc:  # noqa: BLE001
        logger.warning("partner API transfer-request creation failed: %s", exc)
        return None


def get_transfer_request(request_id: str) -> dict | None:
    """GET /api/v1/transfer-requests/:id -- poll a buy-in's status."""
    if not configured():
        logger.warning("PARTNER_APP_KEY/PARTNER_APP_SECRET not set -- cannot poll transfer request")
        return None

    try:
        resp = _session.get(f"{BASE_URL}/api/v1/transfer-requests/{request_id}", headers=_headers(), timeout=10)
        if resp.status_code == 404:
            return None
        resp.raise_for_status()
        return resp.json()
    except Exception as exc:  # noqa: BLE001
        logger.warning("partner API transfer-request lookup failed for %s: %s", request_id, exc)
        return None


def create_payout(
    to_playfab_id: str, amount: float, kind: str = "elix", ticker: str | None = None,
    external_ref: str | None = None, memo: str | None = None, idempotency_key: str | None = None,
) -> dict | None:
    """POST /api/v1/payouts -- pays a player immediately from this app's
    account, no confirmation. Callers moving real value back to a player
    (e.g. a login refund) must always pass idempotency_key, so a retried
    call can't double-pay."""
    if not configured():
        logger.warning("PARTNER_APP_KEY/PARTNER_APP_SECRET not set -- cannot create payout")
        return None

    body = {"toPlayFabId": to_playfab_id, "amount": amount, "kind": kind}
    if kind == "token":
        body["ticker"] = ticker
    if external_ref:
        body["external_ref"] = external_ref
    if memo:
        body["memo"] = memo

    headers = _headers()
    if idempotency_key:
        headers["Idempotency-Key"] = idempotency_key

    try:
        resp = _session.post(f"{BASE_URL}/api/v1/payouts", json=body, headers=headers, timeout=10)
        resp.raise_for_status()
        return resp.json()
    except Exception as exc:  # noqa: BLE001
        logger.warning("partner API payout failed for %s: %s", to_playfab_id, exc)
        return None
