import threading
import time

import pytest
import requests

import config
import playfab_auth


class _FakeResponse:
    def __init__(self, status_code=200, payload=None):
        self.status_code = status_code
        self._payload = payload or {}

    def raise_for_status(self):
        if self.status_code >= 400:
            raise requests.HTTPError(f"{self.status_code}", response=self)

    def json(self):
        return self._payload


def _login_payload(ticket="ticket-1", playfab_id="PF-1", expires_in_hours=24):
    from datetime import datetime, timedelta, timezone
    expiration = (datetime.now(timezone.utc) + timedelta(hours=expires_in_hours)).isoformat()
    return {
        "data": {
            "SessionTicket": ticket,
            "PlayFabId": playfab_id,
            "EntityToken": {"EntityToken": "et-1", "TokenExpiration": expiration},
        }
    }


@pytest.fixture(autouse=True)
def _reset_cache_and_config(monkeypatch):
    monkeypatch.setattr(config, "PLAYFAB_CUSTOM_ID", "test-custom-id")
    playfab_auth.invalidate()
    yield
    playfab_auth.invalidate()


def test_get_session_logs_in_on_first_call(monkeypatch):
    calls = []

    def fake_post(url, json, timeout):
        calls.append((url, json))
        return _FakeResponse(200, _login_payload())

    monkeypatch.setattr(playfab_auth._session, "post", fake_post)

    ticket, playfab_id = playfab_auth.get_session()

    assert ticket == "ticket-1"
    assert playfab_id == "PF-1"
    assert len(calls) == 1
    assert calls[0][0] == playfab_auth.LOGIN_URL
    assert calls[0][1]["CustomId"] == "test-custom-id"
    assert calls[0][1]["TitleId"] == playfab_auth.PLAYFAB_TITLE_ID


def test_get_session_returns_cached_value_without_a_second_login(monkeypatch):
    calls = []

    def fake_post(url, json, timeout):
        calls.append(url)
        return _FakeResponse(200, _login_payload())

    monkeypatch.setattr(playfab_auth._session, "post", fake_post)

    first = playfab_auth.get_session()
    second = playfab_auth.get_session()

    assert first == second
    assert len(calls) == 1


def test_get_session_relogs_in_once_cached_ticket_is_near_expiry(monkeypatch):
    calls = []

    def fake_post(url, json, timeout):
        calls.append(url)
        # First call: a ticket that's already within the refresh safety
        # margin (expires in 30 minutes, well under the 1-hour margin).
        # Second call: a fresh, long-lived ticket.
        if len(calls) == 1:
            return _FakeResponse(200, _login_payload(ticket="ticket-old", expires_in_hours=0.5))
        return _FakeResponse(200, _login_payload(ticket="ticket-new", expires_in_hours=24))

    monkeypatch.setattr(playfab_auth._session, "post", fake_post)

    first_ticket, _ = playfab_auth.get_session()
    second_ticket, _ = playfab_auth.get_session()

    assert first_ticket == "ticket-old"
    assert second_ticket == "ticket-new"
    assert len(calls) == 2


def test_invalidate_forces_a_fresh_login(monkeypatch):
    calls = []

    def fake_post(url, json, timeout):
        calls.append(url)
        return _FakeResponse(200, _login_payload())

    monkeypatch.setattr(playfab_auth._session, "post", fake_post)

    playfab_auth.get_session()
    playfab_auth.invalidate()
    playfab_auth.get_session()

    assert len(calls) == 2


def test_get_session_raises_on_non_200(monkeypatch):
    def fake_post(url, json, timeout):
        return _FakeResponse(403, {"error": "forbidden"})

    monkeypatch.setattr(playfab_auth._session, "post", fake_post)

    with pytest.raises(requests.HTTPError):
        playfab_auth.get_session()


def test_get_session_raises_clear_error_on_400_instead_of_raw_http_error(monkeypatch):
    """A 400 from LoginWithCustomID means PlayFab has no account registered
    with this CustomId (CreateAccount is deliberately False) -- the most
    common cause being a caller passing a PlayFabId (a public account
    identifier) instead of an actual login CustomId. Raise something
    actionable instead of the raw "400 Client Error" HTTPError message."""
    def fake_post(url, json, timeout):
        return _FakeResponse(400, {"error": "AccountNotFound"})

    monkeypatch.setattr(playfab_auth._session, "post", fake_post)

    with pytest.raises(RuntimeError, match="CustomId"):
        playfab_auth.get_session("some-playfab-id-typed-in-by-mistake")


def test_get_session_raises_when_custom_id_unset(monkeypatch):
    monkeypatch.setattr(config, "PLAYFAB_CUSTOM_ID", "")
    calls = []

    def fake_post(url, json, timeout):
        calls.append(url)
        return _FakeResponse(200, _login_payload())

    monkeypatch.setattr(playfab_auth._session, "post", fake_post)

    with pytest.raises(RuntimeError):
        playfab_auth.get_session()

    assert calls == []


def test_login_request_body_disables_create_account(monkeypatch):
    calls = []

    def fake_post(url, json, timeout):
        calls.append((url, json))
        return _FakeResponse(200, _login_payload())

    monkeypatch.setattr(playfab_auth._session, "post", fake_post)

    playfab_auth.get_session()

    assert calls[0][1]["CreateAccount"] is False


def test_get_session_is_thread_safe_and_logs_in_once_under_contention(monkeypatch):
    calls = []
    call_lock = threading.Lock()

    def fake_post(url, json, timeout):
        with call_lock:
            calls.append(url)
        time.sleep(0.05)
        return _FakeResponse(200, _login_payload())

    monkeypatch.setattr(playfab_auth._session, "post", fake_post)

    threads = [threading.Thread(target=playfab_auth.get_session) for _ in range(8)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()

    assert len(calls) == 1


def _send_401_then_ok(calls):
    def send(method, url, headers, **kw):
        calls.append(headers["x-playfab-session"])
        return _FakeResponse(401 if len(calls) == 1 else 200, {"ok": True})
    return send


def test_authed_json_resends_once_on_a_401_by_default(monkeypatch):
    monkeypatch.setattr(playfab_auth, "get_session", lambda: ("t", "PF"))
    calls = []
    assert playfab_auth.authed_json(_send_401_then_ok(calls), "POST", "u", headers={}) == {"ok": True}
    assert len(calls) == 2


def test_authed_json_never_resends_when_retry_on_401_is_off(monkeypatch):
    monkeypatch.setattr(playfab_auth, "get_session", lambda: ("t", "PF"))
    calls = []
    with pytest.raises(requests.HTTPError):
        playfab_auth.authed_json(_send_401_then_ok(calls), "POST", "u", headers={}, retry_on_401=False)
    assert len(calls) == 1
