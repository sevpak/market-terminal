"""Money movement + its audit trail. The single seam between the app's
business logic (auth.py) and partner_api.py's raw HTTP transport: every
real-value in-game transfer or payout goes through here and is recorded to
db.payment_transactions. partner_api.py stays a pure HTTP client and is
imported by NOTHING ELSE (a test enforces this) -- app.py's /api/status
uses payments.configured() rather than reaching past this module.

Every ledger write is wrapped so a DB failure logs and is swallowed: a
broken ledger must never change a payment's outcome, which is always
exactly what partner_api reported.
"""

import json
import logging
from datetime import datetime, timezone

import db
import partner_api

logger = logging.getLogger("payments")

_TERMINAL = {"confirmed", "denied", "expired"}


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z")


def configured() -> bool:
    return partner_api.configured()


def start_transfer_request(purpose, amount, *, external_ref, memo, kind="elix", ticker=None):
    result = partner_api.create_transfer_request(
        amount=amount, kind=kind, ticker=ticker, external_ref=external_ref, memo=memo,
    )
    if result is not None:
        try:
            db.record_payment_transaction(
                direction="in", purpose=purpose, kind=kind, amount=amount, ticker=ticker,
                transfer_request_id=result.get("id"), external_ref=external_ref, playfab_id=None,
                memo=memo, status="created", raw_response=json.dumps(result), now_iso=_now_iso(),
            )
        except Exception:
            logger.exception("payment_transactions: failed to record transfer-request %s", external_ref)
    return result


def poll_transfer_request(transfer_request_id):
    upstream = partner_api.get_transfer_request(transfer_request_id)
    if upstream is None:
        return None
    status = upstream.get("status")
    if status and status != "pending":
        try:
            db.settle_payment_transaction(
                transfer_request_id, status if status in _TERMINAL else "expired",
                upstream.get("fromPlayFabId"), json.dumps(upstream), _now_iso(),
            )
        except Exception:
            logger.exception("payment_transactions: failed to settle %s", transfer_request_id)
    return upstream


def pay_out(purpose, to_playfab_id, amount, *, external_ref, idempotency_key, kind="elix",
            ticker=None, memo=None):
    result = partner_api.create_payout(
        to_playfab_id=to_playfab_id, amount=amount, kind=kind, ticker=ticker,
        external_ref=external_ref, memo=memo, idempotency_key=idempotency_key,
    )
    try:
        db.record_payment_transaction(
            direction="out", purpose=purpose, kind=kind, amount=amount, ticker=ticker,
            transfer_request_id=None, external_ref=external_ref, playfab_id=to_playfab_id, memo=memo,
            status="paid" if result is not None else "error",
            raw_response=json.dumps(result) if result is not None else "partner_api returned None",
            now_iso=_now_iso(),
        )
    except Exception:
        logger.exception("payment_transactions: failed to record payout %s", external_ref)
    return result
