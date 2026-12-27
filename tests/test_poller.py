import pytest
import requests

import config
import poller


class _FakeResponse:
    def __init__(self, status_code=200, payload=None):
        self.status_code = status_code
        self._payload = payload or {}

    def raise_for_status(self):
        # Real requests.Response.raise_for_status() attaches the response
        # itself to the raised error -- callers (e.g. sweep_player_details's
        # 404-detection) read exc.response.status_code, so the fake must
        # match that shape.
        if self.status_code >= 400:
            raise requests.HTTPError(f"{self.status_code}", response=self)

    def json(self):
        return self._payload


def test_fetch_player_live_returns_payload(monkeypatch):
    payload = {"player": {"elixBalance": 500.0}, "portfolioElix": 650.0, "holdings": [], "trades": []}
    monkeypatch.setattr(poller._session, "get", lambda *a, **k: _FakeResponse(200, payload))
    assert poller.fetch_player_live("owner") == payload


def test_fetch_player_live_raises_on_error_status(monkeypatch):
    monkeypatch.setattr(poller._session, "get", lambda *a, **k: _FakeResponse(404))
    with pytest.raises(requests.HTTPError):
        poller.fetch_player_live("nobody")


def _seed_dex_trade(ticker):
    import db

    with db.get_conn() as conn:
        conn.execute(
            "INSERT INTO dex_feed (at, trader, anonymous, buyback, side, ticker, token_amount, elix_amount, price) "
            "VALUES ('2026-01-01T00:00:00.000Z', 'a', 0, 0, 'buy', ?, 1.0, 10.0, 10.0)",
            (ticker,),
        )


def _payload_for(ticker, price):
    return {
        "token": {
            "ticker": ticker, "price": price, "poolElix": 500.0, "supply": 100.0,
            "burned": 0.0, "cloak": False, "status": "live", "createdAt": None,
            "lock": None, "lockedUntil": None, "withdrawableElix": 0.0, "securedElix": 500.0,
        },
        "trades": [],
    }


def test_sweep_token_details_requests_and_stores_each_ticker_correctly(monkeypatch, tmp_path):
    """Per-ticker payloads, keyed by the request URL -- distinguishes a stub
    that ignores which ticker was requested (the previous version of this
    test) from one that actually verifies the sweep hits the right URL per
    ticker and stores the right data for each."""
    import db

    monkeypatch.setattr(db, "DB_PATH", str(tmp_path / "test.db"))
    db.init_db()
    _seed_dex_trade("ORBIT")
    _seed_dex_trade("ETHER")

    payloads_by_ticker = {"ORBIT": _payload_for("ORBIT", 12.0), "ETHER": _payload_for("ETHER", 99.0)}

    def fake_get(url, *a, **k):
        for ticker, payload in payloads_by_ticker.items():
            if url.endswith(f"/token/{ticker}"):
                return _FakeResponse(200, payload)
        raise AssertionError(f"unexpected URL requested: {url}")

    monkeypatch.setattr(poller._session, "get", fake_get)

    poller.sweep_token_details()

    orbit = db.latest_token_detail_for("ORBIT")
    ether = db.latest_token_detail_for("ETHER")
    assert orbit["price"] == 12.0
    assert orbit["pool_elix"] == 500.0
    assert ether["price"] == 99.0


def test_sweep_token_details_continues_past_one_tickers_failure(monkeypatch, tmp_path):
    """One ticker erroring mid-loop must not stop the rest from being swept
    -- this is the sweep's core resilience property, since it hits a
    third-party endpoint 45+ times every run."""
    import db

    monkeypatch.setattr(db, "DB_PATH", str(tmp_path / "test.db"))
    db.init_db()
    _seed_dex_trade("BADTICK")
    _seed_dex_trade("GOODONE")

    good_payload = _payload_for("GOODONE", 42.0)

    def fake_get(url, *a, **k):
        if url.endswith("/token/BADTICK"):
            raise requests.ConnectionError("upstream unreachable")
        if url.endswith("/token/GOODONE"):
            return _FakeResponse(200, good_payload)
        raise AssertionError(f"unexpected URL requested: {url}")

    monkeypatch.setattr(poller._session, "get", fake_get)

    poller.sweep_token_details()

    assert db.latest_token_detail_for("BADTICK") is None
    good = db.latest_token_detail_for("GOODONE")
    assert good["price"] == 42.0


def test_sweep_token_details_records_creation_event_once(monkeypatch, tmp_path):
    """sweep_token_details() must both backfill token_creation_events for a
    ticker it's sweeping for the first time, and NOT duplicate the row on
    a later sweep of the same ticker (INSERT OR IGNORE on the ticker
    natural key)."""
    import db

    monkeypatch.setattr(db, "DB_PATH", str(tmp_path / "test.db"))
    db.init_db()
    _seed_dex_trade("NEWCOIN")

    payload = _payload_for("NEWCOIN", 5.0)
    payload["token"]["createdAt"] = "2026-07-16T00:18:31.654Z"

    monkeypatch.setattr(poller._session, "get", lambda *a, **k: _FakeResponse(200, payload))

    poller.sweep_token_details()
    poller.sweep_token_details()  # second sweep -- must not duplicate

    events = db.token_creation_events()
    assert len(events) == 1
    assert events[0]["ticker"] == "NEWCOIN"
    assert events[0]["created_at"] == "2026-07-16T00:18:31.654Z"


def test_sweep_token_details_fetches_concurrently(monkeypatch, tmp_path):
    """With several tickers behind a slow fake network call, total sweep
    duration must be well under what a fully serial loop would take --
    proves the fetches actually run in the thread pool, not one at a time."""
    import time as time_module
    import db

    monkeypatch.setattr(db, "DB_PATH", str(tmp_path / "test.db"))
    db.init_db()
    tickers = [f"TICK{i}" for i in range(6)]
    for t in tickers:
        _seed_dex_trade(t)

    def slow_fake_get(url, *a, **k):
        time_module.sleep(0.1)
        for t in tickers:
            if url.endswith(f"/token/{t}"):
                return _FakeResponse(200, _payload_for(t, 1.0))
        raise AssertionError(f"unexpected URL requested: {url}")

    monkeypatch.setattr(poller._session, "get", slow_fake_get)

    start = time_module.monotonic()
    poller.sweep_token_details()
    elapsed = time_module.monotonic() - start

    # Fully serial would take >= 6 * 0.1s = 0.6s. Concurrent (SWEEP_FETCH_WORKERS
    # defaults to 8, so all 6 run at once) should finish in roughly one slow
    # call's duration plus overhead.
    assert elapsed < 0.4
    for t in tickers:
        assert db.latest_token_detail_for(t)["price"] == 1.0


def test_sweep_token_details_logs_warning_when_sweep_exceeds_interval(monkeypatch, tmp_path, caplog):
    import logging
    import time as time_module
    import db
    import config

    monkeypatch.setattr(db, "DB_PATH", str(tmp_path / "test.db"))
    db.init_db()
    _seed_dex_trade("SLOWCOIN")
    monkeypatch.setattr(config, "TOKEN_SWEEP_SECONDS", 0.01)

    def slow_fake_get(url, *a, **k):
        time_module.sleep(0.05)
        return _FakeResponse(200, _payload_for("SLOWCOIN", 1.0))

    monkeypatch.setattr(poller._session, "get", slow_fake_get)

    with caplog.at_level(logging.WARNING, logger="poller"):
        poller.sweep_token_details()

    assert any("token detail sweep took" in r.message for r in caplog.records)


def test_sweep_token_details_skips_creation_event_when_created_at_missing(monkeypatch, tmp_path):
    """A ticker whose upstream payload has createdAt: None must NOT get a
    token_creation_events row written at all -- record_token_creation_if_new
    does INSERT OR IGNORE keyed on ticker alone, so writing a NULL now would
    permanently lock out ever recording the real value later. Once upstream
    actually reports a real createdAt on a later sweep, that sweep must
    still be able to record it."""
    import db

    monkeypatch.setattr(db, "DB_PATH", str(tmp_path / "test.db"))
    db.init_db()
    _seed_dex_trade("MYSTERY")

    payload = _payload_for("MYSTERY", 7.0)
    assert payload["token"]["createdAt"] is None

    monkeypatch.setattr(poller._session, "get", lambda *a, **k: _FakeResponse(200, payload))
    poller.sweep_token_details()

    assert db.token_creation_events() == []

    payload["token"]["createdAt"] = "2026-07-20T00:00:00.000Z"
    poller.sweep_token_details()

    events = db.token_creation_events()
    assert len(events) == 1
    assert events[0]["ticker"] == "MYSTERY"
    assert events[0]["created_at"] == "2026-07-20T00:00:00.000Z"


def _seed_dex_trade_for_player(username):
    """Seeds one dex_feed row so `username` shows up via known_players().
    `at` is derived from `username` (not a shared literal) since dex_feed's
    natural key no longer includes trader (see issue #110) -- two different
    players' seeded rows must be genuinely distinct trades, not just
    distinguished by trader."""
    import db

    with db.get_conn() as conn:
        conn.execute(
            "INSERT INTO dex_feed (at, trader, anonymous, buyback, side, ticker, token_amount, elix_amount, price) "
            "VALUES (?, ?, 0, 0, 'buy', 'ORBIT', 1.0, 10.0, 10.0)",
            (f"2026-01-01T00:00:00.000Z#{username}", username),
        )


def _player_payload(balance, portfolio):
    return {"player": {"elixBalance": balance}, "portfolioElix": portfolio, "holdings": [], "trades": []}


def test_sweep_player_details_requests_and_stores_each_player_correctly(monkeypatch, tmp_path):
    import db

    monkeypatch.setattr(db, "DB_PATH", str(tmp_path / "test.db"))
    db.init_db()
    _seed_dex_trade_for_player("alice")
    _seed_dex_trade_for_player("bob")

    payloads_by_username = {"alice": _player_payload(100.0, 200.0), "bob": _player_payload(50.0, 75.0)}

    def fake_get(url, *a, **k):
        for username, payload in payloads_by_username.items():
            if url.endswith(f"/player/{username}"):
                return _FakeResponse(200, payload)
        raise AssertionError(f"unexpected URL requested: {url}")

    monkeypatch.setattr(poller._session, "get", fake_get)

    poller.sweep_player_details()

    alice_history = db.player_history("alice")
    bob_history = db.player_history("bob")
    assert alice_history[-1]["portfolio_elix"] == 200.0
    assert bob_history[-1]["portfolio_elix"] == 75.0


def test_sweep_player_details_continues_past_one_players_failure(monkeypatch, tmp_path):
    """One player erroring mid-loop must not stop the rest from being
    swept -- this is the sweep's core resilience property, matching
    sweep_token_details()'s equivalent test."""
    import db

    monkeypatch.setattr(db, "DB_PATH", str(tmp_path / "test.db"))
    db.init_db()
    _seed_dex_trade_for_player("badplayer")
    _seed_dex_trade_for_player("goodplayer")

    good_payload = _player_payload(42.0, 84.0)

    def fake_get(url, *a, **k):
        if url.endswith("/player/badplayer"):
            raise requests.ConnectionError("upstream unreachable")
        if url.endswith("/player/goodplayer"):
            return _FakeResponse(200, good_payload)
        raise AssertionError(f"unexpected URL requested: {url}")

    monkeypatch.setattr(poller._session, "get", fake_get)

    poller.sweep_player_details()

    assert db.player_history("badplayer") == []
    good_history = db.player_history("goodplayer")
    assert good_history[-1]["portfolio_elix"] == 84.0


def test_sweep_player_details_dedups_snapshots_across_cycles(monkeypatch, tmp_path):
    """Unlike WATCHED_PLAYERS' poll_watchlist() path, the bulk sweep must
    dedup player_snapshots too -- an unchanged balance across two sweep
    cycles should leave only one stored row."""
    import db

    monkeypatch.setattr(db, "DB_PATH", str(tmp_path / "test.db"))
    db.init_db()
    _seed_dex_trade_for_player("steady")

    payload = _player_payload(10.0, 20.0)
    monkeypatch.setattr(poller._session, "get", lambda *a, **k: _FakeResponse(200, payload))

    poller.sweep_player_details()
    poller.sweep_player_details()  # identical payload -> no new snapshot row

    history = db.player_history("steady")
    assert len(history) == 1


def test_sweep_player_details_stops_resweeping_after_confirmed_gone(monkeypatch, tmp_path):
    """A username that 404s PLAYER_404_CONFIRM_THRESHOLD times across
    separate sweep cycles (e.g. it renamed away -- see issue #110) must
    stop being requested at all on later cycles, not just logged as a
    per-cycle failure forever."""
    import db

    monkeypatch.setattr(db, "DB_PATH", str(tmp_path / "test.db"))
    db.init_db()
    monkeypatch.setattr(poller, "_player_404_streaks", {})
    monkeypatch.setattr(poller, "_player_confirmed_gone", set())
    _seed_dex_trade_for_player("gonebyrename")

    request_count = 0

    def fake_get(url, *a, **k):
        nonlocal request_count
        assert url.endswith("/player/gonebyrename")
        request_count += 1
        return _FakeResponse(404)

    monkeypatch.setattr(poller._session, "get", fake_get)

    for _ in range(poller.PLAYER_404_CONFIRM_THRESHOLD):
        poller.sweep_player_details()
    assert request_count == poller.PLAYER_404_CONFIRM_THRESHOLD
    assert "gonebyrename" in poller._player_confirmed_gone

    poller.sweep_player_details()  # one more cycle -- must not re-request
    assert request_count == poller.PLAYER_404_CONFIRM_THRESHOLD


def test_sweep_player_details_fetches_concurrently(monkeypatch, tmp_path):
    """Same proof as sweep_token_details' concurrency test, for the player
    sweep."""
    import time as time_module
    import db

    monkeypatch.setattr(db, "DB_PATH", str(tmp_path / "test.db"))
    db.init_db()
    usernames = [f"player{i}" for i in range(6)]
    for u in usernames:
        _seed_dex_trade_for_player(u)

    def slow_fake_get(url, *a, **k):
        time_module.sleep(0.1)
        for u in usernames:
            if url.endswith(f"/player/{u}"):
                return _FakeResponse(200, _player_payload(1.0, 2.0))
        raise AssertionError(f"unexpected URL requested: {url}")

    monkeypatch.setattr(poller._session, "get", slow_fake_get)

    start = time_module.monotonic()
    poller.sweep_player_details()
    elapsed = time_module.monotonic() - start

    assert elapsed < 0.4
    for u in usernames:
        assert db.player_history(u)[-1]["portfolio_elix"] == 2.0


def test_sweep_player_details_logs_warning_when_sweep_exceeds_interval(monkeypatch, tmp_path, caplog):
    import logging
    import time as time_module
    import db
    import config

    monkeypatch.setattr(db, "DB_PATH", str(tmp_path / "test.db"))
    db.init_db()
    _seed_dex_trade_for_player("slowplayer")
    monkeypatch.setattr(config, "PLAYER_SWEEP_SECONDS", 0.01)

    def slow_fake_get(url, *a, **k):
        time_module.sleep(0.05)
        return _FakeResponse(200, _player_payload(1.0, 2.0))

    monkeypatch.setattr(poller._session, "get", slow_fake_get)

    with caplog.at_level(logging.WARNING, logger="poller"):
        poller.sweep_player_details()

    assert any("player detail sweep took" in r.message for r in caplog.records)


def test_sweep_token_details_success_logs_at_debug_not_info(monkeypatch, tmp_path, caplog):
    import logging
    import db

    monkeypatch.setattr(db, "DB_PATH", str(tmp_path / "test.db"))
    db.init_db()
    _seed_dex_trade("QUIETCOIN")
    payload = _payload_for("QUIETCOIN", 3.0)
    monkeypatch.setattr(poller._session, "get", lambda *a, **k: _FakeResponse(200, payload))

    with caplog.at_level(logging.INFO, logger="poller"):
        poller.sweep_token_details()

    assert not any("tickers stored" in r.message for r in caplog.records if r.levelno == logging.INFO)

    caplog.clear()
    with caplog.at_level(logging.DEBUG, logger="poller"):
        poller.sweep_token_details()

    assert any("tickers stored" in r.message for r in caplog.records if r.levelno == logging.DEBUG)


def test_session_has_expanded_connection_pool():
    """The pool size must scale with SWEEP_FETCH_WORKERS, not be a fixed
    constant -- a hardcoded pool size would silently re-break if
    SWEEP_FETCH_WORKERS is ever tuned up without a matching change here."""
    adapter = poller._session.get_adapter("https://example.com")
    assert adapter._pool_maxsize >= config.SWEEP_FETCH_WORKERS * 2


def test_sweeps_shuffle_but_still_fetch_everyone(monkeypatch, tmp_path):
    """Order is shuffled each run (a leftover 429 miss must not always hit the
    same alphabetical tail) and every entity is still fetched."""
    import db

    monkeypatch.setattr(db, "DB_PATH", str(tmp_path / "test.db"))
    db.init_db()
    for u in ("aa", "bb", "cc"):
        _seed_dex_trade_for_player(u)
    for t in ("AAA", "BBB"):
        _seed_dex_trade(t)
    shuffled = []
    monkeypatch.setattr(poller.random, "shuffle", lambda xs: (shuffled.append(list(xs)), xs.reverse()))
    urls = []

    def fake_get(url, *a, **k):
        urls.append(url)
        if "/token/" in url:
            return _FakeResponse(200, _payload_for(url.rsplit("/", 1)[1], 1.0))
        return _FakeResponse(200, _player_payload(1.0, 2.0))

    monkeypatch.setattr(poller._session, "get", fake_get)
    poller.sweep_player_details()
    poller.sweep_token_details()
    assert any(set(s) >= {"aa", "bb", "cc"} for s in shuffled)
    assert any(set(s) >= {"AAA", "BBB"} for s in shuffled)
    assert {u.rsplit("/", 1)[1] for u in urls} >= {"aa", "bb", "cc", "AAA", "BBB"}
