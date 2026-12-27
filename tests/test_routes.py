import os
import re

import pytest

import config

FRONTEND_BUILT = os.path.exists(
    os.path.join(os.path.dirname(__file__), "..", "frontend", "dist", "index.html")
)
needs_frontend_build = pytest.mark.skipif(
    not FRONTEND_BUILT,
    reason="frontend/dist not built -- run `npm run build` in frontend/ first",
)


@needs_frontend_build
def test_index_renders(client):
    r = client.get("/")
    assert r.status_code == 200
    assert b"Terminal" in r.data


def test_api_requires_login_for_data_routes(client):
    """The one chokepoint (app.py's _require_login_for_api): every /api/*
    route 401s without a session so a logged-out visitor sees only the
    landing page, never the data behind it."""
    import app as flaskapp

    checked = 0
    for rule in flaskapp.app.url_map.iter_rules():
        if not rule.rule.startswith("/api/") or rule.rule.startswith(("/api/auth/", "/api/public/")):
            continue
        path = re.sub(r"<[^>]+>", "x", re.sub(r"<(int|float):[^>]+>", "1", rule.rule))
        method = next(m for m in ("GET", "POST", "PUT", "PATCH", "DELETE") if m in rule.methods)
        r = client.open(path, method=method)
        assert r.status_code == 401, (method, path)
        assert r.get_json() == {"error": "not_logged_in"}, (method, path)
        checked += 1
    assert checked > 40


def test_auth_routes_stay_open_while_logged_out(client):
    """/api/auth/* is one of two allowlisted prefixes -- the landing page
    needs /api/auth/me (and the login endpoints) to work with no session."""
    r = client.get("/api/auth/me")
    assert r.status_code == 200
    assert r.get_json() == {"logged_in": False}


def test_public_landing_stats_is_open_and_narrow(client):
    """/api/public/* is the second allowlisted prefix. It exists so the
    logged-out landing page never has to reach for /api/status, which
    carries payments-ops fields -- so assert both that this is reachable
    and that it exposes ONLY the curated keys."""
    r = client.get("/api/public/landing-stats")
    assert r.status_code == 200
    body = r.get_json()
    assert set(body) == {"data_since", "snapshots_collected", "top_tokens"}
    assert body["snapshots_collected"] == 0
    assert body["top_tokens"] == []
    # The fields /api/status carries that must never leak through here.
    for leaked in ("latest", "partner_api_configured", "refunds_in_flight", "refunds_failed"):
        assert leaked not in body


def test_public_landing_stats_1d_change_zero_only_when_latest_trade_older_than_24h(client):
    """Landing-only rule: null pct_change_1d becomes 0.0 when the token's
    latest trade is at/before the 24h cutoff (price unchanged); a token
    with no trade at/before the cutoff (younger than 24h) stays null."""
    from datetime import datetime, timedelta, timezone

    import db

    def iso(hours_ago):
        t = datetime.now(timezone.utc) - timedelta(hours=hours_ago)
        return t.isoformat(timespec="milliseconds").replace("+00:00", "Z")

    for ticker in ("OLD", "NEW", "MOVED", "NONE"):
        db.store_token_detail(ticker, iso(0), {"token": {"price": 1.0, "poolElix": 100.0}})
    trades = [("OLD", 48, 1.0), ("NEW", 2, 1.0), ("MOVED", 30, 1.0), ("MOVED", 1, 1.1)]
    with db.get_conn() as conn:
        for ticker, hours_ago, price in trades:
            conn.execute(
                "INSERT INTO dex_feed (at, trader, anonymous, buyback, side, ticker, token_amount, elix_amount, price)"
                " VALUES (?, 't', 0, 0, 'buy', ?, 1, ?, ?)",
                (iso(hours_ago), ticker, price, price),
            )

    body = client.get("/api/public/landing-stats").get_json()
    by_ticker = {t["ticker"]: t["pct_change_1d"] for t in body["top_tokens"]}
    assert by_ticker["OLD"] == 0.0
    assert by_ticker["NEW"] is None
    assert by_ticker["NONE"] is None
    assert by_ticker["MOVED"] == pytest.approx(10.0)
    assert all(set(t) == {"ticker", "price", "pct_change_1d"} for t in body["top_tokens"])


def test_api_data_route_reachable_once_logged_in(client):
    _login_as_plain(client)
    r = client.get("/api/tokens/latest")
    assert r.status_code == 200


def test_status_with_no_data(client):
    _login_as_plain(client)
    r = client.get("/api/status")
    assert r.status_code == 200
    body = r.get_json()
    assert body["snapshots_collected"] == 0
    assert body["latest"] is None


def test_history_price_empty(client):
    _login_as_plain(client)
    r = client.get("/api/history/price")
    assert r.status_code == 200
    assert r.get_json() == []


def test_export_unknown_table_404s(client, monkeypatch):
    _login_as_owner(client, monkeypatch)
    r = client.get("/api/export/not_a_real_table.csv")
    assert r.status_code == 404


def test_export_known_table(client, monkeypatch):
    _login_as_owner(client, monkeypatch)
    r = client.get("/api/export/snapshots.csv")
    assert r.status_code == 200
    assert r.mimetype == "text/csv"


def test_stock_trade_feed_not_exportable(client, monkeypatch):
    """stock_trade_feed is deliberately excluded from EXPORTABLE_TABLES --
    it grows ~345k rows/day and the shared export route has no row cap or
    streaming, so serving its full history would risk OOM-killing the
    app's single worker process. See docs/engineering-notes.md."""
    _login_as_owner(client, monkeypatch)
    r = client.get("/api/export/stock_trade_feed.csv")
    assert r.status_code == 404
    assert r.get_json()["error"] == "unknown_table"


def test_token_universe_is_exportable(client, monkeypatch):
    import db

    _login_as_owner(client, monkeypatch)
    db.store_token_universe_snapshot("ORBIT", {"ticker": "ORBIT", "holderCount": 3}, "2026-09-09T00:00:00Z")

    resp = client.get("/api/export/token_universe.csv")

    assert resp.status_code == 200
    assert b"ORBIT" in resp.data


@needs_frontend_build
def test_token_page_renders(client):
    r = client.get("/token/ORBIT")
    assert r.status_code == 200
    assert b"Terminal" in r.data


@needs_frontend_build
def test_player_page_renders(client):
    r = client.get("/player/owner")
    assert r.status_code == 200
    assert b"Terminal" in r.data


def test_unbuilt_frontend_route_is_graceful(client, monkeypatch):
    """When frontend/dist hasn't been built, the SPA catch-all should degrade
    to a clear message instead of a raw 404/500."""
    import app as flaskapp

    monkeypatch.setattr(flaskapp, "FRONTEND_DIST", "/nonexistent/dist/path")
    r = client.get("/")
    assert r.status_code == 501
    assert b"npm run build" in r.data


def test_unknown_api_path_404s_as_json(client):
    _login_as_plain(client)
    r = client.get("/api/totally-not-a-real-route")
    assert r.status_code == 404
    assert r.get_json() == {"error": "not_found"}


def test_token_full_with_no_data_is_graceful(client):
    _login_as_plain(client)
    r = client.get("/api/token/NOBODYKNOWSME/full")
    assert r.status_code == 200
    body = r.get_json()
    assert body["ticker"] == "NOBODYKNOWSME"
    assert body["recent_trades"] == []
    assert body["latest_detail"] is None
    assert body["stats"]["price_pct_change"] is None
    assert body["stats"]["trade_counts"] == {"buys": 0, "sells": 0, "total": 0}
    assert body["stats"]["top_traders"] == []


def test_player_full_unknown_username_404s(client, monkeypatch):
    _login_as_plain(client)
    import poller

    def _raise(username):
        raise Exception("upstream 404")

    monkeypatch.setattr(poller, "fetch_player_live", _raise)
    r = client.get("/api/player/nobody/full")
    assert r.status_code == 404
    assert r.get_json() == {"error": "player not found"}


def test_player_full_live_snapshot(client, monkeypatch):
    _login_as_plain_pro(client)
    import poller

    payload = {
        "player": {"elixBalance": 500.0},
        "portfolioElix": 650.0,
        "holdings": [
            {"ticker": "ORBIT", "name": "Orbit Coin", "balance": 10.0, "price": 15.0, "valueElix": 150.0}
        ],
        "trades": [
            {
                "at": "2026-01-05T00:00:00Z", "trader": "freshplayer", "anonymous": False, "buyback": False,
                "side": "buy", "ticker": "ORBIT", "tokenAmount": 10.0, "elixAmount": 150.0, "price": 15.0,
            }
        ],
    }
    monkeypatch.setattr(poller, "fetch_player_live", lambda username: payload)
    r = client.get("/api/player/freshplayer/full")
    assert r.status_code == 200
    body = r.get_json()

    assert body["live"] is True
    assert body["current"]["elix_balance"] == 500.0
    assert body["current"]["portfolio_elix"] == 650.0
    assert body["portfolio_history"] == []
    assert body["holdings"][0]["ticker"] == "ORBIT"
    assert body["holdings"][0]["value_elix"] == 150.0
    assert body["recent_dex_trades"][0]["trader"] == "freshplayer"
    assert body["recent_dex_trades"][0]["token_amount"] == 10.0
    assert body["recent_dex_trades"][0]["elix_amount"] == 150.0


def test_player_full_dedupes_overlapping_dex_trades(client, monkeypatch):
    """An unwatched trader can have dex trades already in the DB (observed
    via the global /overview rolling window) that also appear in the live
    upstream payload. The merge must dedup on natural key (at/trader/
    ticker/token_amount/side), not just concatenate. See
    the internal design notes."""
    _login_as_plain_pro(client)
    import db
    import poller

    with db.get_conn() as conn:
        conn.execute(
            "INSERT OR IGNORE INTO dex_feed (at, trader, anonymous, buyback, side, ticker, token_amount, elix_amount, price) "
            "VALUES ('2026-01-05T00:00:00Z', 'overlaptrader', 0, 0, 'buy', 'ORBIT', 10.0, 150.0, 15.0)"
        )

    payload = {
        "player": {"elixBalance": 500.0},
        "portfolioElix": 650.0,
        "holdings": [],
        "trades": [
            {
                # Same natural key as the seeded DB row above -- must dedup to one.
                "at": "2026-01-05T00:00:00Z", "trader": "overlaptrader", "anonymous": False, "buyback": False,
                "side": "buy", "ticker": "ORBIT", "tokenAmount": 10.0, "elixAmount": 150.0, "price": 15.0,
            },
            {
                # Distinct trade -- must be kept.
                "at": "2026-01-05T00:05:00Z", "trader": "overlaptrader", "anonymous": False, "buyback": False,
                "side": "sell", "ticker": "ORBIT", "tokenAmount": 5.0, "elixAmount": 80.0, "price": 16.0,
            },
        ],
    }
    monkeypatch.setattr(poller, "fetch_player_live", lambda username: payload)
    r = client.get("/api/player/overlaptrader/full")
    assert r.status_code == 200
    body = r.get_json()

    assert body["live"] is True
    assert len(body["recent_dex_trades"]) == 2
    at_values = sorted(t["at"] for t in body["recent_dex_trades"])
    assert at_values == ["2026-01-05T00:00:00Z", "2026-01-05T00:05:00Z"]


def _seed_token_full_scenario():
    import db

    with db.get_conn() as conn:
        for i, price in enumerate([10.0, 12.0, 15.0]):
            conn.execute(
                "INSERT OR IGNORE INTO top_tokens (snapshot_at, ticker, name, price, liquidity_elix, volume_elix, holders) "
                "VALUES (?, 'ORBIT', 'Orbit Coin', ?, 500, 100, 20)",
                (f"2026-01-0{i+1}T00:00:00Z", price),
            )
        conn.execute(
            "INSERT OR IGNORE INTO token_detail (ticker, fetched_at, price, pool_elix, supply, burned, cloak, status, "
            "created_at, lock, locked_until, withdrawable_elix, secured_elix) VALUES "
            "('ORBIT', '2026-01-03T00:00:00Z', 15.0, 500.0, 1000.0, 10.0, 0, 'live', '2026-01-01T00:00:00Z', 'permanent', NULL, 5.0, 3.0)"
        )
        # token_price_history() now sources price history from dex_feed
        # trades (real trade timestamps), not token_detail poll snapshots
        # -- see db.token_price_history()'s docstring -- so these two
        # trades' prices (10.0 -> 15.0) are what price_pct_change below is
        # actually computed from.
        conn.execute(
            "INSERT OR IGNORE INTO dex_feed (at, trader, anonymous, buyback, side, ticker, token_amount, elix_amount, price) "
            "VALUES ('2026-01-03T00:01:00Z', 'owner', 0, 0, 'buy', 'ORBIT', 10.0, 150.0, 10.0)"
        )
        conn.execute(
            "INSERT OR IGNORE INTO dex_feed (at, trader, anonymous, buyback, side, ticker, token_amount, elix_amount, price) "
            "VALUES ('2026-01-03T00:02:00Z', NULL, 1, 0, 'sell', 'ORBIT', 5.0, 70.0, 15.0)"
        )


def test_token_full_computes_stats_from_seeded_data(client):
    _login_as_plain_pro(client)
    _seed_token_full_scenario()
    r = client.get("/api/token/orbit/full")
    assert r.status_code == 200
    body = r.get_json()

    assert body["ticker"] == "ORBIT"
    assert body["price_source"] == "dex_feed"  # seeded dex_feed trades for ORBIT above
    assert body["latest_detail"]["lock"] == "permanent"
    assert body["stats"]["price_pct_change"] == 50.0  # 10 -> 15
    assert body["stats"]["trade_counts"] == {"buys": 1, "sells": 1, "total": 2}
    assert body["stats"]["avg_trade_size_elix"] == 110.0  # (150 + 70) / 2
    traders = {t["trader"]: t for t in body["stats"]["top_traders"]}
    assert traders["owner"]["elix_volume"] == 150.0
    assert traders["anonymous"]["elix_volume"] == 70.0
    assert body["locked"] is False
    assert body["current_price"] == 15.0


def test_token_full_locks_non_pro_to_a_hero_only_teaser(client):
    """A non-Pro viewer gets the hero's current price plus a locked stats
    teaser, but no history/trades/holders -- mirrors player_full's
    _free_player_view gate (see app.py's _free_token_view)."""
    _login_as_plain(client)
    _seed_token_full_scenario()
    r = client.get("/api/token/orbit/full")
    assert r.status_code == 200
    body = r.get_json()

    assert body["locked"] is True
    assert body["current_price"] == 15.0
    assert body["stats"]["price_pct_change"] == 50.0
    assert body["partner_price_history"] == []
    assert body["leaderboard_history"] == []
    assert body["latest_detail"] is None
    assert body["recent_trades"] == []
    assert body["holders"] == []
    assert body["stats"]["top_traders"] == []
    assert body["stats"]["trade_stats_by_window"] == {}


def _seed_token_holders_scenario():
    import db

    with db.get_conn() as conn:
        conn.execute(
            "INSERT OR IGNORE INTO token_detail (ticker, fetched_at, price, pool_elix, supply, burned, cloak, status, "
            "created_at, lock, locked_until, withdrawable_elix, secured_elix) VALUES "
            "('ORBIT', '2026-01-03T00:00:00Z', 15.0, 500.0, 1000.0, 200.0, 0, 'live', '2026-01-01T00:00:00Z', 'permanent', NULL, 5.0, 3.0)"
        )
        # latest_ticker_holders() resolves each candidate's *latest overall*
        # player_holdings snapshot, then keeps that fetched_at's row for this
        # ticker -- player_snapshots is deliberately not involved.
        conn.execute(
            "INSERT OR IGNORE INTO player_holdings (username, fetched_at, ticker, name, balance, price, value_elix) "
            "VALUES ('whale', '2026-01-03T00:00:00Z', 'ORBIT', 'Orbit Coin', 400.0, 15.0, 6000.0)"
        )
        conn.execute(
            "INSERT OR IGNORE INTO player_holdings (username, fetched_at, ticker, name, balance, price, value_elix) "
            "VALUES ('minnow', '2026-01-03T00:00:00Z', 'ORBIT', 'Orbit Coin', 40.0, 15.0, 600.0)"
        )
        # soldout held ORBIT at an earlier fetched_at, but their latest
        # overall snapshot (a later fetched_at, holding a different ticker)
        # has no ORBIT row -- must NOT appear in the holders list.
        conn.execute(
            "INSERT OR IGNORE INTO player_holdings (username, fetched_at, ticker, name, balance, price, value_elix) "
            "VALUES ('soldout', '2026-01-01T00:00:00Z', 'ORBIT', 'Orbit Coin', 50.0, 15.0, 750.0)"
        )
        conn.execute(
            "INSERT OR IGNORE INTO player_holdings (username, fetched_at, ticker, name, balance, price, value_elix) "
            "VALUES ('soldout', '2026-01-03T00:00:00Z', 'OTHER', 'Other Coin', 1.0, 1.0, 1.0)"
        )


def test_token_full_includes_holders_with_pct_supply(client):
    _login_as_plain_pro(client)
    _seed_token_holders_scenario()
    r = client.get("/api/token/orbit/full")
    assert r.status_code == 200
    body = r.get_json()

    assert {h["username"] for h in body["holders"]} == {"whale", "minnow"}

    by_user = {h["username"]: h for h in body["holders"]}
    # circulating = supply(1000) - burned(200) = 800
    assert by_user["whale"]["balance"] == 400.0
    assert by_user["whale"]["pct_supply"] == 50.0
    assert by_user["minnow"]["pct_supply"] == 5.0

    assert [h["username"] for h in body["holders"]] == ["whale", "minnow"]  # sorted by balance desc


def test_token_full_holders_pct_supply_null_without_supply_data(client):
    _login_as_plain_pro(client)
    import db

    with db.get_conn() as conn:
        conn.execute(
            "INSERT OR IGNORE INTO player_holdings (username, fetched_at, ticker, name, balance, price, value_elix) "
            "VALUES ('whale', '2026-01-03T00:00:00Z', 'NOSUP', 'No Supply Coin', 10.0, 1.0, 10.0)"
        )
    r = client.get("/api/token/nosup/full")
    body = r.get_json()
    assert body["holders"][0]["pct_supply"] is None


def test_token_full_holders_exclude_players_who_sold_out(client):
    """End-to-end version of the db-level sell-out cases: a player who sells
    a ticker (partially liquidating, or fully) must drop off that ticker's
    holders list, while a holder whose portfolio simply didn't change between
    polls must stay on it."""
    _login_as_plain_pro(client)
    import db

    def payload(holdings, elix_balance=100.0):
        return {
            "player": {"elixBalance": elix_balance},
            "portfolioElix": 500.0,
            "holdings": holdings,
            "trades": [],
        }

    orbit = {"ticker": "ORBIT", "name": "Orbit Coin", "balance": 40.0, "price": 15.0, "valueElix": 600.0}
    other = {"ticker": "OTHER", "name": "Other Coin", "balance": 1.0, "price": 1.0, "valueElix": 1.0}

    # holder's ORBIT position never changes, but their elix balance does --
    # so player_holdings is deduped while player_snapshots keeps growing.
    db.store_player("holder", "2026-01-03T00:00:00Z", payload([orbit], elix_balance=100.0))
    db.store_player("holder", "2026-01-03T00:05:00Z", payload([orbit], elix_balance=250.0))
    # soldout keeps OTHER but dumps all of their ORBIT.
    db.store_player("soldout", "2026-01-03T00:00:00Z", payload([orbit, other]))
    db.store_player("soldout", "2026-01-03T00:05:00Z", payload([other]))
    # gone liquidates entirely.
    db.store_player("gone", "2026-01-03T00:00:00Z", payload([orbit]))
    db.store_player("gone", "2026-01-03T00:05:00Z", payload([]))

    body = client.get("/api/token/orbit/full").get_json()

    assert [h["username"] for h in body["holders"]] == ["holder"]
    assert body["holders"][0]["balance"] == 40.0

    # ...and the seller's own Player Detail holdings show no zero-balance row.
    seller = client.get("/api/player/soldout/full").get_json()
    assert {h["ticker"] for h in seller["holdings"]} == {"OTHER"}


def _seed_player_full_scenario():
    import db

    with db.get_conn() as conn:
        for i, portfolio in enumerate([1000.0, 1200.0]):
            conn.execute(
                "INSERT OR IGNORE INTO player_snapshots (username, fetched_at, elix_balance, portfolio_elix) "
                "VALUES ('owner', ?, 500.0, ?)",
                (f"2026-01-0{i+1}T00:00:00Z", portfolio),
            )
        conn.execute(
            "INSERT OR IGNORE INTO player_holdings (username, fetched_at, ticker, name, balance, price, value_elix) "
            "VALUES ('owner', '2026-01-02T00:00:00Z', 'ORBIT', 'Orbit Coin', 10.0, 15.0, 150.0)"
        )
        conn.execute(
            "INSERT OR IGNORE INTO dex_feed (at, trader, anonymous, buyback, side, ticker, token_amount, elix_amount, price) "
            "VALUES ('2026-01-02T00:01:00Z', 'owner', 0, 0, 'buy', 'ORBIT', 10.0, 150.0, 15.0)"
        )
        conn.execute(
            "INSERT OR IGNORE INTO elix_feed (at, trader, side, elix, cash) "
            "VALUES ('2026-01-02T00:02:00Z', 'owner', 'buy', 200.0, 1000.0)"
        )
        conn.execute(
            "INSERT OR IGNORE INTO elix_feed (at, trader, side, elix, cash) "
            "VALUES ('2026-01-02T00:03:00Z', 'owner', 'sell', 50.0, 250.0)"
        )


def test_player_full_computes_stats_from_seeded_data(client):
    _login_as_plain_pro(client)
    _seed_player_full_scenario()
    r = client.get("/api/player/owner/full")
    assert r.status_code == 200
    body = r.get_json()

    assert body["username"] == "owner"
    assert body["holdings"][0]["ticker"] == "ORBIT"
    assert body["stats"]["portfolio_pct_change"] == 20.0  # 1000 -> 1200
    assert body["stats"]["trade_counts"] == {"dex": 1, "elix": 2}
    assert body["stats"]["elix_in"] == 200.0
    assert body["stats"]["elix_out"] == 50.0
    assert body["stats"]["net_elix_flow"] == 150.0
    assert body["stats"]["favorite_tokens"][0]["ticker"] == "ORBIT"
    assert body["live"] is False
    assert body["current"] == {"elix_balance": 500.0, "portfolio_elix": 1200.0, "fetched_at": "2026-01-02T00:00:00Z"}


def _seed_feed_rows():
    import db

    with db.get_conn() as conn:
        conn.execute(
            "INSERT INTO dex_feed (at, trader, anonymous, buyback, side, ticker, token_amount, elix_amount, price) "
            "VALUES ('2026-01-01T00:00:00Z', 'owner', 0, 0, 'buy', 'ORBIT', 10.0, 100.0, 10.0)"
        )
        conn.execute(
            "INSERT INTO elix_feed (at, trader, side, elix, cash) "
            "VALUES ('2026-01-01T00:01:00Z', 'ari', 'sell', 50.0, 500.0)"
        )


def test_feed_route_merges_newest_first(client):
    _login_as_plain_pro(client)
    _seed_feed_rows()
    r = client.get("/api/feed")
    assert r.status_code == 200
    body = r.get_json()
    assert body["total"] == 2
    assert body["page"] == 1
    assert body["limit"] == 50
    assert body["locked"] is False
    assert [row["kind"] for row in body["rows"]] == ["elix", "dex"]


def test_feed_route_locks_non_pro_to_a_short_preview(client):
    """A non-Pro viewer gets at most FREE_FEED_PREVIEW_ROWS rows, page 1,
    regardless of the page/limit they ask for -- the rest is a Pro teaser."""
    import app as app_module

    _login_as_plain(client)
    _seed_feed_rows()
    r = client.get("/api/feed?page=3&limit=500")
    assert r.status_code == 200
    body = r.get_json()
    assert body["locked"] is True
    assert body["page"] == 1
    assert body["limit"] == app_module.FREE_FEED_PREVIEW_ROWS
    assert len(body["rows"]) <= app_module.FREE_FEED_PREVIEW_ROWS
    assert body["total"] == 2  # real total still reported, for the "of N" tease


def test_feed_route_filters_by_ticker_elix(client):
    _login_as_plain(client)
    _seed_feed_rows()
    r = client.get("/api/feed?ticker=ELIX")
    assert r.status_code == 200
    body = r.get_json()
    assert body["total"] == 1
    assert body["rows"][0]["kind"] == "elix"


def test_feed_route_filters_by_trader(client):
    _login_as_plain(client)
    _seed_feed_rows()
    r = client.get("/api/feed?trader=owner")
    assert r.status_code == 200
    body = r.get_json()
    assert body["total"] == 1
    assert body["rows"][0]["kind"] == "dex"


def test_feed_route_filters_by_since_until(client):
    _login_as_plain(client)
    _seed_feed_rows()
    r = client.get("/api/feed?since=2026-01-01T00%3A01%3A00Z&until=2026-01-01T00%3A02%3A00Z")
    assert r.status_code == 200
    body = r.get_json()
    assert body["total"] == 1
    assert body["rows"][0]["kind"] == "elix"


def test_feed_route_fills_owner_name_for_anonymous_buybacks(client):
    _login_as_plain(client)
    import db

    with db.get_conn() as conn:
        # Every real buyback row observed in production carries this exact
        # shape: trader is the NULL->'anonymous' sentinel (not upstream's
        # separate `anonymous` flag, which stays 0 here).
        conn.execute(
            "INSERT INTO dex_feed (at, trader, anonymous, buyback, side, ticker, token_amount, elix_amount, price) "
            "VALUES ('2026-01-01T00:00:00Z', 'anonymous', 0, 1, 'buy', 'ORBIT', 10.0, 100.0, 10.0)"
        )
        conn.execute(
            "INSERT INTO token_owner_snapshot (ticker, fetched_at, deployed_by) VALUES ('ORBIT', '2026-01-01T00:00:00Z', 'owner')"
        )

    for path in ("/api/feed", "/api/feed/dex"):
        r = client.get(path)
        assert r.status_code == 200
        row = r.get_json()["rows"][0] if path == "/api/feed" else r.get_json()[0]
        assert row["trader"] == "owner"
        assert row["anonymous"] == 0


def test_feed_route_limit_is_capped(client):
    _login_as_plain_pro(client)
    _seed_feed_rows()
    r = client.get("/api/feed?limit=99999")
    assert r.status_code == 200
    assert r.get_json()["limit"] == 500


def test_feed_route_huge_page_does_not_500(client):
    _login_as_plain(client)
    r = client.get("/api/feed?page=99999999999999999999")
    assert r.status_code == 200


def test_market_heatmap_empty(client):
    _login_as_plain(client)
    r = client.get("/api/market/heatmap")
    assert r.status_code == 200
    assert r.get_json()["tokens"] == []


def _seed_market_heatmap_scenario():
    import db
    from datetime import datetime, timedelta, timezone

    now = datetime.now(timezone.utc)

    def iso(hours_ago):
        return (now - timedelta(hours=hours_ago)).isoformat(timespec="milliseconds").replace("+00:00", "Z")

    with db.get_conn() as conn:
        conn.execute(
            "INSERT INTO token_detail (ticker, fetched_at, price, pool_elix) VALUES ('ORBIT', ?, 30.0, 1000.0)",
            (iso(0),),
        )
        conn.execute(
            "INSERT INTO dex_feed (at, trader, anonymous, buyback, side, ticker, token_amount, elix_amount, price) "
            "VALUES (?, 'a', 0, 0, 'buy', 'ORBIT', 1.0, 10.0, 10.0)", (iso(30),),
        )
        conn.execute(
            "INSERT INTO dex_feed (at, trader, anonymous, buyback, side, ticker, token_amount, elix_amount, price) "
            "VALUES (?, 'a', 0, 0, 'buy', 'ORBIT', 1.0, 30.0, 30.0)", (iso(0),),
        )


def test_market_heatmap_route_returns_seeded_data(client):
    _login_as_plain(client)
    _seed_market_heatmap_scenario()
    r = client.get("/api/market/heatmap")
    assert r.status_code == 200
    body = r.get_json()["tokens"]
    assert len(body) == 1
    assert body[0]["ticker"] == "ORBIT"
    assert body[0]["pct_change_1d"] == 200.0
    assert body[0]["pct_change_7d"] is None
    assert body[0]["pct_change_all"] == 200.0


def test_market_heatmap_route_wraps_tokens_and_breadth(client):
    import db

    _login_as_plain(client)
    db.store_token_detail("AAA", "2026-09-09T00:00:00Z", {"token": {"price": 1.0, "poolElix": 100.0}})

    resp = client.get("/api/market/heatmap")

    assert resp.status_code == 200
    body = resp.get_json()
    assert isinstance(body["tokens"], list)
    assert "breadth" in body
    assert set(body["breadth"]) == {"advancers_1d", "decliners_1d", "unchanged_1d",
                                    "median_move_1d", "total"}


def test_market_heatmap_route_computes_heatmap_once(client, monkeypatch):
    """The route serves the cached token list AND passes it to
    obsidian_market_breadth() -- so a single request must run the expensive
    market_heatmap() exactly once, not a second uncached time for breadth."""
    import app as flaskapp
    import db

    _login_as_plain(client)
    flaskapp._heatmap_cache.reset()

    real = db.market_heatmap
    calls = []

    def counting():
        calls.append(1)
        return real()

    monkeypatch.setattr(flaskapp, "market_heatmap", counting)
    monkeypatch.setattr(db, "market_heatmap", counting)

    assert client.get("/api/market/heatmap").status_code == 200
    assert len(calls) == 1


def test_meta_no_data(client):
    _login_as_plain(client)
    r = client.get("/api/meta")
    assert r.status_code == 200
    assert r.get_json() == {"data_since": None}


def test_meta_returns_earliest_snapshot(client):
    _login_as_plain(client)
    import db

    with db.get_conn() as conn:
        conn.execute(
            "INSERT INTO snapshots (at, fetched_at) VALUES ('2026-07-22T00:00:00.000Z', '2026-07-22T00:00:00.000Z')"
        )
        conn.execute(
            "INSERT INTO snapshots (at, fetched_at) VALUES ('2026-07-21T10:49:06.872Z', '2026-07-21T10:49:06.872Z')"
        )

    r = client.get("/api/meta")
    assert r.get_json() == {"data_since": "2026-07-21T10:49:06.872Z"}


def test_feed_creations_empty(client):
    _login_as_plain(client)
    r = client.get("/api/feed/creations")
    assert r.status_code == 200
    assert r.get_json() == []


def test_feed_creations_returns_events(client):
    _login_as_plain(client)
    import db

    db.record_token_creation_if_new("NEWCOIN", "2026-07-16T00:18:31.654Z", "2026-07-26T12:00:00Z")

    r = client.get("/api/feed/creations")
    body = r.get_json()
    assert len(body) == 1
    assert body[0]["ticker"] == "NEWCOIN"


def test_feed_page_includes_creation_events(client):
    _login_as_plain(client)
    import db

    db.record_token_creation_if_new("NEWCOIN", "2026-07-16T00:18:31.654Z", "2026-07-26T12:00:00Z")

    r = client.get("/api/feed")
    body = r.get_json()
    kinds = {row["kind"] for row in body["rows"]}
    assert "creation" in kinds

    # Guards against silent column-order corruption in feed_page()'s union:
    # the /api/feed union's correctness depends entirely on positional
    # column alignment across the dex/elix/creation SELECTs in db.py -- if
    # a future edit reorders one SELECT's columns, SQLite raises nothing
    # and values silently land under the wrong JSON keys. Assert the FULL
    # shape of the creation row, not just that "creation" appears.
    creation_row = next(row for row in body["rows"] if row["kind"] == "creation")
    assert creation_row["at"] == "2026-07-16T00:18:31.654Z"
    assert creation_row["trader"] is None
    assert creation_row["side"] is None
    assert creation_row["anonymous"] == 0
    assert creation_row["buyback"] == 0


def test_feed_page_trader_filter_excludes_creation_events(client):
    _login_as_plain(client)
    import db

    db.record_token_creation_if_new("NEWCOIN", "2026-07-16T00:18:31.654Z", "2026-07-26T12:00:00Z")

    r = client.get("/api/feed?trader=owner")
    body = r.get_json()
    assert body["rows"] == []


def test_feed_page_ticker_filter_matches_creation_events(client):
    _login_as_plain(client)
    import db

    db.record_token_creation_if_new("NEWCOIN", "2026-07-16T00:18:31.654Z", "2026-07-26T12:00:00Z")
    db.record_token_creation_if_new("OTHERCOIN", "2026-07-17T00:00:00.000Z", "2026-07-26T12:00:00Z")

    r = client.get("/api/feed?ticker=NEWCOIN")
    body = r.get_json()
    assert len(body["rows"]) == 1
    assert body["rows"][0]["ticker"] == "NEWCOIN"


def test_feed_page_elix_ticker_filter_excludes_creation_events(client):
    _login_as_plain(client)
    import db

    db.record_token_creation_if_new("NEWCOIN", "2026-07-16T00:18:31.654Z", "2026-07-26T12:00:00Z")

    r = client.get("/api/feed?ticker=ELIX")
    body = r.get_json()
    assert body["rows"] == []


def _login_as_plain(client, playfab_id="plain-player"):
    """Test helper: a non-owner, non-admin logged-in session + its cookie.
    Every /api/* route except /api/auth/* now 401s without one (app.py's
    _require_login_for_api), so data-route tests that don't specifically
    need owner access take this instead of _login_as_owner."""
    import auth
    import db

    future = "2099-01-01T00:00:00.000Z"
    db.create_session("test-plain-session", playfab_id, False, auth._now_iso(), future)
    client.set_cookie(auth.SESSION_COOKIE, "test-plain-session")


def _login_as_plain_pro(client, playfab_id="plain-player"):
    """Test helper: a non-owner, non-admin logged-in session with an active
    Pro subscription, for routes gated by auth.require_stock_access /
    require_gem_access (which now require real Pro-or-comp-grant access,
    not just any login)."""
    import auth
    import db

    _login_as_plain(client, playfab_id)
    db.extend_pro_subscription(playfab_id, 30, auth._now_iso())


def _login_as_owner(client, monkeypatch, playfab_id="player-42"):
    """Test helper: bypass the real upstream round-trip and directly create an
    owner session + its cookie, the way a real confirmed login would."""
    import auth
    import config
    import db

    monkeypatch.setattr(config, "OWNER_PLAYFAB_ID", playfab_id)
    future = "2099-01-01T00:00:00.000Z"
    db.create_session("test-owner-session", playfab_id, True, auth._now_iso(), future)
    client.set_cookie(auth.SESSION_COOKIE, "test-owner-session")


def test_auth_me_logged_out(client):
    r = client.get("/api/auth/me")
    assert r.status_code == 200
    assert r.get_json() == {"logged_in": False}


def test_auth_me_logged_in(client, monkeypatch):
    _login_as_owner(client, monkeypatch, playfab_id="player-42")
    r = client.get("/api/auth/me")
    assert r.status_code == 200
    assert r.get_json() == {
        "logged_in": True, "is_owner": True, "is_admin": True,
        "is_pro": True, "pro_expires_at": None,
        "has_secret_access": True,
        "has_stock_access": True, "has_gem_access": True,
        "playfab_id": "player-42", "display_name": None,
        "viewing_as_demo": False, "can_demo_view": True,
    }


def test_auth_me_reports_free_tier_for_plain_session(client):
    _login_as_plain(client)
    body = client.get("/api/auth/me").get_json()
    assert body["is_pro"] is False
    assert body["pro_expires_at"] is None
    assert body["has_stock_access"] is False
    assert body["has_gem_access"] is False


def test_auth_me_reports_pro_after_subscription(client, monkeypatch):
    import auth, db
    _login_as_plain(client)
    monkeypatch.setattr(auth, "_now_iso", lambda: "2026-01-01T00:00:00.000Z")
    db.extend_pro_subscription("plain-player", 30, "2026-01-01T00:00:00.000Z")
    body = client.get("/api/auth/me").get_json()
    assert body["is_pro"] is True
    assert body["pro_expires_at"] == "2026-01-31T00:00:00.000Z"
    # Pro no longer implies Stocks/Gems -- those are owner-grant-only now.
    assert body["has_stock_access"] is False and body["has_gem_access"] is False


def test_stock_and_gem_endpoints_require_a_market_grant(client):
    _login_as_plain_pro(client)  # even an active Pro sub is not enough
    for path in ("/api/admin/stocks/index", "/api/admin/gems"):
        r = client.get(path)
        assert r.status_code == 403, path
        assert r.get_json() == {"error": "pro_required"}, path


def test_stock_endpoint_ok_for_owner_and_for_granted_user(client, monkeypatch):
    import auth, db
    # owner
    _login_as_owner(client, monkeypatch)
    assert client.get("/api/admin/stocks/index").status_code == 200
    # plain session + explicit stock grant
    _login_as_plain(client)
    db.grant_stock_access("plain-player", "granter", auth._now_iso())
    assert client.get("/api/admin/stocks/index").status_code == 200


def test_csv_export_requires_pro(client, monkeypatch):
    _login_as_plain(client)
    assert client.get("/api/export/snapshots.csv").status_code == 403
    import auth, db
    monkeypatch.setattr(auth, "_now_iso", lambda: "2026-01-01T00:00:00.000Z")
    db.extend_pro_subscription("plain-player", 1, "2026-01-01T00:00:00.000Z")
    r = client.get("/api/export/snapshots.csv")
    assert r.status_code == 200 and r.mimetype == "text/csv"


def test_auth_login_start_success(client, monkeypatch):
    import auth

    monkeypatch.setattr(
        auth, "start_login",
        lambda client_ip: {
            "qr_svg_data_uri": "data:image/svg+xml;base64,Zm9v",
            "deep_link": "game://confirm?tx=req-1",
            "expires_at": "2026-07-27T00:05:00Z",
            "nonce": "nonce-1",
        },
    )
    r = client.post("/api/auth/login/start")
    assert r.status_code == 200
    body = r.get_json()
    assert body["deep_link"] == "game://confirm?tx=req-1"
    assert "nonce" not in body  # internal-only, must not leak to the client
    assert f"{auth.PRELOGIN_COOKIE}=nonce-1" in r.headers.get("Set-Cookie", "")


def test_auth_login_start_rate_limited(client, monkeypatch):
    import auth

    def _raise(client_ip):
        raise auth.RateLimited()

    monkeypatch.setattr(auth, "start_login", _raise)
    r = client.post("/api/auth/login/start")
    assert r.status_code == 429
    assert r.get_json() == {"error": "rate_limited"}


def test_auth_login_start_upstream_unavailable(client, monkeypatch):
    import auth

    def _raise(client_ip):
        raise auth.UpstreamUnavailable()

    monkeypatch.setattr(auth, "start_login", _raise)
    r = client.post("/api/auth/login/start")
    assert r.status_code == 502
    assert r.get_json() == {"error": "upstream_unavailable"}


def test_auth_login_status_sets_session_cookie_on_confirm(client, monkeypatch):
    import auth

    monkeypatch.setattr(
        auth, "check_login_status",
        lambda nonce: {"status": "confirmed", "is_owner": True, "_session_id": "sess-abc"},
    )
    client.set_cookie(auth.PRELOGIN_COOKIE, "nonce-1")
    r = client.get("/api/auth/login/status")
    assert r.status_code == 200
    body = r.get_json()
    assert body == {"status": "confirmed", "is_owner": True}  # _session_id stripped
    assert f"{auth.SESSION_COOKIE}=sess-abc" in r.headers.get("Set-Cookie", "")


def test_auth_login_status_pending_sets_no_cookie(client, monkeypatch):
    import auth

    monkeypatch.setattr(auth, "check_login_status", lambda nonce: {"status": "pending", "is_owner": False})
    r = client.get("/api/auth/login/status")
    assert r.status_code == 200
    assert r.get_json() == {"status": "pending", "is_owner": False}
    assert auth.SESSION_COOKIE not in r.headers.get("Set-Cookie", "")


def test_admin_login_success_sets_session_cookie(client, monkeypatch):
    import auth

    monkeypatch.setattr(auth, "admin_login", lambda client_ip, password, code: "sess-admin-1")

    r = client.post("/api/auth/admin-login", json={"password": "x", "code": "123456"})

    assert r.status_code == 200
    assert r.get_json() == {"logged_in": True, "is_owner": True}
    assert f"{auth.SESSION_COOKIE}=sess-admin-1" in r.headers.get("Set-Cookie", "")


def test_admin_login_end_to_end_grants_owner_access(client, monkeypatch):
    import auth
    import config
    import pyotp

    auth._admin_login_limiter._log.clear()
    secret = pyotp.random_base32()
    monkeypatch.setattr(config, "ADMIN_TOTP_SECRET", secret)
    from werkzeug.security import generate_password_hash
    monkeypatch.setattr(config, "ADMIN_PASSWORD_HASH", generate_password_hash("pw-for-test"))

    r = client.post("/api/auth/admin-login", json={"password": "pw-for-test", "code": pyotp.TOTP(secret).now()})
    assert r.status_code == 200

    # The cookie the route set must actually satisfy require_owner on a real gated route.
    assert client.get("/api/admin/tracking").status_code == 200
    assert client.get("/api/auth/me").get_json()["is_owner"] is True


def test_admin_login_invalid_code_returns_401(client, monkeypatch):
    import auth

    monkeypatch.setattr(auth, "admin_login", lambda client_ip, password, code: None)

    r = client.post("/api/auth/admin-login", json={"password": "x", "code": "000000"})

    assert r.status_code == 401
    assert r.get_json() == {"error": "invalid_credentials"}
    assert auth.SESSION_COOKIE not in r.headers.get("Set-Cookie", "")


def test_admin_login_rate_limited_returns_429(client, monkeypatch):
    import auth

    def _raise(client_ip, password, code):
        raise auth.RateLimited()

    monkeypatch.setattr(auth, "admin_login", _raise)

    r = client.post("/api/auth/admin-login", json={"password": "x", "code": "123456"})

    assert r.status_code == 429
    assert r.get_json() == {"error": "rate_limited"}


def test_admin_login_missing_code_returns_400(client):
    r = client.post("/api/auth/admin-login", json={})

    assert r.status_code == 400
    assert r.get_json() == {"error": "missing_credentials"}


def test_admin_login_code_without_password_returns_400(client):
    r = client.post("/api/auth/admin-login", json={"code": "123456"})

    assert r.status_code == 400
    assert r.get_json() == {"error": "missing_credentials"}


def test_auth_logout_clears_session(client, monkeypatch):
    _login_as_owner(client, monkeypatch)
    r = client.post("/api/auth/logout")
    assert r.status_code == 200
    assert r.get_json() == {"ok": True}

    r = client.get("/api/auth/me")
    assert r.get_json() == {"logged_in": False}


def test_auth_me_includes_display_name_when_set(client, monkeypatch):
    import auth
    import db

    db.create_session("test-sess", "player-1", False, auth._now_iso(), "2099-01-01T00:00:00.000Z")
    db.claim_display_name("player-1", "Owner", auth._now_iso(), "2000-01-01T00:00:00.000Z")
    client.set_cookie(auth.SESSION_COOKIE, "test-sess")

    r = client.get("/api/auth/me")
    body = r.get_json()
    assert body["display_name"] == "Owner"


def test_auth_me_display_name_null_when_unset(client, monkeypatch):
    import auth
    import db

    db.create_session("test-sess", "player-1", False, auth._now_iso(), "2099-01-01T00:00:00.000Z")
    client.set_cookie(auth.SESSION_COOKIE, "test-sess")

    r = client.get("/api/auth/me")
    assert r.get_json()["display_name"] is None


def test_set_display_name_requires_login(client):
    r = client.post("/api/auth/display-name", json={"name": "Owner"})
    assert r.status_code == 401


def test_set_display_name_success(client, monkeypatch):
    import auth
    import db

    db.create_session("test-sess", "player-1", False, auth._now_iso(), "2099-01-01T00:00:00.000Z")
    client.set_cookie(auth.SESSION_COOKIE, "test-sess")

    r = client.post("/api/auth/display-name", json={"name": "Owner"})
    assert r.status_code == 200
    assert r.get_json() == {"display_name": "Owner"}


def test_set_display_name_invalid_returns_400(client, monkeypatch):
    import auth
    import db

    db.create_session("test-sess", "player-1", False, auth._now_iso(), "2099-01-01T00:00:00.000Z")
    client.set_cookie(auth.SESSION_COOKIE, "test-sess")

    r = client.post("/api/auth/display-name", json={"name": "   "})
    assert r.status_code == 400
    assert r.get_json() == {"error": "invalid_name"}


def test_set_display_name_taken_returns_409(client, monkeypatch):
    import auth
    import db

    db.create_session("sess-a", "player-a", False, auth._now_iso(), "2099-01-01T00:00:00.000Z")
    db.create_session("sess-b", "player-b", False, auth._now_iso(), "2099-01-01T00:00:00.000Z")
    db.claim_display_name("player-a", "Owner", auth._now_iso(), "2000-01-01T00:00:00.000Z")
    client.set_cookie(auth.SESSION_COOKIE, "sess-b")

    r = client.post("/api/auth/display-name", json={"name": "owner"})
    assert r.status_code == 409
    assert r.get_json() == {"error": "name_taken"}


def test_set_display_name_rate_limited_returns_429(client, monkeypatch):
    import auth
    import db

    db.create_session("test-sess", "player-1", False, auth._now_iso(), "2099-01-01T00:00:00.000Z")
    client.set_cookie(auth.SESSION_COOKIE, "test-sess")
    client.post("/api/auth/display-name", json={"name": "Owner"})

    r = client.post("/api/auth/display-name", json={"name": "SomethingElse"})
    assert r.status_code == 429
    body = r.get_json()
    assert body["error"] == "rate_limited"
    assert "next_allowed_at" in body


def test_get_settings_requires_login(client):
    r = client.get("/api/settings")
    assert r.status_code == 401


def test_get_settings_defaults_when_unset(client, monkeypatch):
    import auth
    import db
    db.create_session("test-sess", "player-1", False, auth._now_iso(), "2099-01-01T00:00:00.000Z")
    client.set_cookie(auth.SESSION_COOKIE, "test-sess")

    r = client.get("/api/settings")
    assert r.status_code == 200
    assert r.get_json() == {
        "default_mode": None, "default_chart_timeframe": None, "show_event_markers": None,
        "enabled_chart_timeframes": ["1H", "6H", "12H", "1D", "7D", "30D", "ALL"],
    }


def test_post_settings_requires_login(client):
    r = client.post("/api/settings", json={"default_mode": "stocks"})
    assert r.status_code == 401


def test_post_settings_updates_default_mode(client, monkeypatch):
    import auth
    import db
    db.create_session("test-sess", "player-1", False, auth._now_iso(), "2099-01-01T00:00:00.000Z")
    client.set_cookie(auth.SESSION_COOKIE, "test-sess")

    r = client.post("/api/settings", json={"default_mode": "stocks"})
    assert r.status_code == 200
    assert r.get_json() == {
        "default_mode": "stocks", "default_chart_timeframe": None, "show_event_markers": None,
        "enabled_chart_timeframes": ["1H", "6H", "12H", "1D", "7D", "30D", "ALL"],
    }


def test_post_settings_rejects_invalid_default_mode(client, monkeypatch):
    import auth
    import db
    db.create_session("test-sess", "player-1", False, auth._now_iso(), "2099-01-01T00:00:00.000Z")
    client.set_cookie(auth.SESSION_COOKIE, "test-sess")

    r = client.post("/api/settings", json={"default_mode": "admin"})
    assert r.status_code == 400
    assert r.get_json() == {"error": "invalid_default_mode"}


def test_post_settings_rejects_secret_without_secret_access(client, monkeypatch):
    import auth
    import db
    db.create_session("test-sess", "player-1", False, auth._now_iso(), "2099-01-01T00:00:00.000Z")
    client.set_cookie(auth.SESSION_COOKIE, "test-sess")

    r = client.post("/api/settings", json={"default_mode": "secret"})
    assert r.status_code == 403
    assert r.get_json() == {"error": "no_secret_access"}


def test_post_settings_allows_secret_with_secret_access(client, monkeypatch):
    import auth
    import db
    db.create_session("test-sess", "player-1", False, auth._now_iso(), "2099-01-01T00:00:00.000Z")
    db.grant_secret_access("player-1", "owner-id", auth._now_iso())
    client.set_cookie(auth.SESSION_COOKIE, "test-sess")

    r = client.post("/api/settings", json={"default_mode": "secret"})
    assert r.status_code == 200
    assert r.get_json()["default_mode"] == "secret"


def test_post_settings_rejects_invalid_chart_timeframe(client, monkeypatch):
    import auth
    import db
    db.create_session("test-sess", "player-1", False, auth._now_iso(), "2099-01-01T00:00:00.000Z")
    client.set_cookie(auth.SESSION_COOKIE, "test-sess")

    r = client.post("/api/settings", json={"default_chart_timeframe": "3D"})
    assert r.status_code == 400
    assert r.get_json() == {"error": "invalid_default_chart_timeframe"}


def test_post_settings_partial_update_preserves_other_field(client, monkeypatch):
    import auth
    import db
    db.create_session("test-sess", "player-1", False, auth._now_iso(), "2099-01-01T00:00:00.000Z")
    client.set_cookie(auth.SESSION_COOKIE, "test-sess")

    client.post("/api/settings", json={"default_mode": "gems"})
    r = client.post("/api/settings", json={"default_chart_timeframe": "1D"})

    assert r.status_code == 200
    assert r.get_json() == {
        "default_mode": "gems", "default_chart_timeframe": "1D", "show_event_markers": None,
        "enabled_chart_timeframes": ["1H", "6H", "12H", "1D", "7D", "30D", "ALL"],
    }


def test_post_settings_rejects_non_bool_show_event_markers(client, monkeypatch):
    import auth
    import db
    db.create_session("test-sess", "player-1", False, auth._now_iso(), "2099-01-01T00:00:00.000Z")
    client.set_cookie(auth.SESSION_COOKIE, "test-sess")

    r = client.post("/api/settings", json={"show_event_markers": "yes"})
    assert r.status_code == 400
    assert r.get_json() == {"error": "invalid_show_event_markers"}


def test_post_settings_updates_show_event_markers_and_persists(client, monkeypatch):
    import auth
    import db
    db.create_session("test-sess", "player-1", False, auth._now_iso(), "2099-01-01T00:00:00.000Z")
    client.set_cookie(auth.SESSION_COOKIE, "test-sess")

    r = client.post("/api/settings", json={"show_event_markers": True})
    assert r.status_code == 200
    assert r.get_json()["show_event_markers"] is True

    # A later partial update (e.g. changing the timeframe) doesn't reset it.
    client.post("/api/settings", json={"default_chart_timeframe": "1D"})
    r = client.get("/api/settings")
    assert r.get_json()["show_event_markers"] is True

    r = client.post("/api/settings", json={"show_event_markers": False})
    assert r.status_code == 200
    assert r.get_json()["show_event_markers"] is False


def test_post_settings_updates_enabled_chart_timeframes_and_persists(client, monkeypatch):
    import auth
    import db
    db.create_session("test-sess", "player-1", False, auth._now_iso(), "2099-01-01T00:00:00.000Z")
    client.set_cookie(auth.SESSION_COOKIE, "test-sess")

    r = client.post("/api/settings", json={"enabled_chart_timeframes": ["10MIN", "1H", "7D", "1Y"]})
    assert r.status_code == 200
    assert r.get_json()["enabled_chart_timeframes"] == ["10MIN", "1H", "7D", "1Y"]

    # A later partial update of another field doesn't reset it.
    client.post("/api/settings", json={"default_chart_timeframe": "1H"})
    r = client.get("/api/settings")
    assert r.get_json()["enabled_chart_timeframes"] == ["10MIN", "1H", "7D", "1Y"]


def test_post_settings_rejects_empty_enabled_chart_timeframes(client, monkeypatch):
    import auth
    import db
    db.create_session("test-sess", "player-1", False, auth._now_iso(), "2099-01-01T00:00:00.000Z")
    client.set_cookie(auth.SESSION_COOKIE, "test-sess")

    r = client.post("/api/settings", json={"enabled_chart_timeframes": []})
    assert r.status_code == 400
    assert r.get_json() == {"error": "invalid_enabled_chart_timeframes"}


def test_post_settings_rejects_unknown_enabled_chart_timeframe(client, monkeypatch):
    import auth
    import db
    db.create_session("test-sess", "player-1", False, auth._now_iso(), "2099-01-01T00:00:00.000Z")
    client.set_cookie(auth.SESSION_COOKIE, "test-sess")

    r = client.post("/api/settings", json={"enabled_chart_timeframes": ["7D", "3D"]})
    assert r.status_code == 400
    assert r.get_json() == {"error": "invalid_enabled_chart_timeframes"}


def test_post_settings_rejects_non_list_enabled_chart_timeframes(client, monkeypatch):
    import auth
    import db
    db.create_session("test-sess", "player-1", False, auth._now_iso(), "2099-01-01T00:00:00.000Z")
    client.set_cookie(auth.SESSION_COOKIE, "test-sess")

    r = client.post("/api/settings", json={"enabled_chart_timeframes": "7D"})
    assert r.status_code == 400
    assert r.get_json() == {"error": "invalid_enabled_chart_timeframes"}


def test_post_settings_accepts_a_new_default_chart_timeframe_key(client, monkeypatch):
    import auth
    import db
    db.create_session("test-sess", "player-1", False, auth._now_iso(), "2099-01-01T00:00:00.000Z")
    client.set_cookie(auth.SESSION_COOKIE, "test-sess")

    r = client.post("/api/settings", json={"default_chart_timeframe": "3M"})
    assert r.status_code == 200
    assert r.get_json()["default_chart_timeframe"] == "3M"


def test_admin_logins_requires_login(client):
    r = client.get("/api/admin/logins")
    assert r.status_code == 401


def test_admin_logins_requires_owner(client, monkeypatch):
    import auth
    import db

    db.create_session("test-non-owner", "someone-else", False, auth._now_iso(), "2099-01-01T00:00:00.000Z")
    client.set_cookie(auth.SESSION_COOKIE, "test-non-owner")

    r = client.get("/api/admin/logins")
    assert r.status_code == 403


def test_admin_logins_allowed_for_owner(client, monkeypatch):
    import auth
    import db

    _login_as_owner(client, monkeypatch)
    db.record_login_event("player-42", True, "transfer", auth._now_iso())

    r = client.get("/api/admin/logins")
    assert r.status_code == 200
    body = r.get_json()
    assert len(body) == 1
    assert body[0]["playfab_id"] == "player-42"


def test_admin_action_log_requires_login(client):
    r = client.get("/api/admin/action-log")
    assert r.status_code == 401


def test_admin_action_log_requires_owner(client, monkeypatch):
    import auth
    import db

    db.create_session("test-non-owner", "someone-else", False, auth._now_iso(), "2099-01-01T00:00:00.000Z")
    client.set_cookie(auth.SESSION_COOKIE, "test-non-owner")

    r = client.get("/api/admin/action-log")
    assert r.status_code == 403


def test_mutating_api_call_is_recorded_in_action_log(client, monkeypatch):
    _login_as_owner(client, monkeypatch)

    r = client.post("/api/settings", json={"default_chart_timeframe": "3M"})
    assert r.status_code == 200

    log = client.get("/api/admin/action-log").get_json()
    matches = [e for e in log if e["path"] == "/api/settings" and e["method"] == "POST"]
    assert len(matches) == 1
    assert matches[0]["status_code"] == 200


def test_get_api_calls_are_not_recorded_in_action_log(client, monkeypatch):
    _login_as_owner(client, monkeypatch)

    client.get("/api/admin/logins")

    log = client.get("/api/admin/action-log").get_json()
    assert not any(e["path"] == "/api/admin/logins" for e in log)


def test_admin_tracking_requires_login(client):
    r = client.get("/api/admin/tracking")
    assert r.status_code == 401


def test_admin_tracking_requires_owner(client, monkeypatch):
    import auth
    import db

    db.create_session("test-non-owner", "someone-else", False, auth._now_iso(), "2099-01-01T00:00:00.000Z")
    client.set_cookie(auth.SESSION_COOKIE, "test-non-owner")

    r = client.get("/api/admin/tracking")
    assert r.status_code == 403


def test_admin_tracking_empty(client, monkeypatch):
    _login_as_owner(client, monkeypatch)
    r = client.get("/api/admin/tracking")
    assert r.status_code == 200
    assert r.get_json() == {"players": [], "tokens": []}


def test_admin_tracking_returns_every_known_player_and_token_unscoped(client, monkeypatch):
    """Unlike the old /api/watchlist/tokens (deliberately scoped to
    WATCHED_TOKENS), /api/admin/tracking must return the FULL known
    universe for both players and tokens -- that's the whole point of
    the page this backs."""
    import db

    _login_as_owner(client, monkeypatch)

    with db.get_conn() as conn:
        conn.execute(
            "INSERT INTO player_snapshots (username, fetched_at, elix_balance, portfolio_elix) "
            "VALUES ('watchedplayer', '2026-01-01T00:00:00Z', 10.0, 20.0)"
        )
        conn.execute(
            "INSERT INTO player_snapshots (username, fetched_at, elix_balance, portfolio_elix) "
            "VALUES ('sweptonly', '2026-01-01T00:00:00Z', 1.0, 2.0)"
        )
        conn.execute(
            "INSERT INTO token_detail (ticker, fetched_at, price, pool_elix) "
            "VALUES ('ORBIT', '2026-01-01T00:00:00Z', 10.0, 100.0)"
        )
        conn.execute(
            "INSERT INTO token_detail (ticker, fetched_at, price, pool_elix) "
            "VALUES ('SWEPTONLY', '2026-01-01T00:00:00Z', 1.0, 5.0)"
        )

    r = client.get("/api/admin/tracking")
    assert r.status_code == 200
    body = r.get_json()
    assert {p["username"] for p in body["players"]} == {"watchedplayer", "sweptonly"}
    assert {t["ticker"] for t in body["tokens"]} == {"ORBIT", "SWEPTONLY"}


def test_auth_me_reflects_granted_admin(client, monkeypatch):
    import auth
    import db

    db.create_session("test-admin-session", "player-99", False, auth._now_iso(), "2099-01-01T00:00:00.000Z")
    db.grant_admin("player-99", "owner-id", auth._now_iso())
    client.set_cookie(auth.SESSION_COOKIE, "test-admin-session")

    r = client.get("/api/auth/me")
    body = r.get_json()
    assert body["is_owner"] is False
    assert body["is_admin"] is True


def test_admin_tracking_allowed_for_granted_admin(client, monkeypatch):
    import auth
    import db

    db.create_session("test-admin-session", "player-99", False, auth._now_iso(), "2099-01-01T00:00:00.000Z")
    db.grant_admin("player-99", "owner-id", auth._now_iso())
    client.set_cookie(auth.SESSION_COOKIE, "test-admin-session")

    r = client.get("/api/admin/tracking")
    assert r.status_code == 200


def test_admin_tracking_still_rejects_plain_session(client, monkeypatch):
    import auth
    import db

    db.create_session("test-plain", "player-1", False, auth._now_iso(), "2099-01-01T00:00:00.000Z")
    client.set_cookie(auth.SESSION_COOKIE, "test-plain")

    r = client.get("/api/admin/tracking")
    assert r.status_code == 403


def test_admin_stocks_requires_login(client):
    r = client.get("/api/admin/stocks")
    assert r.status_code == 401


def test_admin_stocks_allows_logged_in_user(client, monkeypatch):
    import auth
    import db

    db.create_session("test-plain-stocks", "player-1", False, auth._now_iso(), "2099-01-01T00:00:00.000Z")
    client.set_cookie(auth.SESSION_COOKIE, "test-plain-stocks")
    db.extend_pro_subscription("player-1", 30, auth._now_iso())
    db.grant_stock_access("player-1", "granter", auth._now_iso())
    db.grant_gem_access("player-1", "granter", auth._now_iso())

    r = client.get("/api/admin/stocks")
    assert r.status_code == 200


def test_admin_stocks_empty(client, monkeypatch):
    _login_as_owner(client, monkeypatch)
    r = client.get("/api/admin/stocks")
    assert r.status_code == 200
    assert r.get_json() == []


def test_admin_stocks_returns_latest_snapshot(client, monkeypatch):
    import db

    _login_as_owner(client, monkeypatch)
    with db.get_conn() as conn:
        conn.execute(
            "INSERT INTO stock_prices (symbol, fetched_at, price, sector) "
            "VALUES ('CRPT', '2026-08-06T00:00:00Z', 100.0, 'tech_exchange')"
        )

    r = client.get("/api/admin/stocks")
    assert r.status_code == 200
    body = r.get_json()
    assert len(body) == 1
    assert body[0]["symbol"] == "CRPT"
    assert body[0]["price"] == 100.0


def test_admin_stocks_flags_index_members(client, monkeypatch):
    import db

    _login_as_owner(client, monkeypatch)
    for sym in ("CRPT", "DUST", "ACME"):                      # ACME: a company stock (IPO)
        db.store_stock_price(f"u-{sym}", "2026-12-01T00:00:00+00:00", {"symbol": sym, "price": 1.0})
    with db.get_conn() as conn:
        conn.execute("INSERT INTO stock_index_delistings VALUES ('DUST', '2026-12-01T00:00:00+00:00', 'x')")

    body = client.get("/api/admin/stocks").get_json()
    assert {r["symbol"]: r["in_index"] for r in body} == {"CRPT": True, "DUST": False, "ACME": False}


def test_admin_stock_detail_allows_logged_in_user(client, monkeypatch):
    import auth
    import db

    db.create_session("test-plain-stock-detail", "player-1", False, auth._now_iso(), "2099-01-01T00:00:00.000Z")
    client.set_cookie(auth.SESSION_COOKIE, "test-plain-stock-detail")
    db.extend_pro_subscription("player-1", 30, auth._now_iso())
    db.grant_stock_access("player-1", "granter", auth._now_iso())
    db.grant_gem_access("player-1", "granter", auth._now_iso())

    r = client.get("/api/admin/stocks/CRPT")
    assert r.status_code == 404


def test_admin_stock_detail_unknown_symbol_404s(client, monkeypatch):
    _login_as_owner(client, monkeypatch)
    r = client.get("/api/admin/stocks/NOPE")
    assert r.status_code == 404
    assert r.get_json() == {"error": "unknown_symbol"}


def test_admin_stock_detail_returns_latest_and_history(client, monkeypatch):
    import db

    _login_as_owner(client, monkeypatch)
    with db.get_conn() as conn:
        conn.execute(
            "INSERT INTO stock_prices (symbol, fetched_at, price) VALUES ('CRPT', '2026-08-06T00:00:00Z', 100.0)"
        )
        conn.execute(
            "INSERT INTO stock_price_history (symbol, timestamp, price, high, low, volume) "
            "VALUES ('CRPT', '2026-08-01T00:00:00Z', 90.0, 92.0, 88.0, 1000)"
        )

    r = client.get("/api/admin/stocks/CRPT")
    assert r.status_code == 200
    body = r.get_json()
    assert body["latest"]["price"] == 100.0
    # history merges the backfilled stock_price_history row with the
    # ongoing stock_prices row -- 2 rows total, not just the backfill.
    assert len(body["history"]) == 2
    assert body["history"][0]["price"] == 90.0
    assert body["history"][1]["price"] == 100.0


def test_admin_stocks_earnings_upcoming_allows_logged_in_user(client, monkeypatch):
    import auth
    import db

    db.create_session("test-plain-earnings-upcoming", "player-1", False, auth._now_iso(), "2099-01-01T00:00:00.000Z")
    client.set_cookie(auth.SESSION_COOKIE, "test-plain-earnings-upcoming")
    db.extend_pro_subscription("player-1", 30, auth._now_iso())
    db.grant_stock_access("player-1", "granter", auth._now_iso())
    db.grant_gem_access("player-1", "granter", auth._now_iso())

    r = client.get("/api/admin/stocks/earnings/upcoming")
    assert r.status_code == 200


def test_admin_stocks_earnings_upcoming_returns_all_sorted(client, monkeypatch):
    import db

    _login_as_owner(client, monkeypatch)
    with db.get_conn() as conn:
        conn.execute(
            "INSERT INTO earnings_upcoming (symbol, period_label, report_date, fetched_at) "
            "VALUES ('WNST', 'Sep 2026', '2026-09-04T16:00:00.000Z', 't')"
        )
        conn.execute(
            "INSERT INTO earnings_upcoming (symbol, period_label, report_date, fetched_at) "
            "VALUES ('AMBR', 'Aug 2026', '2026-08-10T16:00:00.000Z', 't')"
        )

    r = client.get("/api/admin/stocks/earnings/upcoming")
    assert r.status_code == 200
    body = r.get_json()
    assert [row["symbol"] for row in body] == ["AMBR", "WNST"]


def test_admin_stock_earnings_history_allows_logged_in_user(client, monkeypatch):
    import auth
    import db

    db.create_session("test-plain-earnings-history", "player-1", False, auth._now_iso(), "2099-01-01T00:00:00.000Z")
    client.set_cookie(auth.SESSION_COOKIE, "test-plain-earnings-history")
    db.extend_pro_subscription("player-1", 30, auth._now_iso())
    db.grant_stock_access("player-1", "granter", auth._now_iso())
    db.grant_gem_access("player-1", "granter", auth._now_iso())

    r = client.get("/api/admin/stocks/AMBR/earnings")
    assert r.status_code == 200


def test_admin_stock_earnings_history_returns_reports_newest_first(client, monkeypatch):
    import db

    _login_as_owner(client, monkeypatch)
    with db.get_conn() as conn:
        conn.execute(
            "INSERT INTO earnings_reports (symbol, id, period_label, report_date, key_drivers) "
            "VALUES ('AMBR', 1, 'May 2026', '2026-05-10T16:00:00.000Z', '[]')"
        )
        conn.execute(
            "INSERT INTO earnings_reports (symbol, id, period_label, report_date, key_drivers) "
            "VALUES ('AMBR', 2, 'Jul 2026', '2026-07-10T16:00:00.000Z', '[{\"label\": \"x\"}]')"
        )

    r = client.get("/api/admin/stocks/AMBR/earnings")
    assert r.status_code == 200
    body = r.get_json()
    assert [row["id"] for row in body] == [2, 1]
    assert body[1]["key_drivers"] == "[]"  # stored/returned as raw JSON text; frontend parses it


def test_admin_stocks_earnings_history_all_requires_login(client):
    r = client.get("/api/admin/stocks/earnings/history")
    assert r.status_code == 401


def test_admin_stocks_earnings_history_all_returns_every_ticker_newest_first(client, monkeypatch):
    import db

    _login_as_owner(client, monkeypatch)
    with db.get_conn() as conn:
        conn.execute(
            "INSERT INTO earnings_reports (symbol, id, period_label, report_date, key_drivers) "
            "VALUES ('AMBR', 1, 'May 2026', '2026-05-10T16:00:00.000Z', '[]')"
        )
        conn.execute(
            "INSERT INTO earnings_reports (symbol, id, period_label, report_date, key_drivers) "
            "VALUES ('DMND', 1, 'Jul 2026', '2026-07-10T16:00:00.000Z', '[]')"
        )

    r = client.get("/api/admin/stocks/earnings/history")
    assert r.status_code == 200
    body = r.get_json()
    assert [row["symbol"] for row in body] == ["DMND", "AMBR"]


def test_admin_stocks_earnings_study_requires_login(client):
    assert client.get("/api/admin/stocks/earnings/study").status_code == 401


def test_admin_stocks_earnings_study_returns_aggregate(client, monkeypatch):
    import app as flaskapp

    _login_as_owner(client, monkeypatch)
    expected = {"n": 0, "correlations": {"r_1h": None}, "by_sign": {}, "vol_ratio_1h_mean": None, "points": []}
    monkeypatch.setattr(flaskapp, "stock_earnings_reaction_study", lambda: expected)

    r = client.get("/api/admin/stocks/earnings/study")
    assert r.status_code == 200
    assert r.get_json() == expected


def test_admin_stock_anomaly_history_requires_login(client):
    r = client.get("/api/admin/stocks/AMBR/anomalies")
    assert r.status_code == 401


def test_admin_stock_anomaly_history_returns_symbol_rows(client, monkeypatch):
    import app as flaskapp

    _login_as_owner(client, monkeypatch)
    seen = []
    rows = [{"date": "2026-07-14", "z_score": 2.91, "is_anomaly": True, "latest_return": 0.083}]
    monkeypatch.setattr(flaskapp, "stock_price_anomaly_history_for", lambda symbol: seen.append(symbol) or rows)

    r = client.get("/api/admin/stocks/ambr/anomalies")

    assert r.status_code == 200
    assert seen == ["AMBR"]
    assert r.get_json() == rows


def test_admin_stocks_index_requires_login(client):
    r = client.get("/api/admin/stocks/index")
    assert r.status_code == 401


def test_admin_stocks_index_allows_logged_in_user(client, monkeypatch):
    import auth
    import db

    db.create_session("test-plain-stocks-index", "player-1", False, auth._now_iso(), "2099-01-01T00:00:00.000Z")
    client.set_cookie(auth.SESSION_COOKIE, "test-plain-stocks-index")
    db.extend_pro_subscription("player-1", 30, auth._now_iso())
    db.grant_stock_access("player-1", "granter", auth._now_iso())
    db.grant_gem_access("player-1", "granter", auth._now_iso())

    r = client.get("/api/admin/stocks/index")
    assert r.status_code == 200


def test_admin_stocks_index_returns_aggregate_series(client, monkeypatch):
    import db

    _login_as_owner(client, monkeypatch)
    db.store_stock_price("uuid-a", "2026-08-06T00:00:00Z", {"symbol": "DMND", "marketCap": 100.0, "changePercent": 2.0})

    r = client.get("/api/admin/stocks/index")
    assert r.status_code == 200
    body = r.get_json()
    assert body == [{"fetched_at": "2026-08-06T00:00:00Z", "total_market_cap": 100.0, "avg_change_percent": 2.0, "market_cap_source": "upstream"}]


def test_admin_stocks_heatmap_requires_login(client):
    r = client.get("/api/admin/stocks/heatmap")
    assert r.status_code == 401


def test_admin_stocks_heatmap_allows_logged_in_user(client, monkeypatch):
    import auth
    import db

    db.create_session("test-plain-stocks-heatmap", "player-1", False, auth._now_iso(), "2099-01-01T00:00:00.000Z")
    client.set_cookie(auth.SESSION_COOKIE, "test-plain-stocks-heatmap")
    db.extend_pro_subscription("player-1", 30, auth._now_iso())
    db.grant_stock_access("player-1", "granter", auth._now_iso())
    db.grant_gem_access("player-1", "granter", auth._now_iso())

    r = client.get("/api/admin/stocks/heatmap")
    assert r.status_code == 200


def test_admin_stocks_heatmap_returns_tiles(client, monkeypatch):
    import db

    _login_as_owner(client, monkeypatch)
    db.store_stock_price("uuid-a", "2026-08-06T00:00:00Z", {"symbol": "AAA", "name": "Triple A", "price": 100.0, "marketCap": 5000.0})

    r = client.get("/api/admin/stocks/heatmap")
    assert r.status_code == 200
    body = r.get_json()
    assert len(body) == 1
    assert body[0]["ticker"] == "AAA"
    assert body[0]["liquidity_elix"] == 5000.0


def test_admin_stocks_heatmap_is_cached(client, monkeypatch):
    """The route body is one of the app's expensive whole-market queries and
    is identical for every caller who gets past require_stock_access, same
    as the crypto heatmap -- so two requests inside the TTL must cost one
    computation, not two."""
    import app as flaskapp

    _login_as_owner(client, monkeypatch)
    calls = []
    monkeypatch.setattr(flaskapp, "stock_market_heatmap", lambda: calls.append(1) or [])

    assert client.get("/api/admin/stocks/heatmap").status_code == 200
    assert client.get("/api/admin/stocks/heatmap").status_code == 200
    assert len(calls) == 1


def test_admin_stocks_correlation_requires_login(client):
    r = client.get("/api/admin/stocks/correlation")
    assert r.status_code == 401


def test_admin_stocks_correlation_allows_logged_in_user(client, monkeypatch):
    import auth
    import db

    db.create_session("test-plain-stocks-correlation", "player-1", False, auth._now_iso(), "2099-01-01T00:00:00.000Z")
    client.set_cookie(auth.SESSION_COOKIE, "test-plain-stocks-correlation")
    db.extend_pro_subscription("player-1", 30, auth._now_iso())
    db.grant_stock_access("player-1", "granter", auth._now_iso())
    db.grant_gem_access("player-1", "granter", auth._now_iso())

    r = client.get("/api/admin/stocks/correlation")
    assert r.status_code == 200


def test_admin_stocks_correlation_returns_matrix(client, monkeypatch):
    import db

    _login_as_owner(client, monkeypatch)
    # Return series (not raw prices) are what's correlated -- these prices
    # are chosen so AAA's period-over-period returns are the exact
    # negation of BBB's, giving a perfect -1.0 correlation regardless of
    # each series' own price trend.
    # Anchored to now: the correlation reads only the last
    # STOCK_ANALYSIS_LOOKBACK_DAYS, so a fixed date ages out of it.
    from datetime import datetime, timedelta, timezone
    day = f"{datetime.now(timezone.utc) - timedelta(days=30):%Y-%m-%d}"
    fetched_ats = [f"{day}T{i:02d}:00:00Z" for i in range(21)]
    aaa_prices = [100.0]
    bbb_prices = [200.0]
    for i in range(20):
        factor = 1.01 if i % 2 == 0 else 0.99
        aaa_prices.append(aaa_prices[-1] * factor)
        bbb_prices.append(bbb_prices[-1] * (2 - factor))
    for fetched_at, a_price, b_price in zip(fetched_ats, aaa_prices, bbb_prices):
        db.store_stock_price("uuid-a", fetched_at, {"symbol": "AAA", "sector": "tech_exchange", "price": a_price})
        db.store_stock_price("uuid-b", fetched_at, {"symbol": "BBB", "sector": "tech_exchange", "price": b_price})

    r = client.get("/api/admin/stocks/correlation")
    assert r.status_code == 200
    body = r.get_json()
    assert body["symbols"] == ["AAA", "BBB"]
    assert body["sectors"] == {"AAA": "tech_exchange", "BBB": "tech_exchange"}
    assert body["matrix"][0][0] == 1.0
    assert body["matrix"][1][1] == 1.0
    assert body["matrix"][0][1] == -1.0
    assert body["matrix"][1][0] == -1.0
    # Both symbols share one labeled sector, so k=1 -- both land in the
    # same (only) data-driven cluster too, and cluster_order is just a
    # permutation of symbols.
    assert body["clusters"] == {"AAA": 0, "BBB": 0}
    assert sorted(body["cluster_order"]) == ["AAA", "BBB"]


def test_admin_stocks_correlation_empty(client, monkeypatch):
    _login_as_owner(client, monkeypatch)
    r = client.get("/api/admin/stocks/correlation")
    assert r.status_code == 200
    body = r.get_json()
    assert body["symbols"] == []
    assert body["sectors"] == {}
    assert body["matrix"] == []
    assert body["metadata"]["readiness"] == "insufficient"


def test_admin_stocks_correlation_accepts_regime(client, monkeypatch):
    import auth
    import db

    db.create_session("sess-corr", "player-1", False, auth._now_iso(), "2099-01-01T00:00:00.000Z")
    client.set_cookie(auth.SESSION_COOKIE, "sess-corr")
    db.extend_pro_subscription("player-1", 30, auth._now_iso())
    db.grant_stock_access("player-1", "granter", auth._now_iso())
    db.grant_gem_access("player-1", "granter", auth._now_iso())
    r = client.get("/api/admin/stocks/correlation?regime=turbulent")
    assert r.status_code == 200
    assert r.get_json()["metadata"].get("regime") == "turbulent"

    r2 = client.get("/api/admin/stocks/correlation?regime=bogus")
    assert r2.status_code == 200
    assert r2.get_json()["metadata"].get("regime") in (None,)


def test_admin_stocks_structure_returns_all_panels(client, monkeypatch):
    import app as flaskapp

    _login_as_owner(client, monkeypatch)
    expected = {"correlation": {}, "volatility": [], "trend": [], "anomalies": []}
    monkeypatch.setattr(flaskapp, "stock_structure", lambda: expected)

    r = client.get("/api/admin/stocks/structure")

    assert r.status_code == 200
    assert r.get_json() == expected


def test_admin_stocks_health_requires_login(client):
    assert client.get("/api/admin/stocks/health").status_code == 401


def test_admin_stocks_health_returns_both_panels(client, monkeypatch):
    import app as flaskapp

    _login_as_owner(client, monkeypatch)
    expected = {"quote_health": [], "baselines": {"rows": []}}
    monkeypatch.setattr(flaskapp, "stock_health", lambda: expected)

    r = client.get("/api/admin/stocks/health")

    assert r.status_code == 200
    assert r.get_json() == expected


def test_admin_stocks_situation_requires_login(client):
    assert client.get("/api/admin/stocks/situation").status_code == 401


def test_admin_stocks_situation_returns_summary(client, monkeypatch):
    import app as flaskapp

    _login_as_owner(client, monkeypatch)
    expected = {"verdict": {"stance": "Cautious", "rationale": "x", "score": -1}, "breadth": {}}
    monkeypatch.setattr(flaskapp, "stock_market_situation", lambda: expected)

    r = client.get("/api/admin/stocks/situation")

    assert r.status_code == 200
    assert r.get_json() == expected


def test_admin_stocks_volatility_requires_login(client):
    r = client.get("/api/admin/stocks/volatility")
    assert r.status_code == 401


def test_admin_stocks_volatility_allows_logged_in_user(client, monkeypatch):
    import auth
    import db

    db.create_session("test-plain-stocks-volatility", "player-1", False, auth._now_iso(), "2099-01-01T00:00:00.000Z")
    client.set_cookie(auth.SESSION_COOKIE, "test-plain-stocks-volatility")
    db.extend_pro_subscription("player-1", 30, auth._now_iso())
    db.grant_stock_access("player-1", "granter", auth._now_iso())
    db.grant_gem_access("player-1", "granter", auth._now_iso())

    r = client.get("/api/admin/stocks/volatility")
    assert r.status_code == 200


def test_admin_stocks_volatility_classifies_regimes(client, monkeypatch):
    import db
    from datetime import datetime, timedelta, timezone

    _login_as_owner(client, monkeypatch)
    now = datetime.now(timezone.utc)

    def iso(delta):
        return (now - delta).isoformat(timespec="milliseconds").replace("+00:00", "Z")

    # AAA: calm in the 30d baseline (tiny, steady moves), then a sharp
    # swing in the last 24h -- should flag "turbulent".
    baseline_prices = [100 + (i % 2) * 0.2 for i in range(30)]
    for i, price in enumerate(baseline_prices):
        db.store_stock_price("uuid-aaa", iso(timedelta(days=2, hours=30 - i)), {"symbol": "AAA", "sector": "tech_exchange", "price": price})
    recent_prices = [100, 110, 95, 108] * 7
    for i, price in enumerate(recent_prices):
        db.store_stock_price("uuid-aaa", iso(timedelta(hours=24 - i)), {"symbol": "AAA", "sector": "tech_exchange", "price": price})

    # BBB: the same small steady move repeated in both windows at the
    # *same sampling interval* (1h apart, just shifted 2 days earlier for
    # the baseline half) -- ratio should land near 1.0, well under the
    # turbulent threshold. Returns are normalized by sqrt(time-between-
    # samples) (issue #312), so unlike AAA's/the old version of this
    # test's baseline, the two windows must use matching intervals for a
    # "genuinely steady" ratio -- comparing the same raw step size at a
    # 3-day baseline cadence against an hourly recent cadence would itself
    # read as "turbulent" now, correctly (that many independent hourly
    # steps really would compound into more movement than one every 3
    # days).
    steady_prices = [100, 100.2, 99.9, 100.3, 100.0, 100.1] * 5
    for i, price in enumerate(steady_prices):
        db.store_stock_price("uuid-bbb", iso(timedelta(days=2, hours=30 - i)), {"symbol": "BBB", "sector": "tech_exchange", "price": price})
    for i, price in enumerate(steady_prices):
        db.store_stock_price("uuid-bbb", iso(timedelta(hours=24 - i)), {"symbol": "BBB", "sector": "tech_exchange", "price": price})

    r = client.get("/api/admin/stocks/volatility")
    assert r.status_code == 200
    body = r.get_json()
    by_symbol = {row["symbol"]: row for row in body}

    assert by_symbol["AAA"]["regime"] == "turbulent"
    assert by_symbol["AAA"]["ratio"] >= db.VOLATILITY_TURBULENT_RATIO

    assert by_symbol["BBB"]["regime"] == "calm"
    assert by_symbol["BBB"]["ratio"] < db.VOLATILITY_TURBULENT_RATIO

    # Pre-sorted most-turbulent-first.
    assert body[0]["symbol"] == "AAA"


def test_admin_stocks_volatility_empty(client, monkeypatch):
    _login_as_owner(client, monkeypatch)
    r = client.get("/api/admin/stocks/volatility")
    assert r.status_code == 200
    assert r.get_json() == []


def test_admin_stocks_order_flow_requires_login(client):
    r = client.get("/api/admin/stocks/order-flow")
    assert r.status_code == 401


def test_admin_stocks_order_flow_allows_logged_in_user(client, monkeypatch):
    import auth
    import db

    db.create_session("test-plain-stocks-order-flow", "player-1", False, auth._now_iso(), "2099-01-01T00:00:00.000Z")
    client.set_cookie(auth.SESSION_COOKIE, "test-plain-stocks-order-flow")
    db.extend_pro_subscription("player-1", 30, auth._now_iso())
    db.grant_stock_access("player-1", "granter", auth._now_iso())
    db.grant_gem_access("player-1", "granter", auth._now_iso())

    r = client.get("/api/admin/stocks/order-flow")
    assert r.status_code == 200


def test_admin_stocks_order_flow_derives_direction_from_side(client, monkeypatch):
    import db

    _login_as_owner(client, monkeypatch)
    # Direction comes from the `side` column (verified: it matches the real
    # trade direction 100%; the per-row price->price_after gap is a
    # sign-inverted slippage quote). Every row below sets `side` to the
    # OPPOSITE of what its price movement implies -- the live-feed shape --
    # so a test that read the price gap would get every direction backwards.
    db.store_stock_trades([
        {"id": 1, "timestamp": "2026-08-10T00:00:00.000Z", "symbol": "AAA", "traderName": "P1", "traderType": "player", "side": "sell", "quantity": 10, "price": 100.0, "priceAfter": 101.0},
        {"id": 2, "timestamp": "2026-08-10T00:01:00.000Z", "symbol": "AAA", "traderName": "P1", "traderType": "player", "side": "buy", "quantity": 10, "price": 100.0, "priceAfter": 99.0},
        {"id": 3, "timestamp": "2026-08-10T00:02:00.000Z", "symbol": "AAA", "traderName": "P1", "traderType": "player", "side": "sell", "quantity": 10, "price": 100.0, "priceAfter": 102.0},
        # Not a real player -- must be excluded.
        {"id": 4, "timestamp": "2026-08-10T00:03:00.000Z", "symbol": "AAA", "traderName": "Retail Trader", "traderType": "noise", "side": "sell", "quantity": 10, "price": 100.0, "priceAfter": 105.0},
    ])

    r = client.get("/api/admin/stocks/order-flow")
    assert r.status_code == 200
    body = r.get_json()

    # side: one buy (id 2), two sells (ids 1, 3).
    assert body["overall"]["buy_count"] == 1
    assert body["overall"]["sell_count"] == 2
    assert body["overall"]["imbalance"] == pytest.approx(-1 / 3, abs=1e-4)
    assert body["overall"]["buy_notional"] == pytest.approx(1000.0)
    assert body["overall"]["sell_notional"] == pytest.approx(2000.0)
    assert body["overall"]["notional_imbalance"] == pytest.approx(-1 / 3, abs=1e-4)
    assert body["since"] == "2026-08-10T00:00:00.000Z"

    assert len(body["by_symbol"]) == 1
    assert body["by_symbol"][0]["symbol"] == "AAA"
    assert body["by_symbol"][0]["buy_count"] == 1
    assert body["by_symbol"][0]["sell_count"] == 2


def test_admin_stocks_order_flow_empty(client, monkeypatch):
    _login_as_owner(client, monkeypatch)
    r = client.get("/api/admin/stocks/order-flow")
    assert r.status_code == 200
    body = r.get_json()
    assert body["overall"]["buy_count"] == 0
    assert body["overall"]["sell_count"] == 0
    assert body["overall"]["imbalance"] is None
    assert body["overall"]["notional_imbalance"] is None
    assert body["since"] is None
    assert body["by_symbol"] == []


def test_admin_stocks_whale_trades_requires_login(client):
    r = client.get("/api/admin/stocks/whale-trades")
    assert r.status_code == 401


def test_admin_stocks_whale_trades_allows_logged_in_user(client, monkeypatch):
    import auth
    import db

    db.create_session("test-plain-stocks-whale", "player-1", False, auth._now_iso(), "2099-01-01T00:00:00.000Z")
    client.set_cookie(auth.SESSION_COOKIE, "test-plain-stocks-whale")
    db.extend_pro_subscription("player-1", 30, auth._now_iso())
    db.grant_stock_access("player-1", "granter", auth._now_iso())
    db.grant_gem_access("player-1", "granter", auth._now_iso())

    r = client.get("/api/admin/stocks/whale-trades")
    assert r.status_code == 200


def test_admin_stocks_whale_trades_ranks_by_notional_and_windows_by_time(client, monkeypatch):
    import db
    from datetime import datetime, timedelta, timezone

    _login_as_owner(client, monkeypatch)
    now = datetime.now(timezone.utc)

    def iso(delta):
        return (now - delta).isoformat(timespec="milliseconds").replace("+00:00", "Z")

    db.store_stock_trades([
        # A smaller (but still above WHALE_TRADES_MIN_NOTIONAL) recent
        # trade -- notional 100M, direction "sell" from the `side` column
        # (price_after moves the opposite way, as on the live feed).
        {"id": 1, "timestamp": iso(timedelta(hours=1)), "symbol": "BBB", "traderName": "Small Fry", "traderType": "noise", "side": "sell", "quantity": 1_000_000, "price": 100.0, "priceAfter": 105.0, "priceImpact": 0.001},
        # A big recent trade -- notional 200M, should rank first.
        {"id": 2, "timestamp": iso(timedelta(hours=2)), "symbol": "AAA", "traderName": "Whale Co", "traderType": "apexCapital", "side": "buy", "quantity": 2_000_000, "price": 100.0, "priceAfter": 95.0, "priceImpact": 0.01},
        # An even bigger trade, but 48h old -- outside the 24h window,
        # must be excluded even though its notional dwarfs everything else.
        {"id": 3, "timestamp": iso(timedelta(hours=48)), "symbol": "AAA", "traderName": "Whale Co", "traderType": "apexCapital", "side": "buy", "quantity": 100000, "price": 100.0, "priceAfter": 95.0, "priceImpact": 0.02},
        # A genuinely small, in-window trade -- below
        # WHALE_TRADES_MIN_NOTIONAL, must be excluded by the floor even
        # though nothing else about it (window, ranking) would exclude it.
        {"id": 4, "timestamp": iso(timedelta(hours=1)), "symbol": "BBB", "traderName": "Small Fry", "traderType": "noise", "side": "buy", "quantity": 5, "price": 100.0, "priceAfter": 105.0, "priceImpact": 0.001},
    ])

    r = client.get("/api/admin/stocks/whale-trades")
    assert r.status_code == 200
    body = r.get_json()

    assert len(body["trades"]) == 2
    assert body["trades"][0]["id"] == 2
    assert body["trades"][0]["notional"] == 200_000_000.0
    assert body["trades"][0]["direction"] == "buy"  # from side
    assert body["trades"][1]["id"] == 1
    assert body["trades"][1]["direction"] == "sell"  # from side

    whale_co = next(t for t in body["by_trader"] if t["trader_name"] == "Whale Co")
    assert whale_co["trade_count"] == 1  # the 48h-old trade is excluded here too
    assert whale_co["max_notional"] == 200_000_000.0
    small_fry = next(t for t in body["by_trader"] if t["trader_name"] == "Small Fry")
    assert small_fry["trade_count"] == 1  # the sub-threshold 500-notional trade is excluded


def test_admin_stocks_whale_trades_empty(client, monkeypatch):
    _login_as_owner(client, monkeypatch)
    r = client.get("/api/admin/stocks/whale-trades")
    assert r.status_code == 200
    body = r.get_json()
    assert body["trades"] == []
    assert body["by_trader"] == []


def test_admin_stocks_whale_trades_impact_law_fields(client, monkeypatch):
    import db
    from datetime import datetime, timedelta, timezone

    _login_as_owner(client, monkeypatch)
    now = datetime.now(timezone.utc)
    db.store_stock_price("u-aaa", now.isoformat(), {"symbol": "AAA", "price": 100.0, "outstandingShares": 100_000_000.0})
    db.store_stock_trades([
        {"id": 1, "timestamp": (now - timedelta(hours=1)).isoformat().replace("+00:00", "Z"),
         "symbol": "AAA", "traderName": "W", "traderType": "player", "side": "sell",
         "quantity": 2_000_000, "price": 100.0, "priceAfter": 95.0, "priceImpact": 0.06},
    ])
    body = client.get("/api/admin/stocks/whale-trades").get_json()
    t = body["trades"][0]
    # 2M / 100M = 2% participation; price_impact 0.06 / 0.02 = 3x the impact law.
    assert t["participation_pct"] == pytest.approx(2.0)
    assert t["impact_residual"] == pytest.approx(3.0)


def test_admin_stocks_whale_trades_impact_fields_null_without_float(client, monkeypatch):
    import db
    from datetime import datetime, timedelta, timezone

    _login_as_owner(client, monkeypatch)
    now = datetime.now(timezone.utc)
    db.store_stock_trades([
        {"id": 1, "timestamp": (now - timedelta(hours=1)).isoformat().replace("+00:00", "Z"),
         "symbol": "AAA", "traderName": "W", "traderType": "player", "side": "sell",
         "quantity": 2_000_000, "price": 100.0, "priceAfter": 95.0, "priceImpact": 0.06},
    ])
    t = client.get("/api/admin/stocks/whale-trades").get_json()["trades"][0]
    assert t["participation_pct"] is None
    assert t["impact_residual"] is None


def test_admin_stock_whale_trades_history_requires_login(client):
    r = client.get("/api/admin/stocks/AAA/whale-trades-history")
    assert r.status_code == 401


def test_admin_stock_whale_trades_history_empty_for_unknown_symbol(client, monkeypatch):
    _login_as_owner(client, monkeypatch)
    r = client.get("/api/admin/stocks/NOPE/whale-trades-history")
    assert r.status_code == 200
    assert r.get_json() == []


def test_admin_stock_whale_trades_history_is_scoped_to_one_symbol(client, monkeypatch):
    import db
    from datetime import datetime, timedelta, timezone

    _login_as_owner(client, monkeypatch)
    now = datetime.now(timezone.utc)

    def iso(delta):
        return (now - delta).isoformat(timespec="milliseconds").replace("+00:00", "Z")

    # 100 AAA trades (well over the fixed cap of 15) plus one much bigger
    # BBB trade -- BBB must never leak into AAA's own history.
    trades = [
        {"id": i, "timestamp": iso(timedelta(minutes=i)), "symbol": "AAA", "traderName": "T", "traderType": "noise",
         "side": "buy", "quantity": 1, "price": 100.0, "priceAfter": 100.0 + i * 0.01, "priceImpact": i * 0.0001}
        for i in range(100)
    ]
    trades.append(
        {"id": 1000, "timestamp": iso(timedelta(minutes=1)), "symbol": "BBB", "traderName": "T", "traderType": "noise",
         "side": "buy", "quantity": 1, "price": 100.0, "priceAfter": 200.0, "priceImpact": 0.9}
    )
    db.store_stock_trades(trades)

    r = client.get("/api/admin/stocks/AAA/whale-trades-history")
    assert r.status_code == 200
    body = r.get_json()
    assert {t["symbol"] for t in body} == {"AAA"}
    # Fixed cap of 15, regardless of AAA's 100-trade history: the 15
    # highest price_impact rows, i.e. ids 85-99.
    assert len(body) == 15
    assert {t["id"] for t in body} == set(range(85, 100))


def test_admin_stock_whale_trades_history_has_no_time_window(client, monkeypatch):
    import db
    from datetime import timedelta, timezone, datetime

    _login_as_owner(client, monkeypatch)
    old = (datetime.now(timezone.utc) - timedelta(days=400)).isoformat(timespec="milliseconds").replace("+00:00", "Z")
    db.store_stock_trades([
        {"id": 1, "timestamp": old, "symbol": "AAA", "traderName": "T", "traderType": "noise",
         "side": "buy", "quantity": 1, "price": 100.0, "priceAfter": 105.0, "priceImpact": 0.05},
    ])

    r = client.get("/api/admin/stocks/AAA/whale-trades-history")
    assert r.status_code == 200
    body = r.get_json()
    # Unlike the market-wide /whale-trades endpoint (24h window), a
    # 400-day-old trade still shows up here -- permanent history.
    assert len(body) == 1
    assert body[0]["id"] == 1


def test_admin_stocks_short_interest_requires_login(client):
    r = client.get("/api/admin/stocks/short-interest")
    assert r.status_code == 401


def test_admin_stocks_short_interest_allows_logged_in_user(client, monkeypatch):
    import auth
    import db

    db.create_session("test-plain-stocks-short", "player-1", False, auth._now_iso(), "2099-01-01T00:00:00.000Z")
    client.set_cookie(auth.SESSION_COOKIE, "test-plain-stocks-short")
    db.extend_pro_subscription("player-1", 30, auth._now_iso())
    db.grant_stock_access("player-1", "granter", auth._now_iso())
    db.grant_gem_access("player-1", "granter", auth._now_iso())

    r = client.get("/api/admin/stocks/short-interest")
    assert r.status_code == 200


def test_admin_stocks_short_interest_reads_trader_type_not_side(client, monkeypatch):
    import db

    _login_as_owner(client, monkeypatch)
    db.store_stock_trades([
        {"id": 1, "timestamp": "2026-08-10T00:00:00.000Z", "symbol": "AAA", "traderName": "P1", "traderType": "short_open", "side": "sell", "quantity": 10, "price": 100.0, "priceAfter": 95.0},
        {"id": 2, "timestamp": "2026-08-10T00:01:00.000Z", "symbol": "AAA", "traderName": "P1", "traderType": "short_close", "side": "buy", "quantity": 10, "price": 100.0, "priceAfter": 101.0},
        {"id": 3, "timestamp": "2026-08-10T00:02:00.000Z", "symbol": "AAA", "traderName": "P1", "traderType": "short_close", "side": "buy", "quantity": 10, "price": 100.0, "priceAfter": 102.0},
        {"id": 4, "timestamp": "2026-08-10T00:03:00.000Z", "symbol": "AAA", "traderName": "P1", "traderType": "short_close", "side": "buy", "quantity": 10, "price": 100.0, "priceAfter": 103.0},
        # Plain player trade -- not a short event, must be excluded even
        # though it's in PLAYER_TRADER_TYPES too.
        {"id": 5, "timestamp": "2026-08-10T00:04:00.000Z", "symbol": "AAA", "traderName": "P1", "traderType": "player", "side": "buy", "quantity": 10, "price": 100.0, "priceAfter": 104.0},
    ])

    r = client.get("/api/admin/stocks/short-interest")
    assert r.status_code == 200
    body = r.get_json()

    assert body["overall"]["open_count"] == 1
    assert body["overall"]["close_count"] == 3
    # (close - open) / (open + close) = (3-1)/4 = 0.5.
    assert body["overall"]["event_imbalance"] == pytest.approx(0.5, abs=1e-4)
    assert "net_activity" not in body["overall"]
    assert body["since"] == "2026-08-10T00:00:00.000Z"

    assert len(body["by_symbol"]) == 1
    assert body["by_symbol"][0]["symbol"] == "AAA"
    assert body["by_symbol"][0]["open_count"] == 1
    assert body["by_symbol"][0]["close_count"] == 3


def test_admin_stocks_short_interest_empty(client, monkeypatch):
    _login_as_owner(client, monkeypatch)
    r = client.get("/api/admin/stocks/short-interest")
    assert r.status_code == 200
    body = r.get_json()
    assert body["overall"]["open_count"] == 0
    assert body["overall"]["close_count"] == 0
    assert body["overall"]["event_imbalance"] is None
    assert body["since"] is None
    assert body["by_symbol"] == []


def test_admin_stocks_trend_requires_login(client):
    r = client.get("/api/admin/stocks/trend")
    assert r.status_code == 401


def test_admin_stocks_trend_allows_logged_in_user(client, monkeypatch):
    import auth
    import db

    db.create_session("test-plain-stocks-trend", "player-1", False, auth._now_iso(), "2099-01-01T00:00:00.000Z")
    client.set_cookie(auth.SESSION_COOKIE, "test-plain-stocks-trend")
    db.extend_pro_subscription("player-1", 30, auth._now_iso())
    db.grant_stock_access("player-1", "granter", auth._now_iso())
    db.grant_gem_access("player-1", "granter", auth._now_iso())

    r = client.get("/api/admin/stocks/trend")
    assert r.status_code == 200


def test_admin_stocks_trend_classifies_mean_reversion(client, monkeypatch):
    import db
    from datetime import datetime, timedelta, timezone

    _login_as_owner(client, monkeypatch)
    # Sharp day-to-day oscillation -- textbook negative lag-1 autocorrelation.
    prices = [100, 110] * 11
    start = datetime.now(timezone.utc).date() - timedelta(days=21)
    for i, price in enumerate(prices):
        at = f"{start + timedelta(days=i)}T00:00:00.000Z"
        db.store_stock_price(f"uuid-{i}", at, {"symbol": "AAA", "sector": "tech_exchange", "price": price})

    r = client.get("/api/admin/stocks/trend")
    assert r.status_code == 200
    body = r.get_json()
    aaa = next(row for row in body if row["symbol"] == "AAA")

    assert aaa["days"] == 22
    assert aaa["trend_class"] == "mean-reverting"
    assert aaa["autocorr"] <= -db.TREND_AUTOCORR_THRESHOLD


def test_admin_stocks_trend_insufficient_data_stays_null(client, monkeypatch):
    import db
    from datetime import datetime, timedelta, timezone

    _login_as_owner(client, monkeypatch)
    start = datetime.now(timezone.utc).date() - timedelta(days=2)
    for i, price in enumerate([100, 101, 102]):
        at = f"{start + timedelta(days=i)}T00:00:00.000Z"
        db.store_stock_price(f"uuid-b{i}", at, {"symbol": "BBB", "sector": "tech_exchange", "price": price})

    r = client.get("/api/admin/stocks/trend")
    assert r.status_code == 200
    body = r.get_json()
    bbb = next(row for row in body if row["symbol"] == "BBB")

    assert bbb["days"] == 3
    assert bbb["trend_class"] is None
    assert bbb["autocorr"] is None


def test_admin_stocks_trend_metadata_counts_all_daily_observations(client, monkeypatch):
    import db
    from datetime import datetime, timedelta, timezone

    _login_as_owner(client, monkeypatch)
    start = datetime.now(timezone.utc).replace(hour=0, minute=0, second=0, microsecond=0) - timedelta(days=19)
    for i, price in enumerate([100, 110] * 10):
        at = (start + timedelta(days=i)).isoformat().replace("+00:00", "Z")
        db.store_stock_price(f"uuid-exact-{i}", at, {"symbol": "EXACT", "sector": "test", "price": price})

    response = client.get("/api/admin/stocks/trend")
    row = next(item for item in response.get_json() if item["symbol"] == "EXACT")

    assert row["days"] == 20
    assert row["trend_class"] == "mean-reverting"
    assert row["metadata"]["sample_count"] == 20
    assert row["metadata"]["readiness"] == "ready"


def test_admin_stocks_trend_does_not_join_segments_across_calendar_gap(client, monkeypatch):
    import db
    from datetime import date, timedelta

    _login_as_owner(client, monkeypatch)
    first_start = date.today() - timedelta(days=60)
    for i in range(20):
        day = first_start + timedelta(days=i)
        price = 100.0 if i % 2 == 0 else 110.0
        db.store_stock_price("uuid-gap", f"{day.isoformat()}T00:00:00Z", {"symbol": "GAP", "sector": "test", "price": price})
    second_start = first_start + timedelta(days=31)
    for i in range(20):
        day = second_start + timedelta(days=i)
        db.store_stock_price("uuid-gap", f"{day.isoformat()}T00:00:00Z", {"symbol": "GAP", "sector": "test", "price": 100.0})

    response = client.get("/api/admin/stocks/trend")
    row = next(item for item in response.get_json() if item["symbol"] == "GAP")

    assert row["days"] == 20
    assert row["trend_class"] is None


def test_admin_stocks_trend_empty(client, monkeypatch):
    _login_as_owner(client, monkeypatch)
    r = client.get("/api/admin/stocks/trend")
    assert r.status_code == 200
    assert r.get_json() == []


def test_admin_stocks_anomalies_requires_login(client):
    r = client.get("/api/admin/stocks/anomalies")
    assert r.status_code == 401


def test_admin_stocks_anomalies_allows_logged_in_user(client, monkeypatch):
    import auth
    import db

    db.create_session("test-plain-stocks-anomalies", "player-1", False, auth._now_iso(), "2099-01-01T00:00:00.000Z")
    client.set_cookie(auth.SESSION_COOKIE, "test-plain-stocks-anomalies")
    db.extend_pro_subscription("player-1", 30, auth._now_iso())
    db.grant_stock_access("player-1", "granter", auth._now_iso())
    db.grant_gem_access("player-1", "granter", auth._now_iso())

    r = client.get("/api/admin/stocks/anomalies")
    assert r.status_code == 200


def test_admin_stocks_anomalies_flags_outlier_day(client, monkeypatch):
    import db
    from datetime import date, timedelta

    _login_as_owner(client, monkeypatch)
    # 30 baseline days with tiny alternating noise (nonzero but small
    # stdev), then a sharp final-day jump -- an unambiguous outlier
    # against that baseline. Pure-zero-variance baseline would leave
    # z_score None (division guarded against stdev==0), so the noise is
    # deliberate, not incidental.
    anchor = date.today() - timedelta(days=100)
    prices = [100.0 + (0.01 if i % 2 == 0 else -0.01) for i in range(30)]
    prices.append(130.0)
    for i, price in enumerate(prices):
        db.store_stock_price(f"uuid-c{i}", f"{anchor + timedelta(days=i):%Y-%m-%d}T00:00:00.000Z", {"symbol": "CCC", "sector": "tech_exchange", "price": price})

    r = client.get("/api/admin/stocks/anomalies")
    assert r.status_code == 200
    body = r.get_json()
    ccc = next(row for row in body if row["symbol"] == "CCC")

    assert ccc["is_anomaly"] is True
    assert ccc["z_score"] >= db.ANOMALY_Z_THRESHOLD
    assert ccc["latest_return"] == pytest.approx(0.3, abs=1e-3)


def test_admin_stocks_anomalies_insufficient_data_stays_null(client, monkeypatch):
    import db

    _login_as_owner(client, monkeypatch)
    for i, price in enumerate([100, 101, 102]):
        db.store_stock_price(f"uuid-d{i}", f"2026-04-{i + 1:02d}T00:00:00.000Z", {"symbol": "DDD", "sector": "tech_exchange", "price": price})

    r = client.get("/api/admin/stocks/anomalies")
    assert r.status_code == 200
    body = r.get_json()
    ddd = next(row for row in body if row["symbol"] == "DDD")

    assert ddd["z_score"] is None
    assert ddd["is_anomaly"] is None


def test_admin_stocks_anomalies_empty(client, monkeypatch):
    _login_as_owner(client, monkeypatch)
    r = client.get("/api/admin/stocks/anomalies")
    assert r.status_code == 200
    assert r.get_json() == []


def test_admin_stocks_trades_requires_login(client):
    r = client.get("/api/admin/stocks/trades")
    assert r.status_code == 401


def test_admin_stocks_trades_allows_logged_in_user(client, monkeypatch):
    import auth
    import db

    db.create_session("test-plain-stock-trades", "player-1", False, auth._now_iso(), "2099-01-01T00:00:00.000Z")
    client.set_cookie(auth.SESSION_COOKIE, "test-plain-stock-trades")
    db.extend_pro_subscription("player-1", 30, auth._now_iso())
    db.grant_stock_access("player-1", "granter", auth._now_iso())
    db.grant_gem_access("player-1", "granter", auth._now_iso())

    r = client.get("/api/admin/stocks/trades")
    assert r.status_code == 200


def test_admin_stocks_trades_returns_paginated_rows(client, monkeypatch):
    import db

    _login_as_owner(client, monkeypatch)
    db.store_stock_trades([
        {
            "id": 1, "stockId": "uuid-1", "symbol": "VNTR", "traderName": "Stat Arb Desk",
            "traderType": "meanReversion", "side": "buy", "quantity": 100.0, "price": 1.0,
            "priceImpact": 0.0, "priceAfter": 1.0, "timestamp": "2026-08-10T07:00:00.000Z",
        },
        {
            "id": 2, "stockId": "uuid-2", "symbol": "ACME", "traderName": "Day Trader",
            "traderType": "dayTrader", "side": "sell", "quantity": 50.0, "price": 2.0,
            "priceImpact": 0.0, "priceAfter": 2.0, "timestamp": "2026-08-10T07:01:00.000Z",
        },
    ])

    r = client.get("/api/admin/stocks/trades")
    assert r.status_code == 200
    body = r.get_json()
    assert body["total"] == 2
    assert body["page"] == 1
    assert [row["id"] for row in body["rows"]] == [2, 1]  # newest first


def test_admin_stocks_trades_filters_by_symbol(client, monkeypatch):
    import db

    _login_as_owner(client, monkeypatch)
    db.store_stock_trades([
        {
            "id": 1, "stockId": "uuid-1", "symbol": "VNTR", "traderName": "Stat Arb Desk",
            "traderType": "meanReversion", "side": "buy", "quantity": 100.0, "price": 1.0,
            "priceImpact": 0.0, "priceAfter": 1.0, "timestamp": "2026-08-10T07:00:00.000Z",
        },
        {
            "id": 2, "stockId": "uuid-2", "symbol": "ACME", "traderName": "Day Trader",
            "traderType": "dayTrader", "side": "sell", "quantity": 50.0, "price": 2.0,
            "priceImpact": 0.0, "priceAfter": 2.0, "timestamp": "2026-08-10T07:01:00.000Z",
        },
    ])

    r = client.get("/api/admin/stocks/trades?symbol=vntr")
    assert r.status_code == 200
    body = r.get_json()
    assert body["total"] == 1
    assert body["rows"][0]["symbol"] == "VNTR"


def test_admin_stocks_trades_filters_by_trader_class(client, monkeypatch):
    import db

    _login_as_owner(client, monkeypatch)
    db.store_stock_trades([
        {
            "id": 1, "stockId": "uuid-1", "symbol": "VNTR", "traderName": "Stat Arb Desk",
            "traderType": "meanReversion", "side": "buy", "quantity": 100.0, "price": 1.0,
            "priceImpact": 0.0, "priceAfter": 1.0, "timestamp": "2026-08-10T07:00:00.000Z",
        },
        {
            "id": 2, "stockId": "uuid-2", "symbol": "ACME", "traderName": "owner",
            "traderType": "player", "side": "sell", "quantity": 50.0, "price": 2.0,
            "priceImpact": 0.0, "priceAfter": 2.0, "timestamp": "2026-08-10T07:01:00.000Z",
        },
    ])

    r = client.get("/api/admin/stocks/trades?traderClass=player")
    assert r.status_code == 200
    body = r.get_json()
    assert body["total"] == 1
    assert body["rows"][0]["trader_name"] == "owner"

    r = client.get("/api/admin/stocks/trades?traderClass=ai")
    assert r.status_code == 200
    body = r.get_json()
    assert body["total"] == 1
    assert body["rows"][0]["trader_name"] == "Stat Arb Desk"


def test_admin_stocks_coverage_returns_buckets(client):
    import auth
    import db

    db.create_session("sess-cov", "player-1", False, auth._now_iso(), "2099-01-01T00:00:00.000Z")
    db.extend_pro_subscription("player-1", 30, auth._now_iso())
    db.grant_stock_access("player-1", "granter", auth._now_iso())
    db.grant_gem_access("player-1", "granter", auth._now_iso())
    client.set_cookie(auth.SESSION_COOKIE, "sess-cov")
    with db.get_conn() as conn:
        conn.execute(
            "INSERT INTO stock_poll_runs (feed, fetched_at, success, id_gap, truncated) "
            "VALUES ('trades', '2026-08-25T00:00:00.000Z', 1, 0, 0)"
        )
    r = client.get("/api/admin/stocks/coverage?days=30")
    assert r.status_code == 200
    body = r.get_json()
    assert "trades" in body and "prices" in body and "expected_per_day" in body


def test_admin_stocks_coverage_requires_login(client):
    assert client.get("/api/admin/stocks/coverage").status_code == 401


def test_admin_stocks_coverage_bad_days_falls_back(client):
    import auth
    import db

    db.create_session("sess-cov2", "player-1", False, auth._now_iso(), "2099-01-01T00:00:00.000Z")
    db.extend_pro_subscription("player-1", 30, auth._now_iso())
    db.grant_stock_access("player-1", "granter", auth._now_iso())
    db.grant_gem_access("player-1", "granter", auth._now_iso())
    client.set_cookie(auth.SESSION_COOKIE, "sess-cov2")
    r = client.get("/api/admin/stocks/coverage?days=9999")
    assert r.status_code == 200


def test_admin_logins_still_rejects_granted_admin(client, monkeypatch):
    """Delegated admin explicitly does NOT extend to /admin/logins -- that
    stays owner-only, per the feature's whole point."""
    import auth
    import db

    db.create_session("test-admin-session", "player-99", False, auth._now_iso(), "2099-01-01T00:00:00.000Z")
    db.grant_admin("player-99", "owner-id", auth._now_iso())
    client.set_cookie(auth.SESSION_COOKIE, "test-admin-session")

    r = client.get("/api/admin/logins")
    assert r.status_code == 403


def test_admin_users_requires_login(client):
    r = client.get("/api/admin/users")
    assert r.status_code == 401


def test_admin_users_rejects_granted_admin(client, monkeypatch):
    import auth
    import db

    db.create_session("test-admin-session", "player-99", False, auth._now_iso(), "2099-01-01T00:00:00.000Z")
    db.grant_admin("player-99", "owner-id", auth._now_iso())
    client.set_cookie(auth.SESSION_COOKIE, "test-admin-session")

    r = client.get("/api/admin/users")
    assert r.status_code == 403


def test_admin_users_lists_accounts_with_owner_and_admin_flags(client, monkeypatch):
    import auth
    import db

    monkeypatch.setattr(config, "OWNER_PLAYFAB_ID", "player-42")
    _login_as_owner(client, monkeypatch, playfab_id="player-42")
    db.record_login_event("player-42", True, "transfer", auth._now_iso())
    db.record_login_event("player-99", False, "transfer", auth._now_iso())
    db.grant_admin("player-99", "player-42", auth._now_iso())

    r = client.get("/api/admin/users")
    assert r.status_code == 200
    body = {row["playfab_id"]: row for row in r.get_json()}
    assert body["player-42"]["is_owner"] is True
    assert body["player-99"]["is_owner"] is False
    assert body["player-99"]["is_admin"] is True


def test_admin_grant_and_revoke_round_trip(client, monkeypatch):
    import auth
    import db

    monkeypatch.setattr(config, "OWNER_PLAYFAB_ID", "player-42")
    _login_as_owner(client, monkeypatch, playfab_id="player-42")
    db.record_login_event("player-99", False, "transfer", auth._now_iso())

    r = client.put("/api/admin/users/player-99/admin")
    assert r.status_code == 200
    assert db.is_admin("player-99") is True

    r = client.delete("/api/admin/users/player-99/admin")
    assert r.status_code == 200
    assert db.is_admin("player-99") is False


def test_admin_grant_rejects_owner_playfab_id(client, monkeypatch):
    import auth

    monkeypatch.setattr(config, "OWNER_PLAYFAB_ID", "player-42")
    _login_as_owner(client, monkeypatch, playfab_id="player-42")

    r = client.put("/api/admin/users/player-42/admin")
    assert r.status_code == 400
    assert r.get_json() == {"error": "cannot_modify_owner"}


def test_admin_grant_requires_owner_not_just_admin(client, monkeypatch):
    import auth
    import db

    db.create_session("test-admin-session", "player-99", False, auth._now_iso(), "2099-01-01T00:00:00.000Z")
    db.grant_admin("player-99", "owner-id", auth._now_iso())
    client.set_cookie(auth.SESSION_COOKIE, "test-admin-session")

    r = client.put("/api/admin/users/someone-else/admin")
    assert r.status_code == 403


def test_page_access_grants_round_trip_and_show_in_users(client, monkeypatch):
    import auth
    import db

    monkeypatch.setattr(config, "OWNER_PLAYFAB_ID", "player-42")
    _login_as_owner(client, monkeypatch, playfab_id="player-42")
    db.record_login_event("player-99", False, "transfer", auth._now_iso())

    assert client.put("/api/admin/users/player-99/stock-access").status_code == 200
    assert client.put("/api/admin/users/player-99/gem-access").status_code == 200
    body = {row["playfab_id"]: row for row in client.get("/api/admin/users").get_json()}
    assert body["player-99"]["has_stock_access"] is True
    assert body["player-99"]["has_gem_access"] is True

    assert client.delete("/api/admin/users/player-99/stock-access").status_code == 200
    assert client.delete("/api/admin/users/player-99/gem-access").status_code == 200
    body = {row["playfab_id"]: row for row in client.get("/api/admin/users").get_json()}
    assert body["player-99"]["has_stock_access"] is False
    assert body["player-99"]["has_gem_access"] is False


def test_page_access_grants_reject_owner_and_non_owner_admin(client, monkeypatch):
    import auth
    import db

    monkeypatch.setattr(config, "OWNER_PLAYFAB_ID", "player-42")
    _login_as_owner(client, monkeypatch, playfab_id="player-42")
    assert client.put("/api/admin/users/player-42/stock-access").status_code == 400
    assert client.put("/api/admin/users/player-42/gem-access").status_code == 400

    db.create_session("test-admin-session", "player-99", False, auth._now_iso(), "2099-01-01T00:00:00.000Z")
    db.grant_admin("player-99", "player-42", auth._now_iso())
    client.set_cookie(auth.SESSION_COOKIE, "test-admin-session")
    assert client.put("/api/admin/users/someone-else/stock-access").status_code == 403
    assert client.put("/api/admin/users/someone-else/gem-access").status_code == 403


def test_owner_can_add_and_remove_pro_time(client, monkeypatch):
    import auth, db
    _login_as_owner(client, monkeypatch)
    monkeypatch.setattr(auth, "_now_iso", lambda: "2026-01-01T00:00:00.000Z")

    r = client.post("/api/admin/users/target-1/pro/adjust", json={"days": 30, "note": "promo"})
    assert r.status_code == 200
    assert r.get_json()["pro_expires_at"] == "2026-01-31T00:00:00.000Z"

    r = client.post("/api/admin/users/target-1/pro/adjust", json={"days": -7})
    assert r.get_json()["pro_expires_at"] == "2026-01-24T00:00:00.000Z"

    r = client.post("/api/admin/users/target-1/pro/adjust", json={"days": -999})
    assert r.get_json()["pro_expires_at"] is None  # crossed now -> revoked

    with db.get_conn() as conn:
        deltas = [row["delta_days"] for row in conn.execute("SELECT delta_days FROM pro_grant_log ORDER BY id")]
    assert deltas == [30, -7, -999]


def test_pro_adjust_is_owner_only(client, monkeypatch):
    import auth, db
    # a plain admin (not owner) is rejected
    db.grant_admin("admin-1", "someone", "2026-01-01T00:00:00.000Z")
    db.create_session("s-admin", "admin-1", False, auth._now_iso(), "2099-01-01T00:00:00.000Z")
    client.set_cookie(auth.SESSION_COOKIE, "s-admin")
    r = client.post("/api/admin/users/target-1/pro/adjust", json={"days": 30})
    assert r.status_code == 403


def test_pro_adjust_rejects_zero_days(client, monkeypatch):
    _login_as_owner(client, monkeypatch)
    r = client.post("/api/admin/users/target-1/pro/adjust", json={"days": 0})
    assert r.status_code == 400


def test_admin_grant_admin_notifies_target(client, monkeypatch):
    import auth
    import db

    monkeypatch.setattr(config, "OWNER_PLAYFAB_ID", "player-42")
    _login_as_owner(client, monkeypatch, playfab_id="player-42")
    db.record_login_event("player-99", False, "transfer", auth._now_iso())

    r = client.put("/api/admin/users/player-99/admin")
    assert r.status_code == 200

    items = db.list_notifications("player-99")
    assert len(items) == 1
    assert items[0]["type"] == "admin_granted"


def test_admin_revoke_admin_notifies_target(client, monkeypatch):
    import auth
    import db

    monkeypatch.setattr(config, "OWNER_PLAYFAB_ID", "player-42")
    _login_as_owner(client, monkeypatch, playfab_id="player-42")
    db.record_login_event("player-99", False, "transfer", auth._now_iso())
    db.grant_admin("player-99", "player-42", auth._now_iso())

    r = client.delete("/api/admin/users/player-99/admin")
    assert r.status_code == 200

    items = db.list_notifications("player-99")
    assert items[0]["type"] == "admin_revoked"


def test_admin_pro_adjust_notifies_target(client, monkeypatch):
    import auth
    import db

    monkeypatch.setattr(config, "OWNER_PLAYFAB_ID", "player-42")
    _login_as_owner(client, monkeypatch, playfab_id="player-42")
    db.record_login_event("player-99", False, "transfer", auth._now_iso())

    r = client.post("/api/admin/users/player-99/pro/adjust", json={"days": 7})
    assert r.status_code == 200

    items = db.list_notifications("player-99")
    assert items[0]["type"] == "pro_adjusted"


def test_admin_pro_revoke_notifies_target(client, monkeypatch):
    import auth
    import db

    monkeypatch.setattr(config, "OWNER_PLAYFAB_ID", "player-42")
    _login_as_owner(client, monkeypatch, playfab_id="player-42")
    db.record_login_event("player-99", False, "transfer", auth._now_iso())
    db.extend_pro_subscription("player-99", 5, auth._now_iso())

    r = client.delete("/api/admin/users/player-99/pro")
    assert r.status_code == 200

    items = db.list_notifications("player-99")
    assert items[0]["type"] == "pro_revoked"


def test_get_notifications_requires_login(client):
    r = client.get("/api/notifications")
    assert r.status_code == 401


def test_get_notifications_returns_own_items_and_unread_count(client, monkeypatch):
    import auth
    import db

    db.create_session("test-session", "player-1", False, auth._now_iso(), "2099-01-01T00:00:00.000Z")
    client.set_cookie(auth.SESSION_COOKIE, "test-session")

    db.create_notification("player-1", "pro_activated", "msg", auth._now_iso())
    db.create_notification("player-2", "pro_activated", "someone else's", auth._now_iso())

    r = client.get("/api/notifications")
    assert r.status_code == 200
    body = r.get_json()
    assert body["unread_count"] == 1
    assert len(body["items"]) == 1
    assert body["items"][0]["message"] == "msg"


def test_mark_notification_read_route(client, monkeypatch):
    import auth
    import db

    db.create_session("test-session", "player-1", False, auth._now_iso(), "2099-01-01T00:00:00.000Z")
    client.set_cookie(auth.SESSION_COOKIE, "test-session")
    db.create_notification("player-1", "pro_activated", "msg", auth._now_iso())
    notif_id = db.list_notifications("player-1")[0]["id"]

    r = client.post(f"/api/notifications/{notif_id}/read")
    assert r.status_code == 200
    assert db.unread_notification_count("player-1") == 0


def test_mark_all_notifications_read_route(client, monkeypatch):
    import auth
    import db

    db.create_session("test-session", "player-1", False, auth._now_iso(), "2099-01-01T00:00:00.000Z")
    client.set_cookie(auth.SESSION_COOKIE, "test-session")
    db.create_notification("player-1", "pro_activated", "msg1", auth._now_iso())
    db.create_notification("player-1", "pro_expiring", "msg2", auth._now_iso())

    r = client.post("/api/notifications/read-all")
    assert r.status_code == 200
    assert db.unread_notification_count("player-1") == 0


def test_notifications_all_route_paginates(client, monkeypatch):
    import auth
    import db

    db.create_session("test-session", "player-1", False, auth._now_iso(), "2099-01-01T00:00:00.000Z")
    client.set_cookie(auth.SESSION_COOKIE, "test-session")
    for i in range(15):
        db.create_notification("player-1", "pro_activated", f"msg{i}", auth._now_iso())
    db.create_notification("player-2", "pro_activated", "not mine", auth._now_iso())

    r = client.get("/api/notifications/all?page=1&limit=10")
    assert r.status_code == 200
    body = r.get_json()
    assert body["total"] == 15
    assert len(body["rows"]) == 10
    assert body["page"] == 1
    assert body["limit"] == 10

    r2 = client.get("/api/notifications/all?page=2&limit=10")
    assert len(r2.get_json()["rows"]) == 5


def test_notifications_all_route_requires_login(client):
    r = client.get("/api/notifications/all")
    assert r.status_code == 401


def test_notifications_table_not_in_unauthenticated_export(client, monkeypatch):
    _login_as_owner(client, monkeypatch)  # even owner can't get it via the public CSV route
    r = client.get("/api/export/notifications.csv")
    assert r.status_code == 404


def test_admin_users_payload_includes_pro_expiry(client, monkeypatch):
    import auth, db
    _login_as_owner(client, monkeypatch)
    monkeypatch.setattr(auth, "_now_iso", lambda: "2026-01-01T00:00:00.000Z")
    db.extend_pro_subscription("target-1", 10, "2026-01-01T00:00:00.000Z")
    # target-1 must appear in registered_accounts (it reads login_events); seed one:
    db.record_login_event("target-1", False, "transfer", "2026-01-01T00:00:00.000Z")
    rows = client.get("/api/admin/users").get_json()
    row = next(r for r in rows if r["playfab_id"] == "target-1")
    assert row["pro_expires_at"] == "2026-01-11T00:00:00.000Z"


def test_pro_tables_are_not_unauthenticated_exportable(client, monkeypatch):
    _login_as_owner(client, monkeypatch)  # even owner can't get them via the public CSV route
    for t in ("pro_subscriptions", "pro_purchases", "pro_grant_log"):
        assert client.get(f"/api/export/{t}.csv").status_code == 404


def test_pro_alone_does_not_grant_market_access(client):
    """Post-launch, Stocks/Gems are hidden even for Pro -- only an explicit
    owner grant (or owner/admin) unlocks them."""
    import auth
    import db

    _login_as_plain_pro(client, playfab_id="player-99")
    assert client.get("/api/admin/stocks").status_code == 403
    assert client.get("/api/admin/gems").status_code == 403

    db.grant_stock_access("player-99", "granter", auth._now_iso())
    db.grant_gem_access("player-99", "granter", auth._now_iso())
    assert client.get("/api/admin/stocks").status_code == 200
    assert client.get("/api/admin/gems").status_code == 200


def test_auth_me_includes_has_secret_access_field(client, monkeypatch):
    import auth
    import db

    monkeypatch.setattr(config, "OWNER_PLAYFAB_ID", "player-42")
    db.create_session("sess-1", "player-99", False, auth._now_iso(), "2099-01-01T00:00:00.000Z")
    db.grant_secret_access("player-99", "player-42", auth._now_iso())
    client.set_cookie(auth.SESSION_COOKIE, "sess-1")

    r = client.get("/api/auth/me")
    assert r.status_code == 200
    assert r.get_json()["has_secret_access"] is True


def test_auth_me_includes_effective_page_access_fields(client, monkeypatch):
    import auth
    import db

    monkeypatch.setattr(config, "OWNER_PLAYFAB_ID", "player-42")
    db.create_session("sess-1", "player-99", False, auth._now_iso(), "2099-01-01T00:00:00.000Z")
    client.set_cookie(auth.SESSION_COOKIE, "sess-1")
    db.extend_pro_subscription("player-99", 1, auth._now_iso())

    # Pro no longer implies market access -- both are grant-only now.
    body = client.get("/api/auth/me").get_json()
    assert body["has_stock_access"] is False
    assert body["has_gem_access"] is False

    db.grant_stock_access("player-99", "granter", auth._now_iso())
    db.grant_gem_access("player-99", "granter", auth._now_iso())
    body = client.get("/api/auth/me").get_json()
    assert body["has_stock_access"] is True
    assert body["has_gem_access"] is True


def test_secret_access_grant_and_revoke_round_trip(client, monkeypatch):
    import auth
    import db

    monkeypatch.setattr(config, "OWNER_PLAYFAB_ID", "player-42")
    _login_as_owner(client, monkeypatch, playfab_id="player-42")
    db.record_login_event("player-99", False, "transfer", auth._now_iso())

    r = client.put("/api/admin/users/player-99/secret-access")
    assert r.status_code == 200
    assert db.has_secret_access("player-99") is True

    r = client.delete("/api/admin/users/player-99/secret-access")
    assert r.status_code == 200
    assert db.has_secret_access("player-99") is False


def test_secret_access_grant_rejects_owner_playfab_id(client, monkeypatch):
    monkeypatch.setattr(config, "OWNER_PLAYFAB_ID", "player-42")
    _login_as_owner(client, monkeypatch, playfab_id="player-42")

    r = client.put("/api/admin/users/player-42/secret-access")
    assert r.status_code == 400
    assert r.get_json() == {"error": "cannot_modify_owner"}


def test_secret_access_grant_requires_owner_not_just_admin(client, monkeypatch):
    import auth
    import db

    db.create_session("test-admin-session", "player-99", False, auth._now_iso(), "2099-01-01T00:00:00.000Z")
    db.grant_admin("player-99", "owner-id", auth._now_iso())
    client.set_cookie(auth.SESSION_COOKIE, "test-admin-session")

    r = client.put("/api/admin/users/someone-else/secret-access")
    assert r.status_code == 403


def test_admin_export_db_full_scope_owner_includes_secret_access_grants(client, monkeypatch):
    _login_as_owner(client, monkeypatch)

    r = client.get("/api/admin/export-db?scope=full")
    assert r.status_code == 200
    tables = _tables_in_sqlite_export(r.data)
    assert "secret_access_grants" in tables
    assert "stock_access_grants" in tables
    assert "gem_access_grants" in tables


def test_admin_export_db_full_scope_delegated_admin_omits_secret_access_grants(client):
    import auth
    import db

    db.create_session("test-admin-session", "player-99", False, auth._now_iso(), "2099-01-01T00:00:00.000Z")
    db.grant_admin("player-99", "owner-id", auth._now_iso())
    client.set_cookie(auth.SESSION_COOKIE, "test-admin-session")

    r = client.get("/api/admin/export-db?scope=full")
    assert r.status_code == 200
    tables = _tables_in_sqlite_export(r.data)
    assert "secret_access_grants" not in tables
    assert "stock_access_grants" not in tables
    assert "gem_access_grants" not in tables


def test_admin_anonymous_trades_requires_login(client):
    r = client.get("/api/admin/anonymous-trades")
    assert r.status_code == 401


def test_admin_anonymous_trades_rejects_plain_session(client, monkeypatch):
    import auth
    import db

    db.create_session("test-non-owner", "someone-else", False, auth._now_iso(), "2099-01-01T00:00:00.000Z")
    client.set_cookie(auth.SESSION_COOKIE, "test-non-owner")

    r = client.get("/api/admin/anonymous-trades")
    assert r.status_code == 403


def test_admin_anonymous_trades_allowed_for_granted_admin(client, monkeypatch):
    import auth
    import db

    db.create_session("test-admin-session", "player-99", False, auth._now_iso(), "2099-01-01T00:00:00.000Z")
    db.grant_admin("player-99", "owner-id", auth._now_iso())
    client.set_cookie(auth.SESSION_COOKIE, "test-admin-session")

    r = client.get("/api/admin/anonymous-trades")
    assert r.status_code == 200


def test_admin_anonymous_trades_returns_matched_candidate(client, monkeypatch):
    import db

    _login_as_owner(client, monkeypatch)

    with db.get_conn() as conn:
        conn.execute(
            "INSERT INTO player_snapshots (username, fetched_at, elix_balance, portfolio_elix) "
            "VALUES ('owner', '2026-01-01T00:00:00+00:00', 5000000.0, 5000000.0)"
        )
        conn.execute(
            "INSERT INTO player_snapshots (username, fetched_at, elix_balance, portfolio_elix) "
            "VALUES ('owner', '2026-01-01T00:02:00+00:00', 4000000.0, 4000000.0)"
        )
        conn.execute(
            "INSERT INTO dex_feed (at, trader, anonymous, buyback, side, ticker, token_amount, elix_amount, price) "
            "VALUES ('2026-01-01T00:01:00Z', NULL, 1, 0, 'buy', 'CLOAK', 4200.0, 1000000.0, 238.1)"
        )

    r = client.get("/api/admin/anonymous-trades")
    assert r.status_code == 200
    body = r.get_json()
    assert body["total"] == 1
    assert body["page"] == 1
    assert body["rows"][0]["status"] == "matched"
    assert body["rows"][0]["candidates"] == [{"username": "owner", "confidence_pct": 100.0}]


def test_admin_anonymous_trades_empty(client, monkeypatch):
    _login_as_owner(client, monkeypatch)
    r = client.get("/api/admin/anonymous-trades")
    assert r.status_code == 200
    assert r.get_json() == {"rows": [], "total": 0, "page": 1, "limit": 50}


def _tables_in_sqlite_export(data: bytes) -> set[str]:
    """Test helper: write a query response's raw bytes to a temp file and
    read back its table list -- the export route's actual output format,
    not JSON, so this is how every export test inspects what shipped."""
    import sqlite3
    import tempfile

    with tempfile.NamedTemporaryFile(suffix=".db") as tmp:
        tmp.write(data)
        tmp.flush()
        conn = sqlite3.connect(tmp.name)
        try:
            rows = conn.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()
        finally:
            conn.close()
    return {row[0] for row in rows}


def test_admin_export_db_requires_login(client):
    r = client.get("/api/admin/export-db")
    assert r.status_code == 401


def test_admin_export_db_requires_admin(client, monkeypatch):
    import auth
    import db

    db.create_session("test-non-admin", "someone-else", False, auth._now_iso(), "2099-01-01T00:00:00.000Z")
    client.set_cookie(auth.SESSION_COOKIE, "test-non-admin")

    r = client.get("/api/admin/export-db")
    assert r.status_code == 403


def test_admin_export_db_invalid_scope_returns_400(client, monkeypatch):
    _login_as_owner(client, monkeypatch)

    r = client.get("/api/admin/export-db?scope=bogus")
    assert r.status_code == 400


def test_admin_export_db_full_scope_for_delegated_admin_omits_owner_only_tables(client):
    import auth
    import db

    db.create_session("test-admin-session", "player-99", False, auth._now_iso(), "2099-01-01T00:00:00.000Z")
    db.grant_admin("player-99", "owner-id", auth._now_iso())
    client.set_cookie(auth.SESSION_COOKIE, "test-admin-session")

    r = client.get("/api/admin/export-db?scope=full")
    assert r.status_code == 200
    tables = _tables_in_sqlite_export(r.data)
    assert "snapshots" in tables
    assert "stock_prices" in tables
    assert "admin_grants" not in tables
    assert "stock_access_grants" not in tables
    assert "gem_access_grants" not in tables
    assert "login_events" not in tables
    assert "login_requests" not in tables
    assert "auth_sessions" not in tables


def test_admin_export_db_full_scope_for_owner_includes_owner_only_tables(client, monkeypatch):
    _login_as_owner(client, monkeypatch)

    r = client.get("/api/admin/export-db?scope=full")
    assert r.status_code == 200
    tables = _tables_in_sqlite_export(r.data)
    assert "admin_grants" in tables
    assert "stock_access_grants" in tables
    assert "gem_access_grants" in tables
    assert "login_events" in tables
    assert "login_requests" in tables
    assert "auth_sessions" not in tables  # never included, even for the owner


def test_admin_export_db_crypto_scope_excludes_stock_and_infra_tables(client, monkeypatch):
    _login_as_owner(client, monkeypatch)

    r = client.get("/api/admin/export-db?scope=crypto")
    assert r.status_code == 200
    tables = _tables_in_sqlite_export(r.data)
    assert "snapshots" in tables
    assert "player_display_names" in tables
    assert "stock_prices" not in tables
    assert "stock_price_history" not in tables
    assert "stock_trade_feed" not in tables
    assert "gem_prices" not in tables
    assert "gem_price_history" not in tables
    assert "admin_grants" not in tables
    assert "auth_sessions" not in tables


def test_admin_export_db_stock_scope_excludes_crypto_and_infra_tables(client, monkeypatch):
    _login_as_owner(client, monkeypatch)

    r = client.get("/api/admin/export-db?scope=stock")
    assert r.status_code == 200
    tables = _tables_in_sqlite_export(r.data)
    assert "stock_prices" in tables
    assert "stock_trade_feed" in tables
    assert "snapshots" not in tables
    assert "gem_prices" not in tables
    assert "gem_price_history" not in tables
    assert "admin_grants" not in tables
    assert "auth_sessions" not in tables


def test_admin_export_db_stock_scope_includes_earnings_tables(client, monkeypatch):
    import db

    _login_as_owner(client, monkeypatch)
    with db.get_conn() as conn:
        conn.execute(
            "INSERT INTO earnings_reports (symbol, id, period_label) VALUES ('AMBR', 1, 'Jul 2026')"
        )
        conn.execute(
            "INSERT INTO earnings_upcoming (symbol, period_label, report_date, fetched_at) "
            "VALUES ('AMBR', 'Aug 2026', '2026-08-10T16:00:00.000Z', '2026-08-05T00:00:00Z')"
        )

    r = client.get("/api/admin/export-db?scope=stock")
    assert r.status_code == 200
    tables = _tables_in_sqlite_export(r.data)
    assert "earnings_reports" in tables
    assert "earnings_upcoming" in tables


def test_admin_export_db_gem_scope_excludes_crypto_and_stock_tables(client, monkeypatch):
    _login_as_owner(client, monkeypatch)

    r = client.get("/api/admin/export-db?scope=gem")
    assert r.status_code == 200
    tables = _tables_in_sqlite_export(r.data)
    assert "gem_prices" in tables
    assert "gem_price_history" in tables
    assert "snapshots" not in tables
    assert "stock_prices" not in tables
    assert "stock_trade_feed" not in tables
    assert "admin_grants" not in tables
    assert "auth_sessions" not in tables


def test_admin_export_db_full_scope_includes_gem_tables(client, monkeypatch):
    _login_as_owner(client, monkeypatch)

    r = client.get("/api/admin/export-db?scope=full")
    assert r.status_code == 200
    tables = _tables_in_sqlite_export(r.data)
    assert "gem_prices" in tables
    assert "gem_price_history" in tables


def test_admin_export_db_scrubs_dropped_table_bytes_not_just_names(client, monkeypatch):
    import auth
    import db

    db.create_session("test-admin-session", "player-99", False, auth._now_iso(), "2099-01-01T00:00:00.000Z")
    db.grant_admin("player-99", "owner-id", auth._now_iso())
    client.set_cookie(auth.SESSION_COOKIE, "test-admin-session")

    # A second, distinctive session -- this is the row that must not survive
    # anywhere in the delivered bytes, not just be absent from sqlite_master.
    marker_session_id = "OWNERSECRET-MUST-NOT-LEAK-0001"
    db.create_session(marker_session_id, "owner-id", True, auth._now_iso(), "2099-01-01T00:00:00.000Z")

    r = client.get("/api/admin/export-db?scope=full")
    assert r.status_code == 200
    assert marker_session_id.encode() not in r.data


def test_admin_export_db_rate_limited_after_three_requests(client, monkeypatch):
    _login_as_owner(client, monkeypatch)

    for _ in range(3):
        r = client.get("/api/admin/export-db?scope=crypto")
        assert r.status_code == 200

    r = client.get("/api/admin/export-db?scope=crypto")
    assert r.status_code == 429


def test_admin_export_db_copies_all_rows_across_chunk_boundary(client, monkeypatch):
    """_copy_table_chunked's rowid-keyset loop must not drop or duplicate
    rows at a chunk boundary -- shrink the chunk size so 10 rows spans
    several batches (3+3+3+1) without needing a slow real-size insert."""
    import sqlite3
    import tempfile

    import app as appmod
    import db

    monkeypatch.setattr(appmod, "_EXPORT_CHUNK_ROWS", 3)
    with db.get_conn() as conn:
        for i in range(10):
            conn.execute("INSERT OR IGNORE INTO chart_points (t, p) VALUES (?, ?)", (f"t{i}", float(i)))

    _login_as_owner(client, monkeypatch)
    r = client.get("/api/admin/export-db?scope=full")
    assert r.status_code == 200

    with tempfile.NamedTemporaryFile(suffix=".db") as tmp:
        tmp.write(r.data)
        tmp.flush()
        conn = sqlite3.connect(tmp.name)
        try:
            rows = conn.execute("SELECT t, p FROM chart_points ORDER BY p").fetchall()
        finally:
            conn.close()
    assert rows == [(f"t{i}", float(i)) for i in range(10)]


def test_admin_export_db_preserves_table_indexes(client, monkeypatch):
    """The old backup()+DROP+VACUUM mechanism copied index definitions for
    free via the raw file backup; the new schema-replay mechanism has to
    explicitly recreate them (_copy_table_chunked only copies rows) --
    verify at least one known index survives into the export."""
    import sqlite3
    import tempfile

    _login_as_owner(client, monkeypatch)

    r = client.get("/api/admin/export-db?scope=crypto")
    assert r.status_code == 200

    with tempfile.NamedTemporaryFile(suffix=".db") as tmp:
        tmp.write(r.data)
        tmp.flush()
        conn = sqlite3.connect(tmp.name)
        try:
            indexes = {row[0] for row in conn.execute("SELECT name FROM sqlite_master WHERE type='index'")}
        finally:
            conn.close()
    assert indexes, "export should preserve at least one index from a table with an explicit CREATE INDEX"


def test_admin_gems_requires_login(client):
    r = client.get("/api/admin/gems")
    assert r.status_code == 401


def test_admin_gems_allows_logged_in_user(client, monkeypatch):
    import auth
    import db

    db.create_session("test-plain-gems", "player-1", False, auth._now_iso(), "2099-01-01T00:00:00.000Z")
    client.set_cookie(auth.SESSION_COOKIE, "test-plain-gems")
    db.extend_pro_subscription("player-1", 30, auth._now_iso())
    db.grant_stock_access("player-1", "granter", auth._now_iso())
    db.grant_gem_access("player-1", "granter", auth._now_iso())

    r = client.get("/api/admin/gems")
    assert r.status_code == 200


def test_admin_gems_empty(client, monkeypatch):
    _login_as_owner(client, monkeypatch)
    r = client.get("/api/admin/gems")
    assert r.status_code == 200
    assert r.get_json() == []


def test_admin_gems_structure_requires_login(client):
    r = client.get("/api/admin/gems/structure")
    assert r.status_code == 401


def test_admin_gems_structure_allows_logged_in_user(client, monkeypatch):
    import auth
    import db

    db.create_session("test-plain-gems-structure", "player-1", False, auth._now_iso(), "2099-01-01T00:00:00.000Z")
    client.set_cookie(auth.SESSION_COOKIE, "test-plain-gems-structure")
    db.extend_pro_subscription("player-1", 30, auth._now_iso())
    db.grant_stock_access("player-1", "granter", auth._now_iso())
    db.grant_gem_access("player-1", "granter", auth._now_iso())

    r = client.get("/api/admin/gems/structure")
    assert r.status_code == 200


def test_admin_gems_structure_is_not_captured_as_gem_type(client, monkeypatch):
    _login_as_owner(client, monkeypatch)
    r = client.get("/api/admin/gems/structure")
    assert r.status_code == 200
    assert r.get_json() == {"gems": [], "correlation": {"observations": 0, "ready": False, "pairs": []}}


def test_admin_gems_commodities_requires_login(client):
    r = client.get("/api/admin/gems/commodities")
    assert r.status_code == 401


def test_admin_gems_commodities_is_not_captured_as_gem_type(client, monkeypatch):
    _login_as_owner(client, monkeypatch)
    r = client.get("/api/admin/gems/commodities")
    assert r.status_code == 200
    assert r.get_json() == []


def test_admin_gems_economy_requires_login(client):
    r = client.get("/api/admin/gems/economy")
    assert r.status_code == 401


def test_admin_gems_economy_is_not_captured_as_gem_type(client, monkeypatch):
    _login_as_owner(client, monkeypatch)
    r = client.get("/api/admin/gems/economy")
    assert r.status_code == 200
    assert r.get_json() is None


def test_pawn_history_owner_gets_rows_in_window(client, monkeypatch):
    from datetime import datetime, timedelta, timezone
    import db
    _login_as_owner(client, monkeypatch)
    now = datetime.now(timezone.utc)
    old = (now - timedelta(days=10)).isoformat()
    new = (now - timedelta(hours=1)).isoformat()
    db.store_pawn_rate_snapshot(old, {"pawnRate": 0.45})
    db.store_pawn_rate_snapshot(new, {"pawnRate": 0.28, "marketCondition": "SOFT"})
    db.store_gem_supply_snapshot(new, {"totalRaw": 5}, None)
    db.store_economy_snapshot(new, {"pawnPool": {"currentRate": 0.3, "balance": 9}})
    body = client.get("/api/admin/gems/pawn-history?hours=48").get_json()
    assert [r["pawn_rate"] for r in body["pawnRate"]] == [0.28]
    assert [r["total_raw"] for r in body["supply"]] == [5.0]
    assert body["economyPawnPool"][0]["pawn_pool_rate"] == 0.3
    assert body["economyPawnPool"][0]["pawn_pool_balance"] == 9.0
    wide = client.get("/api/admin/gems/pawn-history?hours=2160").get_json()
    assert [r["pawn_rate"] for r in wide["pawnRate"]] == [0.45, 0.28]


def test_pawn_history_plain_user_forbidden(client):
    _login_as_plain(client)
    assert client.get("/api/admin/gems/pawn-history").status_code == 403


def test_pawn_history_gem_grant_holder_allowed(client):
    import db
    _login_as_plain(client)
    db.grant_gem_access("plain-player", "owner", "2026-01-01T00:00:00.000Z")
    assert client.get("/api/admin/gems/pawn-history").status_code == 200


def test_pawn_history_bad_hours_400_and_clamp(client, monkeypatch):
    _login_as_owner(client, monkeypatch)
    r = client.get("/api/admin/gems/pawn-history?hours=abc")
    assert r.status_code == 400 and r.get_json() == {"error": "invalid_hours"}
    assert client.get("/api/admin/gems/pawn-history?hours=0").status_code == 200
    assert client.get("/api/admin/gems/pawn-history?hours=99999").status_code == 200


def test_pawn_history_anonymous_401(client):
    assert client.get("/api/admin/gems/pawn-history").status_code == 401


def test_admin_gems_reserve_identity_requires_login(client):
    r = client.get("/api/admin/gems/reserve-identity")
    assert r.status_code == 401


def test_admin_gems_reserve_identity_is_not_captured_as_gem_type(client, monkeypatch):
    _login_as_owner(client, monkeypatch)
    r = client.get("/api/admin/gems/reserve-identity")
    assert r.status_code == 200
    assert r.get_json() == {"gems": []}


def test_admin_gems_stock_sector_correlation_requires_login(client):
    r = client.get("/api/admin/gems/stock-sector-correlation")
    assert r.status_code == 401


def test_admin_gems_stock_sector_correlation_is_not_captured_as_gem_type(client, monkeypatch):
    _login_as_owner(client, monkeypatch)
    r = client.get("/api/admin/gems/stock-sector-correlation")
    assert r.status_code == 200
    assert r.get_json() == {"gems": []}


def test_admin_gems_returns_latest_snapshot(client, monkeypatch):
    import db

    _login_as_owner(client, monkeypatch)
    with db.get_conn() as conn:
        conn.execute(
            "INSERT INTO gem_prices (gem_type, fetched_at, current_price, condition) "
            "VALUES ('Diamond', '2026-08-11T00:00:00Z', 11968.64, 'SCARCITY')"
        )

    r = client.get("/api/admin/gems")
    assert r.status_code == 200
    body = r.get_json()
    assert len(body) == 1
    assert body[0]["gem_type"] == "Diamond"
    assert body[0]["current_price"] == 11968.64


def test_admin_gems_index_allows_logged_in_user(client, monkeypatch):
    import auth
    import db

    db.create_session("test-plain-gems-index", "player-1", False, auth._now_iso(), "2099-01-01T00:00:00.000Z")
    client.set_cookie(auth.SESSION_COOKIE, "test-plain-gems-index")
    db.extend_pro_subscription("player-1", 30, auth._now_iso())
    db.grant_stock_access("player-1", "granter", auth._now_iso())
    db.grant_gem_access("player-1", "granter", auth._now_iso())

    r = client.get("/api/admin/gems/index")
    assert r.status_code == 200


def test_admin_gems_index_aggregates_across_gem_types(client, monkeypatch):
    import db

    _login_as_owner(client, monkeypatch)
    with db.get_conn() as conn:
        conn.execute(
            "INSERT INTO gem_prices (gem_type, fetched_at, reserve_cash, volume_today) "
            "VALUES ('Diamond', '2026-08-11T00:00:00Z', 100.0, 10.0)"
        )
        conn.execute(
            "INSERT INTO gem_prices (gem_type, fetched_at, reserve_cash, volume_today) "
            "VALUES ('Sapphire', '2026-08-11T00:00:00Z', 50.0, 5.0)"
        )

    r = client.get("/api/admin/gems/index")
    assert r.status_code == 200
    body = r.get_json()
    assert len(body) == 1
    assert body[0]["total_reserve_cash"] == 150.0
    assert body[0]["total_volume_today"] == 15.0


def test_admin_gem_detail_allows_logged_in_user(client, monkeypatch):
    import auth
    import db

    db.create_session("test-plain-gem-detail", "player-1", False, auth._now_iso(), "2099-01-01T00:00:00.000Z")
    client.set_cookie(auth.SESSION_COOKIE, "test-plain-gem-detail")
    db.extend_pro_subscription("player-1", 30, auth._now_iso())
    db.grant_stock_access("player-1", "granter", auth._now_iso())
    db.grant_gem_access("player-1", "granter", auth._now_iso())

    r = client.get("/api/admin/gems/Diamond")
    assert r.status_code == 404


def test_admin_gem_detail_unknown_gem_type_404s(client, monkeypatch):
    _login_as_owner(client, monkeypatch)
    r = client.get("/api/admin/gems/Ruby")
    assert r.status_code == 404
    assert r.get_json() == {"error": "unknown_gem_type"}


def test_admin_gem_detail_returns_latest_and_history(client, monkeypatch):
    import db

    _login_as_owner(client, monkeypatch)
    with db.get_conn() as conn:
        conn.execute(
            "INSERT INTO gem_prices (gem_type, fetched_at, current_price) "
            "VALUES ('Sapphire', '2026-08-11T00:00:00Z', 3137.35)"
        )
        conn.execute(
            "INSERT INTO gem_price_history (gem_type, timestamp, price, high, low, volume) "
            "VALUES ('Sapphire', '2026-08-10T23:00:00Z', 3000.0, 3050.0, 2950.0, 100)"
        )

    r = client.get("/api/admin/gems/Sapphire")
    assert r.status_code == 200
    body = r.get_json()
    assert body["latest"]["current_price"] == 3137.35
    assert len(body["history"]) == 1
    assert body["history"][0]["price"] == 3000.0


def test_admin_gem_event_history_requires_login(client):
    r = client.get("/api/admin/gems/Diamond/events")
    assert r.status_code == 401


def test_admin_gem_event_history_returns_events_for_gem_type(client, monkeypatch):
    import app as flaskapp

    _login_as_owner(client, monkeypatch)
    seen = []
    events = [{"kind": "condition", "fetched_at": "2026-07-14T03:00:00Z", "from": "Worn", "to": "Pristine"}]
    monkeypatch.setattr(flaskapp, "gem_event_history_for", lambda gem_type: seen.append(gem_type) or events)

    r = client.get("/api/admin/gems/Diamond/events")

    assert r.status_code == 200
    assert seen == ["Diamond"]
    assert r.get_json() == events


def test_admin_stocks_traders_list(client, monkeypatch):
    import db
    import app as flaskapp

    _login_as_owner(client, monkeypatch)
    monkeypatch.setattr(flaskapp, "stock_trader_trades", lambda _: pytest.fail("list route must use SQL aggregates"))
    db.store_stock_trades([{
        "id": 1, "stockId": "uuid", "symbol": "VNTR", "traderName": "Retail Trader",
        "traderType": "noise", "side": "buy", "quantity": 10.0,
        "price": 5.0, "priceImpact": 0.0, "priceAfter": 5.0,
        "timestamp": "2026-08-10T07:00:00.000Z",
    }])
    resp = client.get("/api/admin/stocks/traders")
    assert resp.status_code == 200
    body = resp.get_json()
    noise = next(t for t in body["traders"] if t["trader_type"] == "noise")
    assert noise["avg_price_impact"] == 0.0
    assert noise["net_flow"] == pytest.approx(1.0)  # the one trade is a buy (from `side`)
    assert "net_exposure" not in noise
    assert "total_pnl" not in noise


def test_admin_stocks_traders_impact_ranking(client, monkeypatch):
    import db

    _login_as_owner(client, monkeypatch)
    db.store_stock_trades([
        # Two sells (from `side`) for market_maker; price_after moves the
        # opposite way, the live-feed slippage shape. avg_price_impact is a
        # magnitude (unaffected); net_flow follows `side`.
        {"id": 1, "stockId": "uuid1", "symbol": "VNTR", "traderName": "Market Maker", "traderType": "market_maker", "side": "sell", "quantity": 10.0, "price": 100.0, "priceImpact": 0.01, "priceAfter": 105.0, "timestamp": "2026-08-10T07:00:00.000Z"},
        {"id": 2, "stockId": "uuid2", "symbol": "VNTR", "traderName": "Market Maker", "traderType": "market_maker", "side": "sell", "quantity": 10.0, "price": 100.0, "priceImpact": 0.03, "priceAfter": 110.0, "timestamp": "2026-08-10T07:01:00.000Z"},
    ])
    resp = client.get("/api/admin/stocks/traders")
    assert resp.status_code == 200
    body = resp.get_json()
    mm = next(t for t in body["traders"] if t["trader_type"] == "market_maker")
    assert mm["avg_price_impact"] == pytest.approx(0.02, abs=1e-9)
    assert mm["net_flow"] == pytest.approx(-1.0, abs=1e-9)  # both trades sell-direction (from `side`)


def test_admin_stock_trader_detail_unknown_404(client, monkeypatch):
    _login_as_owner(client, monkeypatch)
    resp = client.get("/api/admin/stocks/traders/not_a_real_persona")
    assert resp.status_code == 404


def test_admin_stock_trader_detail_liquidation_404(client, monkeypatch):
    import db

    _login_as_owner(client, monkeypatch)
    db.store_stock_trades([{
        "id": 1, "stockId": "uuid", "symbol": "VNTR", "traderName": "Harrison Rubin",
        "traderType": "liquidation", "side": "sell", "quantity": 1.0,
        "price": 5.0, "priceImpact": 0.0, "priceAfter": 5.0,
        "timestamp": "2026-08-10T07:00:00.000Z",
    }])
    resp = client.get("/api/admin/stocks/traders/liquidation")
    assert resp.status_code == 404


def test_admin_stock_trader_detail_known_persona(client, monkeypatch):
    import db

    _login_as_owner(client, monkeypatch)
    db.store_stock_trades([{
        "id": 1, "stockId": "uuid", "symbol": "VNTR", "traderName": "Retail Trader",
        "traderType": "noise", "side": "buy", "quantity": 10.0,
        "price": 5.0, "priceImpact": 0.0, "priceAfter": 5.0,
        "timestamp": "2026-08-10T07:00:00.000Z",
    }])
    resp = client.get("/api/admin/stocks/traders/noise")
    assert resp.status_code == 200
    body = resp.get_json()
    assert body["trader_name"] == "Retail Trader"
    assert body["trade_count"] == 1
    assert "positions" not in body
    assert "totals" not in body
    assert len(body["recent_trades"]) == 1
    assert body["avg_price_impact"] == 0.0
    assert body["net_flow"] is None


def _seed_persona_trades(conn, rows):
    """rows: (trader_type, symbol, at, price, price_after, quantity, price_impact)"""
    conn.executemany(
        "INSERT INTO stock_trade_feed (id, at, symbol, trader_name, trader_type, side, "
        "quantity, price, price_impact, price_after) "
        "VALUES (?, ?, ?, ?, ?, 'buy', ?, ?, ?, ?)",
        [
            (1000 + i, at, sym, tt, tt, qty, px, imp, pxa)
            for i, (tt, sym, at, px, pxa, qty, imp) in enumerate(rows)
        ],
    )


def test_admin_stocks_traders_drift_route(client, monkeypatch):
    import auth, db
    db.create_session("sess-drift", "player-1", False, auth._now_iso(), "2099-01-01T00:00:00.000Z")
    client.set_cookie(auth.SESSION_COOKIE, "sess-drift")
    db.extend_pro_subscription("player-1", 30, auth._now_iso())
    db.grant_stock_access("player-1", "granter", auth._now_iso())
    db.grant_gem_access("player-1", "granter", auth._now_iso())
    r = client.get("/api/admin/stocks/traders/drift")
    assert r.status_code == 200
    body = r.get_json()
    assert "personas" in body and "incomplete_days" in body
    # every AI persona present even with no data
    assert {p["trader_type"] for p in body["personas"]} >= {"noise", "apexCapital"}


def test_admin_stocks_persona_flow_requires_login(client):
    assert client.get("/api/admin/stocks/persona-flow").status_code == 401


def test_admin_stocks_persona_flow_returns_net_flow(client, monkeypatch):
    import app as flaskapp

    _login_as_owner(client, monkeypatch)
    expected = {"window_hours": 72, "since": "x", "by_persona": [], "by_symbol": {}}
    monkeypatch.setattr(flaskapp, "stock_persona_net_flow", lambda: expected)

    r = client.get("/api/admin/stocks/persona-flow")
    assert r.status_code == 200
    assert r.get_json() == expected


def test_admin_stock_trader_detail_includes_drift(client, monkeypatch):
    import auth, db
    db.create_session("sess-td", "player-1", False, auth._now_iso(), "2099-01-01T00:00:00.000Z")
    client.set_cookie(auth.SESSION_COOKIE, "sess-td")
    db.extend_pro_subscription("player-1", 30, auth._now_iso())
    db.grant_stock_access("player-1", "granter", auth._now_iso())
    db.grant_gem_access("player-1", "granter", auth._now_iso())
    with db.get_conn() as conn:
        _seed_persona_trades(conn, [
            ("noise", "MUZO", "2026-08-20T01:00:00.000Z", 100.0, 101.0, 5.0, 0.0008),
        ])
    r = client.get("/api/admin/stocks/traders/noise")
    assert r.status_code == 200
    body = r.get_json()
    assert "drift_history" in body and "drift" in body
    # drift is one persona's summary row (bounded single-persona compute,
    # FR6/FR7), not the whole-summary list -- shape check.
    drift = body["drift"]
    assert drift["trader_type"] == "noise"
    assert drift["flag"] in ("ok", "watch", "drift", "insufficient")
    assert set(drift["metrics"]) == {"buy_share", "mean_impact_bps", "iat_cv", "symbols"}


def test_admin_stocks_health_surfaces_breaches(client, monkeypatch):
    """The SPC surface: a real breach recorded by the daily check comes back
    out of the Health route, worst-first. Goes through db, not a stub, so the
    route and db.stock_baselines_status() stay in sync."""
    import db

    _login_as_owner(client, monkeypatch)
    db.stock_baseline_check("2026-09-08T00:00:00.000Z", _observations=[
        {"metric": "slippage.abs_pct", "scope": "market", "bucket": "A",
         "mode": "frozen", "observed": 0.0040},
        {"metric": "persona.buy_share", "scope": "dayTrader", "bucket": "A",
         "mode": "frozen", "observed": 0.499},
    ])

    r = client.get("/api/admin/stocks/health")

    assert r.status_code == 200
    body = r.get_json()["baselines"]
    assert body["breach_count"] == 1
    assert body["rows"][0]["metric"] == "slippage.abs_pct"
    assert body["rows"][0]["status"] == "breach"
    assert body["rows"][0]["upper"] == 0.00291
    assert body["rows"][1]["status"] == "ok"


def test_pro_checkout_creates_request_and_status_confirms_and_stacks(client, monkeypatch):
    import auth, db
    _login_as_plain(client)
    monkeypatch.setattr(auth, "_now_iso", lambda: "2026-01-01T00:00:00.000Z")
    with db.get_conn() as conn:
        conn.execute("INSERT INTO snapshots (at, elix_price) VALUES ('2026-01-01T00:00:00.000Z', 20.0)")

    monkeypatch.setattr(
        "partner_api.create_transfer_request",
        lambda **kw: {"id": "req-xyz", "deepLink": "game://pay/req-xyz", "expiresAt": "2026-01-01T01:00:00.000Z"},
    )
    r = client.post("/api/pro/checkout", json={"plan": "week"})
    assert r.status_code == 200
    body = r.get_json()
    assert body["request_id"] == "req-xyz"
    assert body["amount_elix"] == 600000  # $12M / 20 ELIX
    assert body["plan"] == "week"
    assert body["deep_link"] == "game://pay/req-xyz"
    assert body["qr_svg_data_uri"].startswith("data:image/svg+xml")

    # still pending upstream
    monkeypatch.setattr("partner_api.get_transfer_request", lambda rid: {"status": "pending"})
    s = client.get("/api/pro/checkout/status?request_id=req-xyz").get_json()
    assert s["status"] == "pending"

    # now paid
    monkeypatch.setattr(
        "partner_api.get_transfer_request",
        lambda rid: {"status": "confirmed", "fromPlayFabId": "plain-player"},
    )
    s = client.get("/api/pro/checkout/status?request_id=req-xyz").get_json()
    assert s["status"] == "confirmed"
    assert s["expires_at"] == "2026-01-08T00:00:00.000Z"

    # polling again does not double-extend
    s2 = client.get("/api/pro/checkout/status?request_id=req-xyz").get_json()
    assert s2["expires_at"] == "2026-01-08T00:00:00.000Z"

    with db.get_conn() as conn:
        txns = [dict(r) for r in conn.execute(
            "SELECT direction, purpose, status FROM payment_transactions ORDER BY id")]
    triples = [(t["direction"], t["purpose"], t["status"]) for t in txns]
    assert ("in", "pro_purchase", "confirmed") in triples


def test_pro_checkout_status_rejects_other_users_request(client, monkeypatch):
    import auth, db
    _login_as_plain(client)
    db.create_pro_purchase("req-other", "someone-else", "day", 10000, "2026-01-01T00:00:00.000Z")
    r = client.get("/api/pro/checkout/status?request_id=req-other")
    assert r.status_code == 403


def test_pro_checkout_unknown_plan(client, monkeypatch):
    _login_as_plain(client)
    r = client.post("/api/pro/checkout", json={"plan": "decade"})
    assert r.status_code == 400
    assert r.get_json() == {"error": "unknown_plan"}


def test_pro_checkout_requires_login(client):
    assert client.post("/api/pro/checkout", json={"plan": "day"}).status_code == 401


def test_demo_view_enter_and_exit_for_owner(client):
    import auth, db
    db.create_session("owner-s", "owner-1", True, auth._now_iso(), "2099-01-01T00:00:00.000Z")
    client.set_cookie(auth.SESSION_COOKIE, "owner-s")

    r = client.post("/api/auth/demo-view")
    assert r.status_code == 200 and r.get_json() == {"viewing_as_demo": True}
    assert db.get_session("owner-s")["view_as_demo"] == 1

    me = client.get("/api/auth/me").get_json()
    assert me["viewing_as_demo"] is True
    assert me["is_owner"] is False
    assert me["can_demo_view"] is True
    assert me["playfab_id"] == "__demo__"

    r = client.delete("/api/auth/demo-view")
    assert r.status_code == 200 and r.get_json() == {"viewing_as_demo": False}
    assert db.get_session("owner-s")["view_as_demo"] == 0


def test_demo_view_rejects_non_owner(client):
    import auth, db
    db.create_session("plain-s", "player-1", False, auth._now_iso(), "2099-01-01T00:00:00.000Z")
    client.set_cookie(auth.SESSION_COOKIE, "plain-s")

    assert client.post("/api/auth/demo-view").status_code == 403
    assert client.delete("/api/auth/demo-view").status_code == 403
    assert db.get_session("plain-s")["view_as_demo"] == 0

    me = client.get("/api/auth/me").get_json()
    assert me["can_demo_view"] is False


def test_demo_view_rejects_anonymous(client):
    # No cookie at all -- must be 403, not a 500 from a None session.
    assert client.post("/api/auth/demo-view").status_code == 403
    assert client.delete("/api/auth/demo-view").status_code == 403


def test_require_owner_route_blocked_in_demo_view_then_restored(client):
    import auth, db
    db.create_session("owner-s", "owner-1", True, auth._now_iso(), "2099-01-01T00:00:00.000Z")
    client.set_cookie(auth.SESSION_COOKIE, "owner-s")

    assert client.get("/api/admin/users").status_code == 200
    client.post("/api/auth/demo-view")
    assert client.get("/api/admin/users").status_code == 403
    client.delete("/api/auth/demo-view")
    assert client.get("/api/admin/users").status_code == 200


def test_pro_checkout_demo_grants_pro(client):
    import auth, db
    db.create_session("owner-s", "owner-1", True, auth._now_iso(), "2099-01-01T00:00:00.000Z")
    client.set_cookie(auth.SESSION_COOKIE, "owner-s")
    client.post("/api/auth/demo-view")
    with db.get_conn() as conn:
        conn.execute("INSERT INTO snapshots (at, elix_price) VALUES (?, 20.0)", (auth._now_iso(),))

    plan = next(iter(auth.config.PRO_PLANS))
    r = client.post("/api/pro/checkout/demo", json={"plan": plan})
    assert r.status_code == 200
    assert r.get_json()["status"] == "confirmed"
    assert db.pro_subscription_active("__demo__", auth._now_iso())

    me = client.get("/api/auth/me").get_json()
    assert me["is_pro"] is True


def test_pro_checkout_demo_rejects_normal_free_user(client):
    import auth, db
    db.create_session("plain-s", "player-1", False, auth._now_iso(), "2099-01-01T00:00:00.000Z")
    client.set_cookie(auth.SESSION_COOKIE, "plain-s")
    plan = next(iter(auth.config.PRO_PLANS))
    assert client.post("/api/pro/checkout/demo", json={"plan": plan}).status_code == 403


def test_pro_checkout_demo_unknown_plan(client):
    import auth, db
    db.create_session("owner-s", "owner-1", True, auth._now_iso(), "2099-01-01T00:00:00.000Z")
    client.set_cookie(auth.SESSION_COOKIE, "owner-s")
    client.post("/api/auth/demo-view")
    assert client.post("/api/pro/checkout/demo", json={"plan": "nope"}).status_code == 400


def test_admin_pro_adjust_works_on_demo_account(client):
    import auth, db
    db.create_session("owner-s", "owner-1", True, auth._now_iso(), "2099-01-01T00:00:00.000Z")
    client.set_cookie(auth.SESSION_COOKIE, "owner-s")
    db.ensure_demo_login_event("__demo__", auth._now_iso())

    r = client.post("/api/admin/users/__demo__/pro/adjust", json={"days": 10})
    assert r.status_code == 200
    assert db.pro_subscription_active("__demo__", auth._now_iso())
    with db.get_conn() as conn:
        log = conn.execute(
            "SELECT * FROM pro_grant_log WHERE playfab_id = '__demo__'"
        ).fetchall()
    assert len(log) == 1


def _seed_txns():
    import db
    db.record_payment_transaction(direction="in", purpose="pro_purchase", kind="elix", amount=50000.0, ticker=None,
        transfer_request_id="r-1", external_ref="n1", playfab_id="payer-1", memo="market-terminal pro week",
        status="confirmed", raw_response=None, now_iso="2026-01-02T00:00:00.000Z")
    db.record_payment_transaction(direction="in", purpose="login_buyin", kind="elix", amount=0.0001, ticker=None,
        transfer_request_id="r-2", external_ref="n2", playfab_id=None, memo="market-terminal login",
        status="created", raw_response=None, now_iso="2026-01-01T00:00:00.000Z")


def test_admin_payments_requires_owner(client, monkeypatch):
    assert client.get("/api/admin/payments").status_code == 401
    _login_as_plain(client)
    assert client.get("/api/admin/payments").status_code == 403


def test_admin_payments_lists_and_filters_for_owner(client, monkeypatch):
    _login_as_owner(client, monkeypatch)
    _seed_txns()
    body = client.get("/api/admin/payments").get_json()
    assert body["total"] == 2 and body["page"] == 1 and body["limit"] == 50
    assert body["rows"][0]["transfer_request_id"] == "r-1"  # newest first

    only_login = client.get("/api/admin/payments?purpose=login_buyin").get_json()
    assert only_login["total"] == 1 and only_login["rows"][0]["transfer_request_id"] == "r-2"

    p1 = client.get("/api/admin/payments?playfab_id=payer-1").get_json()
    assert p1["total"] == 1

    assert client.get("/api/admin/payments?direction=sideways").status_code == 400
    assert client.get("/api/admin/payments?purpose=bribe").status_code == 400


def test_admin_payout_owner_only_validated_and_logged(client, monkeypatch):
    import db
    import partner_api
    good = {"kind": "token", "ticker": "obsd", "playfab_id": "A1B2C3D4E5F60718",
            "amount": 75_000_000, "idempotency_key": "key-12345678", "memo": "one-off"}
    assert client.post("/api/admin/payouts", json=good).status_code == 401
    _login_as_plain(client)
    assert client.post("/api/admin/payouts", json=good).status_code == 403

    _login_as_owner(client, monkeypatch)
    monkeypatch.setattr(partner_api, "configured", lambda: True)
    calls = []
    monkeypatch.setattr(partner_api, "create_payout", lambda **kw: calls.append(kw) or {"status": "paid"})
    for bad in ({"kind": "btc"}, {"kind": "token", "ticker": ""}, {"playfab_id": "x/../y"},
                {"amount": 0}, {"amount": True}, {"amount": "75"}, {"idempotency_key": "short"}):
        assert client.post("/api/admin/payouts", json={**good, **bad}).status_code == 400, bad
    assert calls == []

    r = client.post("/api/admin/payouts", json=good)
    assert r.status_code == 200 and r.get_json()["ok"] is True
    assert calls == [{"to_playfab_id": "A1B2C3D4E5F60718", "amount": 75_000_000, "kind": "token",
                      "ticker": "OBSD", "external_ref": "owner_payout_key-12345678", "memo": "one-off",
                      "idempotency_key": "key-12345678"}]

    monkeypatch.setattr(partner_api, "create_payout", lambda **kw: None)
    assert client.post("/api/admin/payouts", json={**good, "kind": "elix"}).status_code == 502

    log = client.get("/api/admin/payments?purpose=owner_payout").get_json()
    assert [(t["status"], t["kind"], t["ticker"], t["memo"]) for t in log["rows"]] == \
        [("error", "elix", None, "one-off"), ("paid", "token", "OBSD", "one-off")]
    with db.get_conn() as conn:
        assert conn.execute("SELECT COUNT(*) FROM payment_transactions").fetchone()[0] == 2


def test_payment_transactions_not_publicly_exportable(client, monkeypatch):
    _login_as_owner(client, monkeypatch)
    assert client.get("/api/export/payment_transactions.csv").status_code == 404


def test_payment_transactions_in_owner_only_export_bucket():
    import app as flaskapp
    assert "payment_transactions" in flaskapp.OWNER_ONLY_EXPORT_TABLES
    assert "payment_transactions" not in flaskapp.EXPORTABLE_TABLES


def test_token_full_events_combines_all_three_sources(client):
    import db

    _login_as_plain_pro(client)
    db.record_token_creation_if_new("AAA", "2026-06-01T00:00:00Z", "2026-06-02T00:00:00Z")
    with db.get_conn() as conn:
        conn.execute(
            "INSERT INTO dex_feed (at, trader, anonymous, buyback, side, ticker, token_amount, elix_amount, price) "
            "VALUES ('2026-07-01T00:00:00Z', 'owner', 0, 1, 'buy', 'AAA', 5, 50, 10)",
        )
    db.store_token_owner_snapshot("AAA", {"token": {"vestClaimed": 0.0}}, "2026-08-01T00:00:00Z")
    db.store_token_owner_snapshot("AAA", {"token": {"vestClaimed": 12.0}}, "2026-08-02T00:00:00Z")

    events = client.get("/api/token/AAA/full").get_json()["events"]
    kinds = [e["kind"] for e in events]

    assert [e["timestamp"] for e in events] == sorted(e["timestamp"] for e in events)
    assert set(kinds) == {"token-creation", "buyback", "vest-claim"}
    # creation (2026-06) precedes buyback (2026-07) precedes vest-claim (2026-08)
    assert kinds == ["token-creation", "buyback", "vest-claim"]


def test_token_full_events_empty_for_unknown_ticker(client):
    _login_as_plain(client)
    assert client.get("/api/token/NOPE/full").get_json()["events"] == []


def test_player_renames_requires_owner(client):
    r = client.get("/api/admin/player-renames")
    assert r.status_code in (401, 403)


def test_player_ids_is_owner_only_even_for_admins(client):
    import auth
    import db
    assert client.get("/api/admin/player-ids").status_code in (401, 403)
    db.create_session("pid-admin-session", "player-99", False, auth._now_iso(), "2099-01-01T00:00:00.000Z")
    db.grant_admin("player-99", "owner-id", auth._now_iso())
    client.set_cookie(auth.SESSION_COOKIE, "pid-admin-session")
    assert client.get("/api/admin/player-ids").status_code == 403


def test_player_ids_groups_current_and_past_names(client, monkeypatch):
    _login_as_owner(client, monkeypatch)
    import db
    pid, other = "0123456789ABCDEF", "FEDCBA9876543210"
    db.record_player_ids("hall_of_tape", [(pid, "KSolo")], "2026-11-01T00:00:00+00:00")
    db.record_player_ids("gems_listings", [(pid, "SoloK"), (other, "Lonely")], "2026-11-02T00:00:00+00:00")
    db.record_player_ids("gems_listings", [(pid, "solok")], "2026-11-03T00:00:00+00:00")   # case-only: not a past name
    with db.get_conn() as conn:
        conn.execute("INSERT INTO player_snapshots (username, fetched_at, elix_balance, portfolio_elix) "
                     "VALUES ('KSolo', 't', 1, 1)")
    players = client.get("/api/admin/player-ids").get_json()["players"]
    assert [p["playfab_id"] for p in players] == [pid, other]              # renamed first
    p = players[0]
    assert p["current_name"].lower() == "solok" and p["current_on_obsidian"] is False
    assert [(n["name"], n["on_obsidian"]) for n in p["past_names"]] == [("KSolo", True)]
    assert p["sources"] == ["gems_listings", "hall_of_tape"]
    assert players[1]["past_names"] == []


def test_player_renames_list_and_approve_flow(client, monkeypatch):
    _login_as_owner(client, monkeypatch)
    import db
    db.record_rename_candidate("oldn", "newn", 88.0, 90.0, 80.0)

    r = client.get("/api/admin/player-renames")
    assert r.status_code == 200
    assert [c["old_username"] for c in r.get_json()["candidates"]] == ["oldn"]

    r = client.post("/api/admin/player-renames/oldn/approve")
    assert r.status_code == 200
    assert r.get_json()["canonical_username"] == "newn"

    assert db.canonical_username("oldn") == "newn"
    assert client.get("/api/admin/player-renames").get_json()["candidates"] == []
    assert [c["old_username"] for c in client.get(
        "/api/admin/player-renames?status=approved").get_json()["candidates"]] == ["oldn"]


def test_player_renames_reject_flow(client, monkeypatch):
    _login_as_owner(client, monkeypatch)
    import db
    db.record_rename_candidate("bad", "wrong", 65.0, 60.0, 70.0)
    r = client.post("/api/admin/player-renames/bad/reject")
    assert r.status_code == 200
    assert db.canonical_username("bad") == "bad"


def test_player_renames_approve_missing_is_404(client, monkeypatch):
    _login_as_owner(client, monkeypatch)
    r = client.post("/api/admin/player-renames/nope/approve")
    assert r.status_code == 404


def test_player_renames_invalid_status_is_400(client, monkeypatch):
    _login_as_owner(client, monkeypatch)
    assert client.get("/api/admin/player-renames?status=bogus").status_code == 400


def test_player_renames_check_requires_owner(client):
    r = client.post("/api/admin/player-renames/check", json={"old_username": "a", "canonical_username": "b"})
    assert r.status_code in (401, 403)


def test_player_renames_check_inserts_pending_and_appears_in_list(client, monkeypatch):
    _login_as_owner(client, monkeypatch)
    r = client.post("/api/admin/player-renames/check", json={"old_username": "YEZ", "canonical_username": "bbc"})
    assert r.status_code == 200
    body = r.get_json()
    assert body["inserted"] is True
    assert body["existing_link"] is None
    assert body["balance_match_pct"] is None  # no player_snapshots rows in this test

    r = client.get("/api/admin/player-renames")
    assert [c["old_username"] for c in r.get_json()["candidates"]] == ["YEZ"]


def test_player_renames_check_surfaces_existing_link_without_reinserting(client, monkeypatch):
    _login_as_owner(client, monkeypatch)
    import db
    db.record_rename_candidate("old", "canon", 70.0, 70.0, 70.0)
    db.approve_rename("old", "__admin__")

    r = client.post("/api/admin/player-renames/check", json={"old_username": "old", "canonical_username": "canon"})
    assert r.status_code == 200
    body = r.get_json()
    assert body["inserted"] is False
    assert body["existing_link"]["status"] == "approved"


def test_check_route_returns_id_evidence(client, monkeypatch):
    _login_as_owner(client, monkeypatch)
    import db
    pid = "0123456789ABCDEF"
    db.record_player_ids("hall_of_tape", [(pid, "KSolo"), (pid, "SoloK")], "2026-11-01T00:00:00+00:00")
    body = client.post(
        "/api/admin/player-renames/check", json={"old_username": "KSolo", "canonical_username": "SoloK"}
    ).get_json()
    assert body["id_verdict"] == "same_account"
    assert body["id_evidence"].startswith("Same account:")
    assert pid not in body["id_evidence"]
    cand = client.get("/api/admin/player-renames").get_json()["candidates"][0]
    assert cand["id_verdict"] == "same_account"


def test_cutover_route_owner_only_and_codes(client, monkeypatch):
    import db
    body = {"old_username": "A", "valid_until": "2026-11-01T00:00:00"}
    assert client.post("/api/admin/player-renames/cutover", json=body).status_code in (401, 403)
    _login_as_owner(client, monkeypatch)
    assert client.post("/api/admin/player-renames/cutover", json=body).status_code == 404
    db.record_rename_candidate("A", "C", 90.0, 90.0, 90.0)
    r = client.post("/api/admin/player-renames/cutover", json=body)
    assert (r.status_code, r.get_json()) == (409, {"error": "not_approved"})
    db.approve_rename("A", "owner")
    bad = client.post("/api/admin/player-renames/cutover", json={**body, "valid_until": "soon"})
    assert bad.status_code == 400
    assert client.post("/api/admin/player-renames/cutover", json=body).get_json() == {"ok": True}
    assert db.canonical_username("A") == "A"
    assert client.post("/api/admin/player-renames/cutover", json={**body, "valid_until": None}).status_code == 200
    assert db.canonical_username("A") == "C"
    pid = "0123456789ABCDEF"
    db.record_player_ids("hall_of_tape", [(pid, "A"), (pid, "C")], "2026-10-01T00:00:00Z")
    db.refresh_link_evidence()
    r = client.post("/api/admin/player-renames/cutover", json=body)
    assert (r.status_code, r.get_json()) == (409, {"error": "same_account"})


def test_cutover_route_rejects_a_delegated_admin(client):
    import auth
    import db
    db.create_session("co-admin", "player-99", False, auth._now_iso(), "2099-01-01T00:00:00.000Z")
    db.grant_admin("player-99", "owner-id", auth._now_iso())
    client.set_cookie(auth.SESSION_COOKIE, "co-admin")
    r = client.post("/api/admin/player-renames/cutover", json={"old_username": "A", "valid_until": None})
    assert r.status_code == 403


def test_player_renames_check_rejects_missing_or_identical_names(client, monkeypatch):
    _login_as_owner(client, monkeypatch)
    assert client.post("/api/admin/player-renames/check", json={"old_username": "", "canonical_username": "b"}).status_code == 400
    assert client.post("/api/admin/player-renames/check", json={"old_username": "same", "canonical_username": "same"}).status_code == 400


def test_player_full_old_name_url_shows_canonical_identity(client, monkeypatch):
    _login_as_owner(client, monkeypatch)
    import db
    with db.get_conn() as conn:
        conn.execute(
            "INSERT OR IGNORE INTO player_snapshots (username, fetched_at, elix_balance, portfolio_elix) "
            "VALUES ('renamedaway', '2026-09-01T00:00:00Z', 100.0, 100.0)"
        )
        conn.execute(
            "INSERT OR IGNORE INTO player_snapshots (username, fetched_at, elix_balance, portfolio_elix) "
            "VALUES ('renamednow', '2026-09-08T00:00:00Z', 200.0, 200.0)"
        )
    db.record_rename_candidate("renamedaway", "renamednow", 88.0, 90.0, 80.0)
    db.approve_rename("renamedaway", "owner", "2026-09-10T00:00:00Z")

    body = client.get("/api/player/renamedaway/full").get_json()
    assert body["username"] == "renamednow"
    assert "renamedaway" not in body["past_usernames"]
    assert body["past_usernames"] == []

    body2 = client.get("/api/player/renamednow/full").get_json()
    assert body2["past_usernames"] == ["renamedaway"]


def test_player_full_after_cutover(client, monkeypatch):
    _login_as_owner(client, monkeypatch)
    import db
    with db.get_conn() as conn:
        for u, ts in (("A", "2026-10-15T00:00:00Z"), ("A", "2026-11-15T00:00:00Z"), ("C", "2026-10-20T00:00:00Z")):
            conn.execute(
                "INSERT OR IGNORE INTO player_snapshots (username, fetched_at, elix_balance, portfolio_elix) "
                "VALUES (?, ?, 100.0, 100.0)", (u, ts))
    db.record_rename_candidate("A", "C", 88.0, 90.0, 80.0)
    db.approve_rename("A", "owner", "2026-09-10T00:00:00Z")
    assert db.set_link_cutover("A", "2026-11-01T00:00:00", "owner") == "ok"

    c = client.get("/api/player/C/full").get_json()
    assert c["username"] == "C" and c["past_usernames"] == ["A"]
    a = client.get("/api/player/A/full").get_json()
    assert a["username"] == "A" and a["past_usernames"] == []
    assert len(a["portfolio_history"]) == 1 and len(c["portfolio_history"]) == 2


def test_starred_routes_require_login(client):
    for method, path in [
        ("get", "/api/starred"), ("put", "/api/starred/token/ORBIT"),
        ("delete", "/api/starred/token/ORBIT"), ("get", "/api/starred/dashboard"),
    ]:
        r = getattr(client, method)(path)
        assert r.status_code == 401, path


def test_starred_routes_require_pro(client):
    _login_as_plain(client)
    for method, path in [
        ("get", "/api/starred"), ("put", "/api/starred/token/ORBIT"),
        ("delete", "/api/starred/token/ORBIT"), ("get", "/api/starred/dashboard"),
    ]:
        r = getattr(client, method)(path)
        assert r.status_code == 403, path
        assert r.get_json() == {"error": "pro_required"}, path


def test_star_and_unstar_token(client):
    _login_as_plain_pro(client)
    r = client.put("/api/starred/token/orbit")  # lowercase in, normalized out
    assert r.status_code == 200
    assert r.get_json() == {"ok": True, "starred": True}

    listed = client.get("/api/starred").get_json()
    assert listed == {"tokens": ["ORBIT"], "players": []}

    r = client.delete("/api/starred/token/orbit")
    assert r.get_json() == {"ok": True, "starred": False}
    assert client.get("/api/starred").get_json() == {"tokens": [], "players": []}


def test_star_token_is_idempotent(client):
    _login_as_plain_pro(client)
    client.put("/api/starred/token/ORBIT")
    r = client.put("/api/starred/token/ORBIT")
    assert r.status_code == 200
    assert len(client.get("/api/starred").get_json()["tokens"]) == 1


def test_star_invalid_kind_rejected(client):
    _login_as_plain_pro(client)
    r = client.put("/api/starred/gem/Diamond")
    assert r.status_code == 400
    assert r.get_json() == {"error": "invalid_kind"}


def test_star_player_resolves_canonical_username(client, monkeypatch):
    import db
    monkeypatch.setattr(db, "canonical_username", lambda u: "owner" if u.lower() == "owner" else u)
    _login_as_plain_pro(client)
    client.put("/api/starred/player/OWNER")
    assert client.get("/api/starred").get_json()["players"] == ["owner"]


def test_starred_cap_enforced(client, monkeypatch):
    import app as app_module
    monkeypatch.setattr(app_module, "STARRED_LIMIT", 2)
    _login_as_plain_pro(client)
    assert client.put("/api/starred/token/AAA").status_code == 200
    assert client.put("/api/starred/token/BBB").status_code == 200
    r = client.put("/api/starred/token/CCC")
    assert r.status_code == 409
    assert r.get_json() == {"error": "starred_full"}
    # re-starring an already-starred entity never counts against the cap
    assert client.put("/api/starred/token/AAA").status_code == 200


def test_starred_dashboard_shape(client, monkeypatch):
    import db
    from datetime import datetime, timezone
    _login_as_plain_pro(client)
    now = datetime.now(timezone.utc).isoformat()
    # store_token_detail's payload is the raw /explorer/api/token/:ticker
    # shape -- token fields nest under "token" (db.py:1857-1877).
    db.store_token_detail("ORBIT", now, {
        "token": {"price": 1.5, "poolElix": 1000.0, "supply": 100.0, "burned": 0.0,
                   "cloak": False, "status": "active", "createdAt": now,
                   "lock": None, "lockedUntil": None, "withdrawableElix": 0.0, "securedElix": 0.0},
        "trades": [],
    })
    db.store_player("owner", now, {
        "player": {"elixBalance": 500.0}, "portfolioElix": 900.0,
        "holdings": [{"ticker": "ORBIT", "name": "Orbit Coin", "balance": 10.0, "price": 1.5, "valueElix": 15.0}],
        "trades": [],
    })
    client.put("/api/starred/token/ORBIT")
    client.put("/api/starred/player/owner")

    r = client.get("/api/starred/dashboard")
    assert r.status_code == 200
    body = r.get_json()
    assert body["tokens"][0]["ticker"] == "ORBIT"
    assert body["players"][0]["username"] == "owner"


def test_starred_dashboard_cache_invalidated_on_unstar(client):
    # Regression test for the stale-cache bug: unstarring must not leave a
    # 15s-old cached dashboard response that still lists the removed entity.
    _login_as_plain_pro(client)
    client.put("/api/starred/token/ORBIT")
    first = client.get("/api/starred/dashboard").get_json()
    assert [t["ticker"] for t in first["tokens"]] == ["ORBIT"]

    client.delete("/api/starred/token/ORBIT")
    second = client.get("/api/starred/dashboard").get_json()
    assert second["tokens"] == []


def test_starred_player_follows_approved_rename(client):
    import db
    _login_as_plain_pro(client)
    client.put("/api/starred/player/renamedaway")
    assert client.get("/api/starred").get_json()["players"] == ["renamedaway"]

    db.record_rename_candidate("renamedaway", "renamednow", 88.0, 90.0, 80.0)
    db.approve_rename("renamedaway", "owner", "2026-09-10T00:00:00Z")

    listed = client.get("/api/starred").get_json()
    assert listed["players"] == ["renamednow"]

    dashboard = client.get("/api/starred/dashboard").get_json()
    assert dashboard["players"][0]["username"] == "renamednow"

    # unstarring by the now-displayed canonical name must still hit the
    # row stored under the stale pre-rename ref
    r = client.delete("/api/starred/player/renamednow")
    assert r.get_json() == {"ok": True, "starred": False}
    assert client.get("/api/starred").get_json()["players"] == []


def test_elix_holders_ranks_latest_snapshot_both_ways(client):
    """#524: each player's latest snapshot only, ranked by raw ELIX and by
    portfolio value separately; approved-rename old names are dropped."""
    import db

    with db.get_conn() as conn:
        conn.executemany(
            "INSERT INTO player_snapshots (username, fetched_at, elix_balance, portfolio_elix) VALUES (?, ?, ?, ?)",
            [
                ("whale", "2026-01-01T00:00:00Z", 999.0, 999.0),  # superseded by the next row
                ("whale", "2026-01-02T00:00:00Z", 10.0, 500.0),
                ("cashy", "2026-01-02T00:00:00Z", 300.0, 300.0),
                ("oldname", "2026-01-01T00:00:00Z", 900.0, 900.0),
            ],
        )
        conn.execute(
            "INSERT INTO player_identity_links (old_username, canonical_username, status, confidence_pct, detected_at) "
            "VALUES ('oldname', 'cashy', 'approved', 95, '2026-01-02T00:00:00Z')"
        )
    _login_as_plain(client)
    body = client.get("/api/elix-holders").get_json()
    assert [r["username"] for r in body["elix"]] == ["cashy", "whale"]
    assert [r["username"] for r in body["portfolio"]] == ["whale", "cashy"]
    assert body["portfolio"][0]["elix_balance"] == 10.0


_GOOD_AUTO = {"gemType": "Sapphire", "minDelaySeconds": 10, "maxDelaySeconds": 60}
_GOOD_SLOT = {"type": "Diamond", "color": "D", "carat": [1, 2], "x": 1, "y": 1}


def test_group_routes_are_owner_only(client):
    for path in ("current", "add"):
        r = client.post(f"/api/admin/player-renames/group/{path}", json={"group": "A", "name": "B"})
        assert r.status_code in (401, 403)


def test_group_routes_status_codes(client, monkeypatch):
    import db
    _login_as_owner(client, monkeypatch)
    pid = "0123456789ABCDEF"
    db.record_player_ids("hall_of_tape", [(pid, "S"), (pid, "X"), (pid, "Y")], "2026-11-01T00:00:00Z")
    cur, add = "/api/admin/player-renames/group/current", "/api/admin/player-renames/group/add"
    assert client.post(cur, json={"group": "S", "name": " "}).status_code == 400
    assert client.post(add, json={"name": "X"}).get_json() == {"error": "missing_username"}
    assert client.post(add, json={"group": "S", "name": "Nobody"}).get_json() == {"error": "not_id_confirmed"}
    assert client.post(add, json={"group": "S", "name": "s"}).get_json() == {"error": "same_name"}
    r = client.post(add, json={"group": "S", "name": "X"})
    assert (r.status_code, r.get_json()) == (200, {"canonical_username": "S"})
    r = client.post(cur, json={"group": "S", "name": "Y"})
    assert (r.status_code, r.get_json()) == (200, {"canonical_username": "Y"})
    assert db.canonical_username("X") == "Y"
    r = client.post(cur, json={"group": "S", "name": "Y"})
    assert (r.status_code, r.get_json()) == (409, {"error": "already_current"})
