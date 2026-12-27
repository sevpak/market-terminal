import pytest
import requests

import db
import gem_poller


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
    """entries: dict of gem_type -> per-gem-type payload dict, matching the
    real GET /gems/prices response's `prices` shape."""
    return {"prices": entries, "timestamp": "2026-08-11T19:03:20.234Z"}


def test_sweep_gem_prices_stores_every_gem_type(monkeypatch, tmp_path):
    monkeypatch.setattr(db, "DB_PATH", str(tmp_path / "test.db"))
    db.init_db()

    payload = _prices_payload({
        "Diamond": {"currentPrice": 11968.64, "condition": "SCARCITY"},
        "Emerald": {"currentPrice": 746.24, "condition": "SCARCITY"},
    })
    monkeypatch.setattr(gem_poller._session, "get", lambda *a, **k: _FakeResponse(200, payload))

    gem_poller.sweep_gem_prices()

    with db.get_conn() as conn:
        rows = {r["gem_type"]: r["current_price"] for r in conn.execute("SELECT gem_type, current_price FROM gem_prices").fetchall()}

    assert rows == {"Diamond": 11968.64, "Emerald": 746.24}


def test_sweep_gem_prices_also_stores_into_gem_price_history(monkeypatch, tmp_path):
    monkeypatch.setattr(db, "DB_PATH", str(tmp_path / "test.db"))
    db.init_db()

    payload = _prices_payload({
        "Diamond": {"currentPrice": 11968.64, "reserveCash": 100.0, "reserveGems": 5.0, "volumeToday": 42.0},
    })
    monkeypatch.setattr(gem_poller._session, "get", lambda *a, **k: _FakeResponse(200, payload))

    gem_poller.sweep_gem_prices()

    with db.get_conn() as conn:
        rows = conn.execute("SELECT * FROM gem_price_history WHERE gem_type = 'Diamond'").fetchall()
    assert len(rows) == 1
    assert rows[0]["price"] == 11968.64
    assert rows[0]["reserve_cash"] == 100.0
    assert rows[0]["reserve_gems"] == 5.0
    assert rows[0]["volume"] == 42.0
    assert rows[0]["high"] is None
    assert rows[0]["low"] is None


def test_sweep_gem_prices_logs_and_skips_on_fetch_failure(monkeypatch, tmp_path):
    monkeypatch.setattr(db, "DB_PATH", str(tmp_path / "test.db"))
    db.init_db()

    def fake_get(*a, **k):
        raise requests.ConnectionError("upstream unreachable")

    monkeypatch.setattr(gem_poller._session, "get", fake_get)

    gem_poller.sweep_gem_prices()  # must not raise

    with db.get_conn() as conn:
        rows = conn.execute("SELECT * FROM gem_prices").fetchall()
    assert rows == []


def test_sweep_gem_prices_continues_past_one_gem_types_storage_failure(monkeypatch, tmp_path):
    monkeypatch.setattr(db, "DB_PATH", str(tmp_path / "test.db"))
    db.init_db()

    payload = _prices_payload({
        "Diamond": {"currentPrice": 1.0},
        "Sapphire": {"currentPrice": 42.0},
    })
    monkeypatch.setattr(gem_poller._session, "get", lambda *a, **k: _FakeResponse(200, payload))

    real_store = db.store_gem_price

    def flaky_store(gem_type, fetched_at, entry):
        if gem_type == "Diamond":
            raise Exception("simulated failure")
        real_store(gem_type, fetched_at, entry)

    monkeypatch.setattr(db, "store_gem_price", flaky_store)

    gem_poller.sweep_gem_prices()

    with db.get_conn() as conn:
        rows = {r["gem_type"] for r in conn.execute("SELECT gem_type FROM gem_prices").fetchall()}
    assert rows == {"Sapphire"}


def test_sweep_gem_price_history_stores_all_points_across_gem_types(monkeypatch, tmp_path):
    monkeypatch.setattr(db, "DB_PATH", str(tmp_path / "test.db"))
    db.init_db()

    prices_payload = _prices_payload({"Diamond": {}, "Emerald": {}})

    def fake_get(url, *a, **k):
        if url.endswith("/gems/prices"):
            return _FakeResponse(200, prices_payload)
        if url.endswith("/gems/prices/history/Diamond"):
            return _FakeResponse(200, {"points": [
                {"price": 11000.0, "high": 11100.0, "low": 10900.0, "volume": 1, "timestamp": "2026-08-11T00:00:00Z"},
                {"price": 11100.0, "high": 11200.0, "low": 11000.0, "volume": 2, "timestamp": "2026-08-11T00:01:00Z"},
            ]})
        if url.endswith("/gems/prices/history/Emerald"):
            return _FakeResponse(200, {"points": [
                {"price": 700.0, "high": 710.0, "low": 690.0, "volume": 3, "timestamp": "2026-08-11T00:00:00Z"},
            ]})
        raise AssertionError(f"unexpected URL requested: {url}")

    monkeypatch.setattr(gem_poller._session, "get", fake_get)

    gem_poller.sweep_gem_price_history()

    with db.get_conn() as conn:
        diamond_rows = conn.execute("SELECT * FROM gem_price_history WHERE gem_type = 'Diamond'").fetchall()
        emerald_rows = conn.execute("SELECT * FROM gem_price_history WHERE gem_type = 'Emerald'").fetchall()
    assert len(diamond_rows) == 2
    assert len(emerald_rows) == 1


def test_sweep_gem_price_history_logs_and_skips_on_discovery_failure(monkeypatch, tmp_path):
    monkeypatch.setattr(db, "DB_PATH", str(tmp_path / "test.db"))
    db.init_db()

    def fake_get(*a, **k):
        raise requests.ConnectionError("upstream unreachable")

    monkeypatch.setattr(gem_poller._session, "get", fake_get)

    gem_poller.sweep_gem_price_history()  # must not raise

    with db.get_conn() as conn:
        rows = conn.execute("SELECT * FROM gem_price_history").fetchall()
    assert rows == []


def test_sweep_gem_price_history_continues_past_one_gem_types_history_failure(monkeypatch, tmp_path):
    monkeypatch.setattr(db, "DB_PATH", str(tmp_path / "test.db"))
    db.init_db()

    prices_payload = _prices_payload({"Diamond": {}, "Sapphire": {}})

    def fake_get(url, *a, **k):
        if url.endswith("/gems/prices"):
            return _FakeResponse(200, prices_payload)
        if url.endswith("/gems/prices/history/Diamond"):
            raise requests.ConnectionError("upstream unreachable")
        if url.endswith("/gems/prices/history/Sapphire"):
            return _FakeResponse(200, {"points": [
                {"price": 3000.0, "high": 3100.0, "low": 2900.0, "volume": 1, "timestamp": "2026-08-11T00:00:00Z"},
            ]})
        raise AssertionError(f"unexpected URL requested: {url}")

    monkeypatch.setattr(gem_poller._session, "get", fake_get)

    gem_poller.sweep_gem_price_history()  # must not raise

    with db.get_conn() as conn:
        diamond_rows = conn.execute("SELECT * FROM gem_price_history WHERE gem_type = 'Diamond'").fetchall()
        sapphire_rows = conn.execute("SELECT * FROM gem_price_history WHERE gem_type = 'Sapphire'").fetchall()
    assert diamond_rows == []
    assert len(sapphire_rows) == 1


def test_backfill_gem_history_stores_points_from_all_ranges_and_dedupes_overlap(monkeypatch, tmp_path):
    monkeypatch.setattr(db, "DB_PATH", str(tmp_path / "test.db"))
    db.init_db()

    calls = []
    # 1y and 3m share timestamp 08-02; 1m and 1w share 08-05 -- real
    # overlap between ranges, same as upstream's actual windows, to prove
    # gem_price_history's (gem_type, timestamp) INSERT OR IGNORE collapses
    # the duplicates rather than just trusting the mock.
    points_by_range = {
        "1y": [
            {"timestamp": "2026-08-01T00:00:00Z", "price": 1},
            {"timestamp": "2026-08-02T00:00:00Z", "price": 2},
        ],
        "3m": [{"timestamp": "2026-08-02T00:00:00Z", "price": 2}],
        "1m": [
            {"timestamp": "2026-08-03T00:00:00Z", "price": 3},
            {"timestamp": "2026-08-04T00:00:00Z", "price": 4},
            {"timestamp": "2026-08-05T00:00:00Z", "price": 5},
        ],
        "1w": [{"timestamp": "2026-08-05T00:00:00Z", "price": 5}],
        "1d": [
            {"timestamp": "2026-08-06T00:00:00Z", "price": 6},
            {"timestamp": "2026-08-07T00:00:00Z", "price": 7},
        ],
    }

    def fake_get(url, params, **kwargs):
        calls.append((url, params))
        return _FakeResponse(200, {"points": points_by_range[params["range"]]})

    monkeypatch.setattr(gem_poller._session, "get", fake_get)

    result = gem_poller.backfill_gem_history("Diamond")

    assert [params["range"] for _, params in calls] == ["1y", "3m", "1m", "1w", "1d"]
    assert all(url == f"{gem_poller.GEM_API_BASE}/terminal/chart/gem/Diamond" for url, _ in calls)
    # Return value counts every point processed, including ones the DB
    # ignores as duplicates -- same convention as backfill_stock_history.
    assert result == 9
    with db.get_conn() as conn:
        rows = conn.execute(
            "SELECT timestamp, price FROM gem_price_history WHERE gem_type = 'Diamond' ORDER BY timestamp"
        ).fetchall()
    # Real dedup: 9 points in, only 7 distinct timestamps stored.
    assert [r["timestamp"] for r in rows] == [
        "2026-08-01T00:00:00Z", "2026-08-02T00:00:00Z", "2026-08-03T00:00:00Z",
        "2026-08-04T00:00:00Z", "2026-08-05T00:00:00Z", "2026-08-06T00:00:00Z",
        "2026-08-07T00:00:00Z",
    ]
    assert [r["price"] for r in rows] == [1, 2, 3, 4, 5, 6, 7]


def test_backfill_gem_history_stops_on_failed_range(monkeypatch):
    calls = []

    def fake_get(url, params, **kwargs):
        calls.append(params["range"])
        if params["range"] == "1m":
            return _FakeResponse(500)
        return _FakeResponse(200, {"points": []})

    monkeypatch.setattr(gem_poller._session, "get", fake_get)

    with pytest.raises(requests.HTTPError):
        gem_poller.backfill_gem_history("Diamond")

    assert calls == ["1y", "3m", "1m"]


def test_run_gem_history_backfill_continues_past_one_gem_type_failure(monkeypatch, tmp_path):
    monkeypatch.setattr(db, "DB_PATH", str(tmp_path / "test.db"))
    db.init_db()

    prices_payload = _prices_payload({"Diamond": {}, "Emerald": {}, "Sapphire": {}})
    one_point = {"points": [{"timestamp": "2026-08-01T00:00:00Z", "price": 1.0}]}

    # Fakes the real per-range HTTP calls backfill_gem_history makes (same
    # approach as test_run_stock_history_backfill_discovers_symbols_and_
    # continues_past_failure) rather than mocking backfill_gem_history
    # itself, so this exercises the actual per-gem-type call path.
    def fake_get(url, *a, **k):
        if url.endswith("/gems/prices"):
            return _FakeResponse(200, prices_payload)
        if url.endswith("/terminal/chart/gem/Emerald"):
            raise requests.ConnectionError("upstream unreachable")
        if url.startswith(f"{gem_poller.GEM_API_BASE}/terminal/chart/gem/"):
            return _FakeResponse(200, one_point)
        raise AssertionError(f"unexpected URL requested: {url}")

    monkeypatch.setattr(gem_poller._session, "get", fake_get)

    results = gem_poller.run_gem_history_backfill()

    # Emerald's very first range call raises, so it's absent -- not 0.
    assert results == {"Diamond": 5, "Sapphire": 5}
    with db.get_conn() as conn:
        gem_types = {r["gem_type"] for r in conn.execute("SELECT DISTINCT gem_type FROM gem_price_history").fetchall()}
    assert gem_types == {"Diamond", "Sapphire"}


