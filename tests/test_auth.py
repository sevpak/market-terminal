from unittest.mock import patch

import pytest

from werkzeug.security import generate_password_hash

import config
import db

ADMIN_PW = "correct horse battery"
_ADMIN_PW_HASH = generate_password_hash(ADMIN_PW)


@pytest.fixture(autouse=True)
def _admin_password(monkeypatch):
    monkeypatch.setattr(config, "ADMIN_PASSWORD_HASH", _ADMIN_PW_HASH)


@pytest.fixture
def isolated_db(tmp_path, monkeypatch):
    monkeypatch.setattr(db, "DB_PATH", str(tmp_path / "test.db"))
    db.init_db()


def test_start_login_creates_pending_request(isolated_db, monkeypatch):
    import auth

    monkeypatch.setattr(
        "partner_api.create_transfer_request",
        lambda **kwargs: {
            "id": "req-1", "status": "pending",
            "deepLink": "game://confirm?tx=req-1", "expiresAt": "2026-07-27T00:05:00Z",
        },
    )

    result = auth.start_login(client_ip="1.2.3.4")

    assert result["deep_link"] == "game://confirm?tx=req-1"
    assert result["expires_at"] == "2026-07-27T00:05:00Z"
    assert result["qr_svg_data_uri"].startswith("data:image/svg+xml;base64,")
    assert "nonce" in result

    row = db.get_login_request_by_nonce(result["nonce"])
    assert row["transfer_request_id"] == "req-1"
    assert row["status"] == "pending"


def test_start_login_rate_limited_after_five_attempts(isolated_db, monkeypatch):
    import auth

    auth._login_limiter._log.clear()
    monkeypatch.setattr(
        "partner_api.create_transfer_request",
        lambda **kwargs: {
            "id": f"req-{kwargs['external_ref']}", "status": "pending",
            "deepLink": "game://confirm?tx=x", "expiresAt": "2026-07-27T00:05:00Z",
        },
    )

    for _ in range(5):
        auth.start_login(client_ip="9.9.9.9")

    with pytest.raises(auth.RateLimited):
        auth.start_login(client_ip="9.9.9.9")


def test_start_login_upstream_failure_raises(isolated_db, monkeypatch):
    import auth

    auth._login_limiter._log.clear()
    monkeypatch.setattr("partner_api.create_transfer_request", lambda **kwargs: None)

    with pytest.raises(auth.UpstreamUnavailable):
        auth.start_login(client_ip="1.2.3.4")


def test_check_login_status_no_pending_login(isolated_db):
    import auth

    assert auth.check_login_status(None) == {"status": "no_pending_login", "is_owner": False}
    assert auth.check_login_status("no-such-nonce") == {"status": "no_pending_login", "is_owner": False}


def test_check_login_status_still_pending(isolated_db, monkeypatch):
    import auth

    db.create_login_request("req-1", "nonce-1", "2026-07-27T00:00:00.000Z")
    monkeypatch.setattr("partner_api.get_transfer_request", lambda rid: {"status": "pending"})

    result = auth.check_login_status("nonce-1")
    assert result == {"status": "pending", "is_owner": False}


def test_check_login_status_confirmed_creates_session_and_refunds(isolated_db, monkeypatch):
    import auth

    monkeypatch.setattr(config, "OWNER_PLAYFAB_ID", "player-42")
    auth._login_limiter._log.clear()
    monkeypatch.setattr(
        "partner_api.create_transfer_request",
        lambda **kwargs: {
            "id": "req-1", "status": "pending",
            "deepLink": "game://confirm?tx=req-1", "expiresAt": "2026-07-27T00:05:00Z",
        },
    )
    nonce = auth.start_login(client_ip="1.2.3.4")["nonce"]

    monkeypatch.setattr(
        "partner_api.get_transfer_request",
        lambda rid: {"status": "confirmed", "fromPlayFabId": "player-42"},
    )
    payout_calls = []
    monkeypatch.setattr(
        "partner_api.create_payout",
        lambda **kwargs: payout_calls.append(kwargs) or {"status": "confirmed"},
    )

    result = auth.check_login_status(nonce)

    assert result["status"] == "confirmed"
    assert result["is_owner"] is True
    assert "_session_id" in result

    assert len(payout_calls) == 1
    assert payout_calls[0]["to_playfab_id"] == "player-42"
    assert payout_calls[0]["idempotency_key"] == "req-1"

    row = db.get_login_request_by_nonce(nonce)
    assert row["status"] == "confirmed"
    assert row["playfab_id"] == "player-42"
    assert row["refund_status"] == "done"

    session = db.get_session(result["_session_id"])
    assert session["playfab_id"] == "player-42"
    assert session["is_owner"] == 1

    with db.get_conn() as conn:
        txns = [dict(r) for r in conn.execute(
            "SELECT direction, purpose, status FROM payment_transactions ORDER BY id")]
    triples = [(t["direction"], t["purpose"], t["status"]) for t in txns]
    assert ("in", "login_buyin", "confirmed") in triples
    assert any(t["purpose"] == "login_refund" and t["direction"] == "out" for t in txns)


def test_check_login_status_confirmed_non_owner(isolated_db, monkeypatch):
    import auth

    monkeypatch.setattr(config, "OWNER_PLAYFAB_ID", "someone-else")
    db.create_login_request("req-1", "nonce-1", "2026-07-27T00:00:00.000Z")
    monkeypatch.setattr(
        "partner_api.get_transfer_request",
        lambda rid: {"status": "confirmed", "fromPlayFabId": "player-42"},
    )
    monkeypatch.setattr("partner_api.create_payout", lambda **kwargs: {"status": "confirmed"})

    result = auth.check_login_status("nonce-1")
    assert result["is_owner"] is False


def test_check_login_status_refund_failure_still_creates_session(isolated_db, monkeypatch):
    import auth

    db.create_login_request("req-1", "nonce-1", "2026-07-27T00:00:00.000Z")
    monkeypatch.setattr(
        "partner_api.get_transfer_request",
        lambda rid: {"status": "confirmed", "fromPlayFabId": "player-42"},
    )
    monkeypatch.setattr("partner_api.create_payout", lambda **kwargs: None)  # refund fails

    result = auth.check_login_status("nonce-1")

    assert result["status"] == "confirmed"  # session still created despite refund failure
    row = db.get_login_request_by_nonce("nonce-1")
    assert row["refund_status"] == "pending"
    assert db.get_session(result["_session_id"]) is not None


def test_check_login_status_denied(isolated_db, monkeypatch):
    import auth

    db.create_login_request("req-1", "nonce-1", "2026-07-27T00:00:00.000Z")
    monkeypatch.setattr("partner_api.get_transfer_request", lambda rid: {"status": "denied"})

    result = auth.check_login_status("nonce-1")
    assert result == {"status": "denied", "is_owner": False}
    assert db.get_login_request_by_nonce("nonce-1")["status"] == "denied"


def test_check_login_status_concurrent_confirm_only_finalizes_once(isolated_db, monkeypatch):
    """Simulates two concurrent check_login_status calls racing to confirm
    the same nonce (e.g. a double-tab): only the first should claim the row
    and run the refund/session side effect via _finalize_login; the second
    must see the row already claimed and skip re-finalizing."""
    import auth

    monkeypatch.setattr(config, "OWNER_PLAYFAB_ID", "player-42")
    db.create_login_request("req-1", "nonce-1", "2026-07-27T00:00:00.000Z")
    monkeypatch.setattr(
        "partner_api.get_transfer_request",
        lambda rid: {"status": "confirmed", "fromPlayFabId": "player-42"},
    )
    payout_calls = []
    monkeypatch.setattr(
        "partner_api.create_payout",
        lambda **kwargs: payout_calls.append(kwargs) or {"status": "confirmed"},
    )

    first = auth.check_login_status("nonce-1")
    second = auth.check_login_status("nonce-1")

    assert "_session_id" in first
    assert "_session_id" not in second
    assert first["status"] == "confirmed"
    assert second["status"] == "confirmed"
    assert second["is_owner"] is True

    # The refund payout (inside _finalize_login) ran exactly once, not twice.
    assert len(payout_calls) == 1


def test_check_login_status_already_resolved_returns_cached(isolated_db, monkeypatch):
    import auth

    monkeypatch.setattr(config, "OWNER_PLAYFAB_ID", "player-42")
    db.create_login_request("req-1", "nonce-1", "2026-07-27T00:00:00.000Z")
    db.update_login_request_status("req-1", "confirmed", "player-42", "2026-07-27T00:01:00.000Z")

    with patch("partner_api.get_transfer_request") as mock_get:
        result = auth.check_login_status("nonce-1")

    mock_get.assert_not_called()  # already resolved -- no need to re-poll upstream
    assert result == {"status": "confirmed", "is_owner": True}


class _FakeRequest:
    """Minimal stand-in for Flask's request object -- just the .cookies
    dict access current_session()/logout() need."""

    def __init__(self, cookies=None):
        self.cookies = cookies or {}


def test_current_session_no_cookie(isolated_db):
    import auth

    assert auth.current_session(_FakeRequest()) is None


def test_current_session_unknown_session_id(isolated_db):
    import auth

    req = _FakeRequest(cookies={auth.SESSION_COOKIE: "no-such-session"})
    assert auth.current_session(req) is None


def test_current_session_valid(isolated_db):
    import auth

    future = (auth.datetime.now(auth.timezone.utc) + auth.timedelta(days=1)) \
        .isoformat(timespec="milliseconds").replace("+00:00", "Z")
    db.create_session("sess-1", "player-42", True, auth._now_iso(), future)

    req = _FakeRequest(cookies={auth.SESSION_COOKIE: "sess-1"})
    session = auth.current_session(req)
    assert session["playfab_id"] == "player-42"
    assert session["is_owner"] == 1


def test_current_session_expired(isolated_db):
    import auth

    past = "2000-01-01T00:00:00.000Z"
    db.create_session("sess-old", "player-42", True, "1999-12-31T00:00:00.000Z", past)

    req = _FakeRequest(cookies={auth.SESSION_COOKIE: "sess-old"})
    assert auth.current_session(req) is None


def test_require_owner_rejects_logged_out(isolated_db):
    import auth
    import app as flaskapp

    @auth.require_owner
    def view():
        return "secret", 200

    with patch("auth.request", _FakeRequest()):
        with flaskapp.app.app_context():
            body, status = view()
    assert status == 401
    assert body.get_json() == {"error": "not_logged_in"}


def test_require_owner_rejects_non_owner(isolated_db):
    import auth
    import app as flaskapp

    future = (auth.datetime.now(auth.timezone.utc) + auth.timedelta(days=1)) \
        .isoformat(timespec="milliseconds").replace("+00:00", "Z")
    db.create_session("sess-1", "player-42", False, auth._now_iso(), future)

    @auth.require_owner
    def view():
        return "secret", 200

    with patch("auth.request", _FakeRequest(cookies={auth.SESSION_COOKIE: "sess-1"})):
        with flaskapp.app.app_context():
            body, status = view()
    assert status == 403
    assert body.get_json() == {"error": "not_owner"}


def test_require_owner_allows_owner(isolated_db):
    import auth

    future = (auth.datetime.now(auth.timezone.utc) + auth.timedelta(days=1)) \
        .isoformat(timespec="milliseconds").replace("+00:00", "Z")
    db.create_session("sess-1", "player-42", True, auth._now_iso(), future)

    @auth.require_owner
    def view():
        return "secret", 200

    with patch("auth.request", _FakeRequest(cookies={auth.SESSION_COOKIE: "sess-1"})):
        body, status = view()
    assert (body, status) == ("secret", 200)


def test_require_admin_or_owner_rejects_logged_out(isolated_db):
    import auth
    import app as flaskapp

    @auth.require_admin_or_owner
    def view():
        return "secret", 200

    with patch("auth.request", _FakeRequest()):
        with flaskapp.app.app_context():
            body, status = view()
    assert status == 401
    assert body.get_json() == {"error": "not_logged_in"}


def test_require_admin_or_owner_rejects_plain_session(isolated_db):
    import auth
    import app as flaskapp

    db.create_session("sess-1", "player-42", False, auth._now_iso(), "2099-01-01T00:00:00.000Z")

    @auth.require_admin_or_owner
    def view():
        return "secret", 200

    with patch("auth.request", _FakeRequest(cookies={auth.SESSION_COOKIE: "sess-1"})):
        with flaskapp.app.app_context():
            body, status = view()
    assert status == 403
    assert body.get_json() == {"error": "not_admin"}


def test_require_admin_or_owner_allows_granted_admin(isolated_db):
    import auth

    db.create_session("sess-1", "player-42", False, auth._now_iso(), "2099-01-01T00:00:00.000Z")
    db.grant_admin("player-42", "owner-id", auth._now_iso())

    @auth.require_admin_or_owner
    def view():
        return "secret", 200

    with patch("auth.request", _FakeRequest(cookies={auth.SESSION_COOKIE: "sess-1"})):
        body, status = view()
    assert (body, status) == ("secret", 200)


def test_require_admin_or_owner_allows_owner(isolated_db):
    import auth

    db.create_session("sess-1", "player-42", True, auth._now_iso(), "2099-01-01T00:00:00.000Z")

    @auth.require_admin_or_owner
    def view():
        return "secret", 200

    with patch("auth.request", _FakeRequest(cookies={auth.SESSION_COOKIE: "sess-1"})):
        body, status = view()
    assert (body, status) == ("secret", 200)


def test_require_admin_or_owner_revoked_admin_loses_access_immediately(isolated_db):
    import auth
    import app as flaskapp

    db.create_session("sess-1", "player-42", False, auth._now_iso(), "2099-01-01T00:00:00.000Z")
    db.grant_admin("player-42", "owner-id", auth._now_iso())
    db.revoke_admin("player-42")

    @auth.require_admin_or_owner
    def view():
        return "secret", 200

    with patch("auth.request", _FakeRequest(cookies={auth.SESSION_COOKIE: "sess-1"})):
        with flaskapp.app.app_context():
            body, status = view()
    assert status == 403


def test_require_secret_access_rejects_logged_out(isolated_db):
    import auth
    import app as flaskapp

    @auth.require_secret_access
    def view():
        return "secret", 200

    with patch("auth.request", _FakeRequest()):
        with flaskapp.app.app_context():
            body, status = view()
    assert status == 401
    assert body.get_json() == {"error": "not_logged_in"}


def test_require_secret_access_rejects_plain_session(isolated_db):
    import auth
    import app as flaskapp

    db.create_session("sess-1", "player-42", False, auth._now_iso(), "2099-01-01T00:00:00.000Z")

    @auth.require_secret_access
    def view():
        return "secret", 200

    with patch("auth.request", _FakeRequest(cookies={auth.SESSION_COOKIE: "sess-1"})):
        with flaskapp.app.app_context():
            body, status = view()
    assert status == 403
    assert body.get_json() == {"error": "no_secret_access"}


def test_require_secret_access_rejects_plain_admin(isolated_db):
    """Being an admin does NOT imply secret access -- the two roles are
    fully independent."""
    import auth
    import app as flaskapp

    db.create_session("sess-1", "player-42", False, auth._now_iso(), "2099-01-01T00:00:00.000Z")
    db.grant_admin("player-42", "owner-id", auth._now_iso())

    @auth.require_secret_access
    def view():
        return "secret", 200

    with patch("auth.request", _FakeRequest(cookies={auth.SESSION_COOKIE: "sess-1"})):
        with flaskapp.app.app_context():
            body, status = view()
    assert status == 403
    assert body.get_json() == {"error": "no_secret_access"}


def test_require_secret_access_allows_granted_user(isolated_db):
    import auth

    db.create_session("sess-1", "player-42", False, auth._now_iso(), "2099-01-01T00:00:00.000Z")
    db.grant_secret_access("player-42", "owner-id", auth._now_iso())

    @auth.require_secret_access
    def view():
        return "secret", 200

    with patch("auth.request", _FakeRequest(cookies={auth.SESSION_COOKIE: "sess-1"})):
        body, status = view()
    assert (body, status) == ("secret", 200)


def test_require_secret_access_allows_owner(isolated_db):
    import auth

    db.create_session("sess-1", "player-42", True, auth._now_iso(), "2099-01-01T00:00:00.000Z")

    @auth.require_secret_access
    def view():
        return "secret", 200

    with patch("auth.request", _FakeRequest(cookies={auth.SESSION_COOKIE: "sess-1"})):
        body, status = view()
    assert (body, status) == ("secret", 200)


def test_require_secret_access_revoked_loses_access_immediately(isolated_db):
    import auth
    import app as flaskapp

    db.create_session("sess-1", "player-42", False, auth._now_iso(), "2099-01-01T00:00:00.000Z")
    db.grant_secret_access("player-42", "owner-id", auth._now_iso())
    db.revoke_secret_access("player-42")

    @auth.require_secret_access
    def view():
        return "secret", 200

    with patch("auth.request", _FakeRequest(cookies={auth.SESSION_COOKIE: "sess-1"})):
        with flaskapp.app.app_context():
            body, status = view()
    assert status == 403


def test_require_market_access_rejects_plain_user_without_pro(isolated_db, monkeypatch):
    import auth
    import app as flaskapp

    monkeypatch.setattr(config, "OWNER_PLAYFAB_ID", "owner-1")
    db.create_session("sess-1", "player-42", False, auth._now_iso(), "2099-01-01T00:00:00.000Z")

    @auth.require_stock_access
    def stock_view():
        return "stocks", 200

    @auth.require_gem_access
    def gem_view():
        return "gems", 200

    with patch("auth.request", _FakeRequest(cookies={auth.SESSION_COOKIE: "sess-1"})):
        with flaskapp.app.app_context():
            body, status = stock_view()
            assert status == 403
            assert body.get_json() == {"error": "pro_required"}

            body, status = gem_view()
            assert status == 403
            assert body.get_json() == {"error": "pro_required"}


def test_require_market_access_ignores_pro_but_honours_explicit_grants(isolated_db, monkeypatch):
    """Post-launch, an active Pro subscription no longer opens Stocks/Gems --
    only an explicit owner grant (or owner/admin) does."""
    import auth
    import app as flaskapp

    monkeypatch.setattr(config, "OWNER_PLAYFAB_ID", "owner-1")
    monkeypatch.setattr(auth, "_now_iso", lambda: "2026-01-05T00:00:00.000Z")
    db.create_session("sess-1", "player-42", False, "2026-01-05T00:00:00.000Z", "2099-01-01T00:00:00.000Z")
    db.extend_pro_subscription("player-42", 7, "2026-01-01T00:00:00.000Z")

    @auth.require_stock_access
    def stock_view():
        return "stocks", 200

    @auth.require_gem_access
    def gem_view():
        return "gems", 200

    with patch("auth.request", _FakeRequest(cookies={auth.SESSION_COOKIE: "sess-1"})):
        with flaskapp.app.app_context():
            # Pro alone: still rejected.
            assert stock_view()[1] == 403
            assert gem_view()[1] == 403

            db.grant_stock_access("player-42", "owner-1", auth._now_iso())
            db.grant_gem_access("player-42", "owner-1", auth._now_iso())
            assert stock_view() == ("stocks", 200)
            assert gem_view() == ("gems", 200)


def test_require_market_access_rejects_logged_out_users(isolated_db):
    import auth
    import app as flaskapp

    @auth.require_stock_access
    def view():
        return "stocks", 200

    with patch("auth.request", _FakeRequest(cookies={})), flaskapp.app.app_context():
        body, status = view()
    assert status == 401
    assert body.get_json() == {"error": "not_logged_in"}

    @auth.require_gem_access
    def gem_view():
        return "gems", 200

    with patch("auth.request", _FakeRequest(cookies={})), flaskapp.app.app_context():
        body, status = gem_view()
    assert status == 401
    assert body.get_json() == {"error": "not_logged_in"}

def test_is_owner_playfab_id_matches_configured_owner(isolated_db, monkeypatch):
    import auth

    monkeypatch.setattr(config, "OWNER_PLAYFAB_ID", "the-owner")
    assert auth.is_owner_playfab_id("the-owner") is True
    assert auth.is_owner_playfab_id("someone-else") is False


def test_is_owner_playfab_id_matches_admin_session_sentinel(isolated_db):
    import auth

    assert auth.is_owner_playfab_id(auth.ADMIN_SESSION_PLAYFAB_ID) is True


def test_logout_deletes_session(isolated_db):
    import auth

    db.create_session("sess-1", "player-42", True, auth._now_iso(), "2099-01-01T00:00:00.000Z")
    auth.logout(_FakeRequest(cookies={auth.SESSION_COOKIE: "sess-1"}))
    assert db.get_session("sess-1") is None


def test_logout_no_cookie_is_a_no_op(isolated_db):
    import auth

    auth.logout(_FakeRequest())  # must not raise


def test_retry_pending_refunds_succeeds(isolated_db, monkeypatch):
    import auth

    db.create_login_request("req-1", "nonce-1", "2026-07-27T00:00:00.000Z")
    db.update_login_request_status("req-1", "confirmed", "player-42", "2026-07-27T00:01:00.000Z")
    db.set_refund_status("req-1", "pending", 1)

    payout_calls = []
    monkeypatch.setattr(
        "partner_api.create_payout",
        lambda **kwargs: payout_calls.append(kwargs) or {"status": "confirmed"},
    )

    auth.retry_pending_refunds()

    assert len(payout_calls) == 1
    assert payout_calls[0]["idempotency_key"] == "req-1"  # same key as the original attempt
    row = db.get_login_request_by_nonce("nonce-1")
    assert row["refund_status"] == "done"
    assert row["refund_attempts"] == 2


def test_retry_pending_refunds_keeps_retrying_below_max(isolated_db, monkeypatch):
    import auth

    db.create_login_request("req-1", "nonce-1", "2026-07-27T00:00:00.000Z")
    db.update_login_request_status("req-1", "confirmed", "player-42", "2026-07-27T00:01:00.000Z")
    db.set_refund_status("req-1", "pending", 1)

    monkeypatch.setattr("partner_api.create_payout", lambda **kwargs: None)  # still failing

    auth.retry_pending_refunds()

    row = db.get_login_request_by_nonce("nonce-1")
    assert row["refund_status"] == "retrying"
    assert row["refund_attempts"] == 2


def test_retry_pending_refunds_gives_up_at_max_attempts(isolated_db, monkeypatch, caplog):
    import auth

    db.create_login_request("req-1", "nonce-1", "2026-07-27T00:00:00.000Z")
    db.update_login_request_status("req-1", "confirmed", "player-42", "2026-07-27T00:01:00.000Z")
    db.set_refund_status("req-1", "retrying", auth.MAX_REFUND_ATTEMPTS - 1)

    monkeypatch.setattr("partner_api.create_payout", lambda **kwargs: None)

    with caplog.at_level("ERROR"):
        auth.retry_pending_refunds()

    row = db.get_login_request_by_nonce("nonce-1")
    assert row["refund_status"] == "failed"
    assert row["refund_attempts"] == auth.MAX_REFUND_ATTEMPTS
    assert "permanently failed" in caplog.text


def test_retry_pending_refunds_skips_already_failed(isolated_db, monkeypatch):
    import auth

    db.create_login_request("req-1", "nonce-1", "2026-07-27T00:00:00.000Z")
    db.update_login_request_status("req-1", "confirmed", "player-42", "2026-07-27T00:01:00.000Z")
    db.set_refund_status("req-1", "failed", auth.MAX_REFUND_ATTEMPTS)

    with patch("partner_api.create_payout") as mock_payout:
        auth.retry_pending_refunds()

    mock_payout.assert_not_called()


def _backdate_login_request(transfer_request_id: str, created_at: str):
    with db.get_conn() as conn:
        conn.execute(
            "UPDATE login_requests SET created_at = ? WHERE transfer_request_id = ?",
            (created_at, transfer_request_id),
        )


def test_reconcile_stale_pending_logins_confirms_and_refunds(isolated_db, monkeypatch):
    """A login the game confirmed (or resolved) but whose browser never polled
    again to learn that must still get refunded and given a session -- the
    safety-net sweep this test exercises is exactly what closes that gap."""
    import auth

    monkeypatch.setattr(config, "OWNER_PLAYFAB_ID", "someone-else")
    db.create_login_request("req-1", "nonce-1", "2026-07-27T00:00:00.000Z")
    stale_created_at = (auth.datetime.now(auth.timezone.utc) - auth.timedelta(seconds=auth.PRELOGIN_TTL_SECONDS + 60)) \
        .isoformat(timespec="milliseconds").replace("+00:00", "Z")
    _backdate_login_request("req-1", stale_created_at)

    monkeypatch.setattr(
        "partner_api.get_transfer_request",
        lambda rid: {"status": "confirmed", "fromPlayFabId": "player-42"},
    )
    payout_calls = []
    monkeypatch.setattr(
        "partner_api.create_payout",
        lambda **kwargs: payout_calls.append(kwargs) or {"status": "confirmed"},
    )

    auth.reconcile_stale_pending_logins()

    row = db.get_login_request_by_nonce("nonce-1")
    assert row["status"] == "confirmed"
    assert row["playfab_id"] == "player-42"
    assert row["refund_status"] == "done"
    assert len(payout_calls) == 1
    assert payout_calls[0]["to_playfab_id"] == "player-42"
    assert payout_calls[0]["idempotency_key"] == "req-1"

    with db.get_conn() as conn:
        session = conn.execute(
            "SELECT * FROM auth_sessions WHERE playfab_id = ?", ("player-42",)
        ).fetchone()
    assert session is not None


def test_reconcile_stale_pending_logins_leaves_genuinely_pending_untouched(isolated_db, monkeypatch):
    import auth

    db.create_login_request("req-1", "nonce-1", "2026-07-27T00:00:00.000Z")
    stale_created_at = (auth.datetime.now(auth.timezone.utc) - auth.timedelta(seconds=auth.PRELOGIN_TTL_SECONDS + 60)) \
        .isoformat(timespec="milliseconds").replace("+00:00", "Z")
    _backdate_login_request("req-1", stale_created_at)

    monkeypatch.setattr("partner_api.get_transfer_request", lambda rid: {"status": "pending"})

    with patch("partner_api.create_payout") as mock_payout:
        auth.reconcile_stale_pending_logins()

    mock_payout.assert_not_called()
    row = db.get_login_request_by_nonce("nonce-1")
    assert row["status"] == "pending"
    assert row["refund_status"] == "not_applicable"


def test_stale_pending_logins_filters_by_created_at(isolated_db, monkeypatch):
    """Confirms db.stale_pending_logins itself only returns rows older than
    the cutoff -- a row created after the cutoff must not be touched by the
    sweep at all."""
    import auth

    db.create_login_request("req-fresh", "nonce-fresh", auth._now_iso())
    # created_at is "now" (well within the TTL window), so this row should
    # not be considered stale.

    with patch("partner_api.get_transfer_request") as mock_get:
        auth.reconcile_stale_pending_logins()

    mock_get.assert_not_called()
    row = db.get_login_request_by_nonce("nonce-fresh")
    assert row["status"] == "pending"


def test_admin_login_valid_code_creates_owner_session(isolated_db, monkeypatch):
    import auth
    import pyotp

    auth._admin_login_limiter._log.clear()
    secret = pyotp.random_base32()
    monkeypatch.setattr(config, "ADMIN_TOTP_SECRET", secret)

    code = pyotp.TOTP(secret).now()
    session_id = auth.admin_login(password=ADMIN_PW, client_ip="1.2.3.4", code=code)

    assert session_id is not None
    session = db.get_session(session_id)
    assert session["is_owner"] == 1
    assert session["playfab_id"] == auth.ADMIN_SESSION_PLAYFAB_ID


def test_admin_login_wrong_code_returns_none(isolated_db, monkeypatch):
    import auth
    import pyotp

    auth._admin_login_limiter._log.clear()
    secret = pyotp.random_base32()
    monkeypatch.setattr(config, "ADMIN_TOTP_SECRET", secret)

    result = auth.admin_login(password=ADMIN_PW, client_ip="1.2.3.4", code="000000")

    assert result is None


def test_admin_login_valid_code_wrong_password_rejected(isolated_db, monkeypatch):
    import auth
    import pyotp

    auth._admin_login_limiter._log.clear()
    secret = pyotp.random_base32()
    monkeypatch.setattr(config, "ADMIN_TOTP_SECRET", secret)

    code = pyotp.TOTP(secret).now()
    assert auth.admin_login(password="wrong", client_ip="1.2.3.4", code=code) is None


def test_admin_login_no_password_hash_configured_always_rejects(isolated_db, monkeypatch):
    import auth
    import pyotp

    auth._admin_login_limiter._log.clear()
    secret = pyotp.random_base32()
    monkeypatch.setattr(config, "ADMIN_TOTP_SECRET", secret)
    monkeypatch.setattr(config, "ADMIN_PASSWORD_HASH", "")

    code = pyotp.TOTP(secret).now()
    assert auth.admin_login(password=ADMIN_PW, client_ip="1.2.3.4", code=code) is None


def test_admin_login_no_secret_configured_always_rejects(isolated_db, monkeypatch):
    import auth
    import pyotp

    auth._admin_login_limiter._log.clear()
    secret = pyotp.random_base32()
    monkeypatch.setattr(config, "ADMIN_TOTP_SECRET", "")  # unset

    # Even a code that would be valid against *some* secret must be rejected.
    code = pyotp.TOTP(secret).now()
    result = auth.admin_login(password=ADMIN_PW, client_ip="1.2.3.4", code=code)

    assert result is None


def test_admin_login_malformed_secret_rejected_cleanly(isolated_db, monkeypatch):
    import auth

    auth._admin_login_limiter._log.clear()
    monkeypatch.setattr(config, "ADMIN_TOTP_SECRET", "not-valid-base32!!!")

    result = auth.admin_login(password=ADMIN_PW, client_ip="1.2.3.4", code="123456")

    assert result is None  # must not raise


def test_admin_login_rate_limited_after_three_attempts(isolated_db, monkeypatch):
    import auth
    import pyotp

    auth._admin_login_limiter._log.clear()
    secret = pyotp.random_base32()
    monkeypatch.setattr(config, "ADMIN_TOTP_SECRET", secret)

    for _ in range(3):
        auth.admin_login(password=ADMIN_PW, client_ip="5.5.5.5", code="000000")  # wrong code, doesn't matter

    with pytest.raises(auth.RateLimited):
        auth.admin_login(password=ADMIN_PW, client_ip="5.5.5.5", code="000000")


def test_admin_login_rate_limit_is_per_ip(isolated_db, monkeypatch):
    import auth
    import pyotp

    auth._admin_login_limiter._log.clear()
    secret = pyotp.random_base32()
    monkeypatch.setattr(config, "ADMIN_TOTP_SECRET", secret)

    for _ in range(3):
        auth.admin_login(password=ADMIN_PW, client_ip="6.6.6.6", code="000000")

    code = pyotp.TOTP(secret).now()
    # A different IP must not be affected by 6.6.6.6's rate limit.
    session_id = auth.admin_login(password=ADMIN_PW, client_ip="7.7.7.7", code=code)
    assert session_id is not None


def test_finalize_login_records_login_event(isolated_db, monkeypatch):
    import auth

    monkeypatch.setattr(config, "OWNER_PLAYFAB_ID", "player-42")
    monkeypatch.setattr("partner_api.create_payout", lambda **kwargs: {"id": "payout-1"})

    auth._finalize_login("req-1", "player-42", auth._now_iso())

    events = db.recent_login_events()
    assert len(events) == 1
    assert events[0]["playfab_id"] == "player-42"
    assert events[0]["is_owner"] is True
    assert events[0]["method"] == "transfer"


def test_admin_login_records_login_event(isolated_db, monkeypatch):
    import auth
    import pyotp

    secret = pyotp.random_base32()
    monkeypatch.setattr(config, "ADMIN_TOTP_SECRET", secret)
    auth._admin_login_limiter._log.clear()
    code = pyotp.TOTP(secret).now()

    auth.admin_login(password=ADMIN_PW, client_ip="1.2.3.4", code=code)

    events = db.recent_login_events()
    assert len(events) == 1
    assert events[0]["playfab_id"] == auth.ADMIN_SESSION_PLAYFAB_ID
    assert events[0]["is_owner"] is True
    assert events[0]["method"] == "admin"


def test_set_display_name_claims_new_name(isolated_db):
    import auth

    result = auth.set_display_name("player-1", "  Owner  ")

    assert result == "Owner"
    assert db.current_display_name("player-1") == "Owner"


def test_set_display_name_rejects_empty(isolated_db):
    import auth

    with pytest.raises(auth.InvalidDisplayName):
        auth.set_display_name("player-1", "   ")


def test_set_display_name_rejects_too_long(isolated_db):
    import auth

    with pytest.raises(auth.InvalidDisplayName):
        auth.set_display_name("player-1", "x" * 33)


def test_set_display_name_raises_taken(isolated_db):
    import auth

    auth.set_display_name("player-1", "Owner")

    with pytest.raises(auth.DisplayNameTaken):
        auth.set_display_name("player-2", "owner")


def test_set_display_name_raises_rate_limited_with_next_allowed_at(isolated_db):
    import auth

    auth.set_display_name("player-1", "Owner")

    with pytest.raises(auth.DisplayNameRateLimited) as exc_info:
        auth.set_display_name("player-1", "SomethingElse")

    assert exc_info.value.next_allowed_at > auth._now_iso()


def test_set_display_name_resubmitting_current_name_is_a_no_op(isolated_db):
    import auth

    auth.set_display_name("player-1", "Owner")
    last_changed = db.display_name_last_changed_at("player-1")

    result = auth.set_display_name("player-1", "owner")

    assert result == "Owner"
    assert db.display_name_last_changed_at("player-1") == last_changed


def test_has_pro_owner_and_admin_bypass(isolated_db, monkeypatch):
    import auth

    monkeypatch.setattr(config, "OWNER_PLAYFAB_ID", "owner-1")
    assert auth.has_pro("owner-1") is True
    db.grant_admin("admin-1", "owner-1", "2026-01-01T00:00:00.000Z")
    assert auth.has_pro("admin-1") is True
    assert auth.has_pro("nobody") is False


def test_has_pro_follows_active_subscription(isolated_db, monkeypatch):
    import auth

    monkeypatch.setattr(config, "OWNER_PLAYFAB_ID", "owner-1")
    monkeypatch.setattr(auth, "_now_iso", lambda: "2026-01-05T00:00:00.000Z")
    db.extend_pro_subscription("p1", 7, "2026-01-01T00:00:00.000Z")   # expires 2026-01-08
    assert auth.has_pro("p1") is True
    monkeypatch.setattr(auth, "_now_iso", lambda: "2026-01-09T00:00:00.000Z")
    assert auth.has_pro("p1") is False


def test_has_stock_access_via_explicit_grant_only(isolated_db, monkeypatch):
    import auth

    monkeypatch.setattr(config, "OWNER_PLAYFAB_ID", "owner-1")
    monkeypatch.setattr(auth, "_now_iso", lambda: "2026-01-05T00:00:00.000Z")
    assert auth.has_stock_access("p1") is False
    db.grant_stock_access("p1", "owner-1", "2026-01-01T00:00:00.000Z")   # comp
    assert auth.has_stock_access("p1") is True
    assert auth.has_gem_access("p1") is False                            # comp is per-mode


def test_require_pro_rejects_logged_out(isolated_db):
    import auth
    import app as flaskapp

    @auth.require_pro
    def view():
        return "pro", 200

    with patch("auth.request", _FakeRequest(cookies={})), flaskapp.app.app_context():
        body, status = view()
    assert status == 401
    assert body.get_json() == {"error": "not_logged_in"}


def test_require_pro_rejects_non_pro_user(isolated_db, monkeypatch):
    import auth
    import app as flaskapp

    monkeypatch.setattr(config, "OWNER_PLAYFAB_ID", "owner-1")
    db.create_session("sess-1", "player-42", False, auth._now_iso(), "2099-01-01T00:00:00.000Z")

    @auth.require_pro
    def view():
        return "pro", 200

    with patch("auth.request", _FakeRequest(cookies={auth.SESSION_COOKIE: "sess-1"})):
        with flaskapp.app.app_context():
            body, status = view()
    assert status == 403
    assert body.get_json() == {"error": "pro_required"}


def test_require_pro_allows_owner(isolated_db, monkeypatch):
    import auth
    import app as flaskapp

    monkeypatch.setattr(config, "OWNER_PLAYFAB_ID", "owner-1")
    db.create_session("sess-1", "owner-1", True, auth._now_iso(), "2099-01-01T00:00:00.000Z")

    @auth.require_pro
    def view():
        return "pro", 200

    with patch("auth.request", _FakeRequest(cookies={auth.SESSION_COOKIE: "sess-1"})):
        with flaskapp.app.app_context():
            assert view() == ("pro", 200)


def test_prune_old_records_deletes_expired_sessions(isolated_db):
    import auth

    past = "2000-01-01T00:00:00.000Z"
    db.create_session("sess-old", "player-42", False, "1999-12-31T00:00:00.000Z", past)

    auth.prune_old_records()

    assert db.get_session("sess-old") is None


def test_reconcile_confirms_paid_but_unpolled_purchase(isolated_db, monkeypatch):
    import auth, db
    monkeypatch.setattr(auth, "_now_iso", lambda: "2026-01-01T02:00:00.000Z")
    db.create_pro_purchase("req-1", "p1", "month", 100000, "2026-01-01T00:00:00.000Z")  # 2h old
    monkeypatch.setattr(
        "partner_api.get_transfer_request",
        lambda rid: {"status": "confirmed", "fromPlayFabId": "p1"},
    )
    auth.reconcile_pending_pro_purchases()
    assert db.get_pro_purchase("req-1")["status"] == "confirmed"
    assert db.pro_subscription_expires_at("p1") == "2026-01-31T02:00:00.000Z"


def test_reconcile_skips_recent_purchases(isolated_db, monkeypatch):
    import auth, db
    monkeypatch.setattr(auth, "_now_iso", lambda: "2026-01-01T00:01:00.000Z")  # 1 min old
    db.create_pro_purchase("req-1", "p1", "day", 10000, "2026-01-01T00:00:00.000Z")
    called = []
    monkeypatch.setattr("partner_api.get_transfer_request", lambda rid: called.append(rid) or {"status": "pending"})
    auth.reconcile_pending_pro_purchases()
    assert called == []  # too new to reconcile


def test_current_session_derives_demo_identity_for_owner(isolated_db):
    import auth, db
    db.create_session("s1", "owner-1", True, auth._now_iso(), "2099-01-01T00:00:00.000Z")
    db.set_session_view_as_demo("s1", True)

    class _Req:
        cookies = {auth.SESSION_COOKIE: "s1"}

    s = auth.current_session(_Req())
    assert s["playfab_id"] == auth.DEMO_SESSION_PLAYFAB_ID
    assert not s["is_owner"]
    assert s["viewing_as_demo"] is True
    assert s["real_playfab_id"] == "owner-1"
    assert s["session_id"] == "s1"


def test_current_session_unchanged_when_flag_off(isolated_db):
    import auth, db
    db.create_session("s1", "owner-1", True, auth._now_iso(), "2099-01-01T00:00:00.000Z")

    class _Req:
        cookies = {auth.SESSION_COOKIE: "s1"}

    s = auth.current_session(_Req())
    assert s["playfab_id"] == "owner-1"
    assert s["is_owner"] == 1
    assert "viewing_as_demo" not in s


def test_current_session_ignores_flag_for_non_owner(isolated_db):
    # A non-owner row should never be masked even if the column somehow got set.
    import auth, db
    db.create_session("s1", "player-1", False, auth._now_iso(), "2099-01-01T00:00:00.000Z")
    db.set_session_view_as_demo("s1", True)

    class _Req:
        cookies = {auth.SESSION_COOKIE: "s1"}

    s = auth.current_session(_Req())
    assert s["playfab_id"] == "player-1"
    assert "viewing_as_demo" not in s


def test_is_real_owner_truth_table():
    import auth
    assert auth.is_real_owner(None) is False
    assert auth.is_real_owner({"is_owner": 0}) is False
    assert auth.is_real_owner({"is_owner": 1}) is True
    assert auth.is_real_owner({"is_owner": 0, "viewing_as_demo": True}) is True


def test_set_display_name_rejects_demo_identity(isolated_db):
    import auth
    with pytest.raises(auth.InvalidDisplayName):
        auth.set_display_name(auth.DEMO_SESSION_PLAYFAB_ID, "cool name")


def test_start_pro_checkout_blocks_demo_identity(isolated_db):
    import auth
    plan = next(iter(auth.config.PRO_PLANS))
    with pytest.raises(ValueError):
        auth.start_pro_checkout(auth.DEMO_SESSION_PLAYFAB_ID, "1.2.3.4", plan)


def _fresh_elix_price():
    import auth, db
    with db.get_conn() as conn:
        conn.execute("INSERT INTO snapshots (at, elix_price) VALUES (?, 20.0)", (auth._now_iso(),))


def test_start_demo_pro_checkout_grants_and_stacks(isolated_db):
    import auth, db
    _fresh_elix_price()
    plan = next(iter(auth.config.PRO_PLANS))
    days = auth.PRO_PLAN_DAYS[plan]

    first = auth.start_demo_pro_checkout(plan)
    assert first["status"] == "confirmed"
    assert db.pro_subscription_active(auth.DEMO_SESSION_PLAYFAB_ID, auth._now_iso())
    exp1 = db.pro_subscription_expires_at(auth.DEMO_SESSION_PLAYFAB_ID)

    second = auth.start_demo_pro_checkout(plan)
    exp2 = db.pro_subscription_expires_at(auth.DEMO_SESSION_PLAYFAB_ID)
    # Second purchase stacks: expiry moves forward roughly another `days`.
    from datetime import datetime
    d1 = datetime.fromisoformat(exp1.replace("Z", "+00:00"))
    d2 = datetime.fromisoformat(exp2.replace("Z", "+00:00"))
    assert (d2 - d1).days >= days - 1


def test_start_demo_pro_checkout_second_purchase_notifies_extended(isolated_db):
    import auth, db
    _fresh_elix_price()
    plan = next(iter(auth.config.PRO_PLANS))

    auth.start_demo_pro_checkout(plan)
    auth.start_demo_pro_checkout(plan)

    types = [item["type"] for item in db.list_notifications(auth.DEMO_SESSION_PLAYFAB_ID)]
    assert types == ["pro_extended", "pro_activated"]  # newest first


def test_start_demo_pro_checkout_unknown_plan(isolated_db):
    import auth
    with pytest.raises(ValueError):
        auth.start_demo_pro_checkout("not-a-plan")


def test_check_pro_checkout_confirmed_sends_notification(isolated_db, monkeypatch):
    import auth

    now = db._now_iso()
    db.create_pro_purchase("req-1", "player-1", "day", 10000, now)

    monkeypatch.setattr(
        "partner_api.get_transfer_request",
        lambda rid: {"status": "confirmed", "fromPlayFabId": "player-1"},
    )

    result = auth.check_pro_checkout("player-1", "req-1")
    assert result["status"] == "confirmed"

    items = db.list_notifications("player-1")
    assert len(items) == 1
    assert items[0]["type"] == "pro_activated"


def test_check_pro_expiring_notifications_fires_once_per_expiry(isolated_db):
    import auth

    now = db._now_iso()
    db.extend_pro_subscription("player-1", 2, now)  # expires in 2 days, inside the 3-day window

    auth.check_pro_expiring_notifications()
    items = db.list_notifications("player-1")
    assert len(items) == 1
    assert items[0]["type"] == "pro_expiring"

    # A second run with the same expiry does not duplicate.
    auth.check_pro_expiring_notifications()
    assert len(db.list_notifications("player-1")) == 1


def test_check_pro_expiring_notifications_ignores_far_future_expiry(isolated_db):
    import auth

    now = db._now_iso()
    db.extend_pro_subscription("player-1", 10, now)  # outside the 3-day window

    auth.check_pro_expiring_notifications()
    assert db.list_notifications("player-1") == []
