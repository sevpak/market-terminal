"""Routes for the post-2.8 displays: per-stock hourly flow, the Flow tab
split, and the Obsidian protocol section -- teaser + Pro, server-side."""
from datetime import datetime, timedelta, timezone

import auth
import db
from test_routes import _login_as_plain, _login_as_plain_pro

NOW = datetime(2026, 12, 9, 22, 0, tzinfo=timezone.utc)


def _bars(symbol, hours, player=1.0, inst=10.0, now=NOW):
    bars = [{"periodStart": (now - timedelta(hours=h)).strftime("%Y-%m-%dT%H:00:00.000Z"), "close": 5.0,
             "trades": 1, "volume": 1.0, "buyVolume": 1.0, "sellVolume": 0.0,
             "institutionalNet": inst, "playerNet": player} for h in range(hours)]
    db.upsert_hourly_bars(symbol, bars, NOW.isoformat())


def _grant(pid="plain-player"):
    db.grant_stock_access(pid, "granter", auth._now_iso())


def test_hourly_flow_teases_non_pro(client):
    _bars("AMBR", 48)
    _login_as_plain(client); _grant()
    body = client.get("/api/admin/stocks/ambr/hourly-flow").get_json()
    assert body["locked"] is True and len(body["bars"]) == 24
    assert body["bars"][-1]["player_net"] == 1.0  # newest kept, oldest first


def test_hourly_flow_full_for_pro(client):
    _bars("AMBR", 48)
    _login_as_plain_pro(client); _grant()
    body = client.get("/api/admin/stocks/AMBR/hourly-flow").get_json()
    assert body["locked"] is False and len(body["bars"]) == 48


def test_hourly_flow_needs_stock_access(client):
    _bars("AMBR", 2)
    _login_as_plain_pro(client)  # Pro does not unlock Stocks
    assert client.get("/api/admin/stocks/AMBR/hourly-flow").status_code == 403


def test_flow_split_sums_and_compares_over_the_same_span(monkeypatch):
    import sqlite3, tempfile, os
    monkeypatch.setattr(db, "DB_PATH", os.path.join(tempfile.mkdtemp(), "t.db")); db.init_db()
    _bars("AMBR", 30, player=2.0, inst=-5.0)
    _bars("HOUS", 30, player=-1.0, inst=3.0)
    _bars("ZZZZ", 30, player=1000.0, inst=1000.0)  # not an index member: must not count
    first = (NOW - timedelta(hours=29)).strftime("%Y-%m-%dT%H:00:00.000Z")
    with db.get_conn() as conn:
        conn.executemany(
            "INSERT INTO stock_trade_feed (id, at, symbol, trader_type, side, quantity, price, price_after) VALUES (?,?,?,?,?,?,?,?)",
            [(1, first, "AMBR", "player", "buy", 10, 2.0, 2.1),          # +20
             (2, first, "AMBR", "short_open", "sell", 5, 2.0, 1.9),      # -10
             (3, first, "AMBR", "player", "buy", 99, 2.0, 2.0),          # no move: skipped (same method)
             (4, first, "AMBR", "momentumTrader", "buy", 99, 2.0, 2.1),  # AI persona: excluded
             (5, "2026-11-01T00:00:00.000Z", "AMBR", "player", "buy", 99, 2.0, 2.1)])  # before the bars' span
    out = db.stock_flow_split(now=NOW)
    assert out["symbols"] == sorted(db.STOCK_INDEX_SYMBOLS)
    assert "ZZZZ" not in {r["symbol"] for r in out["by_symbol"]}
    assert len(out["index_hourly"]) == 30 and out["index_hourly"][-1]["player_net"] == 1.0
    a = next(r for r in out["by_symbol"] if r["symbol"] == "AMBR")
    assert a["player_net_24h"] == 2.0 * 25 and a["player_net_7d"] == 2.0 * 30  # >= now-24h includes the boundary hour
    c = next(r for r in out["comparison"]["rows"] if r["symbol"] == "AMBR")
    assert c["game_player_net"] == 60.0 and c["tape_player_net"] == 10.0 and c["tape_trades"] == 2
    assert out["comparison"]["since"] == first


def test_flow_split_route_withholds_history_for_non_pro(client):
    # The route reads the real clock, so seed relative to it (a fixed NOW broke 24h after it was written).
    _bars("AMBR", 48, now=datetime.now(timezone.utc).replace(minute=0, second=0, microsecond=0))
    _login_as_plain(client); _grant()
    body = client.get("/api/admin/stocks/flow-split").get_json()
    assert body["locked"] is True and len(body["index_hourly"]) <= 24
    assert body["comparison"]["rows"] == [] and body["by_symbol"][0]["player_net_7d"] is None
    assert body["by_symbol"][0]["player_net_24h"] is not None


def _seed_protocol():
    from test_terminal_poller import _OBSIDIAN
    for at in ("2026-12-09T20:00:00+00:00", "2026-12-09T20:15:00+00:00", "2026-12-09T21:10:00+00:00"):
        db.store_obsidian_macro_snapshot(at, _OBSIDIAN)
    db.store_overview({"at": "2026-12-09T21:00:00Z", "stats": {}, "vitrineTreasury": {"elix": 1.0, "minted": 3}})


def test_protocol_route_free_gets_current_figures_only(client):
    _seed_protocol()
    _login_as_plain(client)
    body = client.get("/api/obsidian/protocol").get_json()
    assert body["locked"] is True and body["history"] == []
    assert body["latest"]["holders"] == 639 and body["vitrine"]["minted"] == 3


def test_protocol_route_pro_gets_hourly_history(client):
    _seed_protocol()
    _login_as_plain_pro(client)
    body = client.get("/api/obsidian/protocol").get_json()
    assert body["locked"] is False and len(body["history"]) == 2  # first snapshot of each hour
