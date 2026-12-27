import pytest


class _FakeResponse:
    def __init__(self, status_code, payload):
        self.status_code = status_code
        self._payload = payload

    def raise_for_status(self):
        if self.status_code >= 400:
            raise RuntimeError(f"HTTP {self.status_code}")

    def json(self):
        return self._payload


def test_fetch_owner_snapshot_sends_playfab_headers_and_preserves_payload(monkeypatch):
    import token_owner

    calls = []
    payload = {"token": {"deployedBy": "owner"}}
    monkeypatch.setattr(token_owner.playfab_auth, "get_session", lambda: ("ticket-1", "PF-1"))

    def fake_get(url, headers, params, timeout):
        calls.append((url, headers, params, timeout))
        return _FakeResponse(200, payload)

    monkeypatch.setattr(token_owner._session, "get", fake_get)

    result = token_owner.fetch_owner_snapshot("ORBIT")

    assert result == payload
    assert calls[0][0] == f"{token_owner.API_BASE}/obsidian/tokens/token/ORBIT"
    assert calls[0][1]["x-playfab-session"] == "ticket-1"
    assert calls[0][1]["x-playfab-id"] == "PF-1"
    assert calls[0][3] == 10


def test_fetch_owner_snapshot_retries_exactly_once_after_401(monkeypatch):
    import token_owner

    sessions = iter([("ticket-1", "PF-1"), ("ticket-2", "PF-2")])
    responses = iter([_FakeResponse(401, {}), _FakeResponse(200, {"token": {"deployedBy": "owner"}})])
    calls = []
    invalidated = []
    monkeypatch.setattr(token_owner.playfab_auth, "get_session", lambda: next(sessions))
    monkeypatch.setattr(token_owner.playfab_auth, "invalidate", lambda: invalidated.append(True))
    monkeypatch.setattr(
        token_owner._session,
        "get",
        lambda url, headers, params, timeout: (calls.append((url, headers)), next(responses))[1],
    )

    result = token_owner.fetch_owner_snapshot("ORBIT")

    assert result["token"]["deployedBy"] == "owner"
    assert len(calls) == 2
    assert calls[0][1]["x-playfab-session"] == "ticket-1"
    assert calls[1][1]["x-playfab-session"] == "ticket-2"
    assert invalidated == [True]


def test_fetch_owner_snapshot_does_not_retry_a_second_401(monkeypatch):
    import token_owner

    calls = []
    monkeypatch.setattr(token_owner.playfab_auth, "get_session", lambda: ("ticket-1", "PF-1"))
    monkeypatch.setattr(token_owner.playfab_auth, "invalidate", lambda: None)
    monkeypatch.setattr(
        token_owner._session,
        "get",
        lambda url, headers, params, timeout: (calls.append(1), _FakeResponse(401, {}))[1],
    )

    with pytest.raises(RuntimeError, match="HTTP 401"):
        token_owner.fetch_owner_snapshot("ORBIT")

    assert len(calls) == 2


def test_discover_tickers_returns_sorted_unique_tickers(monkeypatch):
    import token_owner

    monkeypatch.setattr(token_owner.playfab_auth, "get_session", lambda: ("ticket-1", "PF-1"))
    payload = {"tokens": [{"ticker": "BANK"}, {"ticker": "ORBIT"}, {"ticker": "BANK"}, {}]}
    monkeypatch.setattr(
        token_owner._session, "get",
        lambda url, headers, params, timeout: _FakeResponse(200, payload),
    )

    assert token_owner.discover_tickers() == ["BANK", "ORBIT"]


def test_sweep_token_universe_stores_every_row(tmp_path, monkeypatch):
    import db
    import token_owner

    monkeypatch.setattr(db, "DB_PATH", str(tmp_path / "test.db"))
    db.init_db()

    payload = {"tokens": [
        {"ticker": "AAA", "holderCount": 10, "health": {"tier": "ok", "score": 90}},
        {"ticker": "BBB", "holderCount": 5, "health": {"tier": "watch", "score": 40}},
        {"ticker": None},  # skipped -- no ticker
    ]}
    monkeypatch.setattr(token_owner, "_get_authed", lambda path, **params: payload)

    token_owner.sweep_token_universe()

    with db.get_conn() as conn:
        rows = conn.execute("SELECT ticker, holder_count, health_tier FROM token_universe ORDER BY ticker").fetchall()

    assert [r["ticker"] for r in rows] == ["AAA", "BBB"]
    assert rows[0]["holder_count"] == 10
    assert rows[1]["health_tier"] == "watch"


def test_sweep_token_universe_uses_the_directory_endpoint(monkeypatch):
    import token_owner

    calls = []
    monkeypatch.setattr(token_owner, "_get_authed",
                        lambda path, **params: calls.append((path, params)) or {"tokens": []})

    token_owner.sweep_token_universe()

    assert calls == [("/obsidian/tokens/tokens", {"sort": "trending", "limit": 100})]


def test_sweep_token_owner_snapshots_stores_each_and_survives_one_failure(tmp_path, monkeypatch):
    import db
    import token_owner

    monkeypatch.setattr(db, "DB_PATH", str(tmp_path / "test.db"))
    db.init_db()

    # known_tickers() reads from top_tokens/dex_feed; seed dex_feed directly.
    with db.get_conn() as conn:
        for tkr in ("AAA", "BBB", "CCC"):
            conn.execute(
                "INSERT INTO dex_feed (at, trader, anonymous, buyback, side, ticker, token_amount, elix_amount, price) "
                "VALUES (?, ?, 0, 0, 'buy', ?, 1, 1, 1)",
                ("2026-09-01T00:00:00Z", "someone", tkr),
            )

    def fake_fetch(ticker):
        if ticker == "BBB":
            raise RuntimeError("boom")
        return {"token": {"deployedBy": "owner", "vestClaimed": 10.0}}

    monkeypatch.setattr(token_owner, "fetch_owner_snapshot", fake_fetch)

    token_owner.sweep_token_owner_snapshots()

    with db.get_conn() as conn:
        rows = conn.execute("SELECT DISTINCT ticker FROM token_owner_snapshot ORDER BY ticker").fetchall()

    assert [r["ticker"] for r in rows] == ["AAA", "CCC"]


def test_backfill_token_price_history_stores_both_ranges(tmp_path, monkeypatch):
    import db
    import token_owner

    monkeypatch.setattr(db, "DB_PATH", str(tmp_path / "test.db"))
    db.init_db()
    monkeypatch.setattr(token_owner.playfab_auth, "get_session", lambda: ("ticket-1", "PF-1"))

    calls = []

    def fake_get(url, headers, params, timeout):
        calls.append(params["range"])
        if params["range"] == "all":
            points = [{"price": 1.0, "t": "2026-06-18T00:00:00Z"}, {"price": 2.0, "t": "2026-08-10T00:00:00Z"}]
        else:
            points = [{"price": 2.0, "t": "2026-08-10T00:00:00Z"}, {"price": 3.0, "t": "2026-08-17T00:00:00Z"}]
        return _FakeResponse(200, {"ticker": "ORBIT", "points": points})

    monkeypatch.setattr(token_owner._session, "get", fake_get)

    count = token_owner.backfill_token_price_history("ORBIT")

    assert calls == ["all", "1w"]
    assert count == 4
    with db.get_conn() as conn:
        rows = conn.execute(
            "SELECT fetched_at, price FROM token_prices WHERE ticker = 'ORBIT' ORDER BY fetched_at"
        ).fetchall()
    assert [(r["fetched_at"], r["price"]) for r in rows] == [
        ("2026-06-18T00:00:00Z", 1.0),
        ("2026-08-10T00:00:00Z", 2.0),
        ("2026-08-17T00:00:00Z", 3.0),
    ]
