import sqlite3
from datetime import datetime, timedelta

import pytest
import requests

import db
import playfab_auth
import stock_poller


class _FakeResponse:
    def __init__(self, status_code=200, payload=None):
        self.status_code = status_code
        self._payload = payload or {}

    def raise_for_status(self):
        if self.status_code >= 400:
            raise requests.HTTPError(f"{self.status_code}", response=self)

    def json(self):
        return self._payload


def _prices_payload(entries):
    """entries: dict of stock_id -> per-ticker payload dict, matching the
    real GET /prices response's `stocks` shape."""
    return {"stocks": entries, "timestamp": "2026-08-06T00:00:00Z"}


def _trades_payload(trades):
    return {"trades": trades, "timestamp": "2026-08-10T07:35:42.534Z"}


def _sample_trade(id_, symbol="VNTR", ts="2026-08-10T07:35:42.534Z"):
    return {
        "id": id_, "stockId": "uuid-1", "symbol": symbol,
        "traderName": "Stat Arb Desk", "traderType": "meanReversion",
        "side": "buy", "quantity": 81664, "price": 0.0453,
        "priceImpact": 0.000521, "priceAfter": 0.0451, "timestamp": ts,
    }


def test_sweep_stock_prices_stores_every_ticker(monkeypatch, tmp_path):
    monkeypatch.setattr(db, "DB_PATH", str(tmp_path / "test.db"))
    db.init_db()

    payload = _prices_payload({
        "uuid-crpt": {"symbol": "CRPT", "price": 160.9162, "name": "CryptoVault Inc"},
        "uuid-auct": {"symbol": "AUCT", "price": 365.1545, "name": "Auction House Int"},
    })
    monkeypatch.setattr(stock_poller._session, "get", lambda *a, **k: _FakeResponse(200, payload))

    stock_poller.sweep_stock_prices()

    with db.get_conn() as conn:
        rows = {r["symbol"]: r["price"] for r in conn.execute("SELECT symbol, price FROM stock_prices").fetchall()}

    assert rows == {"CRPT": 160.9162, "AUCT": 365.1545}


def test_sweep_stock_prices_logs_and_skips_on_fetch_failure(monkeypatch, tmp_path):
    monkeypatch.setattr(db, "DB_PATH", str(tmp_path / "test.db"))
    db.init_db()

    def fake_get(*a, **k):
        raise requests.ConnectionError("upstream unreachable")

    monkeypatch.setattr(stock_poller._session, "get", fake_get)

    stock_poller.sweep_stock_prices()  # must not raise

    with db.get_conn() as conn:
        rows = conn.execute("SELECT * FROM stock_prices").fetchall()
    assert rows == []


def test_sweep_stock_prices_continues_past_one_tickers_storage_failure(monkeypatch, tmp_path):
    monkeypatch.setattr(db, "DB_PATH", str(tmp_path / "test.db"))
    db.init_db()

    payload = _prices_payload({
        "uuid-bad": {"symbol": "BADTICK", "price": 1.0},
        "uuid-good": {"symbol": "GOODONE", "price": 42.0},
    })
    monkeypatch.setattr(stock_poller._session, "get", lambda *a, **k: _FakeResponse(200, payload))

    real_store = db.store_stock_price

    def flaky_store(stock_id, fetched_at, entry):
        if entry["symbol"] == "BADTICK":
            raise sqlite3.OperationalError("simulated failure")
        real_store(stock_id, fetched_at, entry)

    monkeypatch.setattr(db, "store_stock_price", flaky_store)

    stock_poller.sweep_stock_prices()

    with db.get_conn() as conn:
        rows = {r["symbol"] for r in conn.execute("SELECT symbol FROM stock_prices").fetchall()}
    assert rows == {"GOODONE"}


def test_backfill_stock_history_stores_all_points_and_returns_count(monkeypatch, tmp_path):
    monkeypatch.setattr(db, "DB_PATH", str(tmp_path / "test.db"))
    db.init_db()

    points = [
        {"price": 73.3232, "high": 82.0998, "low": 72.1636, "volume": 1571184435, "timestamp": "2026-03-01T12:59:12.903Z"},
        {"price": 74.0, "high": 83.0, "low": 73.0, "volume": 1600000000, "timestamp": "2026-03-03T06:59:47.816Z"},
    ]
    monkeypatch.setattr(
        stock_poller._session, "get",
        lambda *a, **k: _FakeResponse(200, {"stockId": "uuid-ambr", "range": "all", "points": points}),
    )

    count = stock_poller.backfill_stock_history("AMBR")

    assert count == 2
    with db.get_conn() as conn:
        rows = conn.execute("SELECT * FROM stock_price_history WHERE symbol = 'AMBR'").fetchall()
    assert len(rows) == 2


def test_backfill_stock_history_raises_on_http_failure(monkeypatch, tmp_path):
    monkeypatch.setattr(db, "DB_PATH", str(tmp_path / "test.db"))
    db.init_db()
    monkeypatch.setattr(stock_poller._session, "get", lambda *a, **k: _FakeResponse(500))

    with pytest.raises(requests.HTTPError):
        stock_poller.backfill_stock_history("AMBR")


def test_run_stock_history_backfill_discovers_symbols_and_continues_past_failure(monkeypatch, tmp_path):
    monkeypatch.setattr(db, "DB_PATH", str(tmp_path / "test.db"))
    db.init_db()

    prices_payload = _prices_payload({
        "uuid-bad": {"symbol": "BADTICK"},
        "uuid-good": {"symbol": "GOODONE"},
    })

    def fake_get(url, *a, **k):
        if url.endswith("/prices"):
            return _FakeResponse(200, prices_payload)
        if url.endswith("/prices/history/BADTICK"):
            raise requests.ConnectionError("upstream unreachable")
        if url.endswith("/prices/history/GOODONE"):
            return _FakeResponse(200, {"points": [
                {"price": 1.0, "high": 1.0, "low": 1.0, "volume": 1, "timestamp": "2026-01-01T00:00:00Z"},
            ]})
        raise AssertionError(f"unexpected URL requested: {url}")

    monkeypatch.setattr(stock_poller._session, "get", fake_get)

    results = stock_poller.run_stock_history_backfill()

    assert results == {"GOODONE": 1}


def test_sweep_stock_trades_stores_every_trade(monkeypatch, tmp_path):
    monkeypatch.setattr(db, "DB_PATH", str(tmp_path / "test.db"))
    db.init_db()
    monkeypatch.setattr(stock_poller, "_last_newest_id", None)

    trades = [_sample_trade(1), _sample_trade(2), _sample_trade(3)]
    payload = _trades_payload(trades)
    monkeypatch.setattr(stock_poller._session, "get", lambda *a, **k: _FakeResponse(200, payload))

    stock_poller.sweep_stock_trades()

    with sqlite3.connect(str(tmp_path / "test.db")) as conn:
        rows = conn.execute("SELECT id FROM stock_trade_feed ORDER BY id").fetchall()
    assert [r[0] for r in rows] == [1, 2, 3]


def test_sweep_stock_trades_logs_and_skips_on_fetch_failure(monkeypatch, tmp_path):
    monkeypatch.setattr(db, "DB_PATH", str(tmp_path / "test.db"))
    db.init_db()
    monkeypatch.setattr(stock_poller, "_last_newest_id", None)

    def fake_get(*a, **k):
        raise requests.ConnectionError("boom")

    monkeypatch.setattr(stock_poller._session, "get", fake_get)

    stock_poller.sweep_stock_trades()  # must not raise

    with sqlite3.connect(str(tmp_path / "test.db")) as conn:
        rows = conn.execute("SELECT * FROM stock_trade_feed").fetchall()
    assert rows == []


def test_sweep_stock_trades_warns_on_id_gap(monkeypatch, tmp_path, caplog):
    monkeypatch.setattr(db, "DB_PATH", str(tmp_path / "test.db"))
    db.init_db()
    monkeypatch.setattr(stock_poller, "_last_newest_id", None)

    # First sweep: ids 1-3, newest stored id becomes 3.
    payload_1 = _trades_payload([_sample_trade(1), _sample_trade(2), _sample_trade(3)])
    monkeypatch.setattr(stock_poller._session, "get", lambda *a, **k: _FakeResponse(200, payload_1))
    stock_poller.sweep_stock_trades()

    # Second sweep: oldest id is 10, not adjacent to previous newest (3) -- a gap.
    payload_2 = _trades_payload([_sample_trade(10), _sample_trade(11)])
    monkeypatch.setattr(stock_poller._session, "get", lambda *a, **k: _FakeResponse(200, payload_2))

    with caplog.at_level("WARNING"):
        stock_poller.sweep_stock_trades()

    assert any("gap" in r.message.lower() for r in caplog.records)


def test_sweep_stock_trades_seeds_gap_state_from_db_on_first_sweep_after_restart(
    monkeypatch, tmp_path, caplog
):
    """Simulates a process restart: stock_trade_feed already has rows from
    a previous process's sweeps, but this process's _last_newest_id is
    still None (module just imported). The very first sweep in this
    process should seed from the DB's MAX(id) and still detect a gap,
    instead of unconditionally skipping the check like a genuine
    first-ever run would."""
    monkeypatch.setattr(db, "DB_PATH", str(tmp_path / "test.db"))
    db.init_db()

    # Previous process already stored trades up through id 5.
    db.store_stock_trades([_sample_trade(4), _sample_trade(5)])

    # Fresh process: module-level state reset to None.
    monkeypatch.setattr(stock_poller, "_last_newest_id", None)

    # This sweep's oldest id (20) is not adjacent to the DB's previous
    # max (5) -- a real gap that should be caught on this very first
    # sweep, not silently skipped.
    payload = _trades_payload([_sample_trade(20), _sample_trade(21)])
    monkeypatch.setattr(stock_poller._session, "get", lambda *a, **k: _FakeResponse(200, payload))

    with caplog.at_level("WARNING"):
        stock_poller.sweep_stock_trades()

    assert any("gap" in r.message.lower() for r in caplog.records)


def _earnings_prices_payload(symbols):
    """Matches GET /prices's `stocks` dict shape closely enough for
    sweep_stock_earnings' ticker-discovery step -- only `symbol` is read.
    Distinct from _prices_payload above (which takes pre-built entries)
    since sweep_stock_earnings' tests only care about the symbol list."""
    return {"stocks": {f"uuid-{s}": {"symbol": s} for s in symbols}}


def _earnings_payload(symbol, report_ids, next_report=None):
    return {
        "symbol": symbol,
        "reports": [
            {"id": rid, "period_label": f"Report {rid}", "report_date": f"2026-0{rid}-10T16:00:00.000Z",
             "revenue": "100", "earnings": "50", "eps": "0.5", "key_drivers": [], "status": "released"}
            for rid in report_ids
        ],
        "nextReport": next_report or {"periodLabel": "Next", "reportDate": "2026-09-10T16:00:00.000Z"},
    }


def test_sweep_stock_earnings_stores_reports_and_upcoming_for_every_ticker(monkeypatch, tmp_path):
    monkeypatch.setattr(db, "DB_PATH", str(tmp_path / "test.db"))
    db.init_db()
    monkeypatch.setattr(playfab_auth, "get_session", lambda *a: pytest.fail("earnings must not log in"))

    def fake_get(url, **kwargs):
        assert "x-playfab-session" not in kwargs.get("headers", {})
        if url.endswith("/prices"):
            return _FakeResponse(200, _earnings_prices_payload(["AMBR", "WNST"]))
        if url.endswith("/earnings/stock/AMBR"):
            return _FakeResponse(200, _earnings_payload("AMBR", [1, 2]))
        if url.endswith("/earnings/stock/WNST"):
            return _FakeResponse(200, _earnings_payload("WNST", [3]))
        raise AssertionError(f"unexpected URL {url}")

    monkeypatch.setattr(stock_poller._session, "get", fake_get)

    stock_poller.sweep_stock_earnings()

    with db.get_conn() as conn:
        reports = conn.execute("SELECT symbol, id FROM earnings_reports ORDER BY symbol, id").fetchall()
        upcoming = conn.execute("SELECT symbol FROM earnings_upcoming ORDER BY symbol").fetchall()

    assert [(r["symbol"], r["id"]) for r in reports] == [("AMBR", 1), ("AMBR", 2), ("WNST", 3)]
    assert [r["symbol"] for r in upcoming] == ["AMBR", "WNST"]


def test_sweep_stock_earnings_skips_a_ticker_on_401(monkeypatch, tmp_path):
    monkeypatch.setattr(db, "DB_PATH", str(tmp_path / "test.db"))
    db.init_db()
    monkeypatch.setattr(playfab_auth, "get_session", lambda *a: pytest.fail("earnings must not log in"))

    def fake_get(url, **kwargs):
        assert "x-playfab-session" not in kwargs.get("headers", {})
        if url.endswith("/prices"):
            return _FakeResponse(200, _earnings_prices_payload(["AMBR", "WNST"]))
        if url.endswith("/earnings/stock/AMBR"):
            return _FakeResponse(401)
        return _FakeResponse(200, _earnings_payload("WNST", [3]))

    monkeypatch.setattr(stock_poller._session, "get", fake_get)

    stock_poller.sweep_stock_earnings()

    with db.get_conn() as conn:
        rows = conn.execute("SELECT symbol FROM earnings_reports").fetchall()
    assert [r["symbol"] for r in rows] == ["WNST"]


def test_sweep_stock_earnings_continues_past_one_tickers_failure(monkeypatch, tmp_path):
    monkeypatch.setattr(db, "DB_PATH", str(tmp_path / "test.db"))
    db.init_db()
    monkeypatch.setattr(playfab_auth, "get_session", lambda: ("ticket-1", "PF-1"))

    def fake_get(url, **kwargs):
        if url.endswith("/prices"):
            return _FakeResponse(200, _earnings_prices_payload(["AMBR", "WNST"]))
        if url.endswith("/earnings/stock/AMBR"):
            raise requests.ConnectionError("boom")
        if url.endswith("/earnings/stock/WNST"):
            return _FakeResponse(200, _earnings_payload("WNST", [3]))
        raise AssertionError(f"unexpected URL {url}")

    monkeypatch.setattr(stock_poller._session, "get", fake_get)

    stock_poller.sweep_stock_earnings()  # must not raise

    with db.get_conn() as conn:
        rows = conn.execute("SELECT symbol FROM earnings_reports").fetchall()
    assert [r["symbol"] for r in rows] == ["WNST"]


def test_sweep_stock_earnings_logs_and_returns_on_ticker_discovery_failure(monkeypatch, tmp_path):
    monkeypatch.setattr(db, "DB_PATH", str(tmp_path / "test.db"))
    db.init_db()

    def fake_get(url, **kwargs):
        raise requests.ConnectionError("boom")

    monkeypatch.setattr(stock_poller._session, "get", fake_get)

    stock_poller.sweep_stock_earnings()  # must not raise

    with db.get_conn() as conn:
        rows = conn.execute("SELECT * FROM earnings_reports").fetchall()
    assert rows == []


def _bell(playfab_id):
    return [(n["type"], n["message"]) for n in db.list_notifications(playfab_id)]


def test_unknown_trader_type_bells_both_owner_ids_once(monkeypatch, tmp_path):
    import auth
    import config

    monkeypatch.setattr(db, "DB_PATH", str(tmp_path / "test.db"))
    db.init_db()
    monkeypatch.setattr(config, "OWNER_PLAYFAB_ID", "OWNER1")
    monkeypatch.setattr(stock_poller, "_last_newest_id", None)

    def batch(start):
        trades = [_sample_trade(start)]                                  # known: meanReversion
        for i, name in enumerate(["A", "B", "A", "C", "D"]):
            trades.append({**_sample_trade(start + 1 + i), "traderType": "arbBot", "traderName": name})
        return trades

    for start in (1, 100):                                               # second sweep: nothing new
        payload = _trades_payload(batch(start))
        monkeypatch.setattr(stock_poller._session, "get", lambda *a, **k: _FakeResponse(200, payload))
        stock_poller.sweep_stock_trades()

    for who in (auth.ADMIN_SESSION_PLAYFAB_ID, "OWNER1"):
        bell = _bell(who)
        assert len(bell) == 1 and bell[0][0] == "stock_trader_type_new"
        assert "'arbBot'" in bell[0][1] and "A, B, C" in bell[0][1] and "D" not in bell[0][1]
    # classification unchanged: still an AI persona row, all 12 trades stored
    assert "arbBot" in {r["trader_type"] for r in db.stock_ai_persona_list()}
    with db.get_conn() as conn:
        assert conn.execute("SELECT COUNT(*) AS c FROM stock_trade_feed").fetchone()["c"] == 12


def test_unknown_trader_type_skips_an_unset_owner_id(monkeypatch, tmp_path):
    import auth
    import config

    monkeypatch.setattr(db, "DB_PATH", str(tmp_path / "test.db"))
    db.init_db()
    monkeypatch.setattr(config, "OWNER_PLAYFAB_ID", "")
    stock_poller.alert_unknown_trader_types([{"traderType": "newGuy", "traderName": None}])
    stock_poller.alert_unknown_trader_types([{"traderType": "newGuy", "traderName": "Z"}])
    assert [t for t, _ in _bell(auth.ADMIN_SESSION_PLAYFAB_ID)] == ["stock_trader_type_new"]
    assert _bell("") == []


def test_index_delisting_and_reappearance_bell_both_owner_ids_once(monkeypatch, tmp_path):
    import auth
    import config
    from datetime import timezone

    monkeypatch.setattr(db, "DB_PATH", str(tmp_path / "test.db"))
    db.init_db()
    monkeypatch.setattr(config, "OWNER_PLAYFAB_ID", "OWNER1")

    def sweep(hours, skip=()):
        at = (datetime(2026, 12, 1, tzinfo=timezone.utc) + timedelta(hours=hours)).isoformat()
        for sym in db.STOCK_INDEX_SYMBOLS - set(skip):
            db.store_stock_price(f"u-{sym}", at, {"symbol": sym, "marketCap": 100.0})
        stock_poller.check_index_delistings(at)

    sweep(0)
    sweep(1, skip={"GLSS"})                    # absence observed from here: 24h at the hour-25 sweep
    sweep(24, skip={"GLSS"})
    sweep(25, skip={"GLSS"})
    sweep(26)
    sweep(27)
    for who in (auth.ADMIN_SESSION_PLAYFAB_ID, "OWNER1"):
        assert [t for t, _ in _bell(who)] == ["stock_relisted", "stock_delisted"]   # newest first
        assert all("GLSS" in m for _, m in _bell(who))


def test_stock_index_delistings_is_stock_export_bucket_only():
    import app as flaskapp

    assert "stock_index_delistings" in flaskapp.STOCK_EXPORT_TABLES
    for bucket in (flaskapp.EXPORTABLE_TABLES, flaskapp.CRYPTO_EXPORT_TABLES, flaskapp.GEM_EXPORT_TABLES,
                   flaskapp.OWNER_ONLY_EXPORT_TABLES):
        assert "stock_index_delistings" not in bucket


def test_owner_alerts_sent_is_owner_only_export():
    import app as flaskapp

    assert "owner_alerts_sent" in flaskapp.OWNER_ONLY_EXPORT_TABLES
    assert "owner_alerts_sent" not in flaskapp.EXPORTABLE_TABLES
