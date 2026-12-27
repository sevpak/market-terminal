from datetime import datetime, timedelta, timezone

import pytest

import db


def _days_ago(n):
    """UTC midnight n days before now, for fixtures that must stay inside
    now-relative lookback windows instead of aging out of them."""
    return datetime.now(timezone.utc).replace(hour=0, minute=0, second=0, microsecond=0) - timedelta(days=n)


def _isolate_db(tmp_path, monkeypatch):
    monkeypatch.setattr(db, "DB_PATH", str(tmp_path / "test.db"))
    db.init_db()


def test_store_player_skips_unchanged_holdings(tmp_path, monkeypatch):
    _isolate_db(tmp_path, monkeypatch)

    payload = {
        "player": {"elixBalance": 100.0},
        "portfolioElix": 500.0,
        "holdings": [
            {"ticker": "ORBIT", "name": "Orbit Coin", "balance": 10.0, "price": 25.0, "valueElix": 250.0},
            {"ticker": "ETHER", "name": "Ether", "balance": 1.0, "price": 746.0, "valueElix": 746.0},
        ],
        "trades": [],
    }

    db.store_player("owner", "2026-01-01T00:00:00Z", payload)
    db.store_player("owner", "2026-01-01T00:00:30Z", payload)  # identical -> skipped
    db.store_player("owner", "2026-01-01T00:01:00Z", payload)  # identical -> skipped

    changed_payload = dict(payload, holdings=[
        {"ticker": "ORBIT", "name": "Orbit Coin", "balance": 12.0, "price": 25.0, "valueElix": 300.0},
        {"ticker": "ETHER", "name": "Ether", "balance": 1.0, "price": 746.0, "valueElix": 746.0},
    ])
    db.store_player("owner", "2026-01-01T00:01:30Z", changed_payload)  # changed -> stored

    with db.get_conn() as conn:
        distinct = conn.execute(
            "SELECT DISTINCT fetched_at FROM player_holdings ORDER BY fetched_at"
        ).fetchall()
        snapshot_count = conn.execute("SELECT COUNT(*) AS c FROM player_snapshots").fetchone()["c"]

    assert [r["fetched_at"] for r in distinct] == ["2026-01-01T00:00:00Z", "2026-01-01T00:01:30Z"]
    assert snapshot_count == 4  # unaffected by the holdings dedup -- one row per poll

    latest = db.latest_player_holdings("owner")
    assert {h["ticker"]: h["balance"] for h in latest} == {"ORBIT": 12.0, "ETHER": 1.0}


def test_store_player_without_dedup_flag_stores_every_poll(tmp_path, monkeypatch):
    """Default dedup_snapshot=False must be byte-for-byte unchanged from
    today's WATCHED_PLAYERS behavior -- every poll gets its own
    player_snapshots row even when nothing changed."""
    _isolate_db(tmp_path, monkeypatch)

    payload = {
        "player": {"elixBalance": 100.0},
        "portfolioElix": 500.0,
        "holdings": [],
        "trades": [],
    }

    db.store_player("owner", "2026-01-01T00:00:00Z", payload)
    db.store_player("owner", "2026-01-01T00:01:00Z", payload)
    db.store_player("owner", "2026-01-01T00:02:00Z", payload)

    history = db.player_history("owner")
    assert len(history) == 3


def test_store_player_dedup_snapshot_skips_unchanged_balance(tmp_path, monkeypatch):
    _isolate_db(tmp_path, monkeypatch)

    payload = {
        "player": {"elixBalance": 100.0},
        "portfolioElix": 500.0,
        "holdings": [],
        "trades": [],
    }

    db.store_player("newplayer", "2026-01-01T00:00:00Z", payload, dedup_snapshot=True)
    db.store_player("newplayer", "2026-01-01T00:01:00Z", payload, dedup_snapshot=True)  # identical -> skipped
    db.store_player("newplayer", "2026-01-01T00:02:00Z", payload, dedup_snapshot=True)  # identical -> skipped

    changed_payload = dict(payload, portfolioElix=600.0)
    db.store_player("newplayer", "2026-01-01T00:03:00Z", changed_payload, dedup_snapshot=True)  # changed -> stored

    history = db.player_history("newplayer")
    assert [h["fetched_at"] for h in history] == ["2026-01-01T00:00:00Z", "2026-01-01T00:03:00Z"]
    assert history[-1]["portfolio_elix"] == 600.0


def test_store_player_dedup_snapshot_first_call_always_stores(tmp_path, monkeypatch):
    """A player with no prior snapshot row must always get stored on the
    first call, even with dedup_snapshot=True -- there's nothing to
    compare against yet."""
    _isolate_db(tmp_path, monkeypatch)

    payload = {"player": {"elixBalance": 1.0}, "portfolioElix": 2.0, "holdings": [], "trades": []}
    db.store_player("brandnew", "2026-01-01T00:00:00Z", payload, dedup_snapshot=True)

    history = db.player_history("brandnew")
    assert len(history) == 1


def test_known_tickers_empty_when_no_data(tmp_path, monkeypatch):
    _isolate_db(tmp_path, monkeypatch)
    assert db.known_tickers() == []


def test_anonymous_dex_trades_dedupe_on_repoll(tmp_path, monkeypatch):
    # SQLite treats NULL as always-distinct in a PRIMARY KEY, so an
    # anonymous trade (trader=None from upstream) previously produced a new
    # row every time it was re-seen in the overlapping rolling feed window.
    _isolate_db(tmp_path, monkeypatch)

    trade = {
        "trader": None, "anonymous": True, "buyback": False, "side": "buy",
        "ticker": "CLOAK", "tokenAmount": 1603.59, "elixAmount": 1155, "price": 0.72,
        "at": "2026-07-22T01:38:55.305Z",
    }

    with db.get_conn() as conn:
        db._store_dex_trades(conn, [trade])
        db._store_dex_trades(conn, [trade])  # same trade re-seen on a later poll
        db._store_dex_trades(conn, [trade])
        count = conn.execute("SELECT COUNT(*) AS c FROM dex_feed").fetchone()["c"]
        trader = conn.execute("SELECT trader FROM dex_feed").fetchone()["trader"]

    assert count == 1
    assert trader == "anonymous"


def test_migration_collapses_existing_null_trader_duplicates(tmp_path, monkeypatch):
    """Simulate the pre-#110 schema directly (dex_feed's old PRIMARY KEY
    included `trader`, so this state was reachable in production before
    both migrations existed): the same anonymous trade stored 3 times with
    a literal NULL trader, alongside a distinct real trade. init_db() must
    collapse the NULL duplicates down to one 'anonymous' row and leave the
    real trade untouched -- exercises _migrate_dex_feed_null_traders
    followed by _migrate_dex_feed_trader_key in sequence, the same order
    init_db() itself runs them in."""
    import sqlite3

    db_path = str(tmp_path / "test.db")
    monkeypatch.setattr(db, "DB_PATH", db_path)

    with sqlite3.connect(db_path) as conn:
        conn.execute(
            """
            CREATE TABLE dex_feed (
                at TEXT, trader TEXT, anonymous INTEGER, buyback INTEGER, side TEXT,
                ticker TEXT, token_amount REAL, elix_amount REAL, price REAL,
                PRIMARY KEY (at, ticker, trader, side, token_amount, elix_amount)
            )
            """
        )
        for _ in range(3):
            conn.execute(
                """
                INSERT INTO dex_feed
                (at, trader, anonymous, buyback, side, ticker, token_amount, elix_amount, price)
                VALUES ('2026-07-22T01:38:55.305Z', NULL, 1, 0, 'buy', 'CLOAK', 1603.59, 1155, 0.72)
                """
            )
        # A distinct real trade should be untouched by either migration.
        conn.execute(
            """
            INSERT INTO dex_feed
            (at, trader, anonymous, buyback, side, ticker, token_amount, elix_amount, price)
            VALUES ('2026-07-22T01:39:00.000Z', 'Spyvun', 0, 0, 'buy', 'LEMON', 45395.5, 1154, 0.02)
            """
        )
        count_before = conn.execute("SELECT COUNT(*) AS c FROM dex_feed").fetchone()[0]

    assert count_before == 4

    db.init_db()

    with db.get_conn() as conn:
        rows = conn.execute("SELECT trader, ticker FROM dex_feed ORDER BY ticker").fetchall()

    assert [dict(r) for r in rows] == [
        {"trader": "anonymous", "ticker": "CLOAK"},
        {"trader": "Spyvun", "ticker": "LEMON"},
    ]


def test_migration_collapses_existing_trader_rename_duplicates(tmp_path, monkeypatch):
    """Simulate the actual issue #110 scenario: the same physical trade
    stored twice under two different trader names (a rename), on the
    pre-#110 schema. init_db() must collapse them to one row, keeping
    whichever trader was inserted last (MAX(rowid) as an insertion-order
    proxy) -- see _migrate_dex_feed_trader_key."""
    import sqlite3

    db_path = str(tmp_path / "test.db")
    monkeypatch.setattr(db, "DB_PATH", db_path)

    with sqlite3.connect(db_path) as conn:
        conn.execute(
            """
            CREATE TABLE dex_feed (
                at TEXT, trader TEXT, anonymous INTEGER, buyback INTEGER, side TEXT,
                ticker TEXT, token_amount REAL, elix_amount REAL, price REAL,
                PRIMARY KEY (at, ticker, trader, side, token_amount, elix_amount)
            )
            """
        )
        conn.execute(
            """
            INSERT INTO dex_feed
            (at, trader, anonymous, buyback, side, ticker, token_amount, elix_amount, price)
            VALUES ('2026-07-22T01:38:55.305Z', 'MrWelton', 0, 0, 'buy', 'ORBIT', 10.0, 100.0, 10.0)
            """
        )
        conn.execute(
            """
            INSERT INTO dex_feed
            (at, trader, anonymous, buyback, side, ticker, token_amount, elix_amount, price)
            VALUES ('2026-07-22T01:38:55.305Z', 'DrGoofBallSillyWilly', 0, 0, 'buy', 'ORBIT', 10.0, 100.0, 10.0)
            """
        )
        count_before = conn.execute("SELECT COUNT(*) AS c FROM dex_feed").fetchone()[0]

    assert count_before == 2

    db.init_db()

    with db.get_conn() as conn:
        rows = conn.execute("SELECT trader, ticker FROM dex_feed").fetchall()

    assert [dict(r) for r in rows] == [{"trader": "DrGoofBallSillyWilly", "ticker": "ORBIT"}]

    # Re-running init_db() (which now runs against the already-migrated
    # new-schema table) should be a no-op.
    db.init_db()
    with db.get_conn() as conn:
        count_after = conn.execute("SELECT COUNT(*) AS c FROM dex_feed").fetchone()["c"]
    assert count_after == 1


def test_feed_page_merges_dex_and_elix_newest_first(tmp_path, monkeypatch):
    _isolate_db(tmp_path, monkeypatch)
    with db.get_conn() as conn:
        conn.execute(
            "INSERT INTO dex_feed (at, trader, anonymous, buyback, side, ticker, token_amount, elix_amount, price) "
            "VALUES ('2026-01-01T00:00:00Z', 'owner', 0, 0, 'buy', 'ORBIT', 10.0, 100.0, 10.0)"
        )
        conn.execute(
            "INSERT INTO elix_feed (at, trader, side, elix, cash) "
            "VALUES ('2026-01-01T00:01:00Z', 'ari', 'sell', 50.0, 500.0)"
        )
        conn.execute(
            "INSERT INTO dex_feed (at, trader, anonymous, buyback, side, ticker, token_amount, elix_amount, price) "
            "VALUES ('2026-01-01T00:02:00Z', 'owner', 0, 0, 'sell', 'ORBIT', 5.0, 55.0, 11.0)"
        )

    rows, total = db.feed_page(None, None, page=1, limit=50)

    assert total == 3
    assert [r["at"] for r in rows] == [
        "2026-01-01T00:02:00Z", "2026-01-01T00:01:00Z", "2026-01-01T00:00:00Z",
    ]
    assert rows[0]["kind"] == "dex"
    assert rows[1]["kind"] == "elix"
    assert rows[1]["ticker"] == "ELIX"
    assert rows[1]["elix"] == 50.0


def test_feed_page_ticker_elix_selects_only_elix_feed(tmp_path, monkeypatch):
    _isolate_db(tmp_path, monkeypatch)
    with db.get_conn() as conn:
        conn.execute(
            "INSERT INTO dex_feed (at, trader, anonymous, buyback, side, ticker, token_amount, elix_amount, price) "
            "VALUES ('2026-01-01T00:00:00Z', 'owner', 0, 0, 'buy', 'ORBIT', 10.0, 100.0, 10.0)"
        )
        conn.execute(
            "INSERT INTO elix_feed (at, trader, side, elix, cash) "
            "VALUES ('2026-01-01T00:01:00Z', 'ari', 'sell', 50.0, 500.0)"
        )

    rows, total = db.feed_page("elix", None, page=1, limit=50)  # lowercase, must match case-insensitively

    assert total == 1
    assert rows[0]["kind"] == "elix"


def test_feed_page_ticker_other_selects_only_that_dex_ticker(tmp_path, monkeypatch):
    _isolate_db(tmp_path, monkeypatch)
    with db.get_conn() as conn:
        conn.execute(
            "INSERT INTO dex_feed (at, trader, anonymous, buyback, side, ticker, token_amount, elix_amount, price) "
            "VALUES ('2026-01-01T00:00:00Z', 'owner', 0, 0, 'buy', 'ORBIT', 10.0, 100.0, 10.0)"
        )
        conn.execute(
            "INSERT INTO dex_feed (at, trader, anonymous, buyback, side, ticker, token_amount, elix_amount, price) "
            "VALUES ('2026-01-01T00:01:00Z', 'owner', 0, 0, 'buy', 'ETHER', 1.0, 700.0, 700.0)"
        )
        conn.execute(
            "INSERT INTO elix_feed (at, trader, side, elix, cash) "
            "VALUES ('2026-01-01T00:02:00Z', 'ari', 'sell', 50.0, 500.0)"
        )

    rows, total = db.feed_page("orbit", None, page=1, limit=50)  # lowercase, must match case-insensitively

    assert total == 1
    assert rows[0]["kind"] == "dex"
    assert rows[0]["ticker"] == "ORBIT"


def test_feed_page_trader_matches_both_tables(tmp_path, monkeypatch):
    _isolate_db(tmp_path, monkeypatch)
    with db.get_conn() as conn:
        conn.execute(
            "INSERT INTO dex_feed (at, trader, anonymous, buyback, side, ticker, token_amount, elix_amount, price) "
            "VALUES ('2026-01-01T00:00:00Z', 'owner', 0, 0, 'buy', 'ORBIT', 10.0, 100.0, 10.0)"
        )
        conn.execute(
            "INSERT INTO elix_feed (at, trader, side, elix, cash) "
            "VALUES ('2026-01-01T00:01:00Z', 'owner', 'sell', 50.0, 500.0)"
        )
        conn.execute(
            "INSERT INTO elix_feed (at, trader, side, elix, cash) "
            "VALUES ('2026-01-01T00:02:00Z', 'ari', 'sell', 50.0, 500.0)"
        )

    rows, total = db.feed_page(None, "OWNER", page=1, limit=50)  # uppercase, must match case-insensitively

    assert total == 2
    assert {r["kind"] for r in rows} == {"dex", "elix"}


def test_feed_page_pagination_slices_correctly(tmp_path, monkeypatch):
    _isolate_db(tmp_path, monkeypatch)
    with db.get_conn() as conn:
        for i in range(5):
            conn.execute(
                "INSERT INTO dex_feed (at, trader, anonymous, buyback, side, ticker, token_amount, elix_amount, price) "
                "VALUES (?, 'owner', 0, 0, 'buy', 'ORBIT', 1.0, 1.0, 1.0)",
                (f"2026-01-01T00:0{i}:00Z",),
            )

    page1, total1 = db.feed_page(None, None, page=1, limit=2)
    page2, total2 = db.feed_page(None, None, page=2, limit=2)
    page3, total3 = db.feed_page(None, None, page=3, limit=2)

    assert total1 == total2 == total3 == 5
    assert [r["at"] for r in page1] == ["2026-01-01T00:04:00Z", "2026-01-01T00:03:00Z"]
    assert [r["at"] for r in page2] == ["2026-01-01T00:02:00Z", "2026-01-01T00:01:00Z"]
    assert [r["at"] for r in page3] == ["2026-01-01T00:00:00Z"]


def test_feed_page_since_until_bounds_both_tables(tmp_path, monkeypatch):
    _isolate_db(tmp_path, monkeypatch)
    with db.get_conn() as conn:
        conn.execute(
            "INSERT INTO dex_feed (at, trader, anonymous, buyback, side, ticker, token_amount, elix_amount, price) "
            "VALUES ('2026-01-01T00:00:00Z', 'owner', 0, 0, 'buy', 'ORBIT', 10.0, 100.0, 10.0)"
        )
        conn.execute(
            "INSERT INTO dex_feed (at, trader, anonymous, buyback, side, ticker, token_amount, elix_amount, price) "
            "VALUES ('2026-01-01T00:05:00Z', 'owner', 0, 0, 'sell', 'ORBIT', 5.0, 55.0, 11.0)"
        )
        conn.execute(
            "INSERT INTO dex_feed (at, trader, anonymous, buyback, side, ticker, token_amount, elix_amount, price) "
            "VALUES ('2026-01-01T00:10:00Z', 'owner', 0, 0, 'buy', 'ORBIT', 1.0, 12.0, 12.0)"
        )
        conn.execute(
            "INSERT INTO elix_feed (at, trader, side, elix, cash) "
            "VALUES ('2026-01-01T00:05:30Z', 'ari', 'sell', 50.0, 500.0)"
        )

    rows, total = db.feed_page(
        None, None, page=1, limit=50, since="2026-01-01T00:05:00Z", until="2026-01-01T00:06:00Z",
    )

    assert total == 2
    assert {r["at"] for r in rows} == {"2026-01-01T00:05:00Z", "2026-01-01T00:05:30Z"}


def test_feed_page_since_until_default_to_unbounded(tmp_path, monkeypatch):
    _isolate_db(tmp_path, monkeypatch)
    with db.get_conn() as conn:
        conn.execute(
            "INSERT INTO dex_feed (at, trader, anonymous, buyback, side, ticker, token_amount, elix_amount, price) "
            "VALUES ('2026-01-01T00:00:00Z', 'owner', 0, 0, 'buy', 'ORBIT', 10.0, 100.0, 10.0)"
        )

    rows, total = db.feed_page(None, None, page=1, limit=50)

    assert total == 1
    assert rows[0]["at"] == "2026-01-01T00:00:00Z"


def test_anonymous_trades_page_only_returns_anonymous_rows(tmp_path, monkeypatch):
    _isolate_db(tmp_path, monkeypatch)
    with db.get_conn() as conn:
        conn.execute(
            "INSERT INTO dex_feed (at, trader, anonymous, buyback, side, ticker, token_amount, elix_amount, price) "
            "VALUES ('2026-01-01T00:00:00Z', 'owner', 0, 0, 'buy', 'ORBIT', 10.0, 100.0, 10.0)"
        )
        conn.execute(
            "INSERT INTO dex_feed (at, trader, anonymous, buyback, side, ticker, token_amount, elix_amount, price) "
            "VALUES ('2026-01-01T00:01:00Z', NULL, 1, 0, 'buy', 'CLOAK', 4200.0, 1000000.0, 238.1)"
        )

    rows, total = db.anonymous_trades_page(page=1, limit=50)

    assert total == 1
    assert rows[0]["ticker"] == "CLOAK"


def test_anonymous_trades_page_newest_first_and_paginated(tmp_path, monkeypatch):
    _isolate_db(tmp_path, monkeypatch)
    with db.get_conn() as conn:
        for i in range(3):
            conn.execute(
                "INSERT INTO dex_feed (at, trader, anonymous, buyback, side, ticker, token_amount, elix_amount, price) "
                "VALUES (?, NULL, 1, 0, 'buy', 'CLOAK', 1.0, 1.0, 1.0)",
                (f"2026-01-01T00:0{i}:00Z",),
            )

    page1, total = db.anonymous_trades_page(page=1, limit=2)
    page2, _ = db.anonymous_trades_page(page=2, limit=2)

    assert total == 3
    assert [r["at"] for r in page1] == ["2026-01-01T00:02:00Z", "2026-01-01T00:01:00Z"]
    assert [r["at"] for r in page2] == ["2026-01-01T00:00:00Z"]


def test_history_downsampled_tail_keeps_recent_full_resolution(tmp_path, monkeypatch):
    """The last `recent_days` must come back at full resolution (every
    PriceGlowChart timeframe tab up to 7D depends on this), while anything
    older is capped to `max_older_points` -- see issue [perf-2026-08-03]."""
    _isolate_db(tmp_path, monkeypatch)
    now = datetime.now(timezone.utc)

    with db.get_conn() as conn:
        # 20 recent points (well within 7 days) -- must all survive untouched.
        for i in range(20):
            t = (now - timedelta(hours=i)).isoformat(timespec="milliseconds").replace("+00:00", "Z")
            conn.execute("INSERT INTO chart_points (t, p) VALUES (?, ?)", (t, float(i)))
        # 500 old points (all older than 7 days) -- must be capped.
        for i in range(500):
            t = (now - timedelta(days=10, hours=i)).isoformat(timespec="milliseconds").replace("+00:00", "Z")
            conn.execute("INSERT INTO chart_points (t, p) VALUES (?, ?)", (t, float(1000 + i)))

    with db.get_conn() as conn:
        rows = db._history_with_downsampled_tail(
            conn, "chart_points", "t", "t, p", recent_days=7, max_older_points=50,
        )

    recent_rows = [r for r in rows if r["p"] < 1000]
    older_rows = [r for r in rows if r["p"] >= 1000]
    assert len(recent_rows) == 20  # every recent point kept
    assert 0 < len(older_rows) <= 50  # older points capped, but not dropped entirely
    # Chronological order preserved end-to-end (older points sort before recent ones).
    assert [r["t"] for r in rows] == sorted(r["t"] for r in rows)


def test_history_downsampled_tail_caps_recent_window_too(tmp_path, monkeypatch):
    """Issue #157: the "recent" slice was full resolution with NO cap at
    all -- at POLL_SECONDS=30, 7 days of real production polling is
    ~20,160 rows (~900KB) served fresh on every single request, which is
    exactly the kind of steady-state CPU/bandwidth cost the VM's high
    baseline usage traced back to. Once the recent slice exceeds
    max_recent_points, it must now be downsampled the same way the older
    slice already was."""
    _isolate_db(tmp_path, monkeypatch)
    now = datetime.now(timezone.utc)

    with db.get_conn() as conn:
        # 500 recent points, all well within 7 days -- must be capped to 50.
        for i in range(500):
            t = (now - timedelta(minutes=i)).isoformat(timespec="milliseconds").replace("+00:00", "Z")
            conn.execute("INSERT INTO chart_points (t, p) VALUES (?, ?)", (t, float(i)))

    with db.get_conn() as conn:
        rows = db._history_with_downsampled_tail(
            conn, "chart_points", "t", "t, p", recent_days=7, max_recent_points=50,
        )

    assert 0 < len(rows) <= 50
    assert [r["t"] for r in rows] == sorted(r["t"] for r in rows)


def test_unfiltered_time_bounded_history_uses_rowid_fast_path(tmp_path, monkeypatch):
    """Review finding B-C1: _history_with_downsampled_tail always adds a
    time bound to where_sql, which used to push unfiltered tables like
    chart_points onto the ROW_NUMBER() full-scan path meant only for
    entity-filtered history. Every row of an unfiltered table participates,
    so the cheap rowid-stride scan must still be used."""
    _isolate_db(tmp_path, monkeypatch)
    now = datetime.now(timezone.utc)
    with db.get_conn() as conn:
        for i in range(300):
            t = (now - timedelta(days=10) + timedelta(minutes=i * 60)).isoformat(timespec="milliseconds").replace("+00:00", "Z")
            conn.execute("INSERT INTO chart_points (t, p) VALUES (?, ?)", (t, float(i)))

    statements = []
    with db.get_conn() as conn:
        conn.set_trace_callback(statements.append)
        rows = db._history_with_downsampled_tail(
            conn, "chart_points", "t", "t, p", recent_days=7, max_older_points=20, max_recent_points=20,
        )

    assert not any("ROW_NUMBER" in s for s in statements)
    assert 0 < len(rows) < 60  # floor(n/max) stride can overshoot each slice slightly
    assert [r["t"] for r in rows] == sorted(r["t"] for r in rows)


def test_downsampled_filtered_history_has_no_aliasing_gap(tmp_path, monkeypatch):
    """Confirmed live in production (owner's/Cliffhanger9's Portfolio History
    charts): a *filtered* downsample (one player's rows out of a table
    shared by every watched player) used to stride on the raw table-wide
    rowid, not a row index scoped to that player's own subsequence. A
    fixed-order polling loop writes each watched player's row at a near-
    constant offset in the global rowid stream every cycle (confirmed
    directly against production data: owner's rowid modulo the computed
    stride was constant across thousands of consecutive rows, because
    poll_watchlist() writes one row per watched player in the same order
    every cycle) -- for a stride that aliases against that fixed offset,
    `rowid % stride` then misses ALL of that player's real rows for an
    extended stretch (not just samples them unevenly), producing a
    fabricated multi-day gap on the chart despite plenty of real data
    sitting right there. Reproduces the exact shape: a 10-player
    round-robin insert cycle (like poll_watchlist() looping over
    WATCHED_PLAYERS) with "alice" always 3rd in the cycle, so her global
    rowid is CONSTANT mod 10 -- the same stride the real incident's
    row count happened to compute."""
    _isolate_db(tmp_path, monkeypatch)
    now = datetime.now(timezone.utc)
    base = now - timedelta(days=10)  # all older than the 7-day recent cutoff

    with db.get_conn() as conn:
        # 2000 round-robin cycles of 10 players each (20000 total rows),
        # alice always 3rd -> her rowid is always == 3 (mod 10).
        for cycle in range(2000):
            t = (base + timedelta(minutes=cycle)).isoformat(timespec="milliseconds").replace("+00:00", "Z")
            for slot in range(10):
                username = "alice" if slot == 2 else f"filler{slot}"
                conn.execute(
                    "INSERT INTO player_snapshots (username, fetched_at, elix_balance, portfolio_elix) VALUES (?, ?, ?, ?)",
                    (username, t, float(cycle), float(cycle)),
                )

    with db.get_conn() as conn:
        # alice has exactly 2000 rows -> stride = 2000 // 200 = 10, aliasing
        # against her constant rowid%10==3 offset under the old bug.
        rows = db._history_with_downsampled_tail(
            conn, "player_snapshots", "fetched_at", "fetched_at, portfolio_elix",
            "WHERE username = ?", ("alice",), max_older_points=200,
        )

    assert len(rows) > 0
    times = [datetime.fromisoformat(r["fetched_at"].replace("Z", "+00:00")) for r in rows]
    gaps = [(b - a).total_seconds() for a, b in zip(times, times[1:])]
    # Real data is one point every minute throughout -- the biggest gap in
    # a correct downsample should track the stride (2000/200 = 10 minutes
    # apart), nowhere near the hours/days an aliasing bug would produce.
    assert max(gaps) < timedelta(hours=1).total_seconds()


def test_market_heatmap_excludes_tickers_never_swept(tmp_path, monkeypatch):
    _isolate_db(tmp_path, monkeypatch)
    with db.get_conn() as conn:
        conn.execute(
            "INSERT INTO dex_feed (at, trader, anonymous, buyback, side, ticker, token_amount, elix_amount, price) "
            "VALUES ('2026-01-01T00:00:00.000Z', 'a', 0, 0, 'buy', 'GHOST', 1.0, 5.0, 5.0)"
        )
    # GHOST has trades but was never swept via /token/:ticker (no token_detail
    # row) -- no reliable liquidity figure to size a tile with, so it's absent.
    assert db.market_heatmap() == []


def test_market_heatmap_keeps_tickers_independent(tmp_path, monkeypatch):
    """market_heatmap() batches its window/current/first-trade lookups
    across all tickers in a handful of queries (see
    _dex_latest_price_by_ticker/_dex_first_price_by_ticker) instead of one
    query per ticker -- this specifically guards against a partition-by bug
    where one ticker's trades leak into another's pct-change calculation."""
    _isolate_db(tmp_path, monkeypatch)
    now = datetime.now(timezone.utc)

    def iso(hours_ago):
        return (now - timedelta(hours=hours_ago)).isoformat(timespec="milliseconds").replace("+00:00", "Z")

    with db.get_conn() as conn:
        for ticker, first_price, last_price in [("AAA", 10.0, 20.0), ("BBB", 100.0, 50.0)]:
            conn.execute(
                "INSERT INTO token_detail (ticker, fetched_at, price, pool_elix) VALUES (?, ?, ?, 1.0)",
                (ticker, iso(0), last_price),
            )
            conn.execute(
                "INSERT INTO dex_feed (at, trader, anonymous, buyback, side, ticker, token_amount, elix_amount, price) "
                "VALUES (?, 'a', 0, 0, 'buy', ?, 1.0, ?, ?)",
                (iso(30), ticker, first_price, first_price),
            )
            conn.execute(
                "INSERT INTO dex_feed (at, trader, anonymous, buyback, side, ticker, token_amount, elix_amount, price) "
                "VALUES (?, 'a', 0, 0, 'buy', ?, 1.0, ?, ?)",
                (iso(0), ticker, last_price, last_price),
            )

    result = {row["ticker"]: row for row in db.market_heatmap()}
    assert len(result) == 2
    # AAA: 10.0 -> 20.0 is +100%; BBB: 100.0 -> 50.0 is -50% -- each ticker
    # must see only its own trades, on every window and pct_change_all.
    assert result["AAA"]["pct_change_1d"] == 100.0
    assert result["AAA"]["pct_change_all"] == 100.0
    assert result["BBB"]["pct_change_1d"] == -50.0
    assert result["BBB"]["pct_change_all"] == -50.0


def test_dex_latest_price_by_ticker_handles_same_timestamp_ties(tmp_path, monkeypatch):
    """dex_feed's primary key is (at, ticker, side, token_amount, elix_amount)
    -- two distinct trades for the same ticker can share the exact same
    `at`. _dex_latest_price_by_ticker was rewritten from a PARTITION BY
    ROW_NUMBER() to a GROUP BY MAX(at) + self-join (issue [perf-2026-08-03],
    for query-plan/index reasons -- see its docstring); the self-join can
    return more than one row on a tie, same as ROW_NUMBER()'s tie-breaking
    was never guaranteed either. Must still resolve to exactly one
    (at, price) per ticker, not raise or silently drop the ticker."""
    _isolate_db(tmp_path, monkeypatch)
    now = datetime.now(timezone.utc)
    tied_at = now.isoformat(timespec="milliseconds").replace("+00:00", "Z")

    with db.get_conn() as conn:
        for side, amount, price in [("buy", 1.0, 10.0), ("sell", 2.0, 12.0)]:
            conn.execute(
                "INSERT INTO dex_feed (at, trader, anonymous, buyback, side, ticker, token_amount, elix_amount, price) "
                "VALUES (?, 'a', 0, 0, ?, 'TIED', ?, ?, ?)",
                (tied_at, side, amount, amount * price, price),
            )
        result = db._dex_latest_price_by_ticker(conn)

    assert set(result.keys()) == {"TIED"}
    at, price = result["TIED"]
    assert at == tied_at
    assert price in (10.0, 12.0)


def test_market_heatmap_computes_windowed_pct_change(tmp_path, monkeypatch):
    _isolate_db(tmp_path, monkeypatch)
    now = datetime.now(timezone.utc)

    def iso(hours_ago):
        return (now - timedelta(hours=hours_ago)).isoformat(timespec="milliseconds").replace("+00:00", "Z")

    with db.get_conn() as conn:
        conn.execute(
            "INSERT INTO token_detail (ticker, fetched_at, price, pool_elix) VALUES ('ORBIT', ?, 30.0, 1000.0)",
            (iso(0),),
        )
        conn.execute(
            "INSERT INTO top_tokens (snapshot_at, ticker, name, price, liquidity_elix, volume_elix, holders) "
            "VALUES (?, 'ORBIT', 'Orbit Coin', 30.0, 1000.0, 5.0, 10)",
            (iso(0),),
        )
        # Trade 30h ago (before the 24h cutoff) at price 10.0 -- this is the
        # only trade old enough to anchor the 24h window's "then" price.
        conn.execute(
            "INSERT INTO dex_feed (at, trader, anonymous, buyback, side, ticker, token_amount, elix_amount, price) "
            "VALUES (?, 'a', 0, 0, 'buy', 'ORBIT', 1.0, 10.0, 10.0)", (iso(30),),
        )
        # Trade "now" at price 30.0 -- the current price for every window.
        conn.execute(
            "INSERT INTO dex_feed (at, trader, anonymous, buyback, side, ticker, token_amount, elix_amount, price) "
            "VALUES (?, 'a', 0, 0, 'buy', 'ORBIT', 1.0, 30.0, 30.0)", (iso(0),),
        )

    result = db.market_heatmap()
    assert len(result) == 1
    row = result[0]
    assert row["ticker"] == "ORBIT"
    assert row["name"] == "Orbit Coin"
    assert row["liquidity_elix"] == 1000.0
    # The only trade older than "now" is the one 30h ago -- that's before
    # every cutoff up to and including 24h, so 1h/6h/12h/1d all resolve to
    # the same (30 - 10) / 10 * 100 = 200.0 "then" price.
    assert row["pct_change_1h"] == 200.0
    assert row["pct_change_6h"] == 200.0
    assert row["pct_change_12h"] == 200.0
    assert row["pct_change_1d"] == 200.0
    assert row["pct_change_7d"] is None    # no trade exists 7+ days back yet
    assert row["pct_change_30d"] is None   # no trade exists 30+ days back yet
    # New sub-hour windows: their cutoffs are all inside the last hour, so
    # the 30h-old trade is still the latest one at-or-before each of them.
    # These are the cases a wrong sub-hour cutoff conversion would break.
    assert row["pct_change_10min"] == 200.0
    assert row["pct_change_30min"] == 200.0
    assert row["pct_change_3h"] == 200.0
    # New long windows: nothing exists that far back yet.
    assert row["pct_change_60d"] is None
    assert row["pct_change_3m"] is None
    assert row["pct_change_6m"] is None
    assert row["pct_change_1y"] is None
    assert row["pct_change_all"] == 200.0  # first-ever trade is also the 30h-ago one here


def test_market_heatmap_all_time_uses_first_ever_trade_not_a_cutoff(tmp_path, monkeypatch):
    """pct_change_all must match what "ALL" means on the price chart: this
    ticker's own full history, anchored to its actual first-ever trade --
    not "most recent trade before some fixed cutoff" the way the windowed
    fields work. Seeded so the two approaches give different numbers:
    30d's cutoff-based lookup lands on the 40-day-ago trade (the most
    recent one at/before that 30-day mark), while "all" must use the
    genuinely-first 60-day-ago trade instead."""
    _isolate_db(tmp_path, monkeypatch)
    now = datetime.now(timezone.utc)

    def iso(hours_ago):
        return (now - timedelta(hours=hours_ago)).isoformat(timespec="milliseconds").replace("+00:00", "Z")

    with db.get_conn() as conn:
        conn.execute(
            "INSERT INTO token_detail (ticker, fetched_at, price, pool_elix) VALUES ('OLD', ?, 10.0, 500.0)",
            (iso(0),),
        )
        # First trade ever, 60 days ago.
        conn.execute(
            "INSERT INTO dex_feed (at, trader, anonymous, buyback, side, ticker, token_amount, elix_amount, price) "
            "VALUES (?, 'a', 0, 0, 'buy', 'OLD', 1.0, 2.0, 2.0)", (iso(24 * 60),),
        )
        # A later trade, 40 days ago -- still before the 30-day cutoff, so
        # this is what pct_change_30d's "most recent trade at/before 30
        # days ago" resolves to, distinct from the true first trade above.
        conn.execute(
            "INSERT INTO dex_feed (at, trader, anonymous, buyback, side, ticker, token_amount, elix_amount, price) "
            "VALUES (?, 'a', 0, 0, 'buy', 'OLD', 1.0, 3.0, 3.0)", (iso(24 * 40),),
        )
        # Current trade, now.
        conn.execute(
            "INSERT INTO dex_feed (at, trader, anonymous, buyback, side, ticker, token_amount, elix_amount, price) "
            "VALUES (?, 'a', 0, 0, 'buy', 'OLD', 1.0, 10.0, 10.0)", (iso(0),),
        )

    result = db.market_heatmap()
    assert len(result) == 1
    row = result[0]
    # Same expression shape as stats.pct_change's (current - then) / then *
    # 100, so this lands on the identical float stats.py computes -- no
    # tolerance/approx needed.
    assert row["pct_change_30d"] == (10.0 - 3.0) / 3.0 * 100  # anchored to the 40-day-ago trade
    assert row["pct_change_all"] == (10.0 - 2.0) / 2.0 * 100  # anchored to the true first trade, 60 days ago


def test_market_heatmap_falls_back_to_ticker_when_name_is_null(tmp_path, monkeypatch):
    """top_tokens.name can be a NULL column value for a ticker that's still
    present in the table (not merely absent) -- dict.get(key, default) only
    falls back when the key itself is missing, not when its value is None,
    so the fallback has to be `names.get(ticker) or ticker` rather than
    `names.get(ticker, ticker)`."""
    _isolate_db(tmp_path, monkeypatch)
    with db.get_conn() as conn:
        conn.execute(
            "INSERT INTO token_detail (ticker, fetched_at, price, pool_elix) "
            "VALUES ('GHOST', '2026-01-01T00:00:00Z', 1.0, 100.0)"
        )
        conn.execute(
            "INSERT INTO top_tokens (snapshot_at, ticker, name, price, liquidity_elix, volume_elix, holders) "
            "VALUES ('2026-01-01T00:00:00Z', 'GHOST', NULL, 1.0, 100.0, 1.0, 1)"
        )

    result = db.market_heatmap()
    assert len(result) == 1
    assert result[0]["name"] == "GHOST"


def test_obsidian_market_breadth_counts_and_median(tmp_path, monkeypatch):
    _isolate_db(tmp_path, monkeypatch)

    monkeypatch.setattr(db, "market_heatmap", lambda: [
        {"ticker": "A", "pct_change_1d": 5.0},
        {"ticker": "B", "pct_change_1d": 4.0},
        {"ticker": "C", "pct_change_1d": -3.0},
        {"ticker": "D", "pct_change_1d": -1.0},
        {"ticker": "E", "pct_change_1d": 0.0},
        {"ticker": "F", "pct_change_1d": None},
    ])

    breadth = db.obsidian_market_breadth()

    assert breadth["advancers_1d"] == 2  # 5.0, 4.0
    assert breadth["decliners_1d"] == 2  # -3.0, -1.0
    assert breadth["unchanged_1d"] == 1  # exactly 0.0, not None
    assert breadth["median_move_1d"] == 0.0  # middle of sorted [-3, -1, 0, 4, 5]
    assert breadth["total"] == 6


def test_obsidian_market_breadth_empty(tmp_path, monkeypatch):
    _isolate_db(tmp_path, monkeypatch)
    monkeypatch.setattr(db, "market_heatmap", lambda: [])

    breadth = db.obsidian_market_breadth()

    assert breadth == {"advancers_1d": 0, "decliners_1d": 0, "unchanged_1d": 0,
                       "median_move_1d": None, "total": 0}


def test_latest_token_detail_scopes_to_given_tickers(tmp_path, monkeypatch):
    """latest_token_detail()'s own ticker-scoping behavior, tested in
    isolation: passing `tickers` should return only rows for those tickers,
    not every ticker sweep_token_details() has ever swept. (No current
    caller passes `tickers` -- /api/admin/tracking calls this unscoped --
    but the scoping behavior itself is still real and worth testing.)"""
    _isolate_db(tmp_path, monkeypatch)
    with db.get_conn() as conn:
        conn.execute(
            "INSERT INTO token_detail (ticker, fetched_at, price, pool_elix) "
            "VALUES ('ORBIT', '2026-01-01T00:00:00Z', 10.0, 100.0)"
        )
        conn.execute(
            "INSERT INTO token_detail (ticker, fetched_at, price, pool_elix) "
            "VALUES ('SWEPTONLY', '2026-01-01T00:00:00Z', 1.0, 5.0)"
        )

    assert {r["ticker"] for r in db.latest_token_detail(["ORBIT"])} == {"ORBIT"}
    assert {r["ticker"] for r in db.latest_token_detail()} == {"ORBIT", "SWEPTONLY"}


def test_record_token_creation_if_new_inserts_once(tmp_path, monkeypatch):
    _isolate_db(tmp_path, monkeypatch)

    db.record_token_creation_if_new("ORBIT", "2026-07-16T00:18:31.654Z", "2026-07-26T12:00:00Z")
    db.record_token_creation_if_new("ORBIT", "2026-07-16T00:18:31.654Z", "2026-07-26T12:05:00Z")

    rows = db.token_creation_events()
    assert len(rows) == 1
    assert rows[0]["ticker"] == "ORBIT"
    assert rows[0]["created_at"] == "2026-07-16T00:18:31.654Z"
    assert rows[0]["detected_at"] == "2026-07-26T12:00:00Z"


def test_login_request_lifecycle(tmp_path, monkeypatch):
    _isolate_db(tmp_path, monkeypatch)

    db.create_login_request("req-1", "nonce-abc", "2026-07-27T00:00:00.000Z")

    row = db.get_login_request_by_nonce("nonce-abc")
    assert row["transfer_request_id"] == "req-1"
    assert row["status"] == "pending"
    assert row["playfab_id"] is None
    assert row["refund_status"] == "not_applicable"
    assert row["refund_attempts"] == 0

    assert db.get_login_request_by_nonce("no-such-nonce") is None

    db.update_login_request_status("req-1", "confirmed", "player-42", "2026-07-27T00:01:00.000Z")
    row = db.get_login_request_by_nonce("nonce-abc")
    assert row["status"] == "confirmed"
    assert row["playfab_id"] == "player-42"
    assert row["resolved_at"] == "2026-07-27T00:01:00.000Z"


def test_claim_login_request_is_atomic_compare_and_set(tmp_path, monkeypatch):
    _isolate_db(tmp_path, monkeypatch)

    db.create_login_request("req-claim", "nonce-claim", "2026-07-27T00:00:00.000Z")

    won = db.claim_login_request("req-claim", "confirmed", "player-42", "2026-07-27T00:01:00.000Z")
    assert won is True

    row = db.get_login_request_by_nonce("nonce-claim")
    assert row["status"] == "confirmed"
    assert row["playfab_id"] == "player-42"
    assert row["resolved_at"] == "2026-07-27T00:01:00.000Z"

    # Second claim on the same (now non-pending) row loses the race.
    won_again = db.claim_login_request("req-claim", "confirmed", "someone-else", "2026-07-27T00:02:00.000Z")
    assert won_again is False

    # Row is unchanged from the first, winning claim.
    row = db.get_login_request_by_nonce("nonce-claim")
    assert row["playfab_id"] == "player-42"
    assert row["resolved_at"] == "2026-07-27T00:01:00.000Z"


def test_refund_status_and_pending_refunds(tmp_path, monkeypatch):
    _isolate_db(tmp_path, monkeypatch)

    db.create_login_request("req-2", "nonce-xyz", "2026-07-27T00:00:00.000Z")
    db.update_login_request_status("req-2", "confirmed", "player-9", "2026-07-27T00:01:00.000Z")
    db.set_refund_status("req-2", "pending", 0)

    pending = db.pending_refunds(max_attempts=5)
    assert len(pending) == 1
    assert pending[0]["transfer_request_id"] == "req-2"
    assert pending[0]["playfab_id"] == "player-9"

    db.set_refund_status("req-2", "failed", 5)
    assert db.pending_refunds(max_attempts=5) == []  # attempts >= max excluded

    db.set_refund_status("req-2", "retrying", 2)
    pending = db.pending_refunds(max_attempts=5)
    assert len(pending) == 1
    assert pending[0]["refund_attempts"] == 2


def test_session_lifecycle(tmp_path, monkeypatch):
    _isolate_db(tmp_path, monkeypatch)

    db.create_session("sess-1", "player-42", True, "2026-07-27T00:00:00.000Z", "2026-08-26T00:00:00.000Z")

    session = db.get_session("sess-1")
    assert session["playfab_id"] == "player-42"
    assert session["is_owner"] == 1
    assert session["expires_at"] == "2026-08-26T00:00:00.000Z"

    assert db.get_session("no-such-session") is None

    db.delete_session("sess-1")
    assert db.get_session("sess-1") is None


def test_record_login_event_and_recent_login_events(tmp_path, monkeypatch):
    _isolate_db(tmp_path, monkeypatch)

    db.record_login_event("player-1", True, "transfer", "2026-07-30T10:00:00.000Z")
    db.record_login_event("player-2", False, "admin", "2026-07-30T11:00:00.000Z")

    events = db.recent_login_events()
    assert len(events) == 2
    # newest first
    assert events[0]["playfab_id"] == "player-2"
    assert events[0]["method"] == "admin"
    assert events[0]["is_owner"] is False
    assert events[0]["display_name"] is None
    assert events[0]["aka"] == []
    assert events[1]["playfab_id"] == "player-1"
    assert events[1]["is_owner"] is True


def test_recent_login_events_respects_limit(tmp_path, monkeypatch):
    _isolate_db(tmp_path, monkeypatch)

    for i in range(5):
        db.record_login_event(f"player-{i}", False, "transfer", f"2026-07-30T10:0{i}:00.000Z")

    events = db.recent_login_events(limit=2)
    assert len(events) == 2


def test_record_action_and_recent_action_log(tmp_path, monkeypatch):
    _isolate_db(tmp_path, monkeypatch)

    db.record_action("player-1", None, True, "POST", "/api/admin/users/1/pro/adjust", 200, "2026-07-30T10:00:00.000Z")
    db.record_action("__demo__", "player-1", False, "DELETE", "/api/starred/AAA", 404, "2026-07-30T11:00:00.000Z")

    events = db.recent_action_log()
    assert len(events) == 2
    # newest first
    assert events[0]["playfab_id"] == "__demo__"
    assert events[0]["real_playfab_id"] == "player-1"
    assert events[0]["method"] == "DELETE"
    assert events[0]["status_code"] == 404
    assert events[0]["is_owner"] is False
    assert events[1]["playfab_id"] == "player-1"
    assert events[1]["real_playfab_id"] is None
    assert events[1]["is_owner"] is True


def test_recent_action_log_respects_limit(tmp_path, monkeypatch):
    _isolate_db(tmp_path, monkeypatch)

    for i in range(5):
        db.record_action(f"player-{i}", None, False, "POST", "/api/x", 200, f"2026-07-30T10:0{i}:00.000Z")

    events = db.recent_action_log(limit=2)
    assert len(events) == 2
    assert events[0]["playfab_id"] == "player-4"
    assert events[1]["playfab_id"] == "player-3"


def test_grant_revoke_and_is_admin(tmp_path, monkeypatch):
    _isolate_db(tmp_path, monkeypatch)

    assert db.is_admin("player-1") is False

    db.grant_admin("player-1", "owner-id", "2026-08-05T10:00:00.000Z")
    assert db.is_admin("player-1") is True

    db.revoke_admin("player-1")
    assert db.is_admin("player-1") is False


def test_grant_admin_is_idempotent_and_refreshes_timestamp(tmp_path, monkeypatch):
    _isolate_db(tmp_path, monkeypatch)

    db.grant_admin("player-1", "owner-id", "2026-08-05T10:00:00.000Z")
    db.grant_admin("player-1", "owner-id", "2026-08-06T10:00:00.000Z")

    with db.get_conn() as conn:
        row = conn.execute(
            "SELECT granted_at FROM admin_grants WHERE playfab_id = ?", ("player-1",)
        ).fetchone()
    assert row["granted_at"] == "2026-08-06T10:00:00.000Z"


def test_revoke_admin_never_granted_is_a_no_op(tmp_path, monkeypatch):
    _isolate_db(tmp_path, monkeypatch)

    db.revoke_admin("never-granted")  # must not raise
    assert db.is_admin("never-granted") is False


def test_grant_revoke_and_has_secret_access(tmp_path, monkeypatch):
    _isolate_db(tmp_path, monkeypatch)

    assert db.has_secret_access("player-1") is False

    db.grant_secret_access("player-1", "owner-id", "2026-08-11T10:00:00.000Z")
    assert db.has_secret_access("player-1") is True

    db.revoke_secret_access("player-1")
    assert db.has_secret_access("player-1") is False


def test_grant_secret_access_is_idempotent_and_refreshes_timestamp(tmp_path, monkeypatch):
    _isolate_db(tmp_path, monkeypatch)

    db.grant_secret_access("player-1", "owner-id", "2026-08-11T10:00:00.000Z")
    db.grant_secret_access("player-1", "owner-id", "2026-08-12T10:00:00.000Z")

    with db.get_conn() as conn:
        row = conn.execute(
            "SELECT granted_at FROM secret_access_grants WHERE playfab_id = ?", ("player-1",)
        ).fetchone()
    assert row["granted_at"] == "2026-08-12T10:00:00.000Z"


def test_revoke_secret_access_never_granted_is_a_no_op(tmp_path, monkeypatch):
    _isolate_db(tmp_path, monkeypatch)

    db.revoke_secret_access("never-granted")  # must not raise
    assert db.has_secret_access("never-granted") is False


def test_secret_access_independent_of_admin_grant(tmp_path, monkeypatch):
    _isolate_db(tmp_path, monkeypatch)

    db.grant_admin("player-1", "owner-id", "2026-08-11T10:00:00.000Z")
    assert db.has_secret_access("player-1") is False

    db.grant_secret_access("player-2", "owner-id", "2026-08-11T10:00:00.000Z")
    assert db.is_admin("player-2") is False


def test_stock_and_gem_access_are_independent_grants(tmp_path, monkeypatch):
    _isolate_db(tmp_path, monkeypatch)

    assert db.has_stock_access("player-1") is False
    assert db.has_gem_access("player-1") is False

    db.grant_stock_access("player-1", "owner-id", "2026-08-12T10:00:00.000Z")
    assert db.has_stock_access("player-1") is True
    assert db.has_gem_access("player-1") is False

    db.grant_gem_access("player-1", "owner-id", "2026-08-12T10:01:00.000Z")
    assert db.has_gem_access("player-1") is True

    db.revoke_stock_access("player-1")
    db.revoke_gem_access("player-1")
    assert db.has_stock_access("player-1") is False
    assert db.has_gem_access("player-1") is False


def test_page_access_grants_refresh_timestamps_and_revoke_is_idempotent(tmp_path, monkeypatch):
    _isolate_db(tmp_path, monkeypatch)

    db.grant_stock_access("player-1", "owner-id", "2026-08-12T10:00:00.000Z")
    db.grant_stock_access("player-1", "owner-id", "2026-08-13T10:00:00.000Z")

    with db.get_conn() as conn:
        row = conn.execute(
            "SELECT granted_at FROM stock_access_grants WHERE playfab_id = ?", ("player-1",)
        ).fetchone()
    assert row["granted_at"] == "2026-08-13T10:00:00.000Z"

    db.revoke_stock_access("never-granted")
    db.revoke_gem_access("never-granted")


def test_registered_accounts_includes_has_secret_access_flag(tmp_path, monkeypatch):
    _isolate_db(tmp_path, monkeypatch)

    db.record_login_event("player-1", False, "transfer", "2026-08-01T10:00:00.000Z")
    db.record_login_event("player-2", False, "transfer", "2026-08-02T10:00:00.000Z")
    db.grant_secret_access("player-1", "owner-id", "2026-08-04T00:00:00.000Z")
    db.grant_stock_access("player-1", "owner-id", "2026-08-04T00:01:00.000Z")
    db.grant_gem_access("player-2", "owner-id", "2026-08-04T00:02:00.000Z")

    accounts = {a["playfab_id"]: a for a in db.registered_accounts()}
    assert accounts["player-1"]["has_secret_access"] is True
    assert accounts["player-1"]["has_stock_access"] is True
    assert accounts["player-1"]["has_gem_access"] is False
    assert accounts["player-2"]["has_secret_access"] is False
    assert accounts["player-2"]["has_stock_access"] is False
    assert accounts["player-2"]["has_gem_access"] is True


def test_registered_accounts_empty_when_no_logins(tmp_path, monkeypatch):
    _isolate_db(tmp_path, monkeypatch)

    assert db.registered_accounts() == []


def test_registered_accounts_includes_display_name_admin_and_last_login(tmp_path, monkeypatch):
    _isolate_db(tmp_path, monkeypatch)

    db.record_login_event("player-1", False, "transfer", "2026-08-01T10:00:00.000Z")
    db.record_login_event("player-1", False, "transfer", "2026-08-03T10:00:00.000Z")
    db.record_login_event("player-2", False, "transfer", "2026-08-02T10:00:00.000Z")
    db.claim_display_name("player-1", "Owner", "2026-08-01T10:05:00.000Z", "2026-07-25T10:05:00.000Z")
    db.grant_admin("player-1", "owner-id", "2026-08-04T00:00:00.000Z")

    accounts = db.registered_accounts()
    assert len(accounts) == 2
    # newest last_login_at first
    assert accounts[0]["playfab_id"] == "player-1"
    assert accounts[0]["last_login_at"] == "2026-08-03T10:00:00.000Z"
    assert accounts[0]["display_name"] == "Owner"
    assert accounts[0]["aka"] == []
    assert accounts[0]["is_admin"] is True
    assert accounts[1]["playfab_id"] == "player-2"
    assert accounts[1]["display_name"] is None
    assert accounts[1]["is_admin"] is False


def test_claim_display_name_new_name(tmp_path, monkeypatch):
    _isolate_db(tmp_path, monkeypatch)

    result = db.claim_display_name("player-1", "Owner", "2026-07-30T10:00:00.000Z", "2026-07-23T10:00:00.000Z")

    assert result == "claimed"
    assert db.current_display_name("player-1") == "Owner"


def test_claim_display_name_case_insensitive_taken(tmp_path, monkeypatch):
    _isolate_db(tmp_path, monkeypatch)

    db.claim_display_name("player-1", "Owner", "2026-07-30T10:00:00.000Z", "2026-07-23T10:00:00.000Z")
    result = db.claim_display_name("player-2", "owner", "2026-07-30T11:00:00.000Z", "2026-07-23T11:00:00.000Z")

    assert result == "taken"
    assert db.current_display_name("player-2") is None


def test_claim_display_name_unchanged_is_a_no_op(tmp_path, monkeypatch):
    _isolate_db(tmp_path, monkeypatch)

    db.claim_display_name("player-1", "Owner", "2026-07-30T10:00:00.000Z", "2026-07-23T10:00:00.000Z")
    result = db.claim_display_name("player-1", "owner", "2026-07-30T10:05:00.000Z", "2026-07-23T10:05:00.000Z")

    assert result == "unchanged"
    assert db.display_name_last_changed_at("player-1") == "2026-07-30T10:00:00.000Z"  # untouched


def test_claim_display_name_rate_limited_within_cooldown(tmp_path, monkeypatch):
    _isolate_db(tmp_path, monkeypatch)

    db.claim_display_name("player-1", "Owner", "2026-07-30T10:00:00.000Z", "2026-07-23T10:00:00.000Z")
    # cooldown_cutoff_iso is "now - 7d"; last set_at (07-30) is after it -> still cooling down
    result = db.claim_display_name("player-1", "NewName", "2026-08-02T10:00:00.000Z", "2026-07-26T10:00:00.000Z")

    assert result == "rate_limited"
    assert db.current_display_name("player-1") == "Owner"


def test_claim_display_name_first_claim_never_rate_limited(tmp_path, monkeypatch):
    _isolate_db(tmp_path, monkeypatch)

    # cooldown_cutoff_iso in the future relative to now would rate-limit a
    # *second* claim, but a player's very first claim must never be blocked.
    result = db.claim_display_name("player-1", "Owner", "2026-07-30T10:00:00.000Z", "2026-07-30T09:59:59.000Z")

    assert result == "claimed"


def test_recent_login_events_includes_display_name_and_aka(tmp_path, monkeypatch):
    _isolate_db(tmp_path, monkeypatch)

    db.claim_display_name("player-1", "OldName", "2026-07-01T10:00:00.000Z", "2026-06-24T10:00:00.000Z")
    db.claim_display_name("player-1", "NewName", "2026-07-10T10:00:00.000Z", "2026-07-03T10:00:00.000Z")
    db.record_login_event("player-1", False, "transfer", "2026-07-30T12:00:00.000Z")

    events = db.recent_login_events()

    assert events[0]["display_name"] == "NewName"
    assert events[0]["aka"] == ["OldName"]


def test_latest_ticker_holders_excludes_players_who_sold_out(tmp_path, monkeypatch):
    _isolate_db(tmp_path, monkeypatch)

    def payload(holdings):
        return {"player": {"elixBalance": 100.0}, "portfolioElix": 500.0, "holdings": holdings, "trades": []}

    db.store_player(
        "owner",
        "2026-01-01T00:00:00Z",
        payload([{"ticker": "ORBIT", "name": "Orbit Coin", "balance": 10.0, "price": 25.0, "valueElix": 250.0}]),
    )
    db.store_player(
        "whale",
        "2026-01-01T00:00:00Z",
        payload([{"ticker": "ORBIT", "name": "Orbit Coin", "balance": 100.0, "price": 25.0, "valueElix": 2500.0}]),
    )
    # soldout held ORBIT at t0, then fully sold out by t1 (holdings list no
    # longer includes it) -- must NOT appear in the result.
    db.store_player(
        "soldout",
        "2026-01-01T00:00:00Z",
        payload([{"ticker": "ORBIT", "name": "Orbit Coin", "balance": 5.0, "price": 25.0, "valueElix": 125.0}]),
    )
    db.store_player("soldout", "2026-01-01T00:01:00Z", payload([]))

    holders = db.latest_ticker_holders("ORBIT")

    assert {h["username"] for h in holders} == {"owner", "whale"}
    by_user = {h["username"]: h for h in holders}
    assert by_user["whale"]["balance"] == 100.0
    assert by_user["whale"]["value_elix"] == 2500.0
    assert by_user["owner"]["balance"] == 10.0


def test_latest_ticker_holders_unknown_ticker_returns_empty(tmp_path, monkeypatch):
    _isolate_db(tmp_path, monkeypatch)
    assert db.latest_ticker_holders("NOPE") == []


def _holdings_payload(holdings, elix_balance=100.0, portfolio_elix=500.0):
    return {
        "player": {"elixBalance": elix_balance},
        "portfolioElix": portfolio_elix,
        "holdings": holdings,
        "trades": [],
    }


ORBIT_HOLDING = {"ticker": "ORBIT", "name": "Orbit Coin", "balance": 10.0, "price": 25.0, "valueElix": 250.0}
ETHER_HOLDING = {"ticker": "ETHER", "name": "Ether", "balance": 1.0, "price": 746.0, "valueElix": 746.0}


def test_latest_ticker_holders_keeps_holder_whose_holdings_did_not_change(tmp_path, monkeypatch):
    """A holder whose portfolio didn't move between polls (so player_holdings
    is deduped and gets no new row) but whose elix balance did (so
    player_snapshots does get one) must still count as a current holder.
    Sourcing 'latest snapshot' from player_snapshots instead of
    player_holdings silently dropped exactly these players, since the two
    tables dedup independently and their fetched_at values diverge."""
    _isolate_db(tmp_path, monkeypatch)

    db.store_player("owner", "2026-01-01T00:00:00Z", _holdings_payload([ORBIT_HOLDING], elix_balance=100.0))
    # Identical holdings, different elix balance -> new player_snapshots row,
    # no new player_holdings row.
    db.store_player("owner", "2026-01-01T00:01:00Z", _holdings_payload([ORBIT_HOLDING], elix_balance=175.0))

    assert len(db.player_history("owner")) == 2
    assert [(h["username"], h["balance"]) for h in db.latest_ticker_holders("ORBIT")] == [("owner", 10.0)]


def test_latest_ticker_holders_excludes_partially_liquidated_ticker(tmp_path, monkeypatch):
    """Selling out of one ticker while keeping another must drop the player
    from that ticker's holders, and must not leave a zero-balance row on
    their own Player Detail holdings list."""
    _isolate_db(tmp_path, monkeypatch)

    db.store_player("owner", "2026-01-01T00:00:00Z", _holdings_payload([ORBIT_HOLDING, ETHER_HOLDING]))
    db.store_player("owner", "2026-01-01T00:01:00Z", _holdings_payload([ETHER_HOLDING]))  # sold all ORBIT

    assert db.latest_ticker_holders("ORBIT") == []
    assert [h["username"] for h in db.latest_ticker_holders("ETHER")] == ["owner"]
    assert {h["ticker"] for h in db.latest_player_holdings("owner")} == {"ETHER"}

    # The write path records the sale explicitly rather than just omitting it.
    with db.get_conn() as conn:
        marker = conn.execute(
            "SELECT balance, price, value_elix FROM player_holdings WHERE username = 'owner' "
            "AND fetched_at = '2026-01-01T00:01:00Z' AND ticker = 'ORBIT'"
        ).fetchone()
    assert (marker["balance"], marker["value_elix"]) == (0.0, 0.0)
    assert marker["price"] == 25.0  # last known price carried over


def test_latest_ticker_holders_excludes_fully_liquidated_player(tmp_path, monkeypatch):
    _isolate_db(tmp_path, monkeypatch)

    db.store_player("owner", "2026-01-01T00:00:00Z", _holdings_payload([ORBIT_HOLDING, ETHER_HOLDING]))
    db.store_player("owner", "2026-01-01T00:01:00Z", _holdings_payload([]))  # sold everything

    assert db.latest_ticker_holders("ORBIT") == []
    assert db.latest_ticker_holders("ETHER") == []
    assert db.latest_player_holdings("owner") == []

    # Still holding nothing on a later poll must not re-write markers forever.
    db.store_player("owner", "2026-01-01T00:02:00Z", _holdings_payload([]))
    with db.get_conn() as conn:
        fetches = [
            r["fetched_at"]
            for r in conn.execute(
                "SELECT DISTINCT fetched_at FROM player_holdings WHERE username = 'owner' ORDER BY fetched_at"
            ).fetchall()
        ]
    assert fetches == ["2026-01-01T00:00:00Z", "2026-01-01T00:01:00Z"]


def test_store_player_rebuying_a_sold_out_ticker_restores_the_holder(tmp_path, monkeypatch):
    """The zero-balance marker must not be sticky -- buying back in has to
    produce a real row again."""
    _isolate_db(tmp_path, monkeypatch)

    db.store_player("owner", "2026-01-01T00:00:00Z", _holdings_payload([ORBIT_HOLDING]))
    db.store_player("owner", "2026-01-01T00:01:00Z", _holdings_payload([]))
    db.store_player("owner", "2026-01-01T00:02:00Z", _holdings_payload([ORBIT_HOLDING]))

    assert [(h["username"], h["balance"]) for h in db.latest_ticker_holders("ORBIT")] == [("owner", 10.0)]
    assert {h["ticker"] for h in db.latest_player_holdings("owner")} == {"ORBIT"}


def test_store_stock_price_inserts_full_row(tmp_path, monkeypatch):
    _isolate_db(tmp_path, monkeypatch)

    payload = {
        "symbol": "CRPT", "name": "CryptoVault Inc", "sector": "tech_exchange",
        "price": 160.9162, "previousClose": 156.1715, "dayOpen": 156.1715,
        "dayHigh": 164.3169, "dayLow": 155.9857, "change": 4.7447,
        "changePercent": 3.0381, "volume": 11626929, "trades": 687,
        "bid": 160.7552838, "ask": 161.0771162, "spread": 0.2,
        "outstandingShares": 100000000, "marketCap": 16091620000,
        "ownershipCap": 0.05, "liquidityPercent": 100, "liquidityHealthy": True,
        "liquidityWarning": False, "liquidityCritical": False,
        "tokenReservePercent": 100, "tokenReserveHealthy": True,
        "tokenReserveWarning": False, "tokenReserveCritical": False,
        "dividendYield": 0,
    }

    db.store_stock_price("c0d10001-3333-4333-8333-333333333333", "2026-08-06T00:00:00Z", payload)

    with db.get_conn() as conn:
        row = conn.execute("SELECT * FROM stock_prices WHERE symbol = 'CRPT'").fetchone()

    assert row["stock_id"] == "c0d10001-3333-4333-8333-333333333333"
    assert row["fetched_at"] == "2026-08-06T00:00:00Z"
    assert row["name"] == "CryptoVault Inc"
    assert row["sector"] == "tech_exchange"
    assert row["price"] == 160.9162
    assert row["previous_close"] == 156.1715
    assert row["day_open"] == 156.1715
    assert row["day_high"] == 164.3169
    assert row["day_low"] == 155.9857
    assert row["change"] == 4.7447
    assert row["change_percent"] == 3.0381
    assert row["volume"] == 11626929
    assert row["trades"] == 687
    assert row["bid"] == 160.7552838
    assert row["ask"] == 161.0771162
    assert row["spread"] == 0.2
    assert row["outstanding_shares"] == 100000000
    assert row["market_cap"] == 16091620000
    assert row["ownership_cap"] == 0.05
    assert row["liquidity_percent"] == 100
    assert row["liquidity_healthy"] == 1
    assert row["liquidity_warning"] == 0
    assert row["liquidity_critical"] == 0
    assert row["token_reserve_percent"] == 100
    assert row["token_reserve_healthy"] == 1
    assert row["token_reserve_warning"] == 0
    assert row["token_reserve_critical"] == 0
    assert row["dividend_yield"] == 0


def test_store_stock_price_dedups_on_symbol_and_fetched_at(tmp_path, monkeypatch):
    _isolate_db(tmp_path, monkeypatch)
    payload = {"symbol": "CRPT", "price": 100.0}

    db.store_stock_price("uuid-1", "2026-08-06T00:00:00Z", payload)
    db.store_stock_price("uuid-1", "2026-08-06T00:00:00Z", dict(payload, price=999.0))

    with db.get_conn() as conn:
        rows = conn.execute("SELECT * FROM stock_prices WHERE symbol = 'CRPT'").fetchall()

    assert len(rows) == 1
    assert rows[0]["price"] == 100.0  # first insert wins, INSERT OR IGNORE


def test_store_stock_price_history_inserts_and_dedups(tmp_path, monkeypatch):
    _isolate_db(tmp_path, monkeypatch)
    point = {
        "price": 73.3232, "high": 82.0998, "low": 72.1636,
        "volume": 1571184435, "timestamp": "2026-03-01T12:59:12.903Z",
    }

    db.store_stock_price_history("AMBR", point)
    db.store_stock_price_history("AMBR", dict(point, price=999.0))  # same timestamp -> ignored

    with db.get_conn() as conn:
        rows = conn.execute("SELECT * FROM stock_price_history WHERE symbol = 'AMBR'").fetchall()

    assert len(rows) == 1
    assert rows[0]["price"] == 73.3232
    assert rows[0]["high"] == 82.0998
    assert rows[0]["low"] == 72.1636
    assert rows[0]["volume"] == 1571184435


def test_latest_stock_prices_returns_latest_row_per_symbol(tmp_path, monkeypatch):
    _isolate_db(tmp_path, monkeypatch)
    with db.get_conn() as conn:
        conn.execute(
            "INSERT INTO stock_prices (symbol, fetched_at, price, sector) "
            "VALUES ('CRPT', '2026-08-06T00:00:00Z', 100.0, 'tech_exchange')"
        )
        conn.execute(
            "INSERT INTO stock_prices (symbol, fetched_at, price, sector) "
            "VALUES ('CRPT', '2026-08-06T00:01:00Z', 105.0, 'tech_exchange')"
        )
        conn.execute(
            "INSERT INTO stock_prices (symbol, fetched_at, price, sector) "
            "VALUES ('AUCT', '2026-08-06T00:00:00Z', 300.0, 'luxury_retail')"
        )

    rows = {r["symbol"]: r for r in db.latest_stock_prices()}

    assert set(rows) == {"CRPT", "AUCT"}
    assert rows["CRPT"]["price"] == 105.0  # latest of the two CRPT rows


def test_latest_stock_price_for_returns_none_for_unknown_symbol(tmp_path, monkeypatch):
    _isolate_db(tmp_path, monkeypatch)
    assert db.latest_stock_price_for("NOPE") is None


def test_latest_stock_price_for_returns_latest_row(tmp_path, monkeypatch):
    _isolate_db(tmp_path, monkeypatch)
    with db.get_conn() as conn:
        conn.execute(
            "INSERT INTO stock_prices (symbol, fetched_at, price) VALUES ('CRPT', '2026-08-06T00:00:00Z', 100.0)"
        )
        conn.execute(
            "INSERT INTO stock_prices (symbol, fetched_at, price) VALUES ('CRPT', '2026-08-06T00:01:00Z', 105.0)"
        )

    latest = db.latest_stock_price_for("CRPT")
    assert latest["price"] == 105.0


def test_stock_price_history_for_merges_backfill_and_ongoing_ordered(tmp_path, monkeypatch):
    _isolate_db(tmp_path, monkeypatch)
    with db.get_conn() as conn:
        conn.execute(
            "INSERT INTO stock_price_history (symbol, timestamp, price, high, low, volume) "
            "VALUES ('CRPT', '2026-08-01T00:00:00Z', 90.0, 92.0, 88.0, 1000)"
        )
        conn.execute(
            "INSERT INTO stock_prices (symbol, fetched_at, price, day_high, day_low, volume) "
            "VALUES ('CRPT', '2026-08-06T00:00:00Z', 100.0, 101.0, 99.0, 2000)"
        )

    history = db.stock_price_history_for("CRPT")

    assert [p["timestamp"] for p in history] == ["2026-08-01T00:00:00Z", "2026-08-06T00:00:00Z"]
    assert history[0]["price"] == 90.0
    assert history[1]["price"] == 100.0
    assert history[1]["high"] == 101.0  # mapped from day_high
    assert history[1]["low"] == 99.0  # mapped from day_low


def test_stock_price_history_for_scopes_to_one_symbol(tmp_path, monkeypatch):
    _isolate_db(tmp_path, monkeypatch)
    with db.get_conn() as conn:
        conn.execute(
            "INSERT INTO stock_price_history (symbol, timestamp, price, high, low, volume) "
            "VALUES ('CRPT', '2026-08-01T00:00:00Z', 90.0, 92.0, 88.0, 1000)"
        )
        conn.execute(
            "INSERT INTO stock_price_history (symbol, timestamp, price, high, low, volume) "
            "VALUES ('AUCT', '2026-08-01T00:00:00Z', 300.0, 310.0, 290.0, 500)"
        )

    history = db.stock_price_history_for("CRPT")
    assert len(history) == 1
    assert history[0]["price"] == 90.0


def test_stock_price_history_for_downsamples_unbounded_growth(tmp_path, monkeypatch):
    """stock_prices is polled every STOCK_SWEEP_SECONDS with no value-based
    dedup (its natural key includes fetched_at, which is always new), so
    like every other per-entity history query in this file,
    stock_price_history_for must route through
    _history_with_downsampled_tail rather than returning the raw table --
    see that function's docstring for the incident history this repeats
    if skipped. Seed far more rows across both source tables than either
    max_older_points or max_recent_points and confirm the result stays
    bounded rather than growing linearly with the input."""
    _isolate_db(tmp_path, monkeypatch)
    now = datetime.now(timezone.utc)

    with db.get_conn() as conn:
        # 10,000 old stock_price_history rows (all older than the 7-day
        # recent cutoff, well beyond max_older_points=2000) -- must be
        # capped, not returned in full.
        for i in range(10_000):
            t = (now - timedelta(days=10, minutes=i)).isoformat(timespec="milliseconds").replace("+00:00", "Z")
            conn.execute(
                "INSERT INTO stock_price_history (symbol, timestamp, price, high, low, volume) "
                "VALUES ('CRPT', ?, ?, ?, ?, ?)",
                (t, float(i), float(i) + 1, float(i) - 1, 100.0),
            )
        # 10,000 recent stock_prices rows (well within 7 days, one per
        # STOCK_SWEEP_SECONDS-style poll, well beyond max_recent_points=2000)
        # -- must also be capped.
        for i in range(10_000):
            t = (now - timedelta(minutes=i)).isoformat(timespec="milliseconds").replace("+00:00", "Z")
            conn.execute(
                "INSERT INTO stock_prices (symbol, fetched_at, price, day_high, day_low, volume) "
                "VALUES ('CRPT', ?, ?, ?, ?, ?)",
                (t, float(1000 + i), float(1000 + i) + 1, float(1000 + i) - 1, 200.0),
            )

    history = db.stock_price_history_for("CRPT")

    # 20,000 rows in -> capped to at most max_older_points + max_recent_points
    # (2000 + 2000) rows out, nowhere near growing linearly with the input.
    assert 0 < len(history) < 5000
    assert [p["timestamp"] for p in history] == sorted(p["timestamp"] for p in history)


def test_stock_index_history_aggregates_by_fetched_at(tmp_path, monkeypatch):
    _isolate_db(tmp_path, monkeypatch)

    db.store_stock_price("uuid-a", "2026-08-06T00:00:00Z", {"symbol": "DMND", "marketCap": 100.0, "changePercent": 2.0})
    db.store_stock_price("uuid-b", "2026-08-06T00:00:00Z", {"symbol": "GEMX", "marketCap": 200.0, "changePercent": 4.0})
    db.store_stock_price("uuid-a", "2026-08-06T00:01:00Z", {"symbol": "DMND", "marketCap": 110.0, "changePercent": 3.0})
    db.store_stock_price("uuid-b", "2026-08-06T00:01:00Z", {"symbol": "GEMX", "marketCap": 190.0, "changePercent": -1.0})

    rows = db.stock_index_history()

    assert len(rows) == 2
    assert rows[0]["fetched_at"] == "2026-08-06T00:00:00Z"
    assert rows[0]["total_market_cap"] == 300.0
    assert rows[0]["avg_change_percent"] == 3.0
    assert rows[1]["fetched_at"] == "2026-08-06T00:01:00Z"
    assert rows[1]["total_market_cap"] == 300.0
    assert rows[1]["avg_change_percent"] == 1.0


def test_stock_index_history_ignores_partial_ongoing_snapshots(tmp_path, monkeypatch):
    _isolate_db(tmp_path, monkeypatch)

    db.store_stock_price("uuid-a", "2026-08-06T00:00:00Z", {"symbol": "DMND", "marketCap": 100.0})
    db.store_stock_price("uuid-b", "2026-08-06T00:00:00Z", {"symbol": "GEMX", "marketCap": 200.0})
    db.store_stock_price("uuid-a", "2026-08-06T00:01:00Z", {"symbol": "DMND", "marketCap": 1.0})

    rows = db.stock_index_history()

    assert [(row["fetched_at"], row["total_market_cap"]) for row in rows] == [
        ("2026-08-06T00:00:00Z", 300.0),
    ]


def test_stock_index_history_downsamples_older_points(tmp_path, monkeypatch):
    _isolate_db(tmp_path, monkeypatch)
    from datetime import datetime, timedelta, timezone

    now = datetime.now(timezone.utc)
    # 2500 points older than 7 days -- default max_older_points is 2000,
    # so this must genuinely exceed the cap for the assertion below to
    # actually exercise downsampling rather than passing vacuously.
    for i in range(2500):
        at = (now - timedelta(days=30) + timedelta(minutes=i)).isoformat(timespec="milliseconds").replace("+00:00", "Z")
        db.store_stock_price("uuid-a", at, {"symbol": "DMND", "marketCap": 100.0 + i, "changePercent": 1.0})

    rows = db.stock_index_history()

    assert 0 < len(rows) <= 2000
    fetched_ats = [r["fetched_at"] for r in rows]
    assert fetched_ats == sorted(fetched_ats)


def test_stock_index_history_empty_returns_empty_list(tmp_path, monkeypatch):
    _isolate_db(tmp_path, monkeypatch)
    assert db.stock_index_history() == []


def test_stock_index_history_backfills_from_price_history(tmp_path, monkeypatch):
    _isolate_db(tmp_path, monkeypatch)

    db.store_stock_price(
        "uuid-a", "2026-08-06T00:00:00Z",
        {"symbol": "DMND", "marketCap": 1000.0, "changePercent": 2.0, "outstandingShares": 10.0},
    )
    db.store_stock_price(
        "uuid-b", "2026-08-06T00:00:00Z",
        {"symbol": "GEMX", "marketCap": 2000.0, "changePercent": 4.0, "outstandingShares": 5.0},
    )
    db.store_stock_price_history("DMND", {"timestamp": "2026-03-01T00:00:10.000Z", "price": 50.0, "high": 51.0, "low": 49.0, "volume": 1.0})
    db.store_stock_price_history("GEMX", {"timestamp": "2026-03-01T00:00:20.000Z", "price": 100.0, "high": 101.0, "low": 99.0, "volume": 1.0})
    # Partial bucket (missing GEMX) -- should be dropped, not counted as a
    # lopsided sum.
    db.store_stock_price_history("DMND", {"timestamp": "2026-03-01T00:01:10.000Z", "price": 60.0, "high": 61.0, "low": 59.0, "volume": 1.0})

    rows = db.stock_index_history()

    assert len(rows) == 2
    # Reconstructed timestamps must stay explicitly UTC, matching live rows;
    # otherwise the stock overview parses this bucket as local time and draws
    # a kink where the backfill meets the polled series.
    assert rows[0]["fetched_at"] == "2026-03-01T00:00:00Z"
    assert rows[0]["total_market_cap"] == 50.0 * 10.0 + 100.0 * 5.0
    assert rows[0]["avg_change_percent"] is None
    assert rows[1]["fetched_at"] == "2026-08-06T00:00:00Z"
    assert rows[1]["total_market_cap"] == 3000.0


def _seed_index_sweeps(extra_from: int | None):
    """Three sweeps of all 21 index stocks (cap 100 each, +1%), backfill for
    all of them, and optionally an IPO "ACME" (cap 1e9, +50%) in every sweep
    from index `extra_from` on, plus in the backfill."""
    for k, at in enumerate(("2026-12-01T00:00:00Z", "2026-12-01T00:05:00Z", "2026-12-01T00:10:00Z")):
        for sym in db.STOCK_INDEX_SYMBOLS:
            db.store_stock_price(f"u-{sym}", at, {"symbol": sym, "marketCap": 100.0 + k, "changePercent": 1.0,
                                                  "outstandingShares": 10.0, "price": 10.0})
            db.store_stock_price_history(sym, {"timestamp": "2026-11-01T00:00:00.000Z", "price": 9.0})
        if extra_from is not None and k >= extra_from:
            db.store_stock_price("u-acme", at, {"symbol": "ACME", "marketCap": 1e9, "changePercent": 50.0,
                                                "outstandingShares": 1e8, "price": 10.0})
            db.store_stock_price_history("ACME", {"timestamp": "2026-11-01T00:00:00.000Z", "price": 9.0})


def test_stock_index_history_ignores_a_22nd_symbol(tmp_path, monkeypatch):
    """An IPO listed in /prices must neither hide earlier history (sweeps
    without it used to look incomplete) nor enter the index."""
    _isolate_db(tmp_path, monkeypatch)
    _seed_index_sweeps(extra_from=None)
    baseline = db.stock_index_history()
    assert len(baseline) == 4 and baseline[0]["total_market_cap"] == 21 * 9.0 * 10.0

    (tmp_path / "ipo").mkdir()
    _isolate_db(tmp_path / "ipo", monkeypatch)
    _seed_index_sweeps(extra_from=1)
    assert db.stock_index_history() == baseline


def test_stock_market_aggregates_ignore_a_22nd_symbol(tmp_path, monkeypatch):
    _isolate_db(tmp_path, monkeypatch)
    _seed_index_sweeps(extra_from=0)
    s = db.stock_market_situation()
    assert "ACME" not in s["concentration"]["top3_symbols"]
    assert s["concentration"]["top3_pct"] == pytest.approx(3 / 21 * 100, abs=0.1)
    assert s["breadth"]["total"] == 21
    assert s["market_cap"]["latest"] == 21 * 102.0
    obs = {(o["metric"], o["scope"]): o["observed"] for o in db.stock_baseline_observations()}
    assert obs[("market.total_cap", "market")] == 21 * 102.0


def _sweep(hours, skip=()):
    at = (datetime(2026, 12, 1, tzinfo=timezone.utc) + timedelta(hours=hours)).isoformat()
    for sym in db.STOCK_INDEX_SYMBOLS - set(skip):
        db.store_stock_price(f"u-{sym}", at, {"symbol": sym, "marketCap": 100.0, "changePercent": 1.0})
    return at


def test_index_member_absent_24h_is_delisted_as_of_its_last_price(tmp_path, monkeypatch):
    _isolate_db(tmp_path, monkeypatch)
    t0, t1 = _sweep(0), _sweep(1)
    _sweep(2, skip={"DUST"})
    t12 = _sweep(12, skip={"DUST"})
    assert db.detect_stock_index_delistings(t12) == ([], [])          # under 24h: behaves as today
    before = db.stock_index_history()
    assert [(p["fetched_at"], p["total_market_cap"]) for p in before] == [(t0, 2100.0), (t1, 2100.0)]

    t25 = _sweep(25, skip={"DUST"})
    assert db.detect_stock_index_delistings(t25) == ([], [])          # absent since the hour-2 sweep: 23h observed
    t26 = _sweep(26, skip={"DUST"})
    assert db.detect_stock_index_delistings(t26) == ([{"symbol": "DUST", "last_seen_at": t1}], [])
    assert db.stock_index_delistings()["DUST"] == {"symbol": "DUST", "last_seen_at": t1, "detected_at": t26}
    assert "DUST" not in db.stock_index_members() and len(db.stock_index_members()) == 20
    after = db.stock_index_history()
    assert after[:2] == before                                        # history up to the last price unchanged
    assert [p["total_market_cap"] for p in after[2:]] == [2000.0] * 4
    assert db.detect_stock_index_delistings(t26) == ([], [])          # recorded once

    t27 = _sweep(27)                                                  # DUST reappears
    assert db.detect_stock_index_delistings(t27) == ([], [{"symbol": "DUST", "last_seen_at": t1}])
    assert "DUST" not in db.stock_index_members()                    # not re-added
    assert db.stock_index_history()[-1] == {"fetched_at": t27, "total_market_cap": 2000.0,
                                            "avg_change_percent": 1.0, "market_cap_source": "upstream"}
    s = db.stock_market_situation()
    assert s["breadth"]["total"] == 20 and "DUST" not in s["concentration"]["top3_symbols"]


def test_a_stock_missing_only_after_our_own_outage_is_not_delisted(tmp_path, monkeypatch):
    _isolate_db(tmp_path, monkeypatch)
    _sweep(0)
    t1 = _sweep(1)
    t30 = _sweep(30, skip={"DUST"})                                   # first sweep after a 29h outage of ours
    assert db.detect_stock_index_delistings(t30) == ([], [])          # absence observed for 0h, not 29h
    t53 = _sweep(53, skip={"DUST"})
    assert db.detect_stock_index_delistings(t53) == ([], [])          # 23h observed
    t54 = _sweep(54, skip={"DUST"})
    assert db.detect_stock_index_delistings(t54) == ([{"symbol": "DUST", "last_seen_at": t1}], [])


def test_gem_index_history_backfills_from_gem_price_history(tmp_path, monkeypatch):
    _isolate_db(tmp_path, monkeypatch)

    # The live gem snapshot table establishes the current gem universe. The
    # independently fetched history points differ by seconds, so the index
    # must align them by minute rather than exact timestamp.
    db.store_gem_price("Diamond", "2026-08-06T00:00:00Z", {"reserveCash": 1000.0})
    db.store_gem_price("Sapphire", "2026-08-06T00:00:00Z", {"reserveCash": 500.0})
    db.store_gem_price_history("Diamond", {
        "timestamp": "2026-03-01T00:00:10.000Z", "reserveCash": 100.0, "volume": 10.0,
    })
    db.store_gem_price_history("Sapphire", {
        "timestamp": "2026-03-01T00:00:20.000Z", "reserveCash": 50.0, "volume": 5.0,
    })
    db.store_gem_price_history("Diamond", {
        "timestamp": "2026-03-01T00:01:10.000Z", "reserveCash": 125.0, "volume": 12.0,
    })

    rows = db.gem_index_history()

    # The partial minute is dropped rather than producing an understated
    # total, and the complete minute is reconstructed from both gem histories.
    # Reconstructed timestamps must stay explicitly UTC, matching the live
    # rows' offsets; otherwise browsers parse the backfill bucket as local
    # time and draw a kink at the backfill/live boundary.
    assert len(rows) == 2
    assert rows[0]["fetched_at"] == "2026-03-01T00:00:00Z"
    assert rows[0]["total_reserve_cash"] == 150.0
    assert rows[0]["total_volume_today"] == 15.0
    assert rows[1]["fetched_at"] == "2026-08-06T00:00:00Z"
    assert rows[1]["total_reserve_cash"] == 1500.0


def test_gem_index_history_does_not_double_count_ongoing_sweep_points(tmp_path, monkeypatch):
    _isolate_db(tmp_path, monkeypatch)

    # sweep_gem_prices() writes every live sweep into gem_price_history as
    # well as gem_prices (unlike stocks' backfill-only history table), so a
    # sweep point at or after the earliest gem_prices row must be counted
    # once via ongoing_rows, not again via the backfill bucket scan.
    db.store_gem_price("Diamond", "2026-08-06T00:00:00Z", {"reserveCash": 1000.0})
    db.store_gem_price("Sapphire", "2026-08-06T00:00:00Z", {"reserveCash": 500.0})
    db.store_gem_price_history("Diamond", {
        "timestamp": "2026-08-06T00:00:00Z", "reserveCash": 1000.0, "volume": 10.0,
    })
    db.store_gem_price_history("Sapphire", {
        "timestamp": "2026-08-06T00:00:00Z", "reserveCash": 500.0, "volume": 5.0,
    })

    rows = db.gem_index_history()

    assert len(rows) == 1
    assert rows[0]["fetched_at"] == "2026-08-06T00:00:00Z"
    assert rows[0]["total_reserve_cash"] == 1500.0


def test_gem_index_history_price_index_is_equal_weighted_base_100(tmp_path, monkeypatch):
    _isolate_db(tmp_path, monkeypatch)

    # Diamond starts far pricier than Sapphire; the index must normalize
    # each gem to its own starting price rather than summing raw prices,
    # so Diamond doubling and Sapphire halving should net out to the
    # unweighted average of their two ratios, not be dominated by Diamond.
    db.store_gem_price_history("Diamond", {
        "timestamp": "2026-03-01T00:00:10.000Z", "price": 1000.0, "reserveCash": 1.0,
    })
    db.store_gem_price_history("Sapphire", {
        "timestamp": "2026-03-01T00:00:20.000Z", "price": 100.0, "reserveCash": 1.0,
    })
    db.store_gem_price_history("Diamond", {
        "timestamp": "2026-03-01T00:01:10.000Z", "price": 2000.0, "reserveCash": 1.0,
    })
    db.store_gem_price_history("Sapphire", {
        "timestamp": "2026-03-01T00:01:20.000Z", "price": 50.0, "reserveCash": 1.0,
    })
    db.store_gem_price("Diamond", "2026-08-06T00:00:00Z", {"currentPrice": 4000.0, "reserveCash": 1.0})
    db.store_gem_price("Sapphire", "2026-08-06T00:00:00Z", {"currentPrice": 25.0, "reserveCash": 1.0})

    rows = db.gem_index_history()

    assert len(rows) == 3
    assert rows[0]["price_index"] == 100.0
    assert rows[1]["price_index"] == pytest.approx(125.0)  # avg(2000/1000, 50/100) * 100
    assert rows[2]["price_index"] == pytest.approx(212.5)  # avg(4000/1000, 25/100) * 100


def test_gem_index_history_drops_partial_ongoing_sweep(tmp_path, monkeypatch):
    _isolate_db(tmp_path, monkeypatch)

    # Upstream /gems/prices occasionally returns a partial payload (same
    # failure mode already seen on /overview), so one sweep only stores
    # Sapphire. Summing that bucket anyway understates the total and draws
    # a fake single-point crash that compresses the whole chart.
    db.store_gem_price("Diamond", "2026-08-06T00:00:00Z", {"reserveCash": 1000.0})
    db.store_gem_price("Sapphire", "2026-08-06T00:00:00Z", {"reserveCash": 500.0})
    db.store_gem_price("Sapphire", "2026-08-06T00:01:00Z", {"reserveCash": 500.0})
    db.store_gem_price("Diamond", "2026-08-06T00:02:00Z", {"reserveCash": 1000.0})
    db.store_gem_price("Sapphire", "2026-08-06T00:02:00Z", {"reserveCash": 500.0})

    rows = db.gem_index_history()

    assert [r["fetched_at"] for r in rows] == ["2026-08-06T00:00:00Z", "2026-08-06T00:02:00Z"]
    assert all(r["total_reserve_cash"] == 1500.0 for r in rows)


def test_stock_market_heatmap_computes_windows_from_merged_history(tmp_path, monkeypatch):
    _isolate_db(tmp_path, monkeypatch)
    from datetime import datetime, timedelta, timezone

    now = datetime.now(timezone.utc)
    old = (now - timedelta(days=10)).isoformat(timespec="milliseconds").replace("+00:00", "Z")
    recent = now.isoformat(timespec="milliseconds").replace("+00:00", "Z")

    # Backfilled point (stock_price_history) 10 days ago at price 100.
    db.store_stock_price_history("AAA", {"timestamp": old, "price": 100.0, "high": 100.0, "low": 100.0, "volume": 1})
    # Ongoing snapshot (stock_prices) now, at price 150, with market_cap for sizing.
    db.store_stock_price("uuid-a", recent, {"symbol": "AAA", "name": "Triple A", "price": 150.0, "marketCap": 5000.0})

    rows = db.stock_market_heatmap()

    assert len(rows) == 1
    row = rows[0]
    assert row["ticker"] == "AAA"
    assert row["name"] == "Triple A"
    assert row["price"] == 150.0
    assert row["liquidity_elix"] == 5000.0
    # 7D window's cutoff (7 days ago) is after the 10-day-old backfill point
    # and before the "now" point, so it should resolve to a real (100 -> 150) change.
    assert row["pct_change_7d"] == pytest.approx(50.0)
    # The 10-day-old backfill point is the latest at-or-before every cutoff
    # shorter than 10 days, so each of these is the same 100 -> 150 change.
    assert row["pct_change_10min"] == pytest.approx(50.0)
    assert row["pct_change_30min"] == pytest.approx(50.0)
    assert row["pct_change_3h"] == pytest.approx(50.0)
    # Nothing exists 60 days / 3 months / 6 months / a year back.
    assert row["pct_change_60d"] is None
    assert row["pct_change_3m"] is None
    assert row["pct_change_6m"] is None
    assert row["pct_change_1y"] is None


def test_stock_market_heatmap_empty_when_no_data(tmp_path, monkeypatch):
    _isolate_db(tmp_path, monkeypatch)
    assert db.stock_market_heatmap() == []


def test_store_stock_trades_inserts_and_dedups(tmp_path, monkeypatch):
    import db
    monkeypatch.setattr(db, "DB_PATH", str(tmp_path / "test.db"))
    db.init_db()

    trade = {
        "id": 41123348,
        "stockId": "a7b7c7d7-e7f7-4777-8777-777777777777",
        "symbol": "VNTR",
        "traderName": "Stat Arb Desk",
        "traderType": "meanReversion",
        "side": "buy",
        "quantity": 81664,
        "price": 0.0453,
        "priceImpact": 0.000521,
        "priceAfter": 0.0451,
        "timestamp": "2026-08-10T07:35:42.534Z",
    }

    stored_first = db.store_stock_trades([trade])
    stored_second = db.store_stock_trades([trade])  # same id, must dedup

    assert stored_first == 1
    assert stored_second == 0
    with db.get_conn() as conn:
        row = conn.execute("SELECT * FROM stock_trade_feed WHERE id = 41123348").fetchone()
    assert row["symbol"] == "VNTR"
    assert row["trader_name"] == "Stat Arb Desk"
    assert row["trader_type"] == "meanReversion"
    assert row["side"] == "buy"
    assert row["quantity"] == 81664
    assert row["price"] == 0.0453
    assert row["price_impact"] == 0.000521
    assert row["price_after"] == 0.0451
    assert row["at"] == "2026-08-10T07:35:42.534Z"
    assert row["stock_id"] == "a7b7c7d7-e7f7-4777-8777-777777777777"


def test_store_stock_trades_one_bad_row_does_not_abort_the_batch(tmp_path, monkeypatch, caplog):
    """One malformed trade in a batch (here, a None entry -- a realistic
    'row shaped wrong' case that raises inside the per-row insert, since
    None has no .get()) shouldn't prevent the other, valid trades in the
    same call from being stored, and store_stock_trades() itself must not
    raise."""
    import db
    monkeypatch.setattr(db, "DB_PATH", str(tmp_path / "test.db"))
    db.init_db()

    def _trade(id_):
        return {
            "id": id_, "stockId": "uuid", "symbol": "VNTR", "traderName": "T",
            "traderType": "noise", "side": "buy", "quantity": 1.0,
            "price": 1.0, "priceImpact": 0.0, "priceAfter": 1.0,
            "timestamp": "2026-08-10T07:00:00.000Z",
        }

    trades = [_trade(1), None, _trade(2), _trade(3)]

    with caplog.at_level("ERROR"):
        stored = db.store_stock_trades(trades)  # must not raise

    assert stored == 3
    with db.get_conn() as conn:
        rows = conn.execute("SELECT id FROM stock_trade_feed ORDER BY id").fetchall()
    assert [r["id"] for r in rows] == [1, 2, 3]
    assert any("stock trade store failed" in r.message for r in caplog.records)


def test_stock_trade_feed_page_filters_and_paginates(tmp_path, monkeypatch):
    import db
    monkeypatch.setattr(db, "DB_PATH", str(tmp_path / "test.db"))
    db.init_db()

    def _trade(id_, symbol, trader_type, at):
        return {
            "id": id_, "stockId": "uuid", "symbol": symbol, "traderName": "T",
            "traderType": trader_type, "side": "buy", "quantity": 1.0,
            "price": 1.0, "priceImpact": 0.0, "priceAfter": 1.0, "timestamp": at,
        }

    db.store_stock_trades([
        _trade(1, "VNTR", "meanReversion", "2026-08-10T07:00:00.000Z"),
        _trade(2, "ACME", "noise", "2026-08-10T07:01:00.000Z"),
        _trade(3, "VNTR", "noise", "2026-08-10T07:02:00.000Z"),
    ])

    rows, total = db.stock_trade_feed_page(None, None, page=1, limit=50)
    assert total == 3
    assert [r["id"] for r in rows] == [3, 2, 1]  # newest first

    rows, total = db.stock_trade_feed_page("vntr", None, page=1, limit=50)
    assert total == 2
    assert {r["id"] for r in rows} == {1, 3}

    rows, total = db.stock_trade_feed_page(None, "noise", page=1, limit=50)
    assert total == 2
    assert {r["id"] for r in rows} == {2, 3}

    rows, total = db.stock_trade_feed_page(None, None, page=1, limit=2)
    assert total == 3
    assert len(rows) == 2

    rows, total = db.stock_trade_feed_page(
        None, None, page=1, limit=50, since="2026-08-10T07:01:30.000Z",
    )
    assert total == 1
    assert rows[0]["id"] == 3


def test_stock_trade_feed_page_symbol_matches_trader_name_too(tmp_path, monkeypatch):
    import db
    monkeypatch.setattr(db, "DB_PATH", str(tmp_path / "test.db"))
    db.init_db()

    def _trade(id_, symbol, trader_name):
        return {
            "id": id_, "stockId": "uuid", "symbol": symbol, "traderName": trader_name,
            "traderType": "player", "side": "buy", "quantity": 1.0,
            "price": 1.0, "priceImpact": 0.0, "priceAfter": 1.0,
            "timestamp": f"2026-08-10T07:0{id_}:00.000Z",
        }

    db.store_stock_trades([
        _trade(1, "VNTR", "owner"),
        _trade(2, "ACME", "other"),
    ])

    # Substring match against the ticker.
    rows, total = db.stock_trade_feed_page("vnt", None, page=1, limit=50)
    assert total == 1
    assert rows[0]["id"] == 1

    # Substring match against the trader name -- issue #249.
    rows, total = db.stock_trade_feed_page("own", None, page=1, limit=50)
    assert total == 1
    assert rows[0]["id"] == 1


def test_stock_trade_feed_page_total_value_filter(tmp_path, monkeypatch):
    import db
    monkeypatch.setattr(db, "DB_PATH", str(tmp_path / "test.db"))
    db.init_db()

    def _trade(id_, price, quantity):
        return {
            "id": id_, "stockId": "uuid", "symbol": "VNTR", "traderName": "T",
            "traderType": "player", "side": "buy", "quantity": quantity,
            "price": price, "priceImpact": 0.0, "priceAfter": price,
            "timestamp": f"2026-08-10T07:0{id_}:00.000Z",
        }

    db.store_stock_trades([
        _trade(1, price=20.0, quantity=1.0),   # total 20
        _trade(2, price=2.0, quantity=10.0),   # total 20
        _trade(3, price=1.0, quantity=100.0),  # total 100
    ])

    # A price-only filter (price_min=5) would exclude trade 2 (price=2)
    # and trade 3 (price=1) but include trade 1 (price=20). A total-value
    # filter of total_min=50 should instead exclude 1 and 2 (both total
    # 20) and include only 3 (total 100) -- proving the WHERE clause is
    # comparing price * quantity, not price alone.
    rows, total = db.stock_trade_feed_page(None, None, page=1, limit=50, total_min=50.0)
    assert total == 1
    assert rows[0]["id"] == 3

    rows, total = db.stock_trade_feed_page(None, None, page=1, limit=50, total_max=20.0)
    assert total == 2
    assert {r["id"] for r in rows} == {1, 2}

    rows, total = db.stock_trade_feed_page(None, None, page=1, limit=50, total_min=15.0, total_max=25.0)
    assert total == 2
    assert {r["id"] for r in rows} == {1, 2}


def test_stock_trade_feed_page_trader_class_filter(tmp_path, monkeypatch):
    import db
    monkeypatch.setattr(db, "DB_PATH", str(tmp_path / "test.db"))
    db.init_db()

    def _trade(id_, trader_type, trader_name):
        return {
            "id": id_, "stockId": "uuid", "symbol": "VNTR", "traderName": trader_name,
            "traderType": trader_type, "side": "buy", "quantity": 1.0,
            "price": 1.0, "priceImpact": 0.0, "priceAfter": 1.0,
            "timestamp": f"2026-08-10T07:0{id_}:00.000Z",
        }

    db.store_stock_trades([
        _trade(1, "noise", "AI Bot"),
        _trade(2, "player", "owner"),
        _trade(3, "short_open", "owner"),
    ])

    rows, total = db.stock_trade_feed_page(None, None, page=1, limit=50, trader_class="player")
    assert total == 2
    assert {r["id"] for r in rows} == {2, 3}

    rows, total = db.stock_trade_feed_page(None, None, page=1, limit=50, trader_class="ai")
    assert total == 1
    assert rows[0]["id"] == 1


def test_store_gem_price_inserts_full_row(tmp_path, monkeypatch):
    _isolate_db(tmp_path, monkeypatch)

    payload = {
        "currentPrice": 11968.64355792564, "basePrice": 3000, "fairValue": 11602.3818,
        "priceRatio": 3.9895478526418797, "premiumPercent": 298.954785264188,
        "change": 0.8315115998161857, "condition": "SCARCITY", "description": "Extreme shortage",
        "sellBonusPercent": 0, "effectiveSellPrice": 11968.64355792564,
        "reserveCash": 46636232541.66, "reserveGems": 3896534.5, "volumeToday": 1478488453898,
        "tradesToday": 975200, "processingTime": 5,
    }

    db.store_gem_price("Diamond", "2026-08-11T19:03:20.234Z", payload)

    with db.get_conn() as conn:
        row = conn.execute("SELECT * FROM gem_prices WHERE gem_type = 'Diamond'").fetchone()

    assert row["fetched_at"] == "2026-08-11T19:03:20.234Z"
    assert row["current_price"] == 11968.64355792564
    assert row["base_price"] == 3000
    assert row["fair_value"] == 11602.3818
    assert row["price_ratio"] == 3.9895478526418797
    assert row["premium_percent"] == 298.954785264188
    assert row["change"] == 0.8315115998161857
    assert row["condition"] == "SCARCITY"
    assert row["description"] == "Extreme shortage"
    assert row["sell_bonus_percent"] == 0
    assert row["effective_sell_price"] == 11968.64355792564
    assert row["reserve_cash"] == 46636232541.66
    assert row["reserve_gems"] == 3896534.5
    assert row["volume_today"] == 1478488453898
    assert row["trades_today"] == 975200
    assert row["processing_time"] == 5


def test_store_gem_price_dedups_on_gem_type_and_fetched_at(tmp_path, monkeypatch):
    _isolate_db(tmp_path, monkeypatch)
    payload = {"currentPrice": 100.0}

    db.store_gem_price("Sapphire", "2026-08-11T00:00:00Z", payload)
    db.store_gem_price("Sapphire", "2026-08-11T00:00:00Z", dict(payload, currentPrice=999.0))

    with db.get_conn() as conn:
        rows = conn.execute("SELECT * FROM gem_prices WHERE gem_type = 'Sapphire'").fetchall()

    assert len(rows) == 1
    assert rows[0]["current_price"] == 100.0  # first insert wins, INSERT OR IGNORE


def test_store_gem_price_history_inserts_and_dedups(tmp_path, monkeypatch):
    _isolate_db(tmp_path, monkeypatch)
    point = {
        "price": 11869.2383, "high": 11892.9768, "low": 11845.4998,
        "reserveCash": 46341817159.25, "reserveGems": 3904363.2,
        "volume": 1468463174746, "timestamp": "2026-08-10T19:04:14.551Z",
    }

    db.store_gem_price_history("Diamond", point)
    db.store_gem_price_history("Diamond", dict(point, price=999.0))  # same timestamp -> ignored

    with db.get_conn() as conn:
        rows = conn.execute("SELECT * FROM gem_price_history WHERE gem_type = 'Diamond'").fetchall()

    assert len(rows) == 1
    assert rows[0]["price"] == 11869.2383
    assert rows[0]["high"] == 11892.9768
    assert rows[0]["low"] == 11845.4998
    assert rows[0]["reserve_cash"] == 46341817159.25
    assert rows[0]["reserve_gems"] == 3904363.2
    assert rows[0]["volume"] == 1468463174746


def test_latest_gem_prices_returns_latest_row_per_gem_type(tmp_path, monkeypatch):
    _isolate_db(tmp_path, monkeypatch)
    with db.get_conn() as conn:
        conn.execute(
            "INSERT INTO gem_prices (gem_type, fetched_at, current_price) "
            "VALUES ('Diamond', '2026-08-11T00:00:00Z', 11000.0)"
        )
        conn.execute(
            "INSERT INTO gem_prices (gem_type, fetched_at, current_price) "
            "VALUES ('Diamond', '2026-08-11T00:01:00Z', 11500.0)"
        )
        conn.execute(
            "INSERT INTO gem_prices (gem_type, fetched_at, current_price) "
            "VALUES ('Emerald', '2026-08-11T00:00:00Z', 700.0)"
        )

    rows = {r["gem_type"]: r for r in db.latest_gem_prices()}

    assert set(rows) == {"Diamond", "Emerald"}
    assert rows["Diamond"]["current_price"] == 11500.0  # latest of the two Diamond rows


def test_latest_gem_price_for_returns_none_for_unknown_gem_type(tmp_path, monkeypatch):
    _isolate_db(tmp_path, monkeypatch)
    assert db.latest_gem_price_for("Ruby") is None


def test_latest_gem_price_for_returns_latest_row(tmp_path, monkeypatch):
    _isolate_db(tmp_path, monkeypatch)
    with db.get_conn() as conn:
        conn.execute(
            "INSERT INTO gem_prices (gem_type, fetched_at, current_price) "
            "VALUES ('Sapphire', '2026-08-11T00:00:00Z', 3000.0)"
        )
        conn.execute(
            "INSERT INTO gem_prices (gem_type, fetched_at, current_price) "
            "VALUES ('Sapphire', '2026-08-11T00:01:00Z', 3100.0)"
        )

    row = db.latest_gem_price_for("Sapphire")
    assert row["current_price"] == 3100.0


def test_gem_price_history_for_returns_ordered_rows_for_one_gem_type(tmp_path, monkeypatch):
    _isolate_db(tmp_path, monkeypatch)
    with db.get_conn() as conn:
        conn.execute(
            "INSERT INTO gem_price_history (gem_type, timestamp, price) "
            "VALUES ('Diamond', '2026-08-11T00:01:00Z', 11500.0)"
        )
        conn.execute(
            "INSERT INTO gem_price_history (gem_type, timestamp, price) "
            "VALUES ('Diamond', '2026-08-11T00:00:00Z', 11000.0)"
        )
        conn.execute(
            "INSERT INTO gem_price_history (gem_type, timestamp, price) "
            "VALUES ('Emerald', '2026-08-11T00:00:00Z', 700.0)"
        )

    rows = db.gem_price_history_for("Diamond")

    assert [r["price"] for r in rows] == [11000.0, 11500.0]  # oldest first, scoped to Diamond only


def test_gem_market_structure_aggregates_metrics_and_drops_oversized_gaps(tmp_path, monkeypatch):
    _isolate_db(tmp_path, monkeypatch)
    rows = [
        ("Diamond", "2026-01-01T00:00:00Z", 100.0, 105.0, 5.0, 2.0, 98.0, "NORMAL"),
        ("Sapphire", "2026-01-01T00:00:00Z", 200.0, 210.0, 5.0, 4.0, 196.0, "NORMAL"),
        ("Diamond", "2026-01-01T00:05:00Z", 101.0, 106.0, 5.5, 2.0, 99.0, "NORMAL"),
        ("Sapphire", "2026-01-01T00:05:00Z", 202.0, 211.0, 5.5, 4.0, 198.0, "NORMAL"),
        # Sapphire missed the 00:10 bucket. The aligned 00:05 -> 00:30
        # return is more than 3x the normal five-minute gap and is excluded.
        ("Diamond", "2026-01-01T00:10:00Z", 102.0, 107.0, 6.0, 2.0, 100.0, "SCARCITY"),
        ("Diamond", "2026-01-01T00:30:00Z", 103.0, 108.0, 6.5, 2.0, 101.0, "SCARCITY"),
        ("Sapphire", "2026-01-01T00:30:00Z", 206.0, 214.0, 6.5, 4.0, 202.0, "NORMAL"),
        ("Diamond", "2026-01-01T00:35:00Z", 104.0, 109.0, 7.0, 2.0, 102.0, "SCARCITY"),
        ("Sapphire", "2026-01-01T00:35:00Z", 208.0, 215.0, 7.0, 4.0, 204.0, "NORMAL"),
        ("Diamond", "2026-01-01T00:40:00Z", 105.0, 110.0, 7.5, 2.0, 103.0, "SCARCITY"),
        ("Sapphire", "2026-01-01T00:40:00Z", 210.0, 216.0, 7.5, 4.0, 206.0, "NORMAL"),
    ]
    with db.get_conn() as conn:
        conn.executemany(
            """
            INSERT INTO gem_prices
            (gem_type, fetched_at, current_price, fair_value, premium_percent,
             sell_bonus_percent, effective_sell_price, condition)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """,
            rows,
        )

    result = db.gem_market_structure()

    assert [gem["gem_type"] for gem in result["gems"]] == ["Diamond", "Sapphire"]
    diamond = result["gems"][0]
    assert diamond["premium"]["current_pct"] == 7.5
    assert diamond["exit_cost"]["current_pct"] == pytest.approx((105 - 103) / 105 * 100)
    assert diamond["condition"]["current"] == "SCARCITY"
    assert diamond["condition"]["observations"] == 6
    assert diamond["condition"]["transitions"] == [{
        "from": "NORMAL", "to": "SCARCITY", "count": 1,
        "last_at": "2026-01-01T00:10:00Z",
    }]
    assert result["correlation"]["pairs"][0]["observations"] == 3
    assert result["correlation"]["observations"] == 3


def test_gem_market_structure_returns_json_null_for_unavailable_values(tmp_path, monkeypatch):
    _isolate_db(tmp_path, monkeypatch)
    with db.get_conn() as conn:
        conn.execute(
            "INSERT INTO gem_prices (gem_type, fetched_at, current_price) "
            "VALUES ('Diamond', '2026-01-01T00:00:00Z', 100.0)"
        )

    result = db.gem_market_structure()

    assert result["gems"][0]["premium"]["current_pct"] is None
    assert result["gems"][0]["premium"]["ready"] is False
    assert result["correlation"] == {"observations": 0, "ready": False, "pairs": []}


def test_gem_market_structure_one_hour_volatility_includes_window_boundary(tmp_path, monkeypatch):
    _isolate_db(tmp_path, monkeypatch)
    with db.get_conn() as conn:
        conn.executemany(
            "INSERT INTO gem_prices (gem_type, fetched_at, premium_percent) VALUES (?, ?, ?)",
            [
                ("Diamond", "2026-01-01T00:00:00Z", 2.0),
                ("Diamond", "2026-01-01T01:00:00Z", 6.0),
            ],
        )

    volatility = db.gem_market_structure()["gems"][0]["premium_volatility"]

    assert volatility == {
        "one_hour_std_pct": pytest.approx(2.8284271247461903),
        "observations": 2,
        "ready": True,
    }


def test_latest_gem_commodities_returns_latest_row_per_gem_type(tmp_path, monkeypatch):
    _isolate_db(tmp_path, monkeypatch)
    db.store_gem_commodities_snapshot("Diamond", "2026-08-17T00:00:00Z", {"change24h": 0.1})
    db.store_gem_commodities_snapshot("Diamond", "2026-08-17T00:05:00Z", {"change24h": 0.2})
    db.store_gem_commodities_snapshot("Emerald", "2026-08-17T00:00:00Z", {"change24h": 0.3})

    rows = {r["gem_type"]: r for r in db.latest_gem_commodities()}

    assert set(rows) == {"Diamond", "Emerald"}
    assert rows["Diamond"]["change_24h"] == 0.2


def test_latest_economy_snapshot_returns_none_when_never_polled(tmp_path, monkeypatch):
    _isolate_db(tmp_path, monkeypatch)
    assert db.latest_economy_snapshot() is None


def test_latest_economy_snapshot_returns_most_recent_row(tmp_path, monkeypatch):
    _isolate_db(tmp_path, monkeypatch)
    db.store_economy_snapshot("2026-08-17T00:00:00Z", {"paperPremium": 4.0})
    db.store_economy_snapshot("2026-08-17T00:05:00Z", {"paperPremium": 5.0})

    row = db.latest_economy_snapshot()

    assert row["paper_premium"] == 5.0


def test_gem_reserve_ratio_identity_reports_zero_residual_for_exact_identity(tmp_path, monkeypatch):
    _isolate_db(tmp_path, monkeypatch)
    with db.get_conn() as conn:
        rows = [
            ("Diamond", f"2026-01-{day:02d}T00:00:00Z", 100.0 + day, (100.0 + day) * 5000.0, 5000.0)
            for day in range(1, 22)  # 21 points, above GEM_RESERVE_IDENTITY_MIN_OBSERVATIONS
        ]
        conn.executemany(
            "INSERT INTO gem_price_history (gem_type, timestamp, price, reserve_cash, reserve_gems) VALUES (?, ?, ?, ?, ?)",
            rows,
        )

    result = db.gem_reserve_ratio_identity()

    assert len(result["gems"]) == 1
    diamond = result["gems"][0]
    assert diamond["gem_type"] == "Diamond"
    assert diamond["residual_mean_pct"] == pytest.approx(0.0, abs=1e-9)
    assert diamond["observations"] == 21
    assert diamond["ready"] is True


def test_gem_reserve_ratio_identity_reports_nonzero_residual_and_insufficient_readiness(tmp_path, monkeypatch):
    _isolate_db(tmp_path, monkeypatch)
    with db.get_conn() as conn:
        # price is 10% above the reserve ratio -> a stable positive residual gap.
        conn.execute(
            "INSERT INTO gem_price_history (gem_type, timestamp, price, reserve_cash, reserve_gems) "
            "VALUES ('Sapphire', '2026-01-01T00:00:00Z', 110.0, 500000.0, 5000.0)"
        )

    result = db.gem_reserve_ratio_identity()

    sapphire = result["gems"][0]
    assert sapphire["residual_mean_pct"] == pytest.approx((100.0 / 110.0 - 1) * 100)
    assert sapphire["observations"] == 1
    assert sapphire["ready"] is False


def test_gem_stock_sector_correlation_computes_lag0_and_gates_on_span(tmp_path, monkeypatch):
    _isolate_db(tmp_path, monkeypatch)
    with db.get_conn() as conn:
        for minute in (0, 5, 10, 15, 20):
            conn.execute(
                "INSERT INTO gem_prices (gem_type, fetched_at, current_price) VALUES (?, ?, ?)",
                ("Diamond", f"2026-01-01T00:{minute:02d}:00Z", 100.0 + minute),
            )
            conn.execute(
                "INSERT INTO stock_prices (symbol, fetched_at, sector, price) VALUES (?, ?, 'gem_mining', ?)",
                ("AMBR", f"2026-01-01T00:{minute:02d}:00Z", 10.0 + minute),
            )

    result = db.gem_stock_sector_correlation()

    diamond = result["gems"][0]
    assert diamond["gem_type"] == "Diamond"
    assert diamond["observations"] == 5
    assert diamond["lag0_correlation"] == pytest.approx(1.0)  # both series rise in lockstep
    assert diamond["ready"] is False  # well under the 4-week span gate


def test_gem_stock_sector_correlation_returns_no_gems_without_aligned_stock_data(tmp_path, monkeypatch):
    _isolate_db(tmp_path, monkeypatch)
    with db.get_conn() as conn:
        conn.execute(
            "INSERT INTO gem_prices (gem_type, fetched_at, current_price) VALUES ('Diamond', '2026-01-01T00:00:00Z', 100.0)"
        )

    result = db.gem_stock_sector_correlation()

    assert result["gems"][0]["observations"] == 0
    assert result["gems"][0]["lag0_correlation"] is None
    assert result["gems"][0]["ready"] is False


def test_gem_market_structure_premium_half_life_is_none_until_ready(tmp_path, monkeypatch):
    _isolate_db(tmp_path, monkeypatch)
    with db.get_conn() as conn:
        conn.executemany(
            "INSERT INTO gem_prices (gem_type, fetched_at, premium_percent) VALUES (?, ?, ?)",
            [
                ("Diamond", "2026-01-01T00:00:00Z", 2.0),
                ("Diamond", "2026-01-01T00:05:00Z", 4.0),
            ],
        )

    premium = db.gem_market_structure()["gems"][0]["premium"]

    assert premium["ready"] is False
    assert premium["half_life_hours"] is None


def test_gem_market_structure_premium_half_life_computed_when_ready(tmp_path, monkeypatch):
    _isolate_db(tmp_path, monkeypatch)
    # A mean-reverting premium series: alternates around 0 with a decaying
    # amplitude, giving a lag-1 autocorrelation strictly between 0 and 1.
    import random
    random.seed(0)
    start = datetime(2026, 1, 1, tzinfo=timezone.utc)
    rows = []
    value = 10.0
    for i in range(200):
        value = value * 0.9 + random.uniform(-0.5, 0.5)
        # Span exactly 4 weeks (day 0 -> day 28) so the readiness gate's
        # span >= timedelta(weeks=4) check passes.
        rows.append(("Diamond", (start + timedelta(days=i * 28 / 199)).isoformat().replace("+00:00", "Z"), value))
    with db.get_conn() as conn:
        conn.executemany(
            "INSERT INTO gem_prices (gem_type, fetched_at, premium_percent) VALUES (?, ?, ?)",
            rows,
        )

    premium = db.gem_market_structure()["gems"][0]["premium"]

    assert premium["ready"] is True
    if premium["persistence"] is not None and 0 < premium["persistence"] < 1:
        assert premium["half_life_hours"] > 0
    else:
        assert premium["half_life_hours"] is None


def test_store_earnings_report_inserts_full_row(tmp_path, monkeypatch):
    _isolate_db(tmp_path, monkeypatch)

    report = {
        "id": 2862,
        "period_label": "Jul 2026",
        "period_start": "2026-06-10T00:00:00.000Z",
        "period_end": "2026-07-09T23:59:59.999Z",
        "report_date": "2026-07-10T16:00:00.000Z",
        "revenue": "17572195",
        "earnings": "9215557",
        "eps": "0.092156",
        "revenue_previous": "18116180",
        "earnings_previous": "9181662",
        "eps_previous": "0.091817",
        "key_drivers": [
            {"label": "Gem market prices", "value": 0.227, "change": 0.227, "metric": "GEM_PRICE_CHANGE"},
        ],
        "status": "released",
        "released_at": "2026-07-10T16:01:20.433Z",
        "dividend_action": None,
        "dividend_yield_before": None,
        "dividend_yield_after": None,
    }

    db.store_earnings_report("AMBR", report)

    with db.get_conn() as conn:
        row = conn.execute("SELECT * FROM earnings_reports WHERE symbol = 'AMBR'").fetchone()

    assert row["id"] == 2862
    assert row["period_label"] == "Jul 2026"
    assert row["period_start"] == "2026-06-10T00:00:00.000Z"
    assert row["period_end"] == "2026-07-09T23:59:59.999Z"
    assert row["report_date"] == "2026-07-10T16:00:00.000Z"
    assert row["revenue"] == 17572195.0
    assert row["earnings"] == 9215557.0
    assert row["eps"] == 0.092156
    assert row["revenue_previous"] == 18116180.0
    assert row["earnings_previous"] == 9181662.0
    assert row["eps_previous"] == 0.091817
    assert row["status"] == "released"
    assert row["released_at"] == "2026-07-10T16:01:20.433Z"
    assert row["dividend_action"] is None
    assert row["dividend_yield_before"] is None
    assert row["dividend_yield_after"] is None
    import json
    assert json.loads(row["key_drivers"]) == report["key_drivers"]


def test_store_earnings_report_dedups_on_symbol_and_id(tmp_path, monkeypatch):
    _isolate_db(tmp_path, monkeypatch)
    report = {"id": 5, "period_label": "Mar 2026", "revenue": "1", "key_drivers": []}

    db.store_earnings_report("AMBR", report)
    db.store_earnings_report("AMBR", dict(report, revenue="999"))

    with db.get_conn() as conn:
        rows = conn.execute("SELECT * FROM earnings_reports WHERE symbol = 'AMBR'").fetchall()

    assert len(rows) == 1
    assert rows[0]["revenue"] == 1.0  # first insert wins, INSERT OR IGNORE


def test_store_earnings_upcoming_upserts(tmp_path, monkeypatch):
    _isolate_db(tmp_path, monkeypatch)
    next_report = {"periodLabel": "Aug 2026", "reportDate": "2026-08-10T16:00:00.000Z"}

    db.store_earnings_upcoming("AMBR", next_report, "2026-08-05T00:00:00Z")
    with db.get_conn() as conn:
        row = conn.execute("SELECT * FROM earnings_upcoming WHERE symbol = 'AMBR'").fetchone()
    assert row["period_label"] == "Aug 2026"
    assert row["report_date"] == "2026-08-10T16:00:00.000Z"
    assert row["fetched_at"] == "2026-08-05T00:00:00Z"

    # A later sweep with a newer nextReport replaces the row (mutable cache).
    newer = {"periodLabel": "Sep 2026", "reportDate": "2026-09-10T16:00:00.000Z"}
    db.store_earnings_upcoming("AMBR", newer, "2026-08-11T00:00:00Z")
    with db.get_conn() as conn:
        rows = conn.execute("SELECT * FROM earnings_upcoming WHERE symbol = 'AMBR'").fetchall()
    assert len(rows) == 1
    assert rows[0]["period_label"] == "Sep 2026"
    assert rows[0]["report_date"] == "2026-09-10T16:00:00.000Z"


def test_earnings_history_for_returns_newest_first(tmp_path, monkeypatch):
    _isolate_db(tmp_path, monkeypatch)
    db.store_earnings_report("AMBR", {"id": 1, "report_date": "2026-05-10T16:00:00.000Z", "key_drivers": []})
    db.store_earnings_report("AMBR", {"id": 2, "report_date": "2026-07-10T16:00:00.000Z", "key_drivers": []})
    db.store_earnings_report("AMBR", {"id": 3, "report_date": "2026-06-10T16:00:00.000Z", "key_drivers": []})
    db.store_earnings_report("WNST", {"id": 4, "report_date": "2026-08-10T16:00:00.000Z", "key_drivers": []})

    rows = db.earnings_history_for("AMBR")

    assert [r["id"] for r in rows] == [2, 3, 1]  # July, June, May -- newest first, WNST excluded


def test_earnings_history_for_adds_surprise(tmp_path, monkeypatch):
    monkeypatch.setattr(db, "DB_PATH", str(tmp_path / "test.db"))
    db.init_db()
    with db.get_conn() as conn:
        conn.execute(
            "INSERT INTO earnings_reports (symbol, id, period_label, report_date, "
            "revenue, earnings, eps, revenue_previous, earnings_previous, eps_previous, "
            "key_drivers, status, released_at) VALUES "
            "('MUZO', 1, 'Aug 2026', '2026-08-11T16:00:00.000Z', 120.0, 60.0, 0.01, "
            "100.0, 50.0, 0.008, '[]', 'released', '2026-08-11T16:00:00.000Z')"
        )
    rows = db.earnings_history_for("MUZO")
    assert rows[0]["revenue_surprise"] == pytest.approx(0.2)
    assert rows[0]["earnings_surprise"] == pytest.approx(0.2)
    assert rows[0]["reaction"] is None  # no surrounding price data


def test_earnings_reaction_populated_with_price_window(tmp_path, monkeypatch):
    monkeypatch.setattr(db, "DB_PATH", str(tmp_path / "test.db"))
    db.init_db()
    import datetime as _dt
    t0 = _dt.datetime(2026, 8, 11, 16, 0, tzinfo=_dt.timezone.utc)
    with db.get_conn() as conn:
        conn.execute(
            "INSERT INTO earnings_reports (symbol, id, period_label, report_date, "
            "revenue, earnings, eps, revenue_previous, earnings_previous, eps_previous, "
            "key_drivers, status, released_at) VALUES "
            "('MUZO', 1, 'Aug 2026', ?, 120.0, 60.0, 0.01, 100.0, 50.0, 0.008, '[]', 'released', ?)",
            (t0.isoformat(), t0.isoformat()),
        )
        # minute bars from t0-90min to t0+26h
        for m in range(-90, 26 * 60, 5):
            ts = (t0 + _dt.timedelta(minutes=m)).strftime("%Y-%m-%dT%H:%M:00.000Z")
            price = 100.0 * (1.05 if m >= 0 else 1.0)  # +5% step at release
            conn.execute(
                "INSERT INTO stock_prices (symbol, fetched_at, price) VALUES ('MUZO', ?, ?)",
                (ts, price),
            )
        # a few trades each side of t0 for the volume ratio
        for m in (-30, -20, 20, 30, 40):
            conn.execute(
                "INSERT INTO stock_trade_feed (id, at, symbol, trader_name, trader_type, side, "
                "quantity, price, price_impact, price_after) VALUES (?, ?, 'MUZO', 'x', 'noise', "
                "'buy', 1000, 100.0, 0.0006, 100.1)",
                (5000 + m, (t0 + _dt.timedelta(minutes=m)).isoformat()),
            )
    row = db.earnings_history_for("MUZO")[0]
    assert row["reaction"] is not None
    assert row["reaction"]["r_15m"] == pytest.approx(0.05, abs=0.001)
    assert row["reaction"]["vol_ratio_1h"] == pytest.approx(3 / 2)
    # only +26h of coverage -> r_24h present, r_72h gated off
    assert row["reaction"]["r_24h"] == pytest.approx(0.05, abs=0.001)
    assert row["reaction"]["r_72h"] is None


def _seed_earnings_release(conn, symbol, rid, t0, *, earnings, earnings_prev, step_pct, hours_after=26):
    """Seed one released report (earnings vs earnings_prev drives the
    surprise via stats.earnings_surprise) plus a minute-bar price window
    that steps step_pct at t0."""
    import datetime as _dt
    conn.execute(
        "INSERT INTO earnings_reports (symbol, id, period_label, report_date, "
        "revenue, earnings, eps, revenue_previous, earnings_previous, eps_previous, "
        "key_drivers, status, released_at) VALUES "
        "(?, ?, 'P', ?, 120.0, ?, 0.01, 100.0, ?, 0.008, '[]', 'released', ?)",
        (symbol, rid, t0.isoformat(), earnings, earnings_prev, t0.isoformat()),
    )
    for m in range(-90, hours_after * 60, 5):
        ts = (t0 + _dt.timedelta(minutes=m)).strftime("%Y-%m-%dT%H:%M:00.000Z")
        price = 100.0 * (1.0 + step_pct if m >= 0 else 1.0)
        conn.execute("INSERT INTO stock_prices (symbol, fetched_at, price) VALUES (?, ?, ?)", (symbol, ts, price))


def test_earnings_reaction_r_72h_populated_with_long_window(tmp_path, monkeypatch):
    _isolate_db(tmp_path, monkeypatch)
    import datetime as _dt
    t0 = _dt.datetime(2026, 8, 1, 16, 0, tzinfo=_dt.timezone.utc)
    with db.get_conn() as conn:
        _seed_earnings_release(conn, "MUZO", 1, t0, earnings=20.0, earnings_prev=10.0, step_pct=0.05, hours_after=74)
    rx = db.earnings_history_for("MUZO")[0]["reaction"]
    assert rx["r_24h"] == pytest.approx(0.05, abs=0.001)
    assert rx["r_72h"] == pytest.approx(0.05, abs=0.001)


def test_stock_earnings_reaction_study_aggregates_and_splits_by_sign(tmp_path, monkeypatch):
    _isolate_db(tmp_path, monkeypatch)
    import datetime as _dt
    base = _dt.datetime(2026, 8, 1, 16, 0, tzinfo=_dt.timezone.utc)
    with db.get_conn() as conn:
        # good print -> price up; bad print -> price down; another good -> up
        _seed_earnings_release(conn, "AAA", 1, base, earnings=20.0, earnings_prev=10.0, step_pct=0.05)   # +100% surprise, +5%
        _seed_earnings_release(conn, "BBB", 2, base + _dt.timedelta(days=1), earnings=5.0, earnings_prev=10.0, step_pct=-0.04)  # -50%, -4%
        _seed_earnings_release(conn, "CCC", 3, base + _dt.timedelta(days=2), earnings=12.0, earnings_prev=10.0, step_pct=0.02)  # +20%, +2%

    study = db.stock_earnings_reaction_study()
    assert study["n"] == 3
    assert study["correlations"]["r_1h"] > 0.9  # surprise and +1h return move together
    assert study["by_sign"]["negative"]["n"] == 1
    assert study["by_sign"]["negative"]["r_1h"] == pytest.approx(-0.04, abs=0.002)
    assert study["by_sign"]["positive"]["n"] == 2
    assert study["by_sign"]["positive"]["r_1h"] == pytest.approx(0.035, abs=0.002)
    assert {p["symbol"] for p in study["points"]} == {"AAA", "BBB", "CCC"}


def test_earnings_upcoming_all_ordered_by_report_date(tmp_path, monkeypatch):
    _isolate_db(tmp_path, monkeypatch)
    db.store_earnings_upcoming("WNST", {"periodLabel": "Sep 2026", "reportDate": "2026-09-04T16:00:00.000Z"}, "t")
    db.store_earnings_upcoming("AMBR", {"periodLabel": "Aug 2026", "reportDate": "2026-08-10T16:00:00.000Z"}, "t")

    rows = db.earnings_upcoming_all()

    assert [r["symbol"] for r in rows] == ["AMBR", "WNST"]


def test_stock_ai_persona_list_excludes_players_and_liquidation(tmp_path, monkeypatch):
    import db
    monkeypatch.setattr(db, "DB_PATH", str(tmp_path / "test.db"))
    db.init_db()

    def _trade(id_, trader_type, trader_name, side="buy"):
        return {
            "id": id_, "stockId": "uuid", "symbol": "VNTR", "traderName": trader_name,
            "traderType": trader_type, "side": side, "quantity": 1.0,
            "price": 10.0, "priceImpact": 0.0, "priceAfter": 10.0,
            "timestamp": f"2026-08-10T07:0{id_}:00.000Z",
        }

    db.store_stock_trades([
        _trade(1, "noise", "Retail Trader"),
        _trade(2, "noise", "Retail Trader"),
        _trade(3, "dayTrader", "Day Trader"),
        _trade(4, "player", "owner"),
        _trade(5, "liquidation", "Harrison Rubin"),
    ])

    personas = db.stock_ai_persona_list()
    assert {p["trader_type"] for p in personas} == {"noise", "dayTrader"}
    noise = next(p for p in personas if p["trader_type"] == "noise")
    assert noise["trader_name"] == "Retail Trader"
    assert noise["trade_count"] == 2


def test_stock_trader_trades_ordered_oldest_first(tmp_path, monkeypatch):
    import db
    monkeypatch.setattr(db, "DB_PATH", str(tmp_path / "test.db"))
    db.init_db()

    def _trade(id_, at):
        return {
            "id": id_, "stockId": "uuid", "symbol": "VNTR", "traderName": "Retail Trader",
            "traderType": "noise", "side": "buy", "quantity": 1.0,
            "price": 10.0, "priceImpact": 0.0, "priceAfter": 10.0, "timestamp": at,
        }

    db.store_stock_trades([
        _trade(2, "2026-08-10T07:02:00.000Z"),
        _trade(1, "2026-08-10T07:01:00.000Z"),
        _trade(3, "2026-08-10T07:03:00.000Z"),
    ])

    trades = db.stock_trader_trades("noise")
    assert [t["id"] for t in trades] == [1, 2, 3]


def test_stock_ai_persona_list_aggregates_impact_stats(tmp_path, monkeypatch):
    _isolate_db(tmp_path, monkeypatch)

    def _trade(id_, trader_type, price, price_after, impact, side="buy"):
        return {
            "id": id_, "stockId": "uuid", "symbol": "VNTR", "traderName": trader_type,
            "traderType": trader_type, "side": side, "quantity": 2.0,
            "price": price, "priceImpact": impact, "priceAfter": price_after,
            "timestamp": f"2026-08-10T07:0{id_}:00.000Z",
        }

    db.store_stock_trades([
        _trade(1, "noise", 100.0, 110.0, 0.1, side="buy"),
        _trade(2, "noise", 100.0, 90.0, None, side="sell"),
        _trade(3, "noise", 100.0, 100.0, 0.3, side="buy"),
        _trade(4, "player", 100.0, 200.0, 9.0),
        _trade(5, "liquidation", 100.0, 200.0, 9.0),
    ])

    persona = next(p for p in db.stock_ai_persona_list() if p["trader_type"] == "noise")
    assert persona["avg_price_impact"] == pytest.approx(0.2)
    # notional split by `side` (the real direction): trades 1 + 3 are buys, 2 is a sell.
    assert persona["buy_notional"] == pytest.approx(400.0)
    assert persona["sell_notional"] == pytest.approx(200.0)


def test_trade_direction_reads_side_not_the_inverted_price_gap(tmp_path, monkeypatch):
    """Regression: `side` is the real trade direction. The per-row
    price->price_after gap is a sign-inverted slippage quote (verified
    against the chained-mid series: `side` agrees 100%, the gap ~0-14% for
    AI personas). Every row here is live-feed shape -- `side` opposite to
    the price gap -- so anything still reading the gap gets it backwards."""
    _isolate_db(tmp_path, monkeypatch)

    def _persona_side_row(side, price, price_after):
        return db._persona_side({"side": side, "price": price, "price_after": price_after})

    # `side` wins whenever it is present, regardless of the price gap.
    assert _persona_side_row("buy", 100.0, 99.0) == "buy"
    assert _persona_side_row("sell", 100.0, 101.0) == "sell"
    # Only a missing/garbled `side` falls back to the (inverted) gap.
    assert _persona_side_row(None, 100.0, 101.0) == "buy"
    assert _persona_side_row("", 100.0, 99.0) == "sell"

    # End to end: order-flow direction follows `side`.
    db.store_stock_trades([
        {"id": 1, "stockId": "u", "symbol": "AAA", "traderName": "P", "traderType": "player",
         "side": "buy", "quantity": 10.0, "price": 100.0, "priceImpact": 0.0, "priceAfter": 90.0,
         "timestamp": "2026-08-10T07:00:00.000Z"},
    ])
    flow = db.stock_player_order_flow()
    assert flow["overall"]["buy_count"] == 1
    assert flow["overall"]["sell_count"] == 0


def test_stock_trade_feed_earliest_at(tmp_path, monkeypatch):
    import db
    monkeypatch.setattr(db, "DB_PATH", str(tmp_path / "test.db"))
    db.init_db()

    assert db.stock_trade_feed_earliest_at() is None

    db.store_stock_trades([{
        "id": 1, "stockId": "uuid", "symbol": "VNTR", "traderName": "Retail Trader",
        "traderType": "noise", "side": "buy", "quantity": 1.0,
        "price": 10.0, "priceImpact": 0.0, "priceAfter": 10.0,
        "timestamp": "2026-08-10T07:01:00.000Z",
    }, {
        "id": 2, "stockId": "uuid", "symbol": "VNTR", "traderName": "Retail Trader",
        "traderType": "noise", "side": "buy", "quantity": 1.0,
        "price": 10.0, "priceImpact": 0.0, "priceAfter": 10.0,
        "timestamp": "2026-08-10T06:00:00.000Z",
    }])

    assert db.stock_trade_feed_earliest_at() == "2026-08-10T06:00:00.000Z"


def test_stock_poll_quality_reports_gaps_duplicates_and_readiness(tmp_path, monkeypatch):
    _isolate_db(tmp_path, monkeypatch)
    db.record_stock_poll("trades", "2026-08-10T00:00:00Z", True, 100, 100, 1, 100, False, False, None)
    db.record_stock_poll("trades", "2026-08-10T00:00:05Z", True, 100, 0, 101, 200, True, True, None)

    quality = db.stock_poll_quality("trades", now="2026-08-10T00:00:10Z")

    assert quality["observed_sweeps"] == 2
    assert quality["duplicate_count"] == 100
    assert quality["gap_warning"] is True
    assert quality["truncation_warning"] is True
    assert quality["readiness"] == "insufficient"
    assert quality["confidence_label"] == "insufficient"


def test_gem_weekday_uses_one_close_to_close_return_per_day():
    from datetime import datetime, timezone

    def row(day, minute, price):
        return {
            "at": datetime(2026, 8, day, 12, minute, tzinfo=timezone.utc),
            "current_price": price,
        }

    weekday, observations, ready = db._gem_structure_weekday([
        row(10, 0, 100), row(11, 0, 110), row(11, 5, 120), row(12, 0, 108), row(13, 0, 109),
    ])

    assert observations == 3
    assert sum(item["observations"] for item in weekday) == 3
    assert ready is False


def test_stock_correlation_marks_hourly_gaps_in_metadata(tmp_path, monkeypatch):
    _isolate_db(tmp_path, monkeypatch)
    start = datetime.now(timezone.utc).replace(microsecond=0) - timedelta(days=5)
    timestamps = [(start + timedelta(hours=offset)).isoformat().replace("+00:00", "Z") for offset in (0, 1, 4, 5)]
    for index, at in enumerate(timestamps):
        for symbol, price in (("AAA", 100 + index), ("BBB", 200 + index)):
            db.store_stock_price(symbol, at, {"symbol": symbol, "sector": "test", "price": price})

    result = db.stock_returns_correlation()

    assert result["metadata"]["interval"] == "1h"
    assert result["metadata"]["missing_intervals"] == 2
    assert "missing fixed bars" in result["metadata"]["warnings"]


def test_stock_correlation_metadata_counts_only_usable_returns(tmp_path, monkeypatch):
    from datetime import datetime, timedelta, timezone

    _isolate_db(tmp_path, monkeypatch)
    start = datetime.now(timezone.utc).replace(microsecond=0) - timedelta(days=5)
    for index in range(20):
        at = (start + timedelta(hours=index * 2)).isoformat().replace("+00:00", "Z")
        for symbol, price in (("AAA", 100 + index), ("BBB", 200 + index)):
            db.store_stock_price(symbol, at, {"symbol": symbol, "sector": "test", "price": price})

    result = db.stock_returns_correlation()

    assert result["matrix"][0][1] is None
    assert result["metadata"]["sample_count"] == 0
    assert result["metadata"]["readiness"] == "insufficient"
    assert result["metadata"]["confidence_label"] == "insufficient"


def test_stock_correlation_does_not_publish_pairs_before_return_gate(tmp_path, monkeypatch):
    _isolate_db(tmp_path, monkeypatch)
    start = datetime.now(timezone.utc).replace(microsecond=0) - timedelta(days=5)
    timestamps = [(start + timedelta(hours=index)).isoformat().replace("+00:00", "Z") for index in range(3)]
    prices = [(100, 200), (110, 220), (100, 200)]
    for index, at in enumerate(timestamps):
        for symbol, price in (("AAA", prices[index][0]), ("BBB", prices[index][1])):
            db.store_stock_price(symbol, at, {"symbol": symbol, "sector": "test", "price": price})

    result = db.stock_returns_correlation()

    assert result["metadata"]["sample_count"] == 2
    assert result["metadata"]["readiness"] == "insufficient"
    # Diagonal (a ticker trivially correlates 1.0 with itself) is reported
    # regardless of data sufficiency; only the below-gate off-diagonal
    # pair is withheld.
    assert result["matrix"] == [[1.0, None], [None, 1.0]]


def test_stock_correlation_metadata_reports_fixed_bar_window(tmp_path, monkeypatch):
    _isolate_db(tmp_path, monkeypatch)
    start = datetime.now(timezone.utc).replace(microsecond=0) - timedelta(days=5)
    timestamps = [(start + timedelta(hours=index)).isoformat().replace("+00:00", "Z") for index in range(3)]
    for index, at in enumerate(timestamps):
        for symbol, price in (("AAA", 100 + index), ("BBB", 200 + index)):
            db.store_stock_price(symbol, at, {"symbol": symbol, "sector": "test", "price": price})

    metadata = db.stock_returns_correlation()["metadata"]

    assert metadata["as_of"] == timestamps[-1]
    assert metadata["window_start"] == timestamps[0]
    assert metadata["window_end"] == timestamps[-1]
    assert metadata["elapsed_span_seconds"] == 7200


def test_stock_correlation_does_not_load_each_symbol_history_individually(tmp_path, monkeypatch):
    _isolate_db(tmp_path, monkeypatch)
    start = datetime.now(timezone.utc) - timedelta(days=5)
    for index in range(21):
        at = (start + timedelta(hours=index)).isoformat().replace("+00:00", "Z")
        for symbol, price in (("AAA", 100 + index), ("BBB", 200 + index)):
            db.store_stock_price(symbol, at, {"symbol": symbol, "sector": "test", "price": price})

    def fail_if_called(_symbol):
        raise AssertionError("correlation must bulk-load histories")

    from contextlib import contextmanager

    statements = []
    original_get_conn = db.get_conn

    @contextmanager
    def traced_get_conn():
        with original_get_conn() as conn:
            conn.set_trace_callback(statements.append)
            yield conn
            conn.set_trace_callback(None)

    monkeypatch.setattr(db, "get_conn", traced_get_conn)
    monkeypatch.setattr(db, "stock_price_history_for", fail_if_called)

    result = db.stock_returns_correlation()

    assert result["metadata"]["sample_count"] == 20
    assert sum("FROM stock_price_history" in statement for statement in statements) == 1


def test_stock_structure_bulk_loads_shared_history_once(tmp_path, monkeypatch):
    _isolate_db(tmp_path, monkeypatch)
    now = datetime.now(timezone.utc)
    for index in range(21):
        at = (now - timedelta(hours=20 - index)).isoformat().replace("+00:00", "Z")
        for symbol, price in (("AAA", 100 + index), ("BBB", 200 + index)):
            db.store_stock_price(symbol, at, {"symbol": symbol, "sector": "test", "price": price})

    def fail_if_called(_symbol):
        raise AssertionError("structure analysis must bulk-load histories")

    from contextlib import contextmanager

    statements = []
    original_get_conn = db.get_conn

    @contextmanager
    def traced_get_conn():
        with original_get_conn() as conn:
            conn.set_trace_callback(statements.append)
            yield conn
            conn.set_trace_callback(None)

    monkeypatch.setattr(db, "get_conn", traced_get_conn)
    monkeypatch.setattr(db, "stock_price_history_for", fail_if_called)

    result = db.stock_structure()

    assert set(result) == {"correlation", "volatility", "trend", "reversion", "anomalies"}
    assert sum("FROM stock_price_history" in statement for statement in statements) == 1


def _seed_hourly_prices(monkeypatch, symbol, prices):
    # Anchored to now (30 days back, outside the 7-day "recent" partition):
    # _stock_analysis_context() only reads STOCK_ANALYSIS_LOOKBACK_DAYS.
    t0 = _days_ago(30)
    with db.get_conn() as conn:
        conn.executemany(
            "INSERT INTO stock_prices (symbol, fetched_at, price, sector) VALUES (?, ?, ?, 'test')",
            [(symbol, (t0 + timedelta(hours=i)).isoformat().replace("+00:00", "") + "Z", p) for i, p in enumerate(prices)],
        )


def test_stock_reversion_regime_flags_mean_reverting_from_hourly_autocorr(tmp_path, monkeypatch):
    _isolate_db(tmp_path, monkeypatch)
    # A price that alternates every hour -> returns flip sign every step ->
    # lag-1 autocorrelation of returns is strongly negative.
    osc = [100.0 if i % 2 == 0 else 103.0 for i in range(150)]
    _seed_hourly_prices(monkeypatch, "OSC", osc)

    rows = {r["symbol"]: r for r in db.stock_reversion_regime()}
    assert rows["OSC"]["regime"] == "mean_reverting"
    assert rows["OSC"]["autocorr_hourly"] < -0.10
    assert rows["OSC"]["n"] >= db.REVERSION_MIN_HOURS
    assert rows["OSC"]["metadata"]["readiness"] == "ready"


def test_stock_reversion_regime_insufficient_history(tmp_path, monkeypatch):
    _isolate_db(tmp_path, monkeypatch)
    _seed_hourly_prices(monkeypatch, "THIN", [100.0 + i for i in range(30)])

    row = next(r for r in db.stock_reversion_regime() if r["symbol"] == "THIN")
    assert row["autocorr_hourly"] is None
    assert row["regime"] is None
    assert row["metadata"]["readiness"] == "insufficient"


def test_stock_quote_health_classifies_and_sorts_by_effective_spread(tmp_path, monkeypatch):
    _isolate_db(tmp_path, monkeypatch)
    at = "2026-09-08T00:00:00Z"
    # eff_spread = (ask - bid) / price
    db.store_stock_price("u-tight", at, {"symbol": "TIGHT", "sector": "s", "price": 100.0, "bid": 99.9, "ask": 100.1})   # 0.2%  -> ok
    db.store_stock_price("u-wide", at, {"symbol": "WIDE", "sector": "s", "price": 100.0, "bid": 96.0, "ask": 104.0})     # 8%    -> wide
    db.store_stock_price("u-broke", at, {"symbol": "BROKE", "sector": "s", "price": 100.0, "bid": 40.0, "ask": 140.0})   # 100%  -> untradeable
    db.store_stock_price("u-noquote", at, {"symbol": "NOQUOTE", "sector": "s", "price": 100.0})                          # no bid/ask -> flag None

    rows = {r["symbol"]: r for r in db.stock_quote_health()}
    assert rows["TIGHT"]["flag"] == "ok"
    assert rows["WIDE"]["flag"] == "wide" and rows["WIDE"]["eff_spread"] == pytest.approx(0.08)
    assert rows["BROKE"]["flag"] == "untradeable"
    assert rows["NOQUOTE"]["flag"] is None and rows["NOQUOTE"]["eff_spread"] is None

    order = [r["symbol"] for r in db.stock_quote_health()]
    assert order == ["BROKE", "WIDE", "TIGHT", "NOQUOTE"]  # worst-first, un-quoted last


def _situation_helpers(monkeypatch, *, up, down, mc_change_pct, turbulent, imbalance, quote_flag=None):
    """Monkeypatch the five helpers stock_market_situation() composes so the
    verdict rules can be tested in isolation."""
    symbols = sorted(db.STOCK_INDEX_SYMBOLS)   # breadth counts index stocks only
    heatmap = (
        [{"ticker": t, "pct_change_30d": 5.0, "pct_change_7d": 1.0} for t in symbols[:up]]
        + [{"ticker": t, "pct_change_30d": -5.0, "pct_change_7d": -1.0} for t in symbols[up:up + down]]
    )
    monkeypatch.setattr(db, "stock_market_heatmap", lambda: heatmap)
    monkeypatch.setattr(db, "stock_volatility_regime", lambda: [{"regime": "turbulent"}] * turbulent + [{"regime": "calm"}] * 5)
    monkeypatch.setattr(db, "stock_quote_health", lambda: ([{"symbol": "GLSS", "flag": quote_flag}] if quote_flag else []))
    monkeypatch.setattr(db, "stock_short_interest", lambda: {"overall": {"open_count": 40, "close_count": 40, "event_imbalance": imbalance}})
    base = 1_000_000.0
    monkeypatch.setattr(db, "stock_index_history", lambda: [
        {"fetched_at": "2026-08-09T00:00:00Z", "total_market_cap": base},
        {"fetched_at": "2026-09-08T00:00:00Z", "total_market_cap": base * (1 + mc_change_pct / 100)},
    ])
    monkeypatch.setattr(db, "latest_stock_prices", lambda: [
        {"symbol": "DMND", "price": 100.0, "market_cap": 600.0},
        {"symbol": "GEMX", "price": 100.0, "market_cap": 300.0},
        {"symbol": "AMBR", "price": 100.0, "market_cap": 90.0},
        {"symbol": "DUST", "price": 1.0, "market_cap": 10.0},
    ])


def test_stock_market_situation_verdict_bullish(tmp_path, monkeypatch):
    _isolate_db(tmp_path, monkeypatch)
    _situation_helpers(monkeypatch, up=15, down=6, mc_change_pct=10.0, turbulent=0, imbalance=0.0)
    s = db.stock_market_situation()
    assert set(s) == {"breadth", "volatility", "quote_alerts", "short_interest", "market_cap", "concentration", "verdict"}
    assert s["verdict"]["stance"] == "Bullish"  # breadth + cap + calm vol = score 3
    assert s["breadth"]["advancers_30d"] == 15 and s["breadth"]["decliners_30d"] == 6
    assert s["market_cap"]["change_30d_pct"] == pytest.approx(10.0)
    assert s["concentration"]["top3_symbols"] == ["DMND", "GEMX", "AMBR"]


def test_stock_market_situation_verdict_bearish_with_watch_flags(tmp_path, monkeypatch):
    _isolate_db(tmp_path, monkeypatch)
    _situation_helpers(monkeypatch, up=6, down=15, mc_change_pct=-8.0, turbulent=4, imbalance=-0.3, quote_flag="untradeable")
    s = db.stock_market_situation()
    assert s["verdict"]["stance"] == "Bearish"  # breadth + cap + turbulent + net-opening = score -4
    assert s["quote_alerts"] == {"count": 1, "symbols": ["GLSS"]}
    assert "Watch:" in s["verdict"]["rationale"]
    assert "top 3 names" in s["verdict"]["rationale"]  # 990/1000 = 99% concentration


def test_stock_correlation_bounds_bulk_history_per_symbol(tmp_path, monkeypatch):
    _isolate_db(tmp_path, monkeypatch)
    now = datetime.now(timezone.utc)
    start = now - timedelta(days=170)
    symbols = ("AAA", "BBB")
    with db.get_conn() as conn:
        conn.executemany(
            "INSERT INTO stock_prices (symbol, fetched_at, price, sector) VALUES (?, ?, ?, ?)",
            [(symbol, now.isoformat().replace("+00:00", "Z"), 100.0, "test") for symbol in symbols],
        )
        conn.executemany(
            "INSERT INTO stock_price_history (symbol, timestamp, price) VALUES (?, ?, ?)",
            [
                (symbol, (start + timedelta(minutes=30 * index)).isoformat().replace("+00:00", "Z"), 100.0 + index)
                for symbol in symbols for index in range(5_001)
            ],
        )

    result = db.stock_returns_correlation()

    assert result["metadata"]["sample_count"] <= 3_999


def test_stock_correlation_keeps_adjacent_bars_at_sampling_boundary(tmp_path, monkeypatch):
    _isolate_db(tmp_path, monkeypatch)
    now = datetime.now(timezone.utc)
    start = now - timedelta(days=170)
    symbols = ("AAA", "BBB")
    with db.get_conn() as conn:
        conn.executemany(
            "INSERT INTO stock_prices (symbol, fetched_at, price, sector) VALUES (?, ?, ?, ?)",
            [(symbol, now.isoformat().replace("+00:00", "Z"), 100.0, "test") for symbol in symbols],
        )
        conn.executemany(
            "INSERT INTO stock_price_history (symbol, timestamp, price) VALUES (?, ?, ?)",
            [
                (symbol, (start + timedelta(hours=index)).isoformat().replace("+00:00", "Z"), 100.0 + index)
                for symbol in symbols for index in range(2_001)
            ],
        )

    result = db.stock_returns_correlation()

    assert result["metadata"]["sample_count"] == 2_000


def test_stock_correlation_ignores_history_before_lookback(tmp_path, monkeypatch):
    _isolate_db(tmp_path, monkeypatch)
    now = datetime.now(timezone.utc)
    start = now - timedelta(days=db.STOCK_ANALYSIS_LOOKBACK_DAYS + 1)
    symbols = ("AAA", "BBB")
    with db.get_conn() as conn:
        conn.executemany(
            "INSERT INTO stock_prices (symbol, fetched_at, price, sector) VALUES (?, ?, ?, ?)",
            [(symbol, now.isoformat().replace("+00:00", "Z"), 100.0, "test") for symbol in symbols],
        )
        conn.executemany(
            "INSERT INTO stock_price_history (symbol, timestamp, price) VALUES (?, ?, ?)",
            [
                (symbol, (start + timedelta(hours=index)).isoformat().replace("+00:00", "Z"), 100.0 + index)
                for symbol in symbols for index in range(21)
            ],
        )

    result = db.stock_returns_correlation()

    assert result["metadata"]["sample_count"] == 0


def test_stock_correlation_prefers_current_rows_at_equal_timestamps(tmp_path, monkeypatch):
    _isolate_db(tmp_path, monkeypatch)
    start = datetime.now(timezone.utc) - timedelta(days=5)
    timestamps = [
        (start + timedelta(hours=index)).isoformat().replace("+00:00", "Z")
        for index in range(21)
    ]
    with db.get_conn() as conn:
        conn.executemany(
            "INSERT INTO stock_prices (symbol, fetched_at, price, sector) VALUES (?, ?, ?, ?)",
            [
                (symbol, timestamp, price, "test")
                for index, timestamp in enumerate(timestamps)
                for symbol, price in (("AAA", 300 + index * index), ("BBB", 500 - index * index))
            ],
        )
        conn.executemany(
            "INSERT INTO stock_price_history (symbol, timestamp, price) VALUES (?, ?, ?)",
            [
                (symbol, timestamp, price)
                for index, timestamp in enumerate(timestamps)
                for symbol, price in (("AAA", 100 + index), ("BBB", 200 + index))
            ],
        )

    result = db.stock_returns_correlation()

    assert result["matrix"][0][1] < 0


def _seed_two_symbol_hourly(days=33):
    base = datetime.now(timezone.utc).replace(microsecond=0) - timedelta(days=days)
    hours = 24 * days
    rows = []
    for h in range(hours):
        ts = (base + timedelta(hours=h)).isoformat().replace("+00:00", "Z")
        # Calm ramp for most of the window, a shared volatility spike in the
        # final ~2 days (every other hour jumps) -> some late buckets turbulent
        # for BOTH symbols, so the turbulent-regime intersection is non-empty.
        spike = 1.0 if h > hours - 48 and h % 2 else 0.0
        muzo = 100 + h * 0.02 + 6.0 * spike
        slvr = 50 + h * 0.01 + 3.0 * spike
        rows.append(("MUZO", ts, muzo, "media"))
        rows.append(("SLVR", ts, slvr, "metals"))
    with db.get_conn() as conn:
        conn.executemany(
            "INSERT INTO stock_prices (symbol, fetched_at, price, sector) VALUES (?, ?, ?, ?)",
            rows,
        )


def test_stock_correlation_regime_is_subset_of_all(tmp_path, monkeypatch):
    _isolate_db(tmp_path, monkeypatch)
    _seed_two_symbol_hourly()

    all_c = db.stock_returns_correlation()
    calm = db.stock_returns_correlation(regime="calm")
    turb = db.stock_returns_correlation(regime="turbulent")

    # (a) regime echoed in metadata
    assert all_c["metadata"].get("regime") is None
    assert calm["metadata"]["regime"] == "calm"
    assert turb["metadata"]["regime"] == "turbulent"
    # (b) same symbol set / matrix shape
    assert turb["symbols"] == all_c["symbols"]
    assert calm["symbols"] == all_c["symbols"]
    assert len(turb["matrix"]) == len(all_c["matrix"])
    # (d) a regime-restricted series never has more observations than all-hours,
    # and the turbulent slice must be STRICTLY smaller -- the test fails if the
    # regime `continue` skip is removed. This seed spikes only the last ~2 days.
    all_n = all_c["metadata"]["sample_count"]
    calm_n = calm["metadata"]["sample_count"]
    turb_n = turb["metadata"]["sample_count"]
    assert calm_n <= all_n
    assert 0 < turb_n < all_n // 2
    assert turb_n < calm_n


def test_stock_correlation_ignores_bad_regime(tmp_path, monkeypatch):
    _isolate_db(tmp_path, monkeypatch)
    _seed_two_symbol_hourly()

    bad = db.stock_returns_correlation(regime="nonsense")
    baseline = db.stock_returns_correlation()

    # (c) bad value is a no-op, not a crash: identical to the no-regime call
    assert bad["metadata"]["regime"] is None
    assert bad["matrix"] == baseline["matrix"]
    assert bad["metadata"]["sample_count"] == baseline["metadata"]["sample_count"]


def test_stock_correlation_regime_preserves_days_behaviour(tmp_path, monkeypatch):
    _isolate_db(tmp_path, monkeypatch)
    _seed_two_symbol_hourly()

    # days= narrowing must be byte-for-byte unchanged when regime is unset.
    assert (
        db.stock_returns_correlation(days=7)["matrix"]
        == db.stock_returns_correlation(days=7, regime=None)["matrix"]
    )


def test_stock_trend_metadata_reports_non_empty_fixed_bar_window(tmp_path, monkeypatch):
    from datetime import datetime, timedelta, timezone

    _isolate_db(tmp_path, monkeypatch)
    start = datetime.now(timezone.utc).replace(hour=0, minute=0, second=0, microsecond=0) - timedelta(days=19)
    for index in range(20):
        at = (start + timedelta(days=index)).isoformat().replace("+00:00", "Z")
        db.store_stock_price(
            f"uuid-trend-{index}", at,
            {"symbol": "TREND", "sector": "test", "price": 100 + (index % 2) * 10},
        )

    metadata = db.stock_trend_classification()[0]["metadata"]

    expected_start = start.isoformat().replace("+00:00", "Z")
    expected_end = (start + timedelta(days=19)).isoformat().replace("+00:00", "Z")
    assert metadata["window_start"] == expected_start
    assert metadata["window_end"] == expected_end
    assert metadata["as_of"] == metadata["window_end"]
    assert metadata["elapsed_span_seconds"] == 19 * 24 * 3600


def test_stock_anomaly_metadata_reports_non_empty_fixed_bar_window(tmp_path, monkeypatch):
    from datetime import datetime, timedelta, timezone

    _isolate_db(tmp_path, monkeypatch)
    # Relative to now, not a fixed date: _stock_analysis_context() only reads
    # the last STOCK_ANALYSIS_LOOKBACK_DAYS, so a hardcoded April 2026 window
    # aged out of it in October 2026 and silently emptied the history.
    start = datetime.now(timezone.utc).replace(hour=0, minute=0, second=0, microsecond=0) - timedelta(days=11)
    for index in range(12):
        at = (start + timedelta(days=index)).isoformat().replace("+00:00", "Z")
        db.store_stock_price(
            f"uuid-anomaly-{index}", at,
            {"symbol": "ANOMALY", "sector": "test", "price": 100 + index},
        )

    metadata = db.stock_price_anomalies()[0]["metadata"]

    assert metadata["window_start"] == start.isoformat().replace("+00:00", "Z")
    assert metadata["window_end"] == (start + timedelta(days=11)).isoformat().replace("+00:00", "Z")
    assert metadata["as_of"] == metadata["window_end"]
    assert metadata["elapsed_span_seconds"] == 11 * 24 * 3600


def test_stock_volatility_requires_twenty_independent_returns_for_regime(tmp_path, monkeypatch):
    from datetime import datetime, timedelta, timezone

    _isolate_db(tmp_path, monkeypatch)
    start = _days_ago(30)  # inside _stock_analysis_context()'s lookback
    bars = [(-28, 100.0), (-27, 101.0), (-26, 99.0), (-2, 100.0), (-1, 110.0), (0, 90.0)]
    for index, (hours_ago, price) in enumerate(bars):
        at = (start + timedelta(hours=hours_ago)).isoformat().replace("+00:00", "Z")
        db.store_stock_price(f"uuid-vol-{index}", at, {"symbol": "VOL", "sector": "test", "price": price})

    row = db.stock_volatility_regime()[0]

    assert row["regime"] is None
    assert row["metadata"]["recent"]["sample_count"] == 2
    assert row["metadata"]["recent"]["readiness"] == "insufficient"


def test_stock_price_anomaly_history_returns_sparse_anomalous_days(tmp_path, monkeypatch):
    from datetime import date, timedelta

    _isolate_db(tmp_path, monkeypatch)
    anchor = date.today() - timedelta(days=100)
    prices = [100.0 + (0.01 if i % 2 == 0 else -0.01) for i in range(30)] + [130.0]
    for i, price in enumerate(prices):
        db.store_stock_price(
            f"uuid-history-anomaly-{i}",
            f"{anchor + timedelta(days=i):%Y-%m-%d}T00:00:00.000Z",
            {"symbol": "HIST", "sector": "test", "price": price},
        )

    rows = db.stock_price_anomaly_history_for("HIST")

    assert len(rows) == 1
    assert rows[0]["date"] == f"{anchor + timedelta(days=30):%Y-%m-%d}"
    assert rows[0]["is_anomaly"] is True
    assert rows[0]["latest_return"] == pytest.approx(0.3, abs=1e-3)


def test_stock_price_anomaly_history_dates_return_after_calendar_gap(tmp_path, monkeypatch):
    from datetime import date, timedelta

    _isolate_db(tmp_path, monkeypatch)
    anchor = date.today() - timedelta(days=100)
    prices = [100.0 + (0.01 if i % 2 == 0 else -0.01) for i in range(30)]
    for i, price in enumerate(prices):
        db.store_stock_price(
            f"uuid-gap-anomaly-{i}",
            f"{anchor + timedelta(days=i):%Y-%m-%d}T00:00:00.000Z",
            {"symbol": "GAP", "sector": "test", "price": price},
        )
    db.store_stock_price(
        "uuid-gap-normal",
        f"{anchor + timedelta(days=31):%Y-%m-%d}T00:00:00.000Z",
        {"symbol": "GAP", "sector": "test", "price": 100.0},
    )
    db.store_stock_price(
        "uuid-gap-event",
        f"{anchor + timedelta(days=32):%Y-%m-%d}T00:00:00.000Z",
        {"symbol": "GAP", "sector": "test", "price": 130.0},
    )

    rows = db.stock_price_anomaly_history_for("GAP")

    assert len(rows) == 1
    assert rows[0]["date"] == f"{anchor + timedelta(days=32):%Y-%m-%d}"
    assert rows[0]["latest_return"] == pytest.approx(0.3, abs=1e-3)


def test_stock_price_anomaly_history_omits_days_without_minimum_baseline(tmp_path, monkeypatch):
    from datetime import date, timedelta

    _isolate_db(tmp_path, monkeypatch)
    anchor = date.today() - timedelta(days=100)
    for i, price in enumerate([100.0, 101.0, 102.0, 130.0]):
        db.store_stock_price(
            f"uuid-short-anomaly-{i}",
            f"{anchor + timedelta(days=i):%Y-%m-%d}T00:00:00.000Z",
            {"symbol": "SHORT", "sector": "test", "price": price},
        )

    assert db.stock_price_anomaly_history_for("SHORT") == []


def test_gem_event_history_emits_threshold_crossings_in_timestamp_order(tmp_path, monkeypatch):
    _isolate_db(tmp_path, monkeypatch)
    db.store_gem_price("Diamond", "2026-08-01T00:00:00Z", {
        "condition": "Worn", "premiumPercent": 10.0,
        "effectiveSellPrice": 100.0, "reserveCash": 100.0, "reserveGems": 10.0,
    })
    db.store_gem_price("Diamond", "2026-08-01T00:01:00Z", {
        "condition": "Pristine", "premiumPercent": 15.0,
        "effectiveSellPrice": 110.0, "reserveCash": 85.0, "reserveGems": 11.5,
    })
    db.store_gem_price("Diamond", "2026-08-01T00:02:00Z", {
        "condition": "Pristine", "premiumPercent": 19.0,
        "effectiveSellPrice": 118.0, "reserveCash": 90.0, "reserveGems": 12.0,
    })

    assert db.gem_event_history_for("Diamond") == [
        {"kind": "condition", "fetched_at": "2026-08-01T00:01:00Z", "from": "Worn", "to": "Pristine"},
        {"kind": "gem-premium", "fetched_at": "2026-08-01T00:01:00Z", "from": 10.0, "to": 15.0},
        {"kind": "gem-exit-cost", "fetched_at": "2026-08-01T00:01:00Z", "from": 100.0, "to": 110.0},
        {"kind": "gem-reserve", "fetched_at": "2026-08-01T00:01:00Z", "field": "reserve_cash", "from": 100.0, "to": 85.0},
        {"kind": "gem-reserve", "fetched_at": "2026-08-01T00:01:00Z", "field": "reserve_gems", "from": 10.0, "to": 11.5},
    ]


def test_gem_event_history_skips_null_and_zero_comparisons(tmp_path, monkeypatch):
    _isolate_db(tmp_path, monkeypatch)
    db.store_gem_price("Ruby", "2026-08-01T00:00:00Z", {
        "condition": None, "premiumPercent": None,
        "effectiveSellPrice": 0.0, "reserveCash": 0.0, "reserveGems": 0.0,
    })
    db.store_gem_price("Ruby", "2026-08-01T00:01:00Z", {
        "condition": "Worn", "premiumPercent": 20.0,
        "effectiveSellPrice": 100.0, "reserveCash": 100.0, "reserveGems": 10.0,
    })
    db.store_gem_price("Ruby", "2026-08-01T00:02:00Z", {
        "condition": None, "premiumPercent": None,
        "effectiveSellPrice": None, "reserveCash": None, "reserveGems": None,
    })

    assert db.gem_event_history_for("Ruby") == [
        {"kind": "condition", "fetched_at": "2026-08-01T00:01:00Z", "from": "Unknown", "to": "Worn"},
        {"kind": "condition", "fetched_at": "2026-08-01T00:02:00Z", "from": "Worn", "to": "Unknown"},
    ]


def test_get_user_settings_defaults_when_unset(tmp_path, monkeypatch):
    _isolate_db(tmp_path, monkeypatch)

    settings = db.get_user_settings("player-1")
    assert settings == {
        "default_mode": None, "default_chart_timeframe": None, "show_event_markers": None,
        "enabled_chart_timeframes": ["1H", "6H", "12H", "1D", "7D", "30D", "ALL"],
    }


def test_update_user_settings_creates_row(tmp_path, monkeypatch):
    _isolate_db(tmp_path, monkeypatch)

    db.update_user_settings("player-1", "2026-08-17T10:00:00.000Z", default_mode="stocks")
    settings = db.get_user_settings("player-1")
    assert settings == {
        "default_mode": "stocks", "default_chart_timeframe": None, "show_event_markers": None,
        "enabled_chart_timeframes": ["1H", "6H", "12H", "1D", "7D", "30D", "ALL"],
    }


def test_update_user_settings_partial_update_preserves_other_field(tmp_path, monkeypatch):
    _isolate_db(tmp_path, monkeypatch)

    db.update_user_settings("player-1", "2026-08-17T10:00:00.000Z", default_mode="stocks")
    db.update_user_settings("player-1", "2026-08-17T11:00:00.000Z", default_chart_timeframe="7D")

    settings = db.get_user_settings("player-1")
    assert settings == {
        "default_mode": "stocks", "default_chart_timeframe": "7D", "show_event_markers": None,
        "enabled_chart_timeframes": ["1H", "6H", "12H", "1D", "7D", "30D", "ALL"],
    }


def test_update_user_settings_overwrites_existing_field(tmp_path, monkeypatch):
    _isolate_db(tmp_path, monkeypatch)

    db.update_user_settings("player-1", "2026-08-17T10:00:00.000Z", default_mode="stocks")
    db.update_user_settings("player-1", "2026-08-17T11:00:00.000Z", default_mode="gems")

    assert db.get_user_settings("player-1")["default_mode"] == "gems"


def test_update_user_settings_is_scoped_per_player(tmp_path, monkeypatch):
    _isolate_db(tmp_path, monkeypatch)

    db.update_user_settings("player-1", "2026-08-17T10:00:00.000Z", default_mode="stocks")
    assert db.get_user_settings("player-2") == {
        "default_mode": None, "default_chart_timeframe": None, "show_event_markers": None,
        "enabled_chart_timeframes": ["1H", "6H", "12H", "1D", "7D", "30D", "ALL"],
    }


def test_update_user_settings_show_event_markers_roundtrips_as_bool(tmp_path, monkeypatch):
    _isolate_db(tmp_path, monkeypatch)

    db.update_user_settings("player-1", "2026-08-17T10:00:00.000Z", show_event_markers=True)
    assert db.get_user_settings("player-1")["show_event_markers"] is True

    # False is a real value to persist, not "leave unchanged" -- must not
    # be swallowed by the COALESCE-against-NULL upsert.
    db.update_user_settings("player-1", "2026-08-17T11:00:00.000Z", show_event_markers=False)
    assert db.get_user_settings("player-1")["show_event_markers"] is False

    # An unrelated partial update (None for this field) leaves it alone.
    db.update_user_settings("player-1", "2026-08-17T12:00:00.000Z", default_mode="gems")
    assert db.get_user_settings("player-1")["show_event_markers"] is False


def test_get_user_settings_returns_default_enabled_timeframes_when_unset(tmp_path, monkeypatch):
    _isolate_db(tmp_path, monkeypatch)

    # No row at all.
    assert db.get_user_settings("player-1")["enabled_chart_timeframes"] == [
        "1H", "6H", "12H", "1D", "7D", "30D", "ALL"
    ]
    # A row exists, but the column was never written.
    db.update_user_settings("player-1", "2026-09-06T10:00:00.000Z", default_mode="stocks")
    assert db.get_user_settings("player-1")["enabled_chart_timeframes"] == [
        "1H", "6H", "12H", "1D", "7D", "30D", "ALL"
    ]


def test_update_user_settings_enabled_chart_timeframes_roundtrips(tmp_path, monkeypatch):
    _isolate_db(tmp_path, monkeypatch)

    db.update_user_settings(
        "player-1", "2026-09-06T10:00:00.000Z", enabled_chart_timeframes=["30MIN", "7D", "1Y"]
    )
    assert db.get_user_settings("player-1")["enabled_chart_timeframes"] == ["30MIN", "7D", "1Y"]


def test_update_user_settings_partial_update_preserves_enabled_chart_timeframes(tmp_path, monkeypatch):
    _isolate_db(tmp_path, monkeypatch)

    db.update_user_settings("player-1", "2026-09-06T10:00:00.000Z", enabled_chart_timeframes=["7D", "3M"])
    db.update_user_settings("player-1", "2026-09-06T11:00:00.000Z", default_mode="gems")

    settings = db.get_user_settings("player-1")
    assert settings["default_mode"] == "gems"
    assert settings["enabled_chart_timeframes"] == ["7D", "3M"]


def test_get_user_settings_falls_back_on_corrupt_enabled_chart_timeframes(tmp_path, monkeypatch):
    """A corrupt row must not 500 the settings page."""
    _isolate_db(tmp_path, monkeypatch)

    db.update_user_settings("player-1", "2026-09-06T10:00:00.000Z", default_mode="stocks")
    for stored in ("not json at all", '{"not": "a list"}', "[]"):
        with db.get_conn() as conn:
            conn.execute(
                "UPDATE user_settings SET enabled_chart_timeframes = ? WHERE playfab_id = ?",
                (stored, "player-1"),
            )
        assert db.get_user_settings("player-1")["enabled_chart_timeframes"] == [
            "1H", "6H", "12H", "1D", "7D", "30D", "ALL"
        ]


def test_stock_poll_coverage_buckets_by_day_and_feed(tmp_path, monkeypatch):
    monkeypatch.setattr(db, "DB_PATH", str(tmp_path / "test.db"))
    db.init_db()
    d25, d26 = (f"{_days_ago(n):%Y-%m-%d}" for n in (30, 29))  # within days=365
    with db.get_conn() as conn:
        rows = [
            ("trades", f"{d25}T00:00:00.000Z", 1, 0, 0),
            ("trades", f"{d25}T01:00:00.000Z", 1, 1, 0),
            ("trades", f"{d26}T00:00:00.000Z", 1, 1, 0),
            ("prices", f"{d25}T00:00:00.000Z", 1, 0, 0),
        ]
        conn.executemany(
            "INSERT INTO stock_poll_runs (feed, fetched_at, success, id_gap, truncated) "
            "VALUES (?, ?, ?, ?, ?)", rows,
        )
    cov = db.stock_poll_coverage(days=365)
    trades_by_day = {r["day"]: r for r in cov["trades"]}
    assert trades_by_day[d25]["runs"] == 2
    assert trades_by_day[d25]["ok"] == 2
    assert trades_by_day[d26]["gaps"] == 1
    assert 0.0 < trades_by_day[d25]["completeness"] <= 1.0
    assert len(cov["prices"]) == 1
    # newest first
    assert cov["trades"][0]["day"] == d26


def test_stock_poll_coverage_completeness_clamps_at_one(tmp_path, monkeypatch):
    monkeypatch.setattr(db, "DB_PATH", str(tmp_path / "test.db"))
    db.init_db()
    d25 = f"{_days_ago(30):%Y-%m-%d}"  # within days=365
    with db.get_conn() as conn:
        conn.executemany(
            "INSERT INTO stock_poll_runs (feed, fetched_at, success, id_gap, truncated) "
            "VALUES ('trades', ?, 1, 0, 0)",
            [(f"{d25}T{h:02d}:{m:02d}:00.000Z",) for h in range(24) for m in (0, 15, 30, 45)],
        )
    # 96 runs in a day vastly exceeds any realistic expected/day for a
    # multi-second sweep only if the interval is large; regardless, clamp.
    cov = db.stock_poll_coverage(days=365)
    assert cov["trades"][0]["completeness"] <= 1.0


def test_stock_incomplete_days_flags_a_sparse_day(tmp_path, monkeypatch):
    monkeypatch.setattr(db, "DB_PATH", str(tmp_path / "test.db"))
    db.init_db()
    # Days anchored to now so they stay within lookback_days=365.
    day = [f"{_days_ago(37 - i):%Y-%m-%d}" for i in range(8)]
    with db.get_conn() as conn:
        # 7 dense days then one sparse day (1 run)
        conn.executemany(
            "INSERT INTO stock_poll_runs (feed, fetched_at, success) VALUES ('trades', ?, 1)",
            [(f"{d}T{h:02d}:{m:02d}:00.000Z",)
             for d in day[:7] for h in range(24) for m in (0, 30)],
        )
        conn.execute(
            "INSERT INTO stock_poll_runs (feed, fetched_at, success) "
            "VALUES ('trades', ?, 1)", (f"{day[7]}T12:00:00.000Z",)
        )
    bad = db.stock_incomplete_days("trades", lookback_days=365)
    assert day[7] in bad
    assert day[6] not in bad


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


def test_stock_persona_daily_activity_buckets_and_excludes_penny_from_buy_share(tmp_path, monkeypatch):
    monkeypatch.setattr(db, "DB_PATH", str(tmp_path / "test.db"))
    db.init_db()
    day = (datetime.now(timezone.utc) - timedelta(days=3)).strftime("%Y-%m-%d")
    with db.get_conn() as conn:
        rows = []
        # 25 non-penny "bought" trades (price_after > price) same day
        for i in range(25):
            rows.append(("noise", "MUZO", f"{day}T{i % 24:02d}:00:00.000Z", 100.0, 101.0, 10.0, 0.0006))
        # 25 penny trades same day, price_after < price -> would drag buy_share down if counted
        for i in range(25):
            rows.append(("noise", "DUST", f"{day}T{i % 24:02d}:30:00.000Z", 0.05, 0.049, 10.0, 0.0005))
        _seed_persona_trades(conn, rows)
    days = db.stock_persona_daily_activity("noise")
    assert len(days) == 1
    d = days[0]
    assert d["n"] == 50
    assert d["buy_share"] == 1.0  # penny DUST rows excluded from the direction calc
    assert d["symbols"] == 2
    assert d["mean_impact_bps"] > 0


def test_stock_persona_daily_activity_buy_share_none_when_too_few(tmp_path, monkeypatch):
    monkeypatch.setattr(db, "DB_PATH", str(tmp_path / "test.db"))
    db.init_db()
    day = (datetime.now(timezone.utc) - timedelta(days=3)).strftime("%Y-%m-%d")
    with db.get_conn() as conn:
        _seed_persona_trades(conn, [
            ("momentum", "MUZO", f"{day}T01:00:00.000Z", 100.0, 101.0, 5.0, 0.0008),
            ("momentum", "MUZO", f"{day}T02:00:00.000Z", 100.0, 101.0, 5.0, 0.0008),
        ])
    d = db.stock_persona_daily_activity("momentum")[0]
    assert d["buy_share"] is None
    assert d["n"] == 2


def test_stock_persona_drift_summary_flags(tmp_path, monkeypatch):
    monkeypatch.setattr(db, "DB_PATH", str(tmp_path / "test.db"))
    db.init_db()
    # Dates relative to now, not hardcoded calendar days -- stock_persona_
    # daily_activity bounds its scan to the trailing 30 days, so fixed
    # "2026-08-*" strings age out of that window as real time passes,
    # silently dropping stable days below the >=6-day series minimum
    # (mirrors _seed_persona_drift_days below, which already learned this).
    now = datetime.now(timezone.utc)
    with db.get_conn() as conn:
        rows = []
        # 10 stable days for apexCapital, then a spike day on impact + symbols
        for d in range(11, 1, -1):  # 10 stable days, all >=2d ago and <30d
            day = (now - timedelta(days=d)).strftime("%Y-%m-%d")
            for i in range(30):
                rows.append(("apexCapital", "MUZO", f"{day}T{i % 24:02d}:00:00.000Z",
                             100.0, 101.0, 10.0, 0.0016))
        spike_day = (now - timedelta(days=1)).strftime("%Y-%m-%d")
        for i in range(30):
            rows.append(("apexCapital", "MUZO", f"{spike_day}T{i % 24:02d}:00:00.000Z",
                         100.0, 101.0, 10.0, 0.02))  # 10x impact -> out of band
        _seed_persona_trades(conn, rows)
    summary = {r["trader_type"]: r for r in db.stock_persona_drift_summary()}
    apex = summary["apexCapital"]
    assert apex["metrics"]["mean_impact_bps"]["out_of_band"] is True
    assert apex["flag"] in ("watch", "drift")


def test_stock_persona_net_flow_signs_and_splits_by_symbol(tmp_path, monkeypatch):
    _isolate_db(tmp_path, monkeypatch)
    from datetime import datetime as _dt, timedelta as _td, timezone as _tz
    now = _dt.now(_tz.utc)
    db.store_stock_price("u-aaa", now.isoformat(), {"symbol": "AAA", "price": 100.0, "outstandingShares": 1_000_000.0})

    def _row(rid, tt, side, qty, hours_ago):
        return {
            "id": rid, "stockId": "u", "symbol": "AAA", "traderName": tt, "traderType": tt,
            "side": side, "quantity": qty, "price": 100.0, "priceImpact": 0.001, "priceAfter": 100.1,
            "timestamp": (now - _td(hours=hours_ago)).isoformat().replace("+00:00", "Z"),
        }

    db.store_stock_trades([
        _row(1, "ashfordPartners", "sell", 10_000, 1),
        _row(2, "ashfordPartners", "sell", 10_000, 2),
        _row(3, "ashfordPartners", "sell", 10_000, 3),
        _row(4, "meanReversion", "buy", 20_000, 1),
        _row(5, "meanReversion", "buy", 20_000, 2),
        _row(6, "noise", "buy", 5_000, 200),  # outside the 72h window -> ignored
    ])

    flow = db.stock_persona_net_flow()
    by_persona = {p["trader_type"]: p for p in flow["by_persona"]}
    assert by_persona["ashfordPartners"]["net_flow_pct"] == pytest.approx(-3.0)   # -30k / 1M * 100
    assert by_persona["ashfordPartners"]["buy_share"] == 0.0
    assert by_persona["meanReversion"]["net_flow_pct"] == pytest.approx(4.0)      # +40k / 1M * 100
    assert by_persona["meanReversion"]["buy_share"] == 1.0
    assert "noise" not in by_persona  # its only trade is outside the window
    # sorted most-negative-first
    assert flow["by_persona"][0]["trader_type"] == "ashfordPartners"
    assert [e["trader_type"] for e in flow["by_symbol"]["AAA"]] == ["ashfordPartners", "meanReversion"]


def test_stock_persona_daily_activity_drops_incomplete_days(tmp_path, monkeypatch):
    monkeypatch.setattr(db, "DB_PATH", str(tmp_path / "test.db"))
    db.init_db()
    now = datetime.now(timezone.utc)
    complete = (now - timedelta(days=5)).strftime("%Y-%m-%d")
    sparse = (now - timedelta(days=2)).strftime("%Y-%m-%d")
    with db.get_conn() as conn:
        # 9 dense sweep days then one sparse later day -> sparse flagged by
        # stock_incomplete_days (mirrors test_stock_incomplete_days_flags_a_sparse_day)
        conn.executemany(
            "INSERT INTO stock_poll_runs (feed, fetched_at, success) VALUES ('trades', ?, 1)",
            [(f"{(now - timedelta(days=d)).strftime('%Y-%m-%d')}T{h:02d}:{m:02d}:00.000Z",)
             for d in range(3, 12) for h in range(24) for m in (0, 30)],
        )
        conn.execute(
            "INSERT INTO stock_poll_runs (feed, fetched_at, success) VALUES ('trades', ?, 1)",
            (f"{sparse}T12:00:00.000Z",),
        )
        _seed_persona_trades(conn, [
            ("noise", "MUZO", f"{complete}T0{i}:00:00.000Z", 100.0, 101.0, 5.0, 0.0008)
            for i in range(3)
        ] + [
            ("noise", "MUZO", f"{sparse}T0{i}:00:00.000Z", 100.0, 101.0, 5.0, 0.0008)
            for i in range(3)
        ])
    days = {r["day"] for r in db.stock_persona_daily_activity("noise")}
    assert complete in days
    assert sparse not in days


def test_stock_persona_drift_summary_insufficient_history(tmp_path, monkeypatch):
    monkeypatch.setattr(db, "DB_PATH", str(tmp_path / "test.db"))
    db.init_db()
    day = (datetime.now(timezone.utc) - timedelta(days=3)).strftime("%Y-%m-%d")
    with db.get_conn() as conn:
        _seed_persona_trades(conn, [
            ("noise", "MUZO", f"{day}T01:00:00.000Z", 100.0, 101.0, 5.0, 0.0008),
        ])
    summary = {r["trader_type"]: r for r in db.stock_persona_drift_summary()}
    assert summary["noise"]["flag"] == "insufficient"


def _seed_persona_drift_days(conn, *, spike_impact, spike_symbols):
    """8 identical stable days for apexCapital then one test day. The test
    day matches the stable days exactly except: impact is 10x when
    `spike_impact`, and it also touches 4 extra symbols when
    `spike_symbols`. Stable-metric trailing std is 0, so any deviation on
    the test day is out of band -- lets a test dial the out-of-band metric
    count precisely (FR10)."""
    now = datetime.now(timezone.utc)
    rows = []
    for d in range(9, 1, -1):  # 8 stable days, all >=2d ago and <30d
        day = (now - timedelta(days=d)).strftime("%Y-%m-%d")
        for i in range(25):
            rows.append(("apexCapital", "MUZO", f"{day}T{i % 24:02d}:00:00.000Z",
                         100.0, 101.0, 10.0, 0.0016))
    test_day = (now - timedelta(days=1)).strftime("%Y-%m-%d")
    impact = 0.016 if spike_impact else 0.0016
    for i in range(25):
        rows.append(("apexCapital", "MUZO", f"{test_day}T{i % 24:02d}:00:00.000Z",
                     100.0, 101.0, 10.0, impact))
    if spike_symbols:
        for extra in ("MOOD", "RIVR", "CRUX", "GLOW"):
            for i in range(25):
                rows.append(("apexCapital", extra, f"{test_day}T{i % 24:02d}:30:00.000Z",
                             100.0, 101.0, 10.0, impact))
    _seed_persona_trades(conn, rows)


def test_stock_persona_drift_flag_watch_at_one_metric(tmp_path, monkeypatch):
    monkeypatch.setattr(db, "DB_PATH", str(tmp_path / "test.db"))
    db.init_db()
    with db.get_conn() as conn:
        _seed_persona_drift_days(conn, spike_impact=True, spike_symbols=False)
    apex = {r["trader_type"]: r for r in db.stock_persona_drift_summary()}["apexCapital"]
    oob = [m for m, v in apex["metrics"].items() if v["out_of_band"]]
    assert oob == ["mean_impact_bps"]
    assert apex["flag"] == "watch"


def test_stock_persona_drift_flag_drift_at_two_metrics(tmp_path, monkeypatch):
    monkeypatch.setattr(db, "DB_PATH", str(tmp_path / "test.db"))
    db.init_db()
    with db.get_conn() as conn:
        _seed_persona_drift_days(conn, spike_impact=True, spike_symbols=True)
    apex = {r["trader_type"]: r for r in db.stock_persona_drift_summary()}["apexCapital"]
    oob = {m for m, v in apex["metrics"].items() if v["out_of_band"]}
    assert {"mean_impact_bps", "symbols"} <= oob
    assert apex["flag"] == "drift"


def test_stock_persona_daily_activity_bounds_to_30_days(tmp_path, monkeypatch):
    monkeypatch.setattr(db, "DB_PATH", str(tmp_path / "test.db"))
    db.init_db()
    now = datetime.now(timezone.utc)
    in_window = (now - timedelta(days=3)).strftime("%Y-%m-%d")
    old = (now - timedelta(days=45)).strftime("%Y-%m-%d")
    with db.get_conn() as conn:
        _seed_persona_trades(conn, [
            ("noise", "MUZO", f"{in_window}T0{i}:00:00.000Z", 100.0, 101.0, 5.0, 0.0008)
            for i in range(3)
        ] + [
            ("noise", "MUZO", f"{old}T0{i}:00:00.000Z", 100.0, 101.0, 5.0, 0.0008)
            for i in range(3)
        ])
    days = {r["day"] for r in db.stock_persona_daily_activity("noise")}
    assert in_window in days
    assert old not in days


def test_stock_incomplete_days_does_not_flag_a_normal_day(tmp_path, monkeypatch):
    monkeypatch.setattr(db, "DB_PATH", str(tmp_path / "test.db"))
    db.init_db()
    with db.get_conn() as conn:
        # 7 dense days (48 runs each) then a day at 45 runs -- normal
        # variation, well above half the trailing median (24), so it must
        # NOT be flagged.
        conn.executemany(
            "INSERT INTO stock_poll_runs (feed, fetched_at, success) VALUES ('trades', ?, 1)",
            [(f"2026-08-{d:02d}T{h:02d}:{m:02d}:00.000Z",)
             for d in range(18, 25) for h in range(24) for m in (0, 30)]
            + [(f"2026-08-25T{h:02d}:00:00.000Z",) for h in range(24)]
            + [(f"2026-08-25T{h:02d}:30:00.000Z",) for h in range(21)],
        )
    bad = db.stock_incomplete_days("trades", lookback_days=365)
    assert "2026-08-25" not in bad


# --- Baselines / SPC -------------------------------------------------------
# the internal design notes.

def _obs(metric, scope, observed):
    return {
        "metric": metric,
        "scope": scope,
        "bucket": db._baseline_bucket(metric, scope),
        "mode": db._baseline_mode(metric, scope),
        "observed": observed,
    }


def _write_checks(metric, scope, samples):
    """samples: (observed, status) pairs, oldest first."""
    with db.get_conn() as conn:
        conn.executemany(
            "INSERT INTO baseline_checks (metric, scope, checked_at, observed, baseline, "
            "z_or_ratio, status) VALUES (?, ?, ?, ?, NULL, NULL, ?)",
            [(metric, scope, f"2026-09-{1 + i:02d}T00:00:00.000Z", v, s)
             for i, (v, s) in enumerate(samples)],
        )


def test_stock_baseline_check_materializes_invariant_and_scores_it(tmp_path, monkeypatch):
    _isolate_db(tmp_path, monkeypatch)

    # dead centre of the frozen [0.00250, 0.00291] execution-slippage band
    ok = db.stock_baseline_check("2026-09-08T00:00:00.000Z",
                                 _observations=[_obs("slippage.abs_pct", "market", 0.002705)])
    assert ok[0]["status"] == "ok"
    assert abs(ok[0]["z_or_ratio"]) < 1e-9

    with db.get_conn() as conn:
        seeded = conn.execute(
            "SELECT * FROM stock_baselines WHERE metric = 'slippage.abs_pct'"
        ).fetchone()
    assert seeded["mode"] == "frozen"
    assert (seeded["lower"], seeded["upper"]) == (0.00250, 0.00291)

    # just past the band edge -> warn; far outside -> breach (an incident)
    warn = db.stock_baseline_check("2026-09-09T00:00:00.000Z",
                                   _observations=[_obs("slippage.abs_pct", "market", 0.002935)])
    assert warn[0]["status"] == "warn"
    breach = db.stock_baseline_check("2026-09-10T00:00:00.000Z",
                                     _observations=[_obs("slippage.abs_pct", "market", 0.0040)])
    assert breach[0]["status"] == "breach"

    # append-only: the invariant is materialized once, not re-inserted daily
    with db.get_conn() as conn:
        assert conn.execute(
            "SELECT COUNT(*) c FROM stock_baselines WHERE metric = 'slippage.abs_pct'"
        ).fetchone()["c"] == 1
        assert conn.execute("SELECT COUNT(*) c FROM baseline_checks").fetchone()["c"] == 3


def test_stock_baseline_check_without_a_baseline_is_ok_with_null_ratio(tmp_path, monkeypatch):
    _isolate_db(tmp_path, monkeypatch)
    rows = db.stock_baseline_check("2026-09-08T00:00:00.000Z",
                                   _observations=[_obs("feed.rows_per_day", "market", 260_000)])
    assert rows[0]["status"] == "ok"
    assert rows[0]["z_or_ratio"] is None
    assert rows[0]["baseline"] is None


def test_stock_baseline_recompute_excludes_breached_periods(tmp_path, monkeypatch):
    _isolate_db(tmp_path, monkeypatch)
    # five clean samples around 100, plus two breach days at 500 that must not
    # drag the baseline toward themselves
    _write_checks("feed.rows_per_day", "market",
                  [(100.0, "ok"), (102.0, "ok"), (98.0, "ok"), (101.0, "ok"), (99.0, "ok"),
                   (500.0, "breach"), (520.0, "breach")])

    assert db.stock_baseline_recompute("2026-09-10T00:00:00.000Z",
                                       _observations=[_obs("feed.rows_per_day", "market", 100.0)]) == 1
    with db.get_conn() as conn:
        row = conn.execute("SELECT * FROM stock_baselines WHERE metric = 'feed.rows_per_day'").fetchone()
    assert row["sample_n"] == 5
    assert 99.0 < row["baseline_value"] < 101.0
    assert row["lower"] < 100.0 < row["upper"]
    assert row["mode"] == "frozen"

    # a later 500-row day is now a breach against that clean baseline
    check = db.stock_baseline_check("2026-09-11T00:00:00.000Z",
                                    _observations=[_obs("feed.rows_per_day", "market", 500.0)])
    assert check[0]["status"] == "breach"


def test_stock_baseline_recompute_is_append_only_and_hysteresis_capped(tmp_path, monkeypatch):
    _isolate_db(tmp_path, monkeypatch)
    with db.get_conn() as conn:
        conn.execute(
            "INSERT INTO stock_baselines (metric, scope, computed_at, baseline_value, lower, "
            "upper, window_start, window_end, mode, sample_n) VALUES "
            "('feed.rows_per_day', 'market', '2026-09-01T00:00:00.000Z', 100.0, 90.0, 110.0, "
            "NULL, NULL, 'frozen', 5)"
        )
    # the world jumped to 200; one recompute may only move ~1 sigma (sigma is
    # floored at 1% of the mean, so 2.0 here)
    _write_checks("feed.rows_per_day", "market", [(200.0, "ok")] * 5)
    db.stock_baseline_recompute("2026-09-08T00:00:00.000Z",
                                _observations=[_obs("feed.rows_per_day", "market", 200.0)])

    with db.get_conn() as conn:
        rows = conn.execute(
            "SELECT * FROM stock_baselines WHERE metric = 'feed.rows_per_day' ORDER BY computed_at"
        ).fetchall()
    assert len(rows) == 2, "recompute appends, never overwrites"
    assert rows[1]["baseline_value"] == pytest.approx(102.0)


def test_stock_baseline_rolling_metrics_never_escalate(tmp_path, monkeypatch):
    _isolate_db(tmp_path, monkeypatch)
    _write_checks("market.total_cap", "market", [(100.0, "ok")] * 5)
    obs = [_obs("market.total_cap", "market", 100.0)]
    assert obs[0]["mode"] == "rolling"
    db.stock_baseline_recompute("2026-09-08T00:00:00.000Z", _observations=obs)

    rows = db.stock_baseline_check("2026-09-09T00:00:00.000Z",
                                   _observations=[_obs("market.total_cap", "market", 100_000.0)])
    assert rows[0]["status"] == "ok"          # bucket C: the value IS the signal
    assert rows[0]["z_or_ratio"] > 1.5        # ...but the distance is still recorded


def test_stock_baselines_status_sorts_breaches_first(tmp_path, monkeypatch):
    _isolate_db(tmp_path, monkeypatch)
    db.stock_baseline_check("2026-09-08T00:00:00.000Z", _observations=[
        _obs("slippage.abs_pct", "market", 0.0040),          # breach
        _obs("persona.buy_share", "noise", 0.5175),          # warn
        _obs("persona.buy_share", "dayTrader", 0.499),       # ok
    ])
    status = db.stock_baselines_status()
    assert [r["status"] for r in status["rows"]] == ["breach", "warn", "ok"]
    assert (status["breach_count"], status["warn_count"]) == (1, 1)
    assert status["as_of"] == "2026-09-08T00:00:00.000Z"
    assert [r["bucket"] for r in status["rows"]] == ["A", "A", "A"]
    assert status["rows"][0]["lower"] == 0.00250


def test_stock_baselines_status_carries_trailing_history(tmp_path, monkeypatch):
    _isolate_db(tmp_path, monkeypatch)
    for i, value in enumerate([0.00260, 0.00270]):
        db.stock_baseline_check(f"2026-09-{8 + i:02d}T00:00:00.000Z",
                                _observations=[_obs("slippage.abs_pct", "market", value)])
    row = db.stock_baselines_status()["rows"][0]
    assert row["history"] == [0.00260, 0.00270]      # oldest first
    assert row["history"][-1] == row["observed"]

    # >30 checks keeps only the trailing 30
    _write_checks("feed.rows_per_day", "market", [(float(i), "ok") for i in range(35)])
    hist = next(r for r in db.stock_baselines_status()["rows"]
                if r["metric"] == "feed.rows_per_day")["history"]
    assert hist == [float(i) for i in range(5, 35)]


def test_stock_baseline_observations_covers_all_three_buckets(tmp_path, monkeypatch):
    _isolate_db(tmp_path, monkeypatch)
    recent = datetime.now(timezone.utc) - timedelta(hours=2)
    at = recent.isoformat(timespec="milliseconds").replace("+00:00", "Z")
    with db.get_conn() as conn:
        # 200 noise buys + 200 noise sells -> buy_share 0.5, inside the frozen band
        conn.executemany(
            "INSERT INTO stock_trade_feed (id, at, symbol, trader_name, trader_type, side, "
            "quantity, price, price_impact, price_after) VALUES (?, ?, 'MUZO', 'noise', 'noise', "
            "?, 10.0, 100.0, 0.0006, ?)",
            [(i, at, "buy" if i % 2 else "sell", 100.27 if i % 2 else 99.73) for i in range(400)],
        )
    db.store_stock_price("s1", at, {
        "symbol": "MUZO", "price": 100.0, "bid": 99.9, "ask": 100.1, "spread": 0.2,
        "liquidityPercent": 100.0, "tokenReservePercent": 100.0, "marketCap": 1000.0,
        "changePercent": 1.5, "outstandingShares": 1000.0,
    })

    by_key = {(o["metric"], o["scope"]): o for o in db.stock_baseline_observations()}
    assert by_key[("persona.buy_share", "noise")]["observed"] == pytest.approx(0.5)
    assert by_key[("persona.buy_share", "noise")]["bucket"] == "A"
    assert by_key[("persona.buy_share", "meanReversion")]["bucket"] == "C"
    assert by_key[("persona.trades_per_day", "noise")]["observed"] == pytest.approx(400 / 7)
    assert by_key[("persona.trades_per_day", "noise")]["bucket"] == "B"
    assert by_key[("slippage.abs_pct", "market")]["observed"] == pytest.approx(0.0027)
    assert by_key[("quote.standard_spread_share", "market")]["observed"] == 1.0
    assert by_key[("pool.pinned_share", "market")]["observed"] == 1.0
    assert by_key[("market.breadth_up_share", "market")]["observed"] == 1.0
    assert by_key[("feed.rows_per_day", "market")]["observed"] == 400

    # and the whole daily job runs end-to-end against it
    assert db.stock_baseline_check()


def test_extend_pro_subscription_from_no_row(tmp_path, monkeypatch):
    monkeypatch.setattr(db, "DB_PATH", str(tmp_path / "t.db"))
    db.init_db()
    new_exp = db.extend_pro_subscription("p1", 7, "2026-01-01T00:00:00.000Z")
    assert new_exp == "2026-01-08T00:00:00.000Z"
    assert db.pro_subscription_active("p1", "2026-01-07T23:59:59.000Z") is True
    assert db.pro_subscription_active("p1", "2026-01-08T00:00:00.000Z") is False  # boundary: == expiry is inactive


def test_extend_pro_subscription_stacks_on_future_row(tmp_path, monkeypatch):
    monkeypatch.setattr(db, "DB_PATH", str(tmp_path / "t.db"))
    db.init_db()
    db.extend_pro_subscription("p1", 30, "2026-01-01T00:00:00.000Z")   # -> 2026-01-31
    new_exp = db.extend_pro_subscription("p1", 7, "2026-01-10T00:00:00.000Z")  # now is before expiry
    assert new_exp == "2026-02-07T00:00:00.000Z"                        # 2026-01-31 + 7, not now + 7


def test_extend_pro_subscription_from_expired_row_uses_now(tmp_path, monkeypatch):
    monkeypatch.setattr(db, "DB_PATH", str(tmp_path / "t.db"))
    db.init_db()
    db.extend_pro_subscription("p1", 1, "2026-01-01T00:00:00.000Z")     # -> 2026-01-02
    new_exp = db.extend_pro_subscription("p1", 7, "2026-03-01T00:00:00.000Z")  # already expired
    assert new_exp == "2026-03-08T00:00:00.000Z"


def test_reduce_pro_subscription_crossing_now_deletes_row(tmp_path, monkeypatch):
    monkeypatch.setattr(db, "DB_PATH", str(tmp_path / "t.db"))
    db.init_db()
    db.extend_pro_subscription("p1", 3, "2026-01-01T00:00:00.000Z")     # -> 2026-01-04
    result = db.reduce_pro_subscription("p1", 10, "2026-01-01T12:00:00.000Z")
    assert result is None
    assert db.pro_subscription_expires_at("p1") is None


def test_reduce_pro_subscription_partial(tmp_path, monkeypatch):
    monkeypatch.setattr(db, "DB_PATH", str(tmp_path / "t.db"))
    db.init_db()
    db.extend_pro_subscription("p1", 30, "2026-01-01T00:00:00.000Z")    # -> 2026-01-31
    result = db.reduce_pro_subscription("p1", 7, "2026-01-01T00:00:00.000Z")
    assert result == "2026-01-24T00:00:00.000Z"


def test_confirm_pro_purchase_is_idempotent(tmp_path, monkeypatch):
    monkeypatch.setattr(db, "DB_PATH", str(tmp_path / "t.db"))
    db.init_db()
    db.create_pro_purchase("req-1", "p1", "week", 50000, "2026-01-01T00:00:00.000Z")
    assert db.confirm_pro_purchase("req-1", "2026-01-01T00:01:00.000Z") is True
    assert db.confirm_pro_purchase("req-1", "2026-01-01T00:02:00.000Z") is False
    row = db.get_pro_purchase("req-1")
    assert row["status"] == "confirmed"
    assert row["confirmed_at"] == "2026-01-01T00:01:00.000Z"


def test_pending_pro_purchases_filters_by_age_and_status(tmp_path, monkeypatch):
    monkeypatch.setattr(db, "DB_PATH", str(tmp_path / "t.db"))
    db.init_db()
    db.create_pro_purchase("old", "p1", "day", 10000, "2026-01-01T00:00:00.000Z")
    db.create_pro_purchase("new", "p2", "day", 10000, "2026-01-01T00:10:00.000Z")
    db.confirm_pro_purchase("old", "2026-01-01T00:05:00.000Z")  # now confirmed, excluded
    db.create_pro_purchase("old2", "p3", "day", 10000, "2026-01-01T00:00:00.000Z")
    pending = db.pending_pro_purchases("2026-01-01T00:05:00.000Z")
    assert [r["transfer_request_id"] for r in pending] == ["old2"]


def test_log_pro_grant_writes_signed_rows(tmp_path, monkeypatch):
    monkeypatch.setattr(db, "DB_PATH", str(tmp_path / "t.db"))
    db.init_db()
    db.log_pro_grant("p1", 7, "owner-1", "2026-01-01T00:00:00.000Z", "promo")
    db.log_pro_grant("p1", -3, "owner-1", "2026-01-02T00:00:00.000Z", None)
    with db.get_conn() as conn:
        rows = [dict(r) for r in conn.execute("SELECT * FROM pro_grant_log ORDER BY id")]
    assert [r["delta_days"] for r in rows] == [7, -3]
    assert rows[0]["actor"] == "owner-1"


def test_migrate_auth_sessions_view_as_demo_is_idempotent(tmp_path, monkeypatch):
    import db
    monkeypatch.setattr(db, "DB_PATH", str(tmp_path / "test.db"))
    db.init_db()
    # Running the migration again against a DB that already has the column
    # must not raise.
    with db.get_conn() as conn:
        db._migrate_auth_sessions_view_as_demo(conn)
    cols = _auth_sessions_columns(db)
    assert "view_as_demo" in cols


def _auth_sessions_columns(db):
    with db.get_conn() as conn:
        return {c["name"] for c in conn.execute("PRAGMA table_info(auth_sessions)").fetchall()}


def test_set_session_view_as_demo_toggles(tmp_path, monkeypatch):
    import db, auth
    monkeypatch.setattr(db, "DB_PATH", str(tmp_path / "test.db"))
    db.init_db()
    db.create_session("s1", "owner-1", True, auth._now_iso(), "2099-01-01T00:00:00.000Z")
    assert db.get_session("s1")["view_as_demo"] == 0
    db.set_session_view_as_demo("s1", True)
    assert db.get_session("s1")["view_as_demo"] == 1
    db.set_session_view_as_demo("s1", False)
    assert db.get_session("s1")["view_as_demo"] == 0


def test_ensure_demo_login_event_inserts_once(tmp_path, monkeypatch):
    import db, auth
    monkeypatch.setattr(db, "DB_PATH", str(tmp_path / "test.db"))
    db.init_db()
    db.ensure_demo_login_event("__demo__", auth._now_iso())
    db.ensure_demo_login_event("__demo__", auth._now_iso())
    with db.get_conn() as conn:
        rows = conn.execute(
            "SELECT * FROM login_events WHERE playfab_id = '__demo__'"
        ).fetchall()
    assert len(rows) == 1
    assert rows[0]["method"] == "demo"
    assert rows[0]["is_owner"] == 0
    # And it now appears in the admin users universe.
    assert any(a["playfab_id"] == "__demo__" for a in db.registered_accounts())


def _fresh(tmp_path, monkeypatch):
    monkeypatch.setattr(db, "DB_PATH", str(tmp_path / "t.db"))
    db.init_db()


def test_record_payment_transaction_in_row_is_unsettled(tmp_path, monkeypatch):
    _fresh(tmp_path, monkeypatch)
    db.record_payment_transaction(
        direction="in", purpose="pro_purchase", kind="elix", amount=50000.0, ticker=None,
        transfer_request_id="req-1", external_ref="nonce-1", playfab_id=None, memo="market-terminal pro week",
        status="created", raw_response='{"id":"req-1"}', now_iso="2026-01-01T00:00:00.000Z",
    )
    with db.get_conn() as conn:
        row = dict(conn.execute("SELECT * FROM payment_transactions").fetchone())
    assert row["direction"] == "in" and row["status"] == "created"
    assert row["settled_at"] is None
    assert row["amount"] == 50000.0


def test_record_payment_transaction_terminal_row_is_settled_now(tmp_path, monkeypatch):
    _fresh(tmp_path, monkeypatch)
    db.record_payment_transaction(
        direction="out", purpose="login_refund", kind="elix", amount=0.0001, ticker=None,
        transfer_request_id=None, external_ref="refund_req-1", playfab_id="p1", memo=None,
        status="paid", raw_response=None, now_iso="2026-01-01T00:05:00.000Z",
    )
    with db.get_conn() as conn:
        row = dict(conn.execute("SELECT * FROM payment_transactions").fetchone())
    assert row["status"] == "paid" and row["settled_at"] == "2026-01-01T00:05:00.000Z"


def test_record_payment_transaction_truncates_raw_response(tmp_path, monkeypatch):
    _fresh(tmp_path, monkeypatch)
    db.record_payment_transaction(
        direction="in", purpose="login_buyin", kind="elix", amount=0.0001, ticker=None,
        transfer_request_id="req-x", external_ref="n", playfab_id=None, memo=None,
        status="created", raw_response="x" * 9000, now_iso="2026-01-01T00:00:00.000Z",
    )
    with db.get_conn() as conn:
        rr = conn.execute("SELECT raw_response FROM payment_transactions").fetchone()["raw_response"]
    assert len(rr) == 4096


def test_record_payment_transaction_ignores_duplicate_in_request(tmp_path, monkeypatch):
    _fresh(tmp_path, monkeypatch)
    for _ in range(2):
        db.record_payment_transaction(
            direction="in", purpose="pro_purchase", kind="elix", amount=1.0, ticker=None,
            transfer_request_id="dup", external_ref=None, playfab_id=None, memo=None,
            status="created", raw_response=None, now_iso="2026-01-01T00:00:00.000Z",
        )
    with db.get_conn() as conn:
        assert conn.execute("SELECT COUNT(*) AS c FROM payment_transactions").fetchone()["c"] == 1


def test_settle_payment_transaction_confirms_once(tmp_path, monkeypatch):
    _fresh(tmp_path, monkeypatch)
    db.record_payment_transaction(
        direction="in", purpose="pro_purchase", kind="elix", amount=1.0, ticker=None,
        transfer_request_id="req-2", external_ref=None, playfab_id=None, memo=None,
        status="created", raw_response=None, now_iso="2026-01-01T00:00:00.000Z",
    )
    db.settle_payment_transaction("req-2", "confirmed", "payer-1", '{"status":"confirmed"}', "2026-01-01T00:02:00.000Z")
    db.settle_payment_transaction("req-2", "confirmed", "payer-1", '{"status":"confirmed"}', "2026-01-01T00:09:00.000Z")
    with db.get_conn() as conn:
        rows = [dict(r) for r in conn.execute("SELECT * FROM payment_transactions")]
    assert len(rows) == 1
    assert rows[0]["status"] == "confirmed" and rows[0]["playfab_id"] == "payer-1"
    assert rows[0]["settled_at"] == "2026-01-01T00:02:00.000Z"  # not overwritten by the second call


def test_settle_payment_transaction_writes_recovery_row_when_missing(tmp_path, monkeypatch):
    _fresh(tmp_path, monkeypatch)
    db.settle_payment_transaction("orphan-req", "confirmed", "payer-9", '{"status":"confirmed"}', "2026-01-01T00:00:00.000Z")
    with db.get_conn() as conn:
        row = dict(conn.execute("SELECT * FROM payment_transactions").fetchone())
    assert row["purpose"] == "unknown" and row["direction"] == "in"
    assert row["transfer_request_id"] == "orphan-req" and row["playfab_id"] == "payer-9"
    assert row["status"] == "confirmed" and row["amount"] == 0
    assert row["raw_response"].startswith("[recovered] ")


def test_settle_payment_transaction_records_contradicting_settlement_once(tmp_path, monkeypatch):
    _fresh(tmp_path, monkeypatch)
    db.record_payment_transaction(
        direction="in", purpose="pro_purchase", kind="elix", amount=1.0, ticker=None,
        transfer_request_id="req-x", external_ref=None, playfab_id=None, memo=None,
        status="created", raw_response=None, now_iso="2026-01-01T00:00:00.000Z",
    )
    db.settle_payment_transaction("req-x", "expired", None, "{}", "2026-01-01T00:01:00.000Z")
    for _ in range(2):
        db.settle_payment_transaction("req-x", "confirmed", "payer-1", "{}", "2026-01-01T00:02:00.000Z")
    with db.get_conn() as conn:
        rows = [dict(r) for r in conn.execute("SELECT * FROM payment_transactions ORDER BY id")]
    assert [r["status"] for r in rows] == ["expired", "confirmed"]
    assert rows[1]["transfer_request_id"] is None and rows[1]["external_ref"] == "recovered:req-x"


def test_payment_transactions_page_orders_filters_and_joins_name(tmp_path, monkeypatch):
    _fresh(tmp_path, monkeypatch)
    with db.get_conn() as conn:
        conn.execute(
            "INSERT INTO player_display_names (playfab_id, display_name, set_at) VALUES (?,?,?)",
            ("payer-1", "Owner", "2026-01-01T00:00:00.000Z"),
        )
    db.record_payment_transaction(direction="in", purpose="pro_purchase", kind="elix", amount=1.0, ticker=None,
        transfer_request_id="r-a", external_ref=None, playfab_id="payer-1", memo=None, status="confirmed",
        raw_response=None, now_iso="2026-01-01T00:00:00.000Z")
    db.record_payment_transaction(direction="out", purpose="login_refund", kind="elix", amount=0.0001, ticker=None,
        transfer_request_id=None, external_ref="refund_r-b", playfab_id="payer-2", memo=None, status="paid",
        raw_response=None, now_iso="2026-01-02T00:00:00.000Z")

    rows, total = db.payment_transactions_page(page=1, limit=50)
    assert total == 2
    assert rows[0]["external_ref"] == "refund_r-b"           # newest first
    assert rows[1]["display_name"] == "Owner"                 # correlated subquery
    assert rows[0]["display_name"] is None                   # payer-2 has no name

    only_in, total_in = db.payment_transactions_page(page=1, limit=50, direction="in")
    assert total_in == 1 and only_in[0]["transfer_request_id"] == "r-a"

    only_p2, _ = db.payment_transactions_page(page=1, limit=50, playfab_id="payer-2")
    assert len(only_p2) == 1 and only_p2[0]["direction"] == "out"


def test_store_token_universe_snapshot_roundtrip_and_dedup(tmp_path, monkeypatch):
    _isolate_db(tmp_path, monkeypatch)

    payload = {
        "ticker": "ORBIT",
        "holderCount": 42,
        "effectiveHolders": 30,
        "activeTraders24h": 7,
        "momentum": 1.5,
        "marketCapElix": 12000.0,
        "realMcapElix": 9000.0,
        "volumeElixToday": 350.0,
        "tradesTotal": 563,
        "change24h": -3.2,
        "health": {"tier": "watch", "score": 61, "pillars": {"depth": 0.4}},
        "flags": ["thin_depth"],
        "features": {"vesting": True},
        "badges": ["trending"],
    }

    db.store_token_universe_snapshot("ORBIT", payload, "2026-09-09T00:00:00Z")
    db.store_token_universe_snapshot("ORBIT", payload, "2026-09-09T00:00:00Z")  # dup -> ignored
    db.store_token_universe_snapshot("ORBIT", payload, "2026-09-09T00:05:00Z")

    with db.get_conn() as conn:
        rows = conn.execute(
            "SELECT * FROM token_universe WHERE ticker = ? ORDER BY fetched_at", ("ORBIT",)
        ).fetchall()

    assert [r["fetched_at"] for r in rows] == ["2026-09-09T00:00:00Z", "2026-09-09T00:05:00Z"]
    first = rows[0]
    assert first["holder_count"] == 42
    assert first["effective_holders"] == 30
    assert first["active_traders_24h"] == 7
    assert first["momentum"] == 1.5
    assert first["market_cap_elix"] == 12000.0
    assert first["real_mcap_elix"] == 9000.0
    assert first["volume_elix_today"] == 350.0
    assert first["trades_total"] == 563
    assert first["change_24h"] == -3.2
    assert first["health_tier"] == "watch"
    assert first["health_score"] == 61
    assert '"depth": 0.4' in first["health_json"]
    assert first["flags_json"] == '["thin_depth"]'
    assert '"vesting": true' in first["features_json"]
    assert first["badges_json"] == '["trending"]'


def test_store_token_universe_snapshot_tolerates_missing_fields(tmp_path, monkeypatch):
    _isolate_db(tmp_path, monkeypatch)

    db.store_token_universe_snapshot("BARE", {"ticker": "BARE"}, "2026-09-09T00:00:00Z")

    with db.get_conn() as conn:
        row = conn.execute("SELECT * FROM token_universe WHERE ticker = ?", ("BARE",)).fetchone()

    assert row["holder_count"] is None
    assert row["health_tier"] is None
    assert row["health_json"] is None
    assert row["flags_json"] is None


def test_token_creation_event_getter(tmp_path, monkeypatch):
    _isolate_db(tmp_path, monkeypatch)
    db.record_token_creation_if_new("AAA", "2026-06-01T00:00:00Z", "2026-06-02T00:00:00Z")

    assert db.token_creation_event("AAA")["created_at"] == "2026-06-01T00:00:00Z"
    assert db.token_creation_event("ZZZ") is None


def test_token_vest_claim_events_detects_increases(tmp_path, monkeypatch):
    _isolate_db(tmp_path, monkeypatch)
    for at, claimed in [
        ("2026-09-09T00:00:00Z", 0.0),
        ("2026-09-09T01:00:00Z", 0.0),
        ("2026-09-09T02:00:00Z", 25.0),  # +25
        ("2026-09-09T03:00:00Z", 25.0),
        ("2026-09-09T04:00:00Z", 40.0),  # +15
    ]:
        db.store_token_owner_snapshot("AAA", {"token": {"vestClaimed": claimed}}, at)

    events = db.token_vest_claim_events("AAA")

    assert [(e["at"], e["delta"]) for e in events] == [
        ("2026-09-09T02:00:00Z", 25.0),
        ("2026-09-09T04:00:00Z", 15.0),
    ]


def test_token_vest_claim_events_skips_none_without_disturbing_tracking(tmp_path, monkeypatch):
    _isolate_db(tmp_path, monkeypatch)
    # A None vest_claimed mid-sequence is skipped; prev stays at the last
    # real value so the following increase is still measured from it. A flat
    # non-zero step emits nothing.
    db.store_token_owner_snapshot("AAA", {"token": {"vestClaimed": 0.0}}, "2026-09-09T00:00:00Z")
    db.store_token_owner_snapshot("AAA", {"token": {"vestClaimed": 10.0}}, "2026-09-09T01:00:00Z")  # +10
    db.store_token_owner_snapshot("AAA", {"token": {}}, "2026-09-09T02:00:00Z")  # vest_claimed None
    db.store_token_owner_snapshot("AAA", {"token": {"vestClaimed": 10.0}}, "2026-09-09T03:00:00Z")  # flat
    db.store_token_owner_snapshot("AAA", {"token": {"vestClaimed": 25.0}}, "2026-09-09T04:00:00Z")  # +15 from 10

    events = db.token_vest_claim_events("AAA")

    assert [(e["at"], e["delta"]) for e in events] == [
        ("2026-09-09T01:00:00Z", 10.0),
        ("2026-09-09T04:00:00Z", 15.0),
    ]


def test_add_list_remove_starred(tmp_path, monkeypatch):
    _isolate_db(tmp_path, monkeypatch)

    db.add_starred("p1", "token", "ORBIT", "2026-01-01T00:00:00.000Z")
    db.add_starred("p1", "player", "owner", "2026-01-01T00:00:01.000Z")
    db.add_starred("p2", "token", "ETHER", "2026-01-01T00:00:02.000Z")

    rows = db.list_starred("p1")
    assert [dict(kind=r["kind"], ref=r["ref"]) for r in rows] == [
        {"kind": "token", "ref": "ORBIT"},
        {"kind": "player", "ref": "owner"},
    ]
    assert db.list_starred("p2") == [
        {"kind": "token", "ref": "ETHER", "added_at": "2026-01-01T00:00:02.000Z"}
    ]

    db.remove_starred("p1", "token", "ORBIT")
    assert [r["ref"] for r in db.list_starred("p1")] == ["owner"]


def test_add_starred_is_idempotent(tmp_path, monkeypatch):
    _isolate_db(tmp_path, monkeypatch)

    db.add_starred("p1", "token", "ORBIT", "2026-01-01T00:00:00.000Z")
    db.add_starred("p1", "token", "ORBIT", "2026-01-02T00:00:00.000Z")  # double-star, no-op

    rows = db.list_starred("p1")
    assert len(rows) == 1
    assert rows[0]["added_at"] == "2026-01-01T00:00:00.000Z"  # first write wins, INSERT OR IGNORE


# --- Stock signal baselines -------------------------------------------------
# the internal design notes.


def test_notification_round_trip(tmp_path, monkeypatch):
    import db
    monkeypatch.setattr(db, "DB_PATH", str(tmp_path / "notif.db"))
    db.init_db()

    now = db._now_iso()
    db.create_notification("player-1", "pro_activated", "Pro activated.", now)
    db.create_notification("player-1", "admin_granted", "An owner granted you admin access.", now)
    db.create_notification("player-2", "pro_activated", "Pro activated.", now)

    items = db.list_notifications("player-1")
    assert len(items) == 2
    assert items[0]["type"] == "admin_granted"  # most recent first
    assert items[0]["read_at"] is None

    assert db.unread_notification_count("player-1") == 2
    assert db.unread_notification_count("player-2") == 1

    target_id = items[0]["id"]
    assert db.mark_notification_read("player-1", target_id, db._now_iso()) is True
    assert db.unread_notification_count("player-1") == 1

    # Wrong owner can't mark someone else's notification read.
    other_id = db.list_notifications("player-2")[0]["id"]
    assert db.mark_notification_read("player-1", other_id, db._now_iso()) is False
    assert db.unread_notification_count("player-2") == 1


def test_mark_all_notifications_read(tmp_path, monkeypatch):
    import db
    monkeypatch.setattr(db, "DB_PATH", str(tmp_path / "notif2.db"))
    db.init_db()

    now = db._now_iso()
    db.create_notification("player-1", "pro_activated", "msg1", now)
    db.create_notification("player-1", "pro_expiring", "msg2", now)

    db.mark_all_notifications_read("player-1", db._now_iso())
    assert db.unread_notification_count("player-1") == 0


def test_list_notifications_respects_limit(tmp_path, monkeypatch):
    import db
    monkeypatch.setattr(db, "DB_PATH", str(tmp_path / "notif3.db"))
    db.init_db()

    now = db._now_iso()
    for i in range(5):
        db.create_notification("player-1", "pro_activated", f"msg{i}", now)

    assert len(db.list_notifications("player-1", limit=3)) == 3


def test_notifications_page(tmp_path, monkeypatch):
    import db
    monkeypatch.setattr(db, "DB_PATH", str(tmp_path / "notif_page.db"))
    db.init_db()

    now = db._now_iso()
    for i in range(25):
        db.create_notification("player-1", "pro_activated", f"msg{i}", now)
    db.create_notification("player-2", "pro_activated", "someone else's", now)

    rows, total = db.notifications_page("player-1", page=1, limit=10)
    assert total == 25
    assert len(rows) == 10
    assert rows[0]["message"] == "msg24"  # newest first

    rows_p3, total_p3 = db.notifications_page("player-1", page=3, limit=10)
    assert total_p3 == 25
    assert len(rows_p3) == 5


def test_pro_subscriptions_expiring_soon(tmp_path, monkeypatch):
    from datetime import timedelta
    import db
    monkeypatch.setattr(db, "DB_PATH", str(tmp_path / "notif4.db"))
    db.init_db()

    now = db._now_iso()
    db.extend_pro_subscription("player-soon", 2, now)   # expires in 2 days
    db.extend_pro_subscription("player-far", 10, now)    # expires in 10 days

    cutoff = db._fmt_iso(db._parse_iso(now) + timedelta(days=3))
    rows = db.pro_subscriptions_expiring_soon(now, cutoff)
    playfab_ids = {r["playfab_id"] for r in rows}
    assert "player-soon" in playfab_ids
    assert "player-far" not in playfab_ids


def test_has_pro_expiring_notification_for(tmp_path, monkeypatch):
    import db
    monkeypatch.setattr(db, "DB_PATH", str(tmp_path / "notif5.db"))
    db.init_db()

    now = db._now_iso()
    exp = "2026-10-01T00:00:00.000Z"
    assert db.has_pro_expiring_notification_for("player-1", exp) is False
    db.create_notification("player-1", "pro_expiring", f"Your Pro subscription expires {exp}.", now)
    assert db.has_pro_expiring_notification_for("player-1", exp) is True
    assert db.has_pro_expiring_notification_for("player-1", "2026-11-01T00:00:00.000Z") is False


