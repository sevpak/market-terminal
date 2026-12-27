"""Login via in-game micro-transfer verification -- see
the internal design notes. This module moves
real ELIX (0.0001 per login attempt, refunded immediately after) through
payments -- treat every function here as real-money code, not a toy."""

import base64
import io
import logging
import secrets
from datetime import datetime, timedelta, timezone
from functools import wraps

import pyotp
import qrcode
import qrcode.image.svg
from flask import jsonify, request
from werkzeug.security import check_password_hash

import config
import db
import notifications
import payments
import pro_pricing
from ratelimit import RateLimiter

logger = logging.getLogger("auth")

LOGIN_AMOUNT_ELIX = 0.0001
PRELOGIN_COOKIE = "prelogin"
SESSION_COOKIE = "session_id"
PRELOGIN_TTL_SECONDS = 360
SESSION_TTL_SECONDS = 30 * 24 * 60 * 60
MAX_REFUND_ATTEMPTS = 5
RATE_LIMIT_MAX_ATTEMPTS = 5
RATE_LIMIT_WINDOW_SECONDS = 600
ADMIN_RATE_LIMIT_MAX_ATTEMPTS = 3
ADMIN_RATE_LIMIT_WINDOW_SECONDS = 900
ADMIN_SESSION_PLAYFAB_ID = "__admin__"
DEMO_SESSION_PLAYFAB_ID = "__demo__"
DISPLAY_NAME_MAX_LEN = 32
DISPLAY_NAME_COOLDOWN_SECONDS = 7 * 24 * 60 * 60

# Per-client-IP limiter for start_login calls.
_login_limiter = RateLimiter(RATE_LIMIT_MAX_ATTEMPTS, RATE_LIMIT_WINDOW_SECONDS)

# Separate from _login_limiter above -- the admin-login bypass has its own,
# stricter threshold (see the internal design notes).
_admin_login_limiter = RateLimiter(ADMIN_RATE_LIMIT_MAX_ATTEMPTS, ADMIN_RATE_LIMIT_WINDOW_SECONDS)


def _admin_rate_limited(client_ip: str) -> bool:
    return _admin_login_limiter.check(client_ip)


def evict_stale_rate_limit_entries() -> None:
    """Piggybacks on app.py's existing 60s sweep job -- see issue #145.
    Without this, every distinct IP that has ever attempted a login leaves a
    permanent dict entry in these limiters for the life of the process."""
    _login_limiter.evict_stale()
    _admin_login_limiter.evict_stale()
    _pro_checkout_limiter.evict_stale()


class RateLimited(Exception):
    pass


class UpstreamUnavailable(Exception):
    pass


class InvalidDisplayName(Exception):
    pass


class DisplayNameTaken(Exception):
    pass


class DisplayNameRateLimited(Exception):
    def __init__(self, next_allowed_at: str):
        super().__init__(next_allowed_at)
        self.next_allowed_at = next_allowed_at


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z")


def _fmt_iso_offset(offset_seconds: float) -> str:
    """_now_iso() shifted by offset_seconds (negative for "N seconds ago"),
    formatted the same way -- routes through _now_iso() so tests that mock
    it also control cutoffs computed from this helper."""
    now = datetime.fromisoformat(_now_iso().replace("Z", "+00:00"))
    return (now + timedelta(seconds=offset_seconds)) \
        .isoformat(timespec="milliseconds").replace("+00:00", "Z")


def _rate_limited(client_ip: str) -> bool:
    return _login_limiter.check(client_ip)


def _qr_svg_data_uri(data: str) -> str:
    img = qrcode.make(data, image_factory=qrcode.image.svg.SvgImage)
    buf = io.BytesIO()
    img.save(buf)
    encoded = base64.b64encode(buf.getvalue()).decode("ascii")
    return f"data:image/svg+xml;base64,{encoded}"


def start_login(client_ip: str) -> dict:
    """Begin a login attempt: create an in-game buy-in for LOGIN_AMOUNT_ELIX and
    record it locally. Raises RateLimited or UpstreamUnavailable rather than
    returning a sentinel -- callers (the Flask route) map these to
    429/502."""
    if _rate_limited(client_ip):
        raise RateLimited()

    nonce = secrets.token_urlsafe(24)
    result = payments.start_transfer_request(
        "login_buyin", LOGIN_AMOUNT_ELIX, external_ref=nonce, memo="market-terminal login",
    )
    if result is None:
        raise UpstreamUnavailable()

    db.create_login_request(result["id"], nonce, _now_iso())

    return {
        "qr_svg_data_uri": _qr_svg_data_uri(result["deepLink"]),
        "deep_link": result["deepLink"],
        "expires_at": result["expiresAt"],
        "nonce": nonce,
    }


def _is_owner(playfab_id: str | None) -> bool:
    return bool(config.OWNER_PLAYFAB_ID) and playfab_id == config.OWNER_PLAYFAB_ID


def is_owner_playfab_id(playfab_id: str) -> bool:
    """True for the real owner's game playfab_id (config.OWNER_PLAYFAB_ID)
    or the TOTP admin bypass's session sentinel -- the two identities that
    together mean "the owner." Used by app.py's admin_grants management
    routes to refuse granting/revoking admin on the owner themselves."""
    return _is_owner(playfab_id) or playfab_id == ADMIN_SESSION_PLAYFAB_ID


def is_admin(playfab_id: str | None) -> bool:
    return bool(playfab_id) and db.is_admin(playfab_id)


def has_pro(playfab_id: str | None) -> bool:
    if not playfab_id:
        return False
    if _is_owner(playfab_id) or playfab_id == ADMIN_SESSION_PLAYFAB_ID:
        return True
    if is_admin(playfab_id):
        return True
    return db.pro_subscription_active(playfab_id, _now_iso())


def has_stock_access(playfab_id: str | None) -> bool:
    # Stocks/Gems are hidden by default post-launch, even for Pro -- only an
    # explicit owner grant (or owner/admin via has_pro's own check) unlocks
    # them. See docs/engineering-notes.md "Data, auth, and operations invariants".
    if not playfab_id:
        return False
    if _is_owner(playfab_id) or playfab_id == ADMIN_SESSION_PLAYFAB_ID or is_admin(playfab_id):
        return True
    return db.has_stock_access(playfab_id)


def has_gem_access(playfab_id: str | None) -> bool:
    if not playfab_id:
        return False
    if _is_owner(playfab_id) or playfab_id == ADMIN_SESSION_PLAYFAB_ID or is_admin(playfab_id):
        return True
    return db.has_gem_access(playfab_id)


def _finalize_login(transfer_request_id: str, playfab_id: str, now_iso: str) -> str:
    """Refund the buy-in and create a real session. Returns the new
    session_id. A refund failure does not block session creation -- the
    player already proved ownership; the refund becomes this app's own
    tracked IOU, retried by retry_pending_refunds() (Task 5)."""
    payout = payments.pay_out(
        "login_refund", playfab_id, LOGIN_AMOUNT_ELIX,
        external_ref=f"refund_{transfer_request_id}", idempotency_key=transfer_request_id,
    )
    if payout is None:
        logger.warning(
            "login refund failed inline, queued for retry: request=%s playfab_id=%s amount=%s",
            transfer_request_id, playfab_id, LOGIN_AMOUNT_ELIX,
        )
    try:
        db.set_refund_status(transfer_request_id, "done" if payout is not None else "pending", 0)
    except Exception:
        # The payout attempt itself is already in payment_transactions (payments.py);
        # this row just won't be picked up by retry_pending_refunds, so say so loudly.
        logger.exception(
            "set_refund_status failed -- refund NOT queued for retry, reconcile manually: "
            "request=%s playfab_id=%s paid=%s", transfer_request_id, playfab_id, payout is not None,
        )

    session_id = secrets.token_urlsafe(32)
    expires_at = (datetime.now(timezone.utc) + timedelta(seconds=SESSION_TTL_SECONDS)) \
        .isoformat(timespec="milliseconds").replace("+00:00", "Z")
    db.create_session(session_id, playfab_id, _is_owner(playfab_id), now_iso, expires_at)
    try:
        db.record_login_event(playfab_id, _is_owner(playfab_id), "transfer", now_iso)
    except Exception:
        logger.exception("record_login_event failed after successful login: playfab_id=%s", playfab_id)
    return session_id


def check_login_status(nonce: str | None) -> dict:
    """Look up a login attempt strictly by the server-set nonce -- never by
    a client-supplied request id. Returns {"status", "is_owner"}, plus a
    private "_session_id" key on a freshly-confirmed result (the Flask
    route uses it to set the session cookie, then strips it before
    responding to the client)."""
    if not nonce:
        return {"status": "no_pending_login", "is_owner": False}

    row = db.get_login_request_by_nonce(nonce)
    if row is None:
        return {"status": "no_pending_login", "is_owner": False}

    if row["status"] != "pending":
        return {"status": row["status"], "is_owner": _is_owner(row["playfab_id"])}

    upstream = payments.poll_transfer_request(row["transfer_request_id"])
    if upstream is None:
        return {"status": "pending", "is_owner": False}  # transient failure, stay pending

    upstream_status = upstream["status"]
    if upstream_status == "pending":
        return {"status": "pending", "is_owner": False}

    now = _now_iso()
    if upstream_status == "confirmed":
        playfab_id = upstream["fromPlayFabId"]
        won_claim = db.claim_login_request(row["transfer_request_id"], "confirmed", playfab_id, now)
        if not won_claim:
            # Another concurrent call already claimed this request and
            # performed the refund/session-creation side effect -- don't
            # duplicate them. The winning call's own response carries the
            # new session; this one just reports the now-confirmed state.
            return {"status": "confirmed", "is_owner": _is_owner(playfab_id)}
        session_id = _finalize_login(row["transfer_request_id"], playfab_id, now)
        return {"status": "confirmed", "is_owner": _is_owner(playfab_id), "_session_id": session_id}

    # anything else the game might report is treated as a terminal non-confirmed
    # outcome -- never pass an arbitrary upstream string through
    # unvalidated, since the frontend only knows how to terminate on a
    # fixed set of values.
    final_status = upstream_status if upstream_status in ("denied", "expired") else "expired"
    db.update_login_request_status(row["transfer_request_id"], final_status, None, now)
    return {"status": final_status, "is_owner": False}


def current_session(req) -> dict | None:
    session_id = req.cookies.get(SESSION_COOKIE)
    if not session_id:
        return None
    session = db.get_session(session_id)
    if session is None:
        return None
    if session["expires_at"] < _now_iso():
        return None
    if session["is_owner"] and session["view_as_demo"]:
        # The real owner, viewing the site as an ordinary free user. Mask the
        # identity here -- the single chokepoint every auth check funnels
        # through -- so has_pro/is_admin/require_* all cascade with no other
        # change. real_playfab_id/viewing_as_demo let is_real_owner() and the
        # demo-view routes still recognise the owner behind the mask.
        return {
            **session,
            "playfab_id": DEMO_SESSION_PLAYFAB_ID,
            "is_owner": 0,
            "real_playfab_id": session["playfab_id"],
            "viewing_as_demo": True,
        }
    return session


def is_real_owner(session: dict | None) -> bool:
    """True when the human behind `session` is the owner -- directly (is_owner
    row) or while that owner is in demo-view (is_owner masked to 0, but
    viewing_as_demo marks the real identity). The demo-view toggle and
    fake-pay routes gate on this instead of require_owner, which would 403 the
    exit call on the masked identity. A viewing_as_demo key can only have been
    put on the dict by current_session's own derivation above, which fires
    only for a row with is_owner=1 -- so trusting it is not a hole."""
    if not session:
        return False
    return bool(session["is_owner"] or session.get("viewing_as_demo"))


def require_owner(view):
    @wraps(view)
    def wrapped(*args, **kwargs):
        session = current_session(request)
        if session is None:
            return jsonify({"error": "not_logged_in"}), 401
        if not session["is_owner"]:
            return jsonify({"error": "not_owner"}), 403
        return view(*args, **kwargs)

    return wrapped


def require_admin_or_owner(view):
    @wraps(view)
    def wrapped(*args, **kwargs):
        session = current_session(request)
        if session is None:
            return jsonify({"error": "not_logged_in"}), 401
        if not session["is_owner"] and not is_admin(session["playfab_id"]):
            return jsonify({"error": "not_admin"}), 403
        return view(*args, **kwargs)

    return wrapped


def require_logged_in(view):
    @wraps(view)
    def wrapped(*args, **kwargs):
        if current_session(request) is None:
            return jsonify({"error": "not_logged_in"}), 401
        return view(*args, **kwargs)

    return wrapped


def _require_market_access(view, check):
    @wraps(view)
    def wrapped(*args, **kwargs):
        session = current_session(request)
        if session is None:
            return jsonify({"error": "not_logged_in"}), 401
        if not check(session["playfab_id"]):
            return jsonify({"error": "pro_required"}), 403
        return view(*args, **kwargs)
    return wrapped


def require_stock_access(view):
    return _require_market_access(view, has_stock_access)


def require_gem_access(view):
    return _require_market_access(view, has_gem_access)


def require_pro(view):
    return _require_market_access(view, has_pro)


def require_secret_access(view):
    @wraps(view)
    def wrapped(*args, **kwargs):
        session = current_session(request)
        if session is None:
            return jsonify({"error": "not_logged_in"}), 401
        if not session["is_owner"] and not db.has_secret_access(session["playfab_id"]):
            return jsonify({"error": "no_secret_access"}), 403
        return view(*args, **kwargs)

    return wrapped


def logout(req) -> None:
    session_id = req.cookies.get(SESSION_COOKIE)
    if session_id:
        db.delete_session(session_id)


def retry_pending_refunds() -> None:
    """Background job (see app.py's APScheduler wiring in Task 6) that
    retries any login refund that failed inline in _finalize_login. A
    refund past MAX_REFUND_ATTEMPTS is a real, if tiny, outstanding
    liability -- logged loudly rather than retried forever."""
    for row in db.pending_refunds(MAX_REFUND_ATTEMPTS):
        transfer_request_id = row["transfer_request_id"]
        try:
            payout = payments.pay_out(
                "login_refund", row["playfab_id"], LOGIN_AMOUNT_ELIX,
                external_ref=f"refund_{transfer_request_id}", idempotency_key=transfer_request_id,
            )
            attempts = row["refund_attempts"] + 1
            if payout is not None:
                db.set_refund_status(transfer_request_id, "done", attempts)
            elif attempts >= MAX_REFUND_ATTEMPTS:
                db.set_refund_status(transfer_request_id, "failed", attempts)
                logger.error(
                    "login refund permanently failed after %d attempts: request=%s playfab_id=%s amount=%s",
                    attempts, transfer_request_id, row["playfab_id"], LOGIN_AMOUNT_ELIX,
                )
            else:
                db.set_refund_status(transfer_request_id, "retrying", attempts)
        except Exception:
            logger.exception(
                "retry_pending_refunds: unexpected error processing request %s",
                transfer_request_id,
            )


def admin_login(client_ip: str, password: str, code: str) -> str | None:
    """Owner-only bypass for when the game's buy-in login is structurally
    impossible (the registered dev app is under the owner's own account --
    the game refuses to let you approve a transfer into an account you already
    control). Requires BOTH the owner's password (checked against
    config.ADMIN_PASSWORD_HASH) and a TOTP code (config.ADMIN_TOTP_SECRET),
    so a lucky 6-digit guess alone can't get in; either secret unset means
    always reject. On success, creates a real auth_sessions row with
    is_owner=True directly, skipping payments entirely. See
    the internal design notes."""
    if _admin_rate_limited(client_ip):
        raise RateLimited()

    if not config.ADMIN_TOTP_SECRET or not config.ADMIN_PASSWORD_HASH:
        return None

    try:
        # Both checks always run, so the response time doesn't reveal which failed.
        password_ok = check_password_hash(config.ADMIN_PASSWORD_HASH, password)
        code_ok = pyotp.TOTP(config.ADMIN_TOTP_SECRET).verify(code, valid_window=1)
    except Exception:
        logger.warning("admin_login: malformed admin secret/hash or input, client_ip=%s", client_ip)
        return None

    if not (password_ok and code_ok):
        logger.warning("admin_login: invalid credentials from client_ip=%s", client_ip)
        return None

    now_iso = _now_iso()
    session_id = secrets.token_urlsafe(32)
    expires_at = (datetime.now(timezone.utc) + timedelta(seconds=SESSION_TTL_SECONDS)) \
        .isoformat(timespec="milliseconds").replace("+00:00", "Z")
    db.create_session(session_id, ADMIN_SESSION_PLAYFAB_ID, True, now_iso, expires_at)
    try:
        db.record_login_event(ADMIN_SESSION_PLAYFAB_ID, True, "admin", now_iso)
    except Exception:
        logger.exception("record_login_event failed after successful admin login")
    return session_id


def set_display_name(playfab_id: str, raw_name: str) -> str:
    """Validate and claim a display name for playfab_id. Returns the
    stored (trimmed) name on success. Raises InvalidDisplayName,
    DisplayNameTaken, or DisplayNameRateLimited -- see
    the internal design notes."""
    if playfab_id == DEMO_SESSION_PLAYFAB_ID:
        # The demo session must not be able to permanently claim a
        # globally-unique display name a real player wants.
        raise InvalidDisplayName()
    name = "".join(ch for ch in raw_name if ch.isprintable()).strip()
    if not name or len(name) > DISPLAY_NAME_MAX_LEN:
        raise InvalidDisplayName()

    now_iso = _now_iso()
    cooldown_cutoff_iso = (datetime.now(timezone.utc) - timedelta(seconds=DISPLAY_NAME_COOLDOWN_SECONDS)) \
        .isoformat(timespec="milliseconds").replace("+00:00", "Z")

    result = db.claim_display_name(playfab_id, name, now_iso, cooldown_cutoff_iso)
    if result == "taken":
        raise DisplayNameTaken()
    if result == "rate_limited":
        last_changed = db.display_name_last_changed_at(playfab_id)
        next_allowed_at = (
            datetime.fromisoformat(last_changed.replace("Z", "+00:00"))
            + timedelta(seconds=DISPLAY_NAME_COOLDOWN_SECONDS)
        ).isoformat(timespec="milliseconds").replace("+00:00", "Z")
        raise DisplayNameRateLimited(next_allowed_at)

    stored_name = db.current_display_name(playfab_id)
    assert stored_name is not None, "claim_display_name returned claimed/unchanged but no row exists"
    return stored_name


def reconcile_stale_pending_logins() -> None:
    """Safety net for a login the game confirmed (or resolved) but whose browser
    never polled again to learn that -- the approving device (phone) isn't
    the polling device (desktop) in this QR flow, and the tab can close or
    the network can drop in between. Without this sweep, such a row stays
    'pending' forever on our side while real ELIX already moved on the game's,
    with no refund ever attempted and nothing to show for it."""
    cutoff = (datetime.now(timezone.utc) - timedelta(seconds=PRELOGIN_TTL_SECONDS)) \
        .isoformat(timespec="milliseconds").replace("+00:00", "Z")
    for row in db.stale_pending_logins(cutoff):
        try:
            upstream = payments.poll_transfer_request(row["transfer_request_id"])
            if upstream is None:
                continue  # transient upstream failure -- retry next sweep

            upstream_status = upstream["status"]
            now = _now_iso()
            if upstream_status == "confirmed":
                playfab_id = upstream["fromPlayFabId"]
                won_claim = db.claim_login_request(row["transfer_request_id"], "confirmed", playfab_id, now)
                if won_claim:
                    _finalize_login(row["transfer_request_id"], playfab_id, now)
            elif upstream_status == "pending":
                continue  # still genuinely pending upstream, try again next sweep
            else:
                final_status = upstream_status if upstream_status in ("denied", "expired") else "expired"
                db.claim_login_request(row["transfer_request_id"], final_status, None, now)
        except Exception:
            logger.exception(
                "reconcile_stale_pending_logins: unexpected error processing request %s",
                row.get("transfer_request_id"),
            )


LOGIN_REQUEST_RETENTION_SECONDS = 30 * 24 * 60 * 60


def prune_old_records() -> None:
    """Periodic housekeeping (see app.py's hourly job) -- see issue #131.
    Deletes resolved login_requests older than LOGIN_REQUEST_RETENTION_SECONDS
    and any auth_sessions past their own expiry. login_events (the
    permanent login audit log) is untouched -- see docs/engineering-notes.md's note on why
    that table is a deliberate exception to pruning."""
    cutoff = (datetime.now(timezone.utc) - timedelta(seconds=LOGIN_REQUEST_RETENTION_SECONDS)) \
        .isoformat(timespec="milliseconds").replace("+00:00", "Z")
    db.prune_old_login_requests(cutoff)
    db.prune_expired_sessions(_now_iso())


class PurchaseNotFound(Exception):
    pass


class PurchaseForbidden(Exception):
    pass


PRO_PLAN_DAYS = {k: days for k, (_amt, days) in config.PRO_PLANS.items()}

_pro_checkout_limiter = RateLimiter(max_attempts=10, window_seconds=300)


def start_pro_checkout(playfab_id: str, client_ip: str, plan: str) -> dict:
    """Begin a Pro purchase: create an in-game buy-in for the plan's
    cash-anchored ELIX amount (pro_pricing.quote) and record it locally as a pending pro_purchases row.
    Unlike start_login's LOGIN_AMOUNT_ELIX buy-in, this payment is kept as
    real payment on confirmation -- there is no refund path here."""
    if plan not in config.PRO_PLANS:
        raise ValueError("unknown_plan")
    if playfab_id == DEMO_SESSION_PLAYFAB_ID:
        # Real ELIX / partner_api checkout is never valid for the demo
        # identity -- it would create a live transfer request that can never
        # confirm. The fake-pay path is start_demo_pro_checkout.
        raise ValueError("demo_session")
    if _pro_checkout_limiter.check(client_ip):
        raise RateLimited()
    # Raises pro_pricing.PriceUnavailable (route -> 503) before anything is
    # charged when the ELIX price is missing or >30 min old.
    q = pro_pricing.quote(plan, _now_iso())
    amount = q["elix"]
    nonce = secrets.token_urlsafe(24)
    result = payments.start_transfer_request(
        "pro_purchase", amount, external_ref=nonce, memo=f"market-terminal pro {plan}",
    )
    if result is None:
        raise UpstreamUnavailable()
    db.create_pro_purchase(result["id"], playfab_id, plan, amount, _now_iso(),
                           cash_anchor=q["cash"], elix_price_used=q["elix_price"])
    return {
        "request_id": result["id"],
        "deep_link": result["deepLink"],
        "qr_svg_data_uri": _qr_svg_data_uri(result["deepLink"]),
        "expires_at": result["expiresAt"],
        "amount_elix": amount,
        "plan": plan,
    }


def _notify_pro_purchase(playfab_id: str, plan: str, was_active: bool, expires_at: str) -> None:
    """was_active distinguishes a fresh activation from stacking more time
    onto an already-active subscription (db.extend_pro_subscription stacks
    rather than overwrites)."""
    plan_label = f"{plan.capitalize()} plan"
    if was_active:
        notifications.notify(
            playfab_id, "pro_extended",
            f"Pro extended ({plan_label}), now expires {expires_at}.",
        )
    else:
        notifications.notify(
            playfab_id, "pro_activated",
            f"Pro activated ({plan_label}), expires {expires_at}.",
        )


def start_demo_pro_checkout(plan: str) -> dict:
    """Fake-pay path for the owner's demo-view session: no partner_api
    round-trip, just the same confirmed-purchase writes check_pro_checkout
    performs, so __demo__ gets a real (stackable, expiring) pro_subscriptions
    row plus a pro_purchases row. The Flask route enforces that this is only
    reachable from a demo-view session owned by the real owner."""
    if plan not in config.PRO_PLANS:
        raise ValueError("unknown_plan")
    now = _now_iso()
    q = pro_pricing.quote(plan, now)
    req_id = f"demo_{secrets.token_urlsafe(16)}"
    db.create_pro_purchase(req_id, DEMO_SESSION_PLAYFAB_ID, plan, q["elix"], now,
                           cash_anchor=q["cash"], elix_price_used=q["elix_price"])
    if db.confirm_pro_purchase(req_id, now):
        was_active = db.pro_subscription_active(DEMO_SESSION_PLAYFAB_ID, now)
        db.extend_pro_subscription(DEMO_SESSION_PLAYFAB_ID, PRO_PLAN_DAYS[plan], now)
        expires_at = db.pro_subscription_expires_at(DEMO_SESSION_PLAYFAB_ID)
        _notify_pro_purchase(DEMO_SESSION_PLAYFAB_ID, plan, was_active, expires_at)
    return {
        "status": "confirmed",
        "expires_at": db.pro_subscription_expires_at(DEMO_SESSION_PLAYFAB_ID),
    }


def check_pro_checkout(playfab_id: str, request_id: str) -> dict:
    """Poll a pending Pro purchase by its upstream request id (ownership-checked
    against the calling session's playfab_id). Confirms and extends the
    subscription (via db.extend_pro_subscription, which stacks on top of any
    existing unexpired subscription) the first time upstream reports
    confirmed -- db.confirm_pro_purchase is the idempotency guard, so a
    second poll after confirmation never double-extends. Confirm and extend
    are separate writes: a crash between them (very unlikely) leaves a paid
    purchase without credited time, recoverable via the owner pro/adjust
    endpoint."""
    row = db.get_pro_purchase(request_id)
    if row is None:
        raise PurchaseNotFound()
    if row["playfab_id"] != playfab_id:
        raise PurchaseForbidden()
    if row["status"] == "confirmed":
        return {"status": "confirmed", "expires_at": db.pro_subscription_expires_at(playfab_id)}
    if row["status"] in ("expired", "denied"):
        return {"status": "expired", "expires_at": db.pro_subscription_expires_at(playfab_id)}

    upstream = payments.poll_transfer_request(request_id)
    if upstream is None or upstream["status"] == "pending":
        return {"status": "pending", "expires_at": None}

    now = _now_iso()
    if upstream["status"] == "confirmed":
        if db.confirm_pro_purchase(request_id, now):
            was_active = db.pro_subscription_active(playfab_id, now)
            db.extend_pro_subscription(playfab_id, PRO_PLAN_DAYS[row["plan"]], now)
            expires_at = db.pro_subscription_expires_at(playfab_id)
            _notify_pro_purchase(playfab_id, row["plan"], was_active, expires_at)
        return {"status": "confirmed", "expires_at": db.pro_subscription_expires_at(playfab_id)}

    db.set_pro_purchase_status(request_id, "expired")
    return {"status": "expired", "expires_at": db.pro_subscription_expires_at(playfab_id)}


PRO_PURCHASE_RECONCILE_AGE_SECONDS = 120


def reconcile_pending_pro_purchases() -> None:
    """Safety net for a Pro purchase the game confirmed (or resolved) but whose
    client stopped polling before learning that -- mirrors
    reconcile_stale_pending_logins's cutoff/per-row-error idiom."""
    cutoff = _fmt_iso_offset(-PRO_PURCHASE_RECONCILE_AGE_SECONDS)
    for row in db.pending_pro_purchases(cutoff):
        try:
            upstream = payments.poll_transfer_request(row["transfer_request_id"])
            if upstream is None or upstream["status"] == "pending":
                continue
            now = _now_iso()
            if upstream["status"] == "confirmed":
                if db.confirm_pro_purchase(row["transfer_request_id"], now):
                    was_active = db.pro_subscription_active(row["playfab_id"], now)
                    db.extend_pro_subscription(row["playfab_id"], PRO_PLAN_DAYS[row["plan"]], now)
                    expires_at = db.pro_subscription_expires_at(row["playfab_id"])
                    _notify_pro_purchase(row["playfab_id"], row["plan"], was_active, expires_at)
            else:
                db.set_pro_purchase_status(row["transfer_request_id"], "expired")
        except Exception:
            logger.exception("reconcile_pending_pro_purchases: error on %s", row["transfer_request_id"])


PRO_EXPIRING_WARNING_DAYS = 3


def check_pro_expiring_notifications() -> None:
    """Daily sweep: warns a user once per distinct expires_at value when
    their Pro subscription is within PRO_EXPIRING_WARNING_DAYS of lapsing.
    Dedup is by checking whether a pro_expiring notification already
    mentions this exact expires_at -- an extension changes expires_at, so
    a fresh extension naturally gets its own warning later."""
    now = _now_iso()
    cutoff = _fmt_iso_offset(PRO_EXPIRING_WARNING_DAYS * 86400)
    for row in db.pro_subscriptions_expiring_soon(now, cutoff):
        playfab_id, expires_at = row["playfab_id"], row["expires_at"]
        if db.has_pro_expiring_notification_for(playfab_id, expires_at):
            continue
        notifications.notify(
            playfab_id, "pro_expiring",
            f"Your Pro subscription expires {expires_at}.",
        )
