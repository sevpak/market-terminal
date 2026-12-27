import pytest

import db


def _login_as_plain(client, playfab_id="plain-player"):
    """A non-owner logged-in session + cookie. The /api/token/<t>/owner
    route isn't owner-gated (it cloaks by content, not by auth), but every
    /api/* route now 401s without *some* session -- app.py's
    _require_login_for_api."""
    import auth

    db.create_session(
        "test-plain-session", playfab_id, False, auth._now_iso(),
        "2099-01-01T00:00:00.000Z",
    )
    client.set_cookie(auth.SESSION_COOKIE, "test-plain-session")


def _isolate_db(tmp_path, monkeypatch):
    monkeypatch.setattr(db, "DB_PATH", str(tmp_path / "test.db"))
    db.init_db()


def _owner_payload(**overrides):
    token = {
        "deployedBy": "owner",
        "cloak": False,
        "createdAt": "2026-08-02T00:00:00Z",
        "ownership": {"creatorPct": 0.3296},
        "creatorAllocationBps": 1000,
        "creatorBurned": 4137820.11,
        "buybackCount": 15,
        "lastBuybackAt": "2026-06-28T17:25:27.711Z",
        "swapTaxBps": 198,
        "burnBps": 0,
        "vestTotal": 1000000.0,
        "vestClaimed": 250000.0,
        "vestStart": "2026-01-01T00:00:00Z",
        "vestDays": 90,
        "vestedNow": 500000.0,
        "claimable": 250000.0,
    }
    token.update(overrides)
    return {"token": token}


def _store_trades(trades):
    with db.get_conn() as conn:
        db._store_dex_trades(conn, trades)


def test_owner_trade_query_filters_owner_case_insensitively_and_orders_ascending(tmp_path, monkeypatch):
    _isolate_db(tmp_path, monkeypatch)
    _store_trades([
        {"at": "2026-08-17T03:00:00Z", "trader": "OwNer", "anonymous": False, "ticker": "ORBIT",
         "side": "sell", "tokenAmount": 2, "elixAmount": 20, "price": 10},
        {"at": "2026-08-17T01:00:00Z", "trader": "OWNER", "anonymous": False, "ticker": "ORBIT",
         "side": "buy", "tokenAmount": 4, "elixAmount": 20, "price": 5},
        {"at": "2026-08-17T02:00:00Z", "trader": "other", "anonymous": False, "ticker": "ORBIT",
         "side": "buy", "tokenAmount": 9, "elixAmount": 9, "price": 1},
        {"at": "2026-08-17T00:00:00Z", "trader": "owner", "anonymous": False, "ticker": "OTHER",
         "side": "buy", "tokenAmount": 1, "elixAmount": 1, "price": 1},
    ])

    rows = db.dex_trades_for_ticker_and_trader("ORBIT", "owner")

    assert [(row["at"], row["trader"]) for row in rows] == [
        ("2026-08-17T01:00:00Z", "OWNER"),
        ("2026-08-17T03:00:00Z", "OwNer"),
    ]


def test_buyback_trade_query_filters_and_orders_ascending(tmp_path, monkeypatch):
    _isolate_db(tmp_path, monkeypatch)
    _store_trades([
        {"at": "2026-08-17T03:00:00Z", "trader": "anonymous", "anonymous": True, "buyback": True,
         "ticker": "ORBIT", "side": "buy", "tokenAmount": 3, "elixAmount": 30, "price": 10},
        {"at": "2026-08-17T01:00:00Z", "trader": "anonymous", "anonymous": True, "buyback": False,
         "ticker": "ORBIT", "side": "buy", "tokenAmount": 2, "elixAmount": 10, "price": 5},
        {"at": "2026-08-17T02:00:00Z", "trader": "anonymous", "anonymous": True, "buyback": True,
         "ticker": "ORBIT", "side": "buy", "tokenAmount": 4, "elixAmount": 40, "price": 10},
    ])

    rows = db.dex_trades_for_ticker_buyback("ORBIT")

    assert [(row["at"], row["buyback"]) for row in rows] == [
        ("2026-08-17T02:00:00Z", 1),
        ("2026-08-17T03:00:00Z", 1),
    ]


def test_earliest_dex_trade_at_returns_ticker_minimum(tmp_path, monkeypatch):
    _isolate_db(tmp_path, monkeypatch)
    _store_trades([
        {"at": "2026-08-17T03:00:00Z", "ticker": "ORBIT", "trader": "a", "side": "buy",
         "tokenAmount": 1, "elixAmount": 1, "price": 1},
        {"at": "2026-08-17T01:00:00Z", "ticker": "ORBIT", "trader": "b", "side": "buy",
         "tokenAmount": 1, "elixAmount": 1, "price": 1},
        {"at": "2026-08-17T00:00:00Z", "ticker": "OTHER", "trader": "c", "side": "buy",
         "tokenAmount": 1, "elixAmount": 1, "price": 1},
    ])

    assert db.earliest_dex_trade_at("ORBIT") == "2026-08-17T01:00:00Z"


def test_dex_feed_collection_start_returns_global_minimum(tmp_path, monkeypatch):
    _isolate_db(tmp_path, monkeypatch)
    _store_trades([
        {"at": "2026-08-17T03:00:00Z", "ticker": "ORBIT", "trader": "a", "side": "buy",
         "tokenAmount": 1, "elixAmount": 1, "price": 1},
        {"at": "2026-08-17T01:00:00Z", "ticker": "OTHER", "trader": "b", "side": "buy",
         "tokenAmount": 1, "elixAmount": 1, "price": 1},
    ])

    assert db.dex_feed_collection_start() == "2026-08-17T01:00:00Z"


def _store_token_detail(ticker="ORBIT", created_at="2026-08-02T00:00:00Z", price=12.0):
    with db.get_conn() as conn:
        conn.execute(
            "INSERT OR IGNORE INTO token_detail "
            "(ticker, fetched_at, price, created_at) VALUES (?, ?, ?, ?)",
            (ticker, "2026-08-17T00:00:00Z", price, created_at),
        )


def _owner_route_payload(**overrides):
    return _owner_payload(**overrides)


def test_owner_route_returns_observed_trades_facts_and_current_rate_estimates(client, monkeypatch):
    _login_as_plain(client)
    import app as flaskapp

    _store_token_detail()
    _store_trades([
        {"at": "2026-08-03T00:00:00Z", "trader": "owner", "anonymous": False,
         "ticker": "ORBIT", "side": "buy", "tokenAmount": 10, "elixAmount": 100, "price": 10},
        {"at": "2026-08-04T00:00:00Z", "trader": "anonymous", "anonymous": True, "buyback": True,
         "ticker": "ORBIT", "side": "buy", "tokenAmount": 20, "elixAmount": 200, "price": 10},
    ])
    monkeypatch.setattr(
        flaskapp.token_owner,
        "fetch_owner_snapshot",
        lambda ticker: _owner_route_payload(swapTaxBps=100, burnBps=50),
    )

    response = client.get("/api/token/orbit/owner")

    assert response.status_code == 200
    body = response.get_json()
    assert body["available"] is True
    assert body["owner"] == "owner"
    assert body["coverage"] == {"since": "2026-08-03T00:00:00Z", "trade_count": 2}
    # Newest first (2026-08-04 buyback before 2026-08-03 named), matching
    # the regular feed's sort order.
    assert [trade["attribution"] for trade in body["trades"]] == ["buyback_mechanic", "named"]
    assert body["trades"][0]["est_tax_elix"] == 2.0
    assert body["trades"][0]["est_burn_elix"] == 1.0
    assert body["trades"][1]["est_tax_elix"] == 1.0
    assert body["trades"][1]["est_burn_elix"] == 0.5
    assert all(trade["est_basis"] == "current_rate" for trade in body["trades"])
    assert body["buyback_spend_elix"] == 200.0
    assert body["fees"] == {
        "est_tax_generated_elix": 3.0,
        "est_burn_generated_elix": 1.5,
        "basis": "current_rate",
        "swap_tax_bps": 100,
        "burn_bps": 50,
    }
    assert body["vested_allocation"]["claimed"] == 250000.0
    assert body["creator_stats"]["buyback_count"] == 15


@pytest.mark.parametrize(
    ("overrides", "reason"),
    [
        ({"cloak": True}, "cloaked"),
        ({"deployedBy": None}, "unknown"),
        ({"deployedBy": ""}, "unknown"),
        ({"deployedBy": "   "}, "unknown"),
    ],
)
def test_owner_route_hides_cloaked_or_unknown_owner(client, monkeypatch, overrides, reason):
    _login_as_plain(client)
    import app as flaskapp

    _store_trades([
        {"at": "2026-08-03T00:00:00Z", "trader": "owner", "anonymous": False,
         "ticker": "ORBIT", "side": "buy", "tokenAmount": 10, "elixAmount": 100, "price": 10},
    ])
    monkeypatch.setattr(flaskapp.token_owner, "fetch_owner_snapshot", lambda ticker: _owner_route_payload(**overrides))

    response = client.get("/api/token/orbit/owner")

    assert response.status_code == 200
    assert response.get_json() == {"available": False, "reason": reason}


def test_owner_route_keeps_zero_fee_rates_numeric_and_labeled(client, monkeypatch):
    _login_as_plain(client)
    import app as flaskapp

    _store_token_detail()
    _store_trades([
        {"at": "2026-08-03T00:00:00Z", "trader": "owner", "anonymous": False,
         "ticker": "ORBIT", "side": "buy", "tokenAmount": 10, "elixAmount": 100, "price": 10},
    ])
    monkeypatch.setattr(
        flaskapp.token_owner,
        "fetch_owner_snapshot",
        lambda ticker: _owner_route_payload(swapTaxBps=0, burnBps=0),
    )

    body = client.get("/api/token/orbit/owner").get_json()

    assert body["fees"]["est_tax_generated_elix"] == 0
    assert body["fees"]["est_burn_generated_elix"] == 0
    assert body["fees"]["basis"] == "current_rate"
    assert body["trades"][0]["est_tax_elix"] == 0
    assert body["trades"][0]["est_burn_elix"] == 0


@pytest.mark.parametrize("missing_mode", ["omitted", "null"])
def test_owner_route_marks_missing_fee_rates_unavailable(client, monkeypatch, missing_mode):
    _login_as_plain(client)
    import app as flaskapp

    _store_token_detail()
    _store_trades([
        {"at": "2026-08-03T00:00:00Z", "trader": "owner", "anonymous": False,
         "ticker": "ORBIT", "side": "buy", "tokenAmount": 10, "elixAmount": 100, "price": 10},
    ])
    payload = _owner_route_payload()
    if missing_mode == "omitted":
        payload["token"].pop("swapTaxBps")
        payload["token"].pop("burnBps")
    else:
        payload["token"]["swapTaxBps"] = None
        payload["token"]["burnBps"] = None
    monkeypatch.setattr(flaskapp.token_owner, "fetch_owner_snapshot", lambda ticker: payload)

    body = client.get("/api/token/orbit/owner").get_json()

    assert body["fees"] == {
        "est_tax_generated_elix": None,
        "est_burn_generated_elix": None,
        "basis": "unavailable",
        "swap_tax_bps": None,
        "burn_bps": None,
    }
    assert body["trades"][0]["est_tax_elix"] is None
    assert body["trades"][0]["est_burn_elix"] is None
    assert body["trades"][0]["est_basis"] == "unavailable"


@pytest.mark.parametrize(("swap_tax", "burn"), [(100, None), (None, 50)])
def test_owner_route_suppresses_both_fee_estimates_when_one_rate_is_missing(client, monkeypatch, swap_tax, burn):
    _login_as_plain(client)
    import app as flaskapp

    _store_token_detail()
    _store_trades([
        {"at": "2026-08-03T00:00:00Z", "trader": "owner", "anonymous": False,
         "ticker": "ORBIT", "side": "buy", "tokenAmount": 10, "elixAmount": 100, "price": 10},
    ])
    payload = _owner_route_payload(swapTaxBps=swap_tax, burnBps=burn)
    monkeypatch.setattr(flaskapp.token_owner, "fetch_owner_snapshot", lambda ticker: payload)

    body = client.get("/api/token/orbit/owner").get_json()

    assert body["fees"]["est_tax_generated_elix"] is None
    assert body["fees"]["est_burn_generated_elix"] is None
    assert body["fees"]["basis"] == "unavailable"
    assert body["trades"][0]["est_tax_elix"] is None
    assert body["trades"][0]["est_burn_elix"] is None
    assert body["trades"][0]["est_basis"] == "unavailable"


def test_owner_route_buyback_reattribution_and_observed_delta(client, monkeypatch):
    _login_as_plain(client)
    import app as flaskapp

    db.store_token_owner_snapshot(
        "ORBIT", _owner_route_payload(buybackCount=1, creatorBurned=10.0), "2026-08-01T00:00:00Z"
    )
    _store_trades([
        {"at": "2026-08-02T00:00:00Z", "trader": "anonymous", "anonymous": True, "buyback": True,
         "ticker": "ORBIT", "side": "buy", "tokenAmount": 20, "elixAmount": 30, "price": 1.5},
    ])
    monkeypatch.setattr(
        flaskapp.token_owner,
        "fetch_owner_snapshot",
        lambda ticker: _owner_route_payload(buybackCount=2, creatorBurned=30.0),
    )

    body = client.get("/api/token/orbit/owner").get_json()

    assert body["buybacks_since_last_view"]["since"] == "2026-08-01T00:00:00Z"
    assert len(body["buybacks_since_last_view"]["recent_buybacks"]) == 1
    assert body["buybacks_since_last_view"]["recent_buybacks"][0]["attribution"] == "buyback_mechanic"
    assert body["buybacks_since_last_view"]["unaccounted"] == {"count": 0, "burned": 0}


def test_owner_route_reports_buyback_counter_remainder_without_fabricating_rows(client, monkeypatch):
    _login_as_plain(client)
    import app as flaskapp

    db.store_token_owner_snapshot(
        "ORBIT", _owner_route_payload(buybackCount=1, creatorBurned=10.0), "2026-08-01T00:00:00Z"
    )
    _store_trades([
        {"at": "2026-08-02T00:00:00Z", "trader": "anonymous", "anonymous": True, "buyback": True,
         "ticker": "ORBIT", "side": "buy", "tokenAmount": 20, "elixAmount": 30, "price": 1.5},
    ])
    monkeypatch.setattr(
        flaskapp.token_owner,
        "fetch_owner_snapshot",
        lambda ticker: _owner_route_payload(buybackCount=3, creatorBurned=50.0),
    )

    body = client.get("/api/token/orbit/owner").get_json()

    assert len(body["buybacks_since_last_view"]["recent_buybacks"]) == 1
    assert body["buybacks_since_last_view"]["unaccounted"] == {"count": 1, "burned": 20.0}


def test_owner_route_omits_buyback_delta_on_first_or_unchanged_snapshot(client, monkeypatch):
    _login_as_plain(client)
    import app as flaskapp

    monkeypatch.setattr(flaskapp.token_owner, "fetch_owner_snapshot", lambda ticker: _owner_route_payload())
    first = client.get("/api/token/orbit/owner").get_json()
    assert "buybacks_since_last_view" not in first

    flaskapp._token_owner_cache.reset()
    second = client.get("/api/token/orbit/owner").get_json()
    assert "buybacks_since_last_view" not in second


def test_owner_route_omits_cost_basis_for_token_before_collection_start(client, monkeypatch):
    _login_as_plain(client)
    import app as flaskapp

    _store_trades([
        {"at": "2026-08-02T00:00:00Z", "trader": "owner", "anonymous": False,
         "ticker": "ORBIT", "side": "buy", "tokenAmount": 10, "elixAmount": 100, "price": 10},
    ])
    monkeypatch.setattr(
        flaskapp.token_owner,
        "fetch_owner_snapshot",
        lambda ticker: _owner_route_payload(createdAt="2026-08-01T00:00:00Z"),
    )

    body = client.get("/api/token/orbit/owner").get_json()

    assert "cost_basis" not in body
    assert body["pnl_unavailable_reason"] == "predates_collection"


def test_owner_route_replays_full_vest_claim_history_into_cost_basis(client, monkeypatch):
    _login_as_plain(client)
    import app as flaskapp

    _store_trades([
        {"at": "2026-08-01T00:00:00Z", "trader": "other", "anonymous": False,
         "ticker": "OTHER", "side": "buy", "tokenAmount": 1, "elixAmount": 1, "price": 1},
        {"at": "2026-08-03T00:00:00Z", "trader": "owner", "anonymous": False,
         "ticker": "ORBIT", "side": "buy", "tokenAmount": 10, "elixAmount": 100, "price": 10},
    ])
    db.store_token_owner_snapshot(
        "ORBIT", _owner_route_payload(vestClaimed=100.0), "2026-08-02T00:00:00Z"
    )
    db.store_token_owner_snapshot(
        "ORBIT", _owner_route_payload(vestClaimed=150.0), "2026-08-03T00:00:00Z"
    )
    monkeypatch.setattr(
        flaskapp.token_owner,
        "fetch_owner_snapshot",
        lambda ticker: _owner_route_payload(vestClaimed=200.0),
    )

    body = client.get("/api/token/orbit/owner").get_json()
    position = body["cost_basis"]["positions"][0]

    assert body["cost_basis"]["totals"]["trade_count"] == 4
    assert position["quantity"] == 210.0
    assert position["avg_cost"] == pytest.approx(100.0 / 210.0)


def test_owner_route_seeds_first_vest_claim_before_real_sell(client, monkeypatch):
    _login_as_plain(client)
    import app as flaskapp

    _store_trades([
        {"at": "2026-08-01T00:00:00Z", "trader": "other", "anonymous": False,
         "ticker": "OTHER", "side": "buy", "tokenAmount": 1, "elixAmount": 1, "price": 1},
        {"at": "2026-08-03T00:00:00Z", "trader": "owner", "anonymous": False,
         "ticker": "ORBIT", "side": "sell", "tokenAmount": 40, "elixAmount": 200, "price": 5},
    ])
    monkeypatch.setattr(
        flaskapp.token_owner,
        "fetch_owner_snapshot",
        lambda ticker: _owner_route_payload(vestClaimed=100.0, vestStart="2026-08-01T00:00:00Z"),
    )

    body = client.get("/api/token/orbit/owner").get_json()

    assert body["cost_basis"]["positions"][0]["quantity"] == 60.0
    assert body["cost_basis"]["totals"]["realized_pnl"] == 200.0


def test_owner_route_uses_current_renamed_trader_value(client, monkeypatch):
    _login_as_plain(client)
    import app as flaskapp

    _store_trades([
        {"at": "2026-08-03T00:00:00Z", "trader": "oldname", "anonymous": False,
         "ticker": "ORBIT", "side": "buy", "tokenAmount": 10, "elixAmount": 100, "price": 10},
    ])
    _store_trades([
        {"at": "2026-08-03T00:00:00Z", "trader": "newname", "anonymous": False,
         "ticker": "ORBIT", "side": "buy", "tokenAmount": 10, "elixAmount": 100, "price": 10},
    ])
    monkeypatch.setattr(
        flaskapp.token_owner,
        "fetch_owner_snapshot",
        lambda ticker: _owner_route_payload(deployedBy="newname"),
    )

    body = client.get("/api/token/orbit/owner").get_json()

    assert len(body["trades"]) == 1
    assert body["trades"][0]["trader"] == "newname"


def test_owner_route_fetch_failure_is_cached(client, monkeypatch):
    _login_as_plain(client)
    import app as flaskapp

    _store_trades([
        {"at": "2026-08-03T00:00:00Z", "trader": "owner", "anonymous": False,
         "ticker": "ORBIT", "side": "buy", "tokenAmount": 10, "elixAmount": 100, "price": 10},
    ])
    calls = []

    def fail(ticker):
        calls.append(ticker)
        raise RuntimeError("upstream unavailable")

    monkeypatch.setattr(flaskapp.token_owner, "fetch_owner_snapshot", fail)

    first = client.get("/api/token/orbit/owner")
    second = client.get("/api/token/orbit/owner")

    assert first.get_json() == {"available": False, "reason": "fetch_failed"}
    assert second.get_json() == {"available": False, "reason": "fetch_failed"}
    assert calls == ["ORBIT"]


def test_owner_route_rejects_unknown_ticker_without_fetching(client, monkeypatch):
    _login_as_plain(client)
    import app as flaskapp

    calls = []
    monkeypatch.setattr(flaskapp.token_owner, "fetch_owner_snapshot", lambda ticker: calls.append(ticker))

    response = client.get("/api/token/nosuchticker/owner")

    assert response.status_code == 404
    assert response.get_json() == {"available": False, "reason": "unknown_ticker"}
    assert calls == []


def test_owner_snapshot_is_in_public_crypto_exports(client):
    import app as flaskapp

    assert flaskapp.EXPORTABLE_TABLES["token_owner_snapshot"] == "fetched_at"
    assert "token_owner_snapshot" in flaskapp.CRYPTO_EXPORT_TABLES


def test_backfill_elix_price_history_only_fills_gap_before_live_data(tmp_path, monkeypatch):
    import token_owner

    _isolate_db(tmp_path, monkeypatch)
    db.store_chart_point("2026-06-01T00:00:00Z", 1.0)  # existing "live" point

    payload = {
        "points": [
            {"t": "2026-05-01T00:00:00Z", "price": 0.5},  # older -- should backfill
            {"t": "2026-06-01T00:00:00Z", "price": 999.0},  # collides with live point -- skipped
            {"t": "2026-07-01T00:00:00Z", "price": 2.0},  # newer than live -- skipped
        ]
    }
    monkeypatch.setattr(token_owner, "_get_authed", lambda *a, **k: pytest.fail("elix chart is public"))
    monkeypatch.setattr(token_owner, "_get_public", lambda path, **params: payload)

    inserted = token_owner.backfill_elix_price_history()

    assert inserted == 1
    rows = {r["t"]: r["p"] for r in db.chart_points_history()}
    assert rows["2026-05-01T00:00:00Z"] == 0.5
    assert rows["2026-06-01T00:00:00Z"] == 1.0  # untouched by the colliding backfill point
    assert "2026-07-01T00:00:00Z" not in rows


def test_backfill_elix_price_history_fetch_failure_returns_zero(tmp_path, monkeypatch):
    import token_owner

    _isolate_db(tmp_path, monkeypatch)

    def _boom(path, **params):
        raise RuntimeError("upstream down")

    monkeypatch.setattr(token_owner, "_get_authed", lambda *a, **k: pytest.fail("elix chart is public"))
    monkeypatch.setattr(token_owner, "_get_public", _boom)

    assert token_owner.backfill_elix_price_history() == 0


def test_discover_tickers_unions_extra_sorts(monkeypatch):
    import token_owner
    seen = []
    pages = {"trending": ["A", "B"], "new": ["B", "C"], "other": ["Z"]}

    def fake(path, **params):
        seen.append((path, params["sort"], params["limit"]))
        return {"tokens": [{"ticker": t} for t in pages[params["sort"]]]}

    monkeypatch.setattr(token_owner, "_get_authed", fake)
    monkeypatch.setattr(token_owner, "DIRECTORY_EXTRA_SORTS", ("new",))
    assert token_owner.discover_tickers() == ["A", "B", "C"]
    assert [s for _, s, _ in seen] == ["trending", "new"] and {lim for *_, lim in seen} == {100}


def test_discover_tickers_keeps_trending_when_an_extra_sort_fails(monkeypatch):
    import token_owner

    def fake(path, **params):
        if params["sort"] == "new":
            raise RuntimeError("502")
        return {"tokens": [{"ticker": "A"}]}

    monkeypatch.setattr(token_owner, "_get_authed", fake)
    monkeypatch.setattr(token_owner, "DIRECTORY_EXTRA_SORTS", ("new",))
    assert token_owner.discover_tickers() == ["A"]
