"""Candles for the ELIX chart (free) and token pages (Pro)."""
from datetime import datetime, timedelta, timezone

import auth
import db
from test_routes import _login_as_plain

NOW = datetime.now(timezone.utc).replace(minute=0, second=0, microsecond=0)


def _at(hours_ago, minute=0):
    return (NOW - timedelta(hours=hours_ago) + timedelta(minutes=minute)).strftime("%Y-%m-%dT%H:%M:%S.000Z")


def _trade(ticker, at, price, side="buy", elix=10.0):
    with db.get_conn() as conn:
        conn.execute("INSERT INTO dex_feed (at, side, ticker, token_amount, elix_amount, price) VALUES (?, ?, ?, 1, ?, ?)",
                     (at, side, ticker, elix, price))


def test_token_candles_open_at_the_last_close_and_fill_quiet_hours(client):
    _trade("ORBIT", _at(3, 5), 2.0)
    _trade("ORBIT", _at(3, 10), 3.0, "sell", 4.0)
    _trade("ORBIT", _at(1, 0), 5.0)  # one trade: still a full candle, 3 to 5
    _trade("OTHER", _at(2), 99.0)
    assert db.token_candles("ORBIT") == [
        [_at(3), 2.0, 3.0, 2.0, 3.0, 10.0, 4.0],
        [_at(2), 3.0, 3.0, 3.0, 3.0, 0, 0],
        [_at(1), 3.0, 5.0, 3.0, 5.0, 10.0, 0],
        [_at(0), 5.0, 5.0, 5.0, 5.0, 0, 0],
    ]


def test_elix_volume_is_dollars_and_null_before_our_first_trade(client):
    with db.get_conn() as conn:
        conn.executemany("INSERT INTO chart_points (t, p) VALUES (?, ?)", [(_at(2), 28.0), (_at(1, 5), 30.0), (_at(1, 10), 27.0)])
        conn.execute("INSERT INTO elix_feed (at, side, elix, cash) VALUES (?, 'sell', 2, 55)", (_at(1, 7),))
    assert db.elix_candles() == [
        [_at(2), 28.0, 28.0, 28.0, 28.0, None, None],
        [_at(1), 28.0, 30.0, 27.0, 27.0, 0, 55.0],
        [_at(0), 27.0, 27.0, 27.0, 27.0, 0, 0],
    ]


def test_elix_candles_are_free_and_token_candles_are_pro(client):
    _trade("ORBIT", _at(0), 2.0)
    assert client.get("/api/history/elix-candles").status_code == 401
    assert client.get("/api/token/ORBIT/candles").status_code == 401
    _login_as_plain(client)
    assert client.get("/api/history/elix-candles").get_json() == {"candles": []}
    assert client.get("/api/token/ORBIT/candles").status_code == 403
    db.extend_pro_subscription("plain-player", 30, auth._now_iso())
    assert len(client.get("/api/token/orbit/candles").get_json()["candles"]) == 1
    assert client.get("/api/token/NOPE/candles").get_json() == {"candles": []}
