"""Candles for the stock page: game bars, our own older hours, the newest hours."""
from datetime import datetime, timedelta

import auth
import db
from test_routes import _login_as_plain


def _bar(start, o=10.0, h=12.0, low=9.0, c=11.0, buy=5.0, sell=4.0):
    return {"periodStart": start, "open": o, "high": h, "low": low, "close": c, "trades": 1, "volume": buy + sell,
            "buyVolume": buy, "sellVolume": sell, "institutionalNet": 1.0, "playerNet": 0.0}


def _prices(symbol, start, prices, step_minutes=20):
    t = datetime.fromisoformat(start)
    with db.get_conn() as conn:
        conn.executemany("INSERT INTO stock_prices (symbol, fetched_at, price) VALUES (?, ?, ?)",
                         [(symbol, (t + timedelta(minutes=i * step_minutes)).isoformat(), p) for i, p in enumerate(prices)])


def test_backfill_builds_older_hours_and_never_touches_game_bars(client):
    db.upsert_hourly_bars("AMBR", [_bar("2026-11-10T01:00:00.000Z")], "x")
    # 23:00 has 3 polls, 00:00 has none, 01:00 is the game's own hour
    _prices("AMBR", "2026-11-09T23:00:00+00:00", [5.0, 8.0, 6.0])
    _prices("AMBR", "2026-11-10T01:00:00+00:00", [99.0, 99.0])
    assert db.backfill_hourly_bars("AMBR") == 1
    assert db.backfill_hourly_bars("AMBR") == 0  # safe to re-run
    assert db.stock_candles("AMBR") == [
        ["2026-11-09T23:00:00.000Z", 5.0, 8.0, 5.0, 6.0, None, None],
        ["2026-11-10T01:00:00.000Z", 10.0, 12.0, 9.0, 11.0, None, None],
    ]
    # the players-vs-institutions panel still sees only the game's bar
    assert [r["period_start"] for r in db.stock_hourly_flow("AMBR")] == ["2026-11-10T01:00:00.000Z"]


def test_backfill_needs_a_game_bar_to_stop_at(client):
    _prices("NEWW", "2026-11-09T23:00:00+00:00", [5.0])
    assert db.backfill_hourly_bars("NEWW") == 0


def test_volume_is_null_until_the_game_reports_it_reliably(client):
    db.upsert_hourly_bars("AMBR", [_bar("2026-11-29T09:00:00.000Z"), _bar("2026-11-29T10:00:00.000Z")], "x")
    assert [r[5:] for r in db.stock_candles("AMBR")] == [[None, None], [5.0, 4.0]]


def test_newest_hours_come_from_our_prices_once(client):
    db.upsert_hourly_bars("AMBR", [_bar("2026-12-24T04:00:00.000Z")], "x")
    _prices("AMBR", "2026-12-24T04:40:00+00:00", [50.0, 7.0, 9.0])  # 04:40 is already in the game's bar
    assert db.stock_candles("AMBR")[1:] == [["2026-12-24T05:00:00.000Z", 7.0, 9.0, 7.0, 9.0, None, None]]


def test_a_zero_low_is_repaired(client):
    db.upsert_hourly_bars("DMND", [_bar("2026-12-13T17:00:00.000Z", o=1782.2, h=0.0, low=0.0, c=1726.4)], "x")
    assert db.stock_candles("DMND")[0][1:5] == [1782.2, 1782.2, 1726.4, 1726.4]


def test_route_is_open_to_stock_access_without_pro(client):
    db.upsert_hourly_bars("AMBR", [_bar("2026-12-24T04:00:00.000Z")], "x")
    _login_as_plain(client)
    assert client.get("/api/admin/stocks/AMBR/candles").status_code == 403
    db.grant_stock_access("plain-player", "granter", auth._now_iso())
    assert len(client.get("/api/admin/stocks/ambr/candles").get_json()["candles"]) == 1
    assert client.get("/api/admin/stocks/NOPE/candles").get_json() == {"candles": []}
