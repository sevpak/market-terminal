from datetime import datetime, timedelta, timezone

import pytest

import auth
import db
import obsidian_reports as rep
from test_routes import _login_as_plain

NOW = datetime(2026, 3, 1, 12, 0, tzinfo=timezone.utc)
NOW_ISO = "2026-03-01T12:00:00.000Z"


def _ago(hours):
    return (NOW - timedelta(hours=hours)).isoformat(timespec="milliseconds").replace("+00:00", "Z")


def _trade(conn, hours_ago, trader, side, ticker, elix, anonymous=0, buyback=0, qty=10):
    conn.execute(
        "INSERT INTO dex_feed (at, trader, anonymous, buyback, side, ticker, token_amount, elix_amount, price) "
        "VALUES (?, ?, ?, ?, ?, ?, ?, ?, 0)",
        (_ago(hours_ago), trader, anonymous, buyback, side, ticker, qty, elix),
    )


@pytest.fixture
def conn(client):
    with db.get_conn() as c:
        yield c


def test_flow_net_and_sort(conn):
    _trade(conn, 1, "a", "buy", "AAA", 100)
    _trade(conn, 2, "b", "sell", "AAA", 30)
    _trade(conn, 1, "a", "sell", "BBB", 500)
    _trade(conn, 1, "a", "buy", "CCC", 10)
    _trade(conn, 30, "a", "buy", "CCC", 9999)  # outside the 24h window
    conn.commit()
    rows = rep.flow(conn, NOW_ISO)
    assert [r["ticker"] for r in rows] == ["BBB", "AAA", "CCC"]
    assert rows[0] == {"ticker": "BBB", "buys_elix": 0, "sells_elix": 500, "net_elix": -500, "trades": 1}
    assert rows[1] == {"ticker": "AAA", "buys_elix": 100, "sells_elix": 30, "net_elix": 70, "trades": 2}


def test_flow_excludes_buybacks(conn):
    _trade(conn, 1, "a", "buy", "AAA", 100)
    _trade(conn, 1, "anonymous", "buy", "AAA", 1000, buyback=1)
    conn.commit()
    assert rep.flow(conn, NOW_ISO) == [
        {"ticker": "AAA", "buys_elix": 100, "sells_elix": 0, "net_elix": 100, "trades": 1}
    ]


def test_whales_threshold_inclusive(conn):
    _trade(conn, 1, "a", "buy", "AAA", 1_000_000)
    _trade(conn, 2, "b", "sell", "BBB", 2_000_000)
    _trade(conn, 1, "c", "buy", "AAA", 999_999)
    _trade(conn, 1, "secret", "buy", "AAA", 5_000_000, anonymous=1)
    _trade(conn, 30, "d", "buy", "AAA", 9_000_000)  # outside the window
    conn.commit()
    rows = rep.whales(conn, NOW_ISO)
    assert [(r["trader"], r["elix_amount"]) for r in rows] == [("b", 2_000_000), ("a", 1_000_000)]
    assert set(rows[0]) == {"at", "trader", "ticker", "side", "elix_amount"}
    assert rep.whales(conn, NOW_ISO, min_elix=2_000_000)[0]["trader"] == "b"


def test_smart_money_only_top_traders_and_not_anonymous(conn):
    # Old round trips build the realized-P&L ranking: p2 > p1 > p0.
    for i in range(3):
        _trade(conn, 100 + i, f"p{i}", "buy", "AAA", 10)
        _trade(conn, 99 - i / 10, f"p{i}", "sell", "AAA", 10 + 10 * i)
    _trade(conn, 100, "secret", "buy", "AAA", 1, anonymous=1)
    _trade(conn, 99, "secret", "sell", "AAA", 1_000_000, anonymous=1)
    # Recent trades in the window.
    _trade(conn, 3, "p2", "buy", "BBB", 50)
    _trade(conn, 1, "p1", "sell", "CCC", 40)
    _trade(conn, 2, "p0", "buy", "DDD", 30)        # p0 is not in the top 2
    _trade(conn, 1, "secret", "buy", "BBB", 99, anonymous=1)
    conn.commit()
    rows = rep.smart_money(conn, NOW_ISO, top_n=2)
    assert [(r["trader"], r["rank"], r["ticker"]) for r in rows] == [("p1", 2, "CCC"), ("p2", 1, "BBB")]
    assert rows[1]["realized_pnl_elix"] == pytest.approx(20.0)
    assert set(rows[0]) == {"trader", "rank", "realized_pnl_elix", "ticker", "side", "elix_amount", "at"}
    assert "secret" not in str(rows)


def test_smart_money_top_traders_are_the_recently_active(conn):
    # p2 has the best realized P&L but no trade in the last 30 days; p0 broke even (not a top
    # trader). p1 keeps its leaderboard rank, #2.
    for i, hours in ((0, 100), (1, 102), (2, 31 * 24)):
        _trade(conn, hours + 1, f"p{i}", "buy", "AAA", 10)
        _trade(conn, hours, f"p{i}", "sell", "AAA", 10 + 10 * i)
    _trade(conn, 1, "p0", "buy", "BBB", 30)
    _trade(conn, 2, "p1", "buy", "CCC", 40)
    conn.commit()
    rows = rep.smart_money(conn, NOW_ISO, top_n=2)
    assert [(r["trader"], r["rank"], r["ticker"]) for r in rows] == [("p1", 2, "CCC")]


def test_launches_window_and_fields(conn):
    for ticker, hours in (("NEW", 2), ("MID", 20), ("OLD", 50)):
        conn.execute("INSERT INTO token_creation_events (ticker, created_at) VALUES (?, ?)", (ticker, _ago(hours)))
    conn.execute(
        "INSERT INTO token_detail (ticker, fetched_at, pool_elix, status, lock) VALUES ('NEW', ?, 500, 'live', 'unlocked')",
        (_ago(0.5),),
    )
    conn.execute("INSERT INTO token_universe (ticker, fetched_at, holder_count) VALUES ('NEW', ?, 12)", (_ago(0.5),))
    conn.execute(
        "INSERT INTO token_owner_snapshot (ticker, fetched_at, creator_pct, swap_tax_bps) VALUES ('NEW', ?, 0.6, 300)",
        (_ago(0.5),),
    )
    conn.commit()
    rows = rep.launches(conn, NOW_ISO)
    assert [r["ticker"] for r in rows] == ["NEW", "MID"]
    new = rows[0]
    assert set(new) == {"ticker", "created_at", "holders", "pool_elix", "locked", "creator_pct",
                        "swap_tax_bps", "risk_score", "tier"}
    assert new["holders"] == 12 and new["pool_elix"] == 500 and new["locked"] is False
    assert new["creator_pct"] == 0.6 and new["swap_tax_bps"] == 300
    assert new["risk_score"] >= 30 and new["tier"] in ("elevated", "high")  # unlocked + creator majority
    assert rows[1]["locked"] is None  # no token_detail row yet
    assert [r["ticker"] for r in rep.launches(conn, NOW_ISO, days=3)] == ["NEW", "MID", "OLD"]


@pytest.fixture
def reports_client(client):
    import app

    app._obsidian_reports_reset()
    app._obsidian_traders_cache.reset()
    yield client
    app._obsidian_reports_reset()
    app._obsidian_traders_cache.reset()


def _seed_whales(n=7):
    now = datetime.now(timezone.utc)
    with db.get_conn() as c:
        for i in range(n):
            at = (now - timedelta(minutes=i + 1)).isoformat(timespec="milliseconds").replace("+00:00", "Z")
            c.execute(
                "INSERT INTO dex_feed (at, trader, anonymous, buyback, side, ticker, token_amount, elix_amount, price) "
                "VALUES (?, ?, 0, 0, 'buy', ?, 1, ?, 0)",
                (at, f"w{i}", f"T{i}", 1_000_000 + i),
            )


def test_routes_teaser(reports_client):
    import app

    _seed_whales()
    _login_as_plain(reports_client)
    body = reports_client.get("/api/obsidian/whales").get_json()
    assert len(body["rows"]) == app.FREE_ANALYTICS_PREVIEW_ROWS
    assert body["total"] == 7 and body["locked"] is True and body["generated_at"]
    flow = reports_client.get("/api/obsidian/flow").get_json()
    assert len(flow["rows"]) <= 5 and flow["locked"] is True
    for path in ("/api/obsidian/smart-money", "/api/obsidian/launches?days=3"):
        body = reports_client.get(path).get_json()
        assert set(body) == {"generated_at", "rows", "total", "locked"}

    db.extend_pro_subscription("plain-player", 30, auth._now_iso())
    body = reports_client.get("/api/obsidian/whales").get_json()
    assert len(body["rows"]) == 7 and body["locked"] is False


def test_routes_reject_bad_params(reports_client):
    _login_as_plain(reports_client)
    for path in ("/api/obsidian/launches?days=2", "/api/obsidian/launches?days=x",
                 "/api/obsidian/whales?min=5", "/api/obsidian/whales?min=abc"):
        assert reports_client.get(path).status_code == 400, path
    assert reports_client.get("/api/obsidian/launches?days=7").status_code == 200
    assert reports_client.get("/api/obsidian/whales?min=10000000").status_code == 200
