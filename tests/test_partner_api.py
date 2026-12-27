from unittest.mock import MagicMock, patch

import config
import partner_api


def _configure(monkeypatch):
    monkeypatch.setattr(config, "PARTNER_APP_KEY", "app_live_test")
    monkeypatch.setattr(config, "PARTNER_APP_SECRET", "secret_test")


def test_create_transfer_request_not_configured(monkeypatch):
    monkeypatch.setattr(config, "PARTNER_APP_KEY", None)
    monkeypatch.setattr(config, "PARTNER_APP_SECRET", None)
    assert partner_api.create_transfer_request(amount=0.0001) is None


def test_create_transfer_request_success(monkeypatch):
    _configure(monkeypatch)
    fake_resp = MagicMock()
    fake_resp.json.return_value = {
        "id": "req-1", "status": "pending", "deepLink": "game://confirm?tx=req-1",
        "expiresAt": "2026-07-27T00:05:00Z",
    }
    fake_resp.raise_for_status.return_value = None
    with patch("partner_api._session.post", return_value=fake_resp) as mock_post:
        result = partner_api.create_transfer_request(amount=0.0001, external_ref="nonce-1")
    assert result["id"] == "req-1"
    kwargs = mock_post.call_args.kwargs
    assert kwargs["json"]["amount"] == 0.0001
    assert kwargs["json"]["kind"] == "elix"
    assert kwargs["json"]["external_ref"] == "nonce-1"
    assert kwargs["headers"]["Idempotency-Key"] == "nonce-1"


def test_create_transfer_request_upstream_failure_returns_none(monkeypatch):
    _configure(monkeypatch)
    with patch("partner_api._session.post", side_effect=Exception("network error")):
        assert partner_api.create_transfer_request(amount=0.0001) is None


def test_get_transfer_request_success(monkeypatch):
    _configure(monkeypatch)
    fake_resp = MagicMock()
    fake_resp.status_code = 200
    fake_resp.json.return_value = {"id": "req-1", "status": "confirmed", "fromPlayFabId": "player-42"}
    fake_resp.raise_for_status.return_value = None
    with patch("partner_api._session.get", return_value=fake_resp):
        result = partner_api.get_transfer_request("req-1")
    assert result["status"] == "confirmed"
    assert result["fromPlayFabId"] == "player-42"


def test_get_transfer_request_404_returns_none(monkeypatch):
    _configure(monkeypatch)
    fake_resp = MagicMock()
    fake_resp.status_code = 404
    with patch("partner_api._session.get", return_value=fake_resp):
        assert partner_api.get_transfer_request("no-such-id") is None


def test_create_payout_success_sends_idempotency_key(monkeypatch):
    _configure(monkeypatch)
    fake_resp = MagicMock()
    fake_resp.json.return_value = {"id": "payout-1", "status": "confirmed"}
    fake_resp.raise_for_status.return_value = None
    with patch("partner_api._session.post", return_value=fake_resp) as mock_post:
        result = partner_api.create_payout(
            to_playfab_id="player-42", amount=0.0001, idempotency_key="req-1",
        )
    assert result["status"] == "confirmed"
    kwargs = mock_post.call_args.kwargs
    assert kwargs["json"]["toPlayFabId"] == "player-42"
    assert kwargs["headers"]["Idempotency-Key"] == "req-1"


def test_create_payout_not_configured(monkeypatch):
    monkeypatch.setattr(config, "PARTNER_APP_KEY", None)
    monkeypatch.setattr(config, "PARTNER_APP_SECRET", None)
    assert partner_api.create_payout(to_playfab_id="player-42", amount=0.0001) is None


def test_create_payout_upstream_failure_returns_none(monkeypatch):
    _configure(monkeypatch)
    with patch("partner_api._session.post", side_effect=Exception("network error")):
        assert partner_api.create_payout(to_playfab_id="player-42", amount=0.0001) is None


def test_get_transfer_request_upstream_failure_returns_none(monkeypatch):
    _configure(monkeypatch)
    with patch("partner_api._session.get", side_effect=Exception("network error")):
        assert partner_api.get_transfer_request("req-1") is None


def test_requests_carry_app_key_and_secret_headers(monkeypatch):
    """Every authenticated call must send x-app-key/x-app-secret -- the
    single point of truth for that is _headers(), but this pins the
    contract at the call sites too."""
    _configure(monkeypatch)
    fake_resp = MagicMock()
    fake_resp.status_code = 200
    fake_resp.json.return_value = {}
    fake_resp.raise_for_status.return_value = None

    with patch("partner_api._session.get", return_value=fake_resp) as mock_get:
        partner_api.get_transfer_request("req-1")
    assert mock_get.call_args.kwargs["headers"]["x-app-key"] == "app_live_test"
    assert mock_get.call_args.kwargs["headers"]["x-app-secret"] == "secret_test"

    with patch("partner_api._session.get", return_value=fake_resp) as mock_get:
        partner_api.get_transfer_request("req-1")
    assert mock_get.call_args.kwargs["headers"]["x-app-key"] == "app_live_test"

    with patch("partner_api._session.post", return_value=fake_resp) as mock_post:
        partner_api.create_transfer_request(amount=0.0001)
    assert mock_post.call_args.kwargs["headers"]["x-app-secret"] == "secret_test"

    with patch("partner_api._session.post", return_value=fake_resp) as mock_post:
        partner_api.create_payout(to_playfab_id="player-42", amount=0.0001)
    assert mock_post.call_args.kwargs["headers"]["x-app-key"] == "app_live_test"
