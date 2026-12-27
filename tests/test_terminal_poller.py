import requests

import db
import terminal_poller


class _FakeResponse:
    def __init__(self, status_code=200, payload=None):
        self.status_code = status_code
        self._payload = payload or {}

    def raise_for_status(self):
        if self.status_code >= 400:
            raise requests.HTTPError(f"{self.status_code}", response=self)

    def json(self):
        return self._payload


def test_sweep_gem_commodities_stores_every_gem_type(monkeypatch, tmp_path):
    monkeypatch.setattr(db, "DB_PATH", str(tmp_path / "test.db"))
    db.init_db()

    payload = {"gems": {
        "Diamond": {
            "change24h": 0.002, "change7d": 0.007, "change30d": 0.001,
            "marketCondition": "NORMAL", "poolHealth": 98.8,
            "pool": {"gems": 3817110.2, "cash": 45804444778.72},
            "volume24h": {"marketplace": 33563591.85, "pawn": 128288736.96, "pool": 7930612686.65},
            "volumeToday": 1420115336952, "tradesToday": 941157,
            "periodVolume": {
                "current30d": 14941857080.93, "previous30d": 120639219.18,
                "avg3mo": 5033441054.36, "change": 122.85, "vsAvg": 1.97,
            },
            "sparkline": [11993.5, 11996.0],
            "price": 10331.0, "fairValue": 10512.0, "priceRatio": 0.983,
        },
        "Emerald": {"change24h": 0.01},
    },
        "supply": {"totalRaw": 11145996, "totalRevealed": 717112, "currentlyProcessing": 241284,
                   "mined24h": 25666, "processed24h": 7682},
        "snapshotTime": "2026-11-27T20:28:00Z"}
    monkeypatch.setattr(terminal_poller._session, "get", lambda *a, **k: _FakeResponse(200, payload))

    terminal_poller.sweep_gem_commodities()

    with db.get_conn() as conn:
        rows = {r["gem_type"]: r for r in conn.execute("SELECT * FROM gem_commodities_snapshots").fetchall()}

    assert set(rows) == {"Diamond", "Emerald"}
    diamond = rows["Diamond"]
    assert diamond["change_24h"] == 0.002
    assert diamond["market_condition"] == "NORMAL"
    assert diamond["pool_gems"] == 3817110.2
    assert diamond["pool_cash"] == 45804444778.72
    assert diamond["volume_24h_marketplace"] == 33563591.85
    assert diamond["period_volume_current_30d"] == 14941857080.93
    assert diamond["sparkline"] is None
    assert (diamond["price"], diamond["fair_value"], diamond["price_ratio"]) == (10331.0, 10512.0, 0.983)
    with db.get_conn() as conn:
        supply = conn.execute("SELECT * FROM gem_supply_snapshots").fetchall()
    assert len(supply) == 1
    assert supply[0]["total_raw"] == 11145996 and supply[0]["processed_24h"] == 7682
    assert supply[0]["snapshot_time"] == "2026-11-27T20:28:00Z"


def test_sweep_gem_commodities_dedups_on_gem_type_and_fetched_at(monkeypatch, tmp_path):
    monkeypatch.setattr(db, "DB_PATH", str(tmp_path / "test.db"))
    db.init_db()
    fetched_at = "2026-08-17T00:00:00Z"

    db.store_gem_commodities_snapshot("Diamond", fetched_at, {"change24h": 0.1})
    db.store_gem_commodities_snapshot("Diamond", fetched_at, {"change24h": 999.0})

    with db.get_conn() as conn:
        rows = conn.execute("SELECT * FROM gem_commodities_snapshots WHERE gem_type = 'Diamond'").fetchall()
    assert len(rows) == 1
    assert rows[0]["change_24h"] == 0.1


def test_sweep_gem_commodities_logs_and_skips_on_fetch_failure(monkeypatch, tmp_path, caplog):
    monkeypatch.setattr(db, "DB_PATH", str(tmp_path / "test.db"))
    db.init_db()

    def _raise(*a, **k):
        raise requests.ConnectionError("boom")
    monkeypatch.setattr(terminal_poller._session, "get", _raise)

    terminal_poller.sweep_gem_commodities()

    with db.get_conn() as conn:
        count = conn.execute("SELECT COUNT(*) AS c FROM gem_commodities_snapshots").fetchone()["c"]
    assert count == 0


def test_sweep_economy_stores_macro_fields(monkeypatch, tmp_path):
    monkeypatch.setattr(db, "DB_PATH", str(tmp_path / "test.db"))
    db.init_db()

    payload = {
        "moneySupply": {"current": 54812908275.5, "change": 0.011},
        "totalAssets": 70333621582.22, "notionalAssets": 299354309055.63,
        "assetRatio": 1.28, "paperPremium": 4.26,
        "activePlayers": {"last24h": 592, "last7d": 698},
        "volume": {"marketplace": 83297330.14, "pawn": 2531555410.81, "transfers": 0, "total": 2614852740.95},
        "shorts": {"totalInterest": 3445744854.62},
        "dividendPools": {"totalBalance": 8306299816.72, "totalDeposited": 11543231513.99, "totalDistributed": 3236931697.27},
        "mining": {"totalOutput": 16792},
        "labor": {"openJobs": 52},
    }
    monkeypatch.setattr(terminal_poller._session, "get", lambda *a, **k: _FakeResponse(200, payload))

    terminal_poller.sweep_economy()

    with db.get_conn() as conn:
        row = conn.execute("SELECT * FROM economy_snapshots").fetchone()

    assert row["money_supply_current"] == 54812908275.5
    assert row["total_assets"] == 70333621582.22
    assert row["paper_premium"] == 4.26
    assert row["active_players_24h"] == 592
    assert row["active_players_7d"] == 698
    assert row["volume_marketplace"] == 83297330.14
    assert row["shorts_total_interest"] == 3445744854.62
    assert row["dividend_pools_balance"] == 8306299816.72


def test_sweep_economy_logs_and_skips_on_fetch_failure(monkeypatch, tmp_path):
    monkeypatch.setattr(db, "DB_PATH", str(tmp_path / "test.db"))
    db.init_db()

    def _raise(*a, **k):
        raise requests.ConnectionError("boom")
    monkeypatch.setattr(terminal_poller._session, "get", _raise)

    terminal_poller.sweep_economy()

    with db.get_conn() as conn:
        count = conn.execute("SELECT COUNT(*) AS c FROM economy_snapshots").fetchone()["c"]
    assert count == 0


def test_commodities_without_supply_writes_no_supply_row(monkeypatch, tmp_path):
    monkeypatch.setattr(db, "DB_PATH", str(tmp_path / "test.db"))
    db.init_db()
    monkeypatch.setattr(terminal_poller._session, "get",
                        lambda *a, **k: _FakeResponse(200, {"gems": {"Emerald": {"change24h": 0.01}}}))
    terminal_poller.sweep_gem_commodities()
    with db.get_conn() as conn:
        assert conn.execute("SELECT COUNT(*) FROM gem_supply_snapshots").fetchone()[0] == 0
        assert conn.execute("SELECT COUNT(*) FROM gem_commodities_snapshots").fetchone()[0] == 1


def test_gem_supply_snapshots_is_gem_scoped_not_public():
    import app as flaskapp
    assert "gem_supply_snapshots" in flaskapp.GEM_EXPORT_TABLES
    assert "gem_supply_snapshots" not in flaskapp.EXPORTABLE_TABLES


def test_sweep_economy_stores_pawn_pool_mining_processing_labor(monkeypatch, tmp_path):
    monkeypatch.setattr(db, "DB_PATH", str(tmp_path / "test.db"))
    db.init_db()
    payload = {
        "moneySupply": {"current": 1.0},
        "mining": {"totalOutput": 25666, "change": -0.1},
        "processing": {"throughput24h": 7682, "change": -0.6},
        "labor": {"openJobs": 58, "employedWorkers": 163, "change": 0.04},
        "pawnPool": {"balance": 959976014.75, "totalDeposited": 7.1e11, "totalWithdrawn": 7.0e11,
                     "currentRate": 0.6, "currentRatePercent": 60, "marketCondition": "NORMAL",
                     "priceRatio": 0.99751, "targetBalance": 1000000000},
        "snapshotDate": "2026-11-27T20:28:00.000Z",
    }
    monkeypatch.setattr(terminal_poller._session, "get", lambda *a, **k: _FakeResponse(200, payload))
    terminal_poller.sweep_economy()
    row = db.latest_economy_snapshot()
    assert row["pawn_pool_rate"] == 0.6
    assert row["pawn_pool_condition"] == "NORMAL"
    assert row["pawn_pool_price_ratio"] == 0.99751
    assert row["pawn_pool_target_balance"] == 1000000000
    assert row["mining_total_output"] == 25666
    assert row["processing_throughput_24h"] == 7682
    assert row["labor_open_jobs"] == 58 and row["labor_employed_workers"] == 163
    assert row["snapshot_date"] == "2026-11-27T20:28:00.000Z"


def test_economy_snapshot_without_new_blocks_stores_nulls(tmp_path, monkeypatch):
    monkeypatch.setattr(db, "DB_PATH", str(tmp_path / "test.db"))
    db.init_db()
    db.store_economy_snapshot("2026-11-27T00:00:00Z", {"moneySupply": {"current": 5.0}})
    row = db.latest_economy_snapshot()
    assert row["money_supply_current"] == 5.0
    assert row["pawn_pool_rate"] is None and row["mining_total_output"] is None


def test_economy_migration_adds_columns_to_an_old_table(tmp_path, monkeypatch):
    monkeypatch.setattr(db, "DB_PATH", str(tmp_path / "test.db"))
    with db.get_conn() as conn:
        conn.execute("CREATE TABLE economy_snapshots (fetched_at TEXT PRIMARY KEY, money_supply_current REAL)")
        conn.execute("CREATE TABLE gem_commodities_snapshots (gem_type TEXT, fetched_at TEXT, sparkline TEXT, PRIMARY KEY (gem_type, fetched_at))")
    db.init_db()
    with db.get_conn() as conn:
        cols = {c["name"] for c in conn.execute("PRAGMA table_info(economy_snapshots)")}
        gcols = {c["name"] for c in conn.execute("PRAGMA table_info(gem_commodities_snapshots)")}
    assert {"pawn_pool_rate", "labor_change", "snapshot_date"} <= cols
    assert {"price", "fair_value", "price_ratio"} <= gcols


def test_malformed_economy_and_commodities_payload_still_stores(tmp_path, monkeypatch):
    monkeypatch.setattr(db, "DB_PATH", str(tmp_path / "test.db"))
    db.init_db()
    db.store_economy_snapshot("2026-11-27T00:00:00Z", {
        "moneySupply": [1, 2], "volume": "oops",
        "pawnPool": {"balance": "n/a", "currentRate": "0.28", "marketCondition": 5},
        "labor": {"openJobs": "x", "employedWorkers": "163"}, "mining": None, "snapshotDate": 7,
    })
    row = db.latest_economy_snapshot()
    assert row["pawn_pool_balance"] is None and row["pawn_pool_rate"] == 0.28
    assert row["pawn_pool_condition"] is None and row["snapshot_date"] is None
    assert row["labor_open_jobs"] is None and row["labor_employed_workers"] == 163
    assert row["money_supply_current"] is None
    db.store_gem_commodities_snapshot(
        "Diamond", "t", {"price": "bad", "fairValue": "10512", "priceRatio": float("nan"), "pool": "x"})
    db.store_gem_supply_snapshot("t", {"totalRaw": "bad", "mined24h": "5"}, 123)
    with db.get_conn() as conn:
        c = conn.execute("SELECT * FROM gem_commodities_snapshots").fetchone()
        s = conn.execute("SELECT * FROM gem_supply_snapshots").fetchone()
    assert c["price"] is None and c["fair_value"] == 10512.0 and c["price_ratio"] is None
    assert s["total_raw"] is None and s["mined_24h"] == 5.0 and s["snapshot_time"] is None


_MARKETS = {"sectors": {
    "gem_mining": {"stocks": [{
        "symbol": "AMBR", "price": 1065.2661, "change24h": 0.01, "change7d": 0.02, "volume24h": 5.0,
        "fairValue": 1044.0807, "liquidity": {"cash": 53058167323.1178, "tokens": 49807432},
        "shortInterest": {"positionCount": 11, "sharesShort": 320498, "totalValue": 474839550.74}}],
        "topGainers": [{"symbol": "AMBR", "price": 1}]},
    "house_universe": {"stocks": [{"symbol": "HOUS", "price": 2.0, "liquidity": None, "shortInterest": None}]},
}}


def test_sweep_markets_stores_each_sector_stock_once(tmp_path, monkeypatch):
    monkeypatch.setattr(db, "DB_PATH", str(tmp_path / "test.db"))
    db.init_db()
    monkeypatch.setattr(terminal_poller._session, "get", lambda *a, **k: _FakeResponse(200, _MARKETS))
    terminal_poller.sweep_markets()
    with db.get_conn() as conn:
        rows = {r["symbol"]: r for r in conn.execute("SELECT * FROM stock_fundamentals_snapshots")}
    assert set(rows) == {"AMBR", "HOUS"}
    a = rows["AMBR"]
    assert a["sector"] == "gem_mining" and a["fair_value"] == 1044.0807 and a["short_positions"] == 11
    assert a["liquidity_cash"] == 53058167323.1178 and a["shares_short"] == 320498
    import app as flaskapp
    assert "stock_fundamentals_snapshots" in flaskapp.STOCK_EXPORT_TABLES
    assert "stock_fundamentals_snapshots" not in flaskapp.EXPORTABLE_TABLES


def test_sweep_markets_tolerates_null_short_interest(tmp_path, monkeypatch):
    monkeypatch.setattr(db, "DB_PATH", str(tmp_path / "test.db"))
    db.init_db()
    payload = {"sectors": {"s": {"stocks": [{"symbol": "ZZZ", "price": 3.0, "shortInterest": None}, "junk", {"price": 1}]}}}
    monkeypatch.setattr(terminal_poller._session, "get", lambda *a, **k: _FakeResponse(200, payload))
    terminal_poller.sweep_markets()
    with db.get_conn() as conn:
        rows = conn.execute("SELECT * FROM stock_fundamentals_snapshots").fetchall()
    assert len(rows) == 1 and rows[0]["symbol"] == "ZZZ"
    assert rows[0]["short_positions"] is None and rows[0]["liquidity_cash"] is None and rows[0]["price"] == 3.0


_OBSIDIAN = {
    "phase": "live", "timestamp": "2026-12-09T23:48:14.811Z",
    "elix": {"priceCash": 20.96, "change24h": -0.32, "marketCapCash": 1.7e11, "volumeCashToday": 8.6e9,
             "tradesToday": 44, "low24h": 19.17, "high24h": 30.94, "entryFee": 0.08, "exitFee": 0.25},
    "supply": {"genesis": 8.48e9, "heldByPlayers": 4.18e9, "inPool": 8.9e8, "inTokenPools": 3.1e9,
               "undistributedAirdrop": 0, "burned": 3.0e8, "circulating": 8.18e9},
    "bridge": {"reserveCash": 1.87e10, "reserveElix": 8.9e8, "totalCashBurned": 6.07e10,
               "feeRevenue": {"today": 1.7e9, "trailing7d": 2.3e9, "trailing30d": 4.5e9}},
    "tokenMarket": {"liveTokens": 356, "totalLaunched": 356, "tvlElix": 3.1e9,
                    "aggregateMarketCapElix": 5.3e14, "volumeElix24h": 9.7e6, "launches7d": 0},
    "network": {"holders": 639, "activeTokens24h": 14, "airdropReserveElix": 0, "airdropDistributedElix": 1.488e8},
}


def test_sweep_obsidian_stores_every_block(tmp_path, monkeypatch):
    monkeypatch.setattr(db, "DB_PATH", str(tmp_path / "test.db"))
    db.init_db()
    monkeypatch.setattr(terminal_poller._session, "get", lambda *a, **k: _FakeResponse(200, _OBSIDIAN))
    terminal_poller.sweep_obsidian()
    with db.get_conn() as conn:
        r = conn.execute("SELECT * FROM obsidian_macro_snapshots").fetchone()
    assert r["upstream_at"] == "2026-12-09T23:48:14.811Z" and r["elix_price"] == 20.96
    assert r["elix_trades_today"] == 44 and r["exit_fee"] == 0.25 and r["circulating"] == 8.18e9
    assert r["bridge_reserve_cash"] == 1.87e10 and r["fee_revenue_30d"] == 4.5e9
    assert r["live_tokens"] == 356 and r["launches_7d"] == 0 and r["volume_elix_24h"] == 9.7e6
    assert r["holders"] == 639 and r["airdrop_distributed_elix"] == 1.488e8
    import app as flaskapp
    assert "obsidian_macro_snapshots" in flaskapp.CRYPTO_EXPORT_TABLES
    assert "obsidian_macro_snapshots" not in flaskapp.EXPORTABLE_TABLES


def test_sweep_obsidian_tolerates_missing_blocks(tmp_path, monkeypatch):
    monkeypatch.setattr(db, "DB_PATH", str(tmp_path / "test.db"))
    db.init_db()
    monkeypatch.setattr(terminal_poller._session, "get", lambda *a, **k: _FakeResponse(200, {"bridge": None, "elix": "junk"}))
    terminal_poller.sweep_obsidian()
    with db.get_conn() as conn:
        r = conn.execute("SELECT * FROM obsidian_macro_snapshots").fetchone()
    assert r is not None and r["elix_price"] is None and r["bridge_reserve_cash"] is None


def _bar(start, close, trades=0):
    return {"periodStart": start, "open": 1.0, "high": 2.0, "low": 0.5, "close": close, "trades": trades,
            "volume": 10.0, "buyVolume": 6.0, "sellVolume": 4.0, "institutionalNet": 3.0, "playerNet": -1.0}


def test_sweep_hourly_bars_backfills_then_overwrites_recent(tmp_path, monkeypatch):
    monkeypatch.setattr(db, "DB_PATH", str(tmp_path / "test.db"))
    db.init_db()
    monkeypatch.setattr(terminal_poller, "BARS_CALL_SPACING_SECONDS", 0)
    prices = {"stocks": {"id1": {"symbol": "AMBR"}, "id2": {"symbol": "HOUS"}, "id3": "junk"}}
    history = {"AMBR": [_bar("2026-12-09T20:00:00.000Z", 5.0), _bar("2026-12-09T21:00:00.000Z", 6.0)],
               "HOUS": [_bar("2026-12-09T21:00:00.000Z", 9.0)]}
    calls = []

    def fake_get(url, params=None, **k):
        if url.endswith("/prices"):
            return _FakeResponse(200, prices)
        sym = url.rsplit("/", 1)[1]
        calls.append((sym, params["from"]))
        if sym == "HOUS" and len(calls) > 2:
            return _FakeResponse(503)  # one symbol failing must not stop the others
        return _FakeResponse(200, {"data": history[sym]})

    monkeypatch.setattr(terminal_poller._session, "get", fake_get)
    terminal_poller.sweep_hourly_bars()
    assert calls == [("AMBR", terminal_poller.BARS_BACKFILL_FROM), ("HOUS", terminal_poller.BARS_BACKFILL_FROM)]

    # Second run: start from the newest bar minus BAR_REFRESH_HOURS, and a revised bar overwrites.
    history["AMBR"] = [_bar("2026-12-09T21:00:00.000Z", 7.5, trades=3), _bar("2026-12-09T22:00:00.000Z", 8.0)]
    terminal_poller.sweep_hourly_bars()
    assert calls[2] == ("AMBR", "2026-12-09T09:00:00Z")
    with db.get_conn() as conn:
        rows = {(r["symbol"], r["period_start"]): r for r in conn.execute("SELECT * FROM stock_hourly_bars")}
    assert len(rows) == 4
    r = rows[("AMBR", "2026-12-09T21:00:00.000Z")]
    assert r["close"] == 7.5 and r["trades"] == 3 and r["institutional_net"] == 3.0 and r["player_net"] == -1.0
    assert rows[("AMBR", "2026-12-09T20:00:00.000Z")]["close"] == 5.0
    import app as flaskapp
    assert "stock_hourly_bars" in flaskapp.STOCK_EXPORT_TABLES
    assert "stock_hourly_bars" not in flaskapp.EXPORTABLE_TABLES


def test_vitrine_treasury_row_only_on_change(tmp_path, monkeypatch):
    monkeypatch.setattr(db, "DB_PATH", str(tmp_path / "test.db"))
    db.init_db()
    v = {"elix": 15690611.24, "fromMintElix": 4700000, "fromFeesElix": 10990611.24,
         "secondaryVolumeElix": 366353708, "minted": 470}
    for at, block in [("2026-12-09T00:00:00Z", v), ("2026-12-09T00:00:30Z", dict(v)),
                      ("2026-12-09T00:01:00Z", {**v, "minted": 471}), ("2026-12-09T00:01:30Z", None)]:
        db.store_overview({"at": at, "stats": {}, "vitrineTreasury": block})
    with db.get_conn() as conn:
        rows = conn.execute("SELECT at, minted FROM vitrine_treasury_snapshots ORDER BY at").fetchall()
    assert [tuple(r) for r in rows] == [("2026-12-09T00:00:00Z", 470), ("2026-12-09T00:01:00Z", 471)]
