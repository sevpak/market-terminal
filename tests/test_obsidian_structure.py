import math
from datetime import date, timedelta

import obsidian_structure as structure
from test_routes import _login_as_plain, _login_as_plain_pro


def test_daily_bars_builds_utc_ohlcv_and_skips_bad_prices():
    bars = structure.daily_bars([
        ("2026-09-01T01:00:00Z", "AAA", 2.0, 10.0, 5.0),
        ("2026-09-01T05:00:00Z", "AAA", 3.0, 6.0, 2.0),
        ("2026-09-01T09:00:00Z", "AAA", 1.0, 1.0, 1.0),
        ("2026-09-01T10:00:00Z", "AAA", 0.0, 1.0, 1.0),  # dropped: non-positive
        ("2026-09-01T23:59:00Z", "AAA", 1.5, 3.0, 2.0),
        ("2026-09-02T00:00:01Z", "AAA", 4.0, 4.0, 1.0),
    ])
    first, second = bars["AAA"]
    assert first == {
        "day": "2026-09-01", "open": 2.0, "high": 3.0, "low": 1.0, "close": 1.5,
        "close_at": "2026-09-01T23:59:00Z", "volume_elix": 20.0, "volume_tokens": 10.0, "trades": 4,
    }
    assert second["day"] == "2026-09-02" and second["trades"] == 1


def _trades(ticker, days, per_day=1, start=date(2026, 7, 1), price_fn=None, elix=1.0):
    rows = []
    for d in range(days):
        for i in range(per_day):
            price = price_fn(d) if price_fn else 1.0 + 0.1 * ((d * 7 + i) % 5)
            rows.append(((start + timedelta(days=d)).isoformat() + f"T{10 + i:02d}:00:00Z", ticker, price, elix, 1.0))
    return rows


def _universe():
    """8 matrix-eligible tickers (30 days x 1 trade), one with enough trades
    but too few traded days, and one below the trade minimum."""
    rows = _all_rows()
    rows += _trades("BURST", 3, per_day=10, elix=1000.0)  # 30 trades, 3 days
    rows += _trades("THIN", 5)  # 5 trades
    rows.sort()
    return structure.daily_bars(rows)


def test_compute_applies_eligibility_cutoffs():
    full = structure.compute(_universe(), as_of=date(2026, 7, 30))
    meta = full["metadata"]
    assert meta["tickers_total"] == 10
    assert meta["tickers_eligible"] == 9  # THIN excluded
    assert meta["tickers_matrix_eligible"] == 8  # BURST excluded (3 traded days)
    corr = full["correlation"]
    assert "BURST" not in corr["symbols"] and "THIN" not in corr["symbols"]
    assert len(corr["matrix"]) == 8 and corr["metadata"]["interval"] == "1d"
    assert any(v is not None for row in corr["matrix"] for v in row if v != 1.0)
    assert set(full["correlation_teaser"]["symbols"]) == {"T0", "T1", "T2", "T3", "T4"}  # top-5 volume
    assert {r["symbol"] for r in full["volatility"]} <= set(corr["symbols"]) | {"BURST"}
    assert all(r["z_score"] is not None for r in full["anomalies"])


def test_volatility_uses_gap_scaled_log_returns():
    bars = structure.daily_bars(
        [("2026-07-01T10:00:00Z", "A", 1.0, 1.0, 1.0)]
        + [((date(2026, 7, 1) + timedelta(days=2 * k)).isoformat() + "T10:00:00Z", "A", 2.0 ** (k % 2), 1.0, 1.0) for k in range(1, 12)]
    )
    (row,) = structure.volatility(bars, ["A"], date(2026, 7, 23))
    # Every step is +/-log(2) over a 2-day gap.
    assert math.isclose(row["realized_vol"], math.log(2) / math.sqrt(2), rel_tol=0.1)


def _seed(conn_rows):
    import db

    with db.get_conn() as conn:
        conn.executemany(
            "INSERT OR IGNORE INTO dex_feed (at, trader, anonymous, buyback, side, ticker, token_amount, elix_amount, price) "
            "VALUES (?, 'p', 0, 0, 'buy', ?, ?, ?, ?)",
            [(at, t, tok, elix, price) for at, t, price, elix, tok in conn_rows],
        )


def _all_rows():
    rows = []
    for n in range(8):
        rows += _trades(f"T{n}", 30, price_fn=lambda d, n=n: 1.0 + 0.01 * ((d * (n + 3)) % 11), elix=100.0 - n)
    return rows


def test_route_teaser_for_non_pro(client):
    import app as flaskapp

    flaskapp._obsidian_structure_cache.reset()
    _seed(_all_rows())
    _login_as_plain(client)
    body = client.get("/api/obsidian/structure").get_json()
    assert body["correlation"]["locked"] is True
    assert body["correlation"]["total"] == 8
    assert len(body["correlation"]["symbols"]) == 5
    assert len(body["volatility"]["rows"]) == 5 and body["volatility"]["total"] == 8
    assert body["volatility"]["locked"] is True
    assert body["metadata"]["min_trades"] == structure.MIN_TRADES


def test_route_full_for_pro(client):
    import app as flaskapp

    flaskapp._obsidian_structure_cache.reset()
    _seed(_all_rows())
    _login_as_plain_pro(client)
    body = client.get("/api/obsidian/structure").get_json()
    assert body["correlation"]["locked"] is False
    assert len(body["correlation"]["symbols"]) == 8
    assert len(body["volatility"]["rows"]) == 8 and body["volatility"]["locked"] is False
