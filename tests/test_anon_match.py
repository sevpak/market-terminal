from contextlib import contextmanager
from datetime import datetime, timedelta

import db
import anon_match


def _isolate_db(tmp_path, monkeypatch):
    monkeypatch.setattr(db, "DB_PATH", str(tmp_path / "test.db"))
    db.init_db()


class _RecordingConn:
    """Wraps a real sqlite3 connection and logs every (sql, params) pair,
    so a test can assert on the *bounds* a query was issued with -- not
    just on its result."""

    def __init__(self, conn, log):
        self._conn = conn
        self._log = log

    def execute(self, sql, params=()):
        self._log.append((sql, tuple(params)))
        return self._conn.execute(sql, params)

    def __getattr__(self, name):
        return getattr(self._conn, name)


def _record_queries(monkeypatch):
    log = []

    @contextmanager
    def fake_get_conn():
        with db.get_conn() as conn:
            yield _RecordingConn(conn, log)

    monkeypatch.setattr(anon_match, "get_conn", fake_get_conn)
    return log


def test_single_unambiguous_match(tmp_path, monkeypatch):
    _isolate_db(tmp_path, monkeypatch)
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

    trade = {
        "at": "2026-01-01T00:01:00Z", "side": "buy", "ticker": "CLOAK",
        "token_amount": 4200.0, "elix_amount": 1000000.0,
    }
    result = anon_match.candidates_for_page([trade])

    key = anon_match.trade_key(trade)
    assert result[key]["status"] == "matched"
    assert result[key]["candidates"] == [{"username": "owner", "confidence_pct": 100.0}]


def test_confound_subtraction_isolates_anonymous_portion(tmp_path, monkeypatch):
    _isolate_db(tmp_path, monkeypatch)
    with db.get_conn() as conn:
        conn.execute(
            "INSERT INTO player_snapshots (username, fetched_at, elix_balance, portfolio_elix) "
            "VALUES ('owner', '2026-01-01T00:00:00+00:00', 5000000.0, 5000000.0)"
        )
        conn.execute(
            "INSERT INTO player_snapshots (username, fetched_at, elix_balance, portfolio_elix) "
            "VALUES ('owner', '2026-01-01T00:03:00+00:00', 3000000.0, 3000000.0)"
        )
        # owner's own non-anonymous trade in the same bracket window explains
        # half of the total 2,000,000 drop -- residual for the anonymous
        # trade below should be exactly 1,000,000, not the raw 2,000,000.
        conn.execute(
            "INSERT INTO dex_feed (at, trader, anonymous, buyback, side, ticker, token_amount, elix_amount, price) "
            "VALUES ('2026-01-01T00:01:00Z', 'owner', 0, 0, 'buy', 'ORBIT', 100.0, 1000000.0, 10000.0)"
        )
        conn.execute(
            "INSERT INTO dex_feed (at, trader, anonymous, buyback, side, ticker, token_amount, elix_amount, price) "
            "VALUES ('2026-01-01T00:02:00Z', NULL, 1, 0, 'buy', 'CLOAK', 4200.0, 1000000.0, 238.1)"
        )

    trade = {
        "at": "2026-01-01T00:02:00Z", "side": "buy", "ticker": "CLOAK",
        "token_amount": 4200.0, "elix_amount": 1000000.0,
    }
    result = anon_match.candidates_for_page([trade])

    key = anon_match.trade_key(trade)
    assert result[key]["status"] == "matched"
    assert result[key]["candidates"] == [{"username": "owner", "confidence_pct": 100.0}]


def test_ambiguity_guard_when_two_anonymous_trades_share_a_bracket(tmp_path, monkeypatch):
    _isolate_db(tmp_path, monkeypatch)
    with db.get_conn() as conn:
        conn.execute(
            "INSERT INTO player_snapshots (username, fetched_at, elix_balance, portfolio_elix) "
            "VALUES ('owner', '2026-01-01T00:00:00+00:00', 5000000.0, 5000000.0)"
        )
        conn.execute(
            "INSERT INTO player_snapshots (username, fetched_at, elix_balance, portfolio_elix) "
            "VALUES ('owner', '2026-01-01T00:03:00+00:00', 4000000.0, 4000000.0)"
        )

    # Both trades' size matches owner's single observed 1,000,000 drop --
    # can't tell which one (if either alone) actually caused it.
    trade_a = {
        "at": "2026-01-01T00:01:00Z", "side": "buy", "ticker": "CLOAK",
        "token_amount": 4200.0, "elix_amount": 1000000.0,
    }
    trade_b = {
        "at": "2026-01-01T00:02:00Z", "side": "buy", "ticker": "CLOAK",
        "token_amount": 4200.0, "elix_amount": 1000000.0,
    }
    result = anon_match.candidates_for_page([trade_a, trade_b])

    assert result[anon_match.trade_key(trade_a)] == {"status": "ambiguous", "candidates": []}
    assert result[anon_match.trade_key(trade_b)] == {"status": "ambiguous", "candidates": []}


def test_no_match_when_no_balance_change_lines_up(tmp_path, monkeypatch):
    _isolate_db(tmp_path, monkeypatch)
    with db.get_conn() as conn:
        conn.execute(
            "INSERT INTO player_snapshots (username, fetched_at, elix_balance, portfolio_elix) "
            "VALUES ('owner', '2026-01-01T00:00:00+00:00', 5000000.0, 5000000.0)"
        )
        conn.execute(
            "INSERT INTO player_snapshots (username, fetched_at, elix_balance, portfolio_elix) "
            "VALUES ('owner', '2026-01-01T00:03:00+00:00', 4999999.0, 4999999.0)"
        )

    trade = {
        "at": "2026-01-01T00:01:00Z", "side": "buy", "ticker": "CLOAK",
        "token_amount": 4200.0, "elix_amount": 1000000.0,
    }
    result = anon_match.candidates_for_page([trade])

    assert result[anon_match.trade_key(trade)] == {"status": "no_match", "candidates": []}


def test_cluster_trades_splits_temporally_distant_trades():
    near_a = {"at": "2026-01-01T00:00:00Z"}
    near_b = {"at": "2026-01-01T00:09:00Z"}  # 9 min gap -- inside the 600s buffer
    far = {"at": "2026-01-09T00:00:00Z"}

    clusters = anon_match.cluster_trades([far, near_b, near_a])

    assert [[t["at"] for _, t in c] for c in clusters] == [
        ["2026-01-01T00:00:00Z", "2026-01-01T00:09:00Z"],
        ["2026-01-09T00:00:00Z"],
    ]


def test_query_window_tracks_cluster_span_not_page_span(tmp_path, monkeypatch):
    """Regression: ANON_MATCH_BUFFER_SECONDS used to pad the whole PAGE's
    [min(at), max(at)], so one page of sparse anonymous trades could load
    every player_snapshots/dex_feed/elix_feed row across many days into
    memory on every request."""
    _isolate_db(tmp_path, monkeypatch)
    with db.get_conn() as conn:
        for user, day in (("alpha", "2026-01-01"), ("beta", "2026-01-09")):
            conn.execute(
                "INSERT INTO player_snapshots (username, fetched_at, elix_balance, portfolio_elix) "
                f"VALUES ('{user}', '{day}T00:00:00+00:00', 5000000.0, 5000000.0)"
            )
            conn.execute(
                "INSERT INTO player_snapshots (username, fetched_at, elix_balance, portfolio_elix) "
                f"VALUES ('{user}', '{day}T00:02:00+00:00', 4000000.0, 4000000.0)"
            )

    trades = [
        {"at": f"{day}T00:01:00Z", "side": "buy", "ticker": "CLOAK",
         "token_amount": 4200.0, "elix_amount": 1000000.0}
        for day in ("2026-01-01", "2026-01-09")
    ]

    log = _record_queries(monkeypatch)
    result = anon_match.candidates_for_page(trades)

    # Still correct: each trade resolves against its own day's player.
    assert result[anon_match.trade_key(trades[0])]["candidates"] == [
        {"username": "alpha", "confidence_pct": 100.0}
    ]
    assert result[anon_match.trade_key(trades[1])]["candidates"] == [
        {"username": "beta", "confidence_pct": 100.0}
    ]

    windows = [
        params for sql, params in log
        if "FROM player_snapshots" in sql and sql.startswith("SELECT username, fetched_at")
    ]
    assert len(windows) == 2, "expected one snapshot window query per cluster"
    for lo, hi in windows:
        span = datetime.fromisoformat(hi) - datetime.fromisoformat(lo)
        # 2 * ANON_MATCH_BUFFER_SECONDS around a single-trade cluster.
        assert span == timedelta(seconds=2 * anon_match.ANON_MATCH_BUFFER_SECONDS)

    # No query anywhere reaches across the 8-day page span.
    for sql, params in log:
        bounds = sorted(
            datetime.fromisoformat(p.replace("Z", "+00:00"))
            for p in params
            if isinstance(p, str) and p.startswith("2026-")
        )
        if len(bounds) >= 2:
            assert bounds[-1] - bounds[0] < timedelta(days=1), sql


def test_ambiguity_guard_fires_when_sibling_trade_is_on_another_page(tmp_path, monkeypatch):
    """Regression: bracket occupancy used to be built only from the trades
    handed to candidates_for_page, so two anonymous trades sharing one
    player's bracket but landing on different pages each came back
    `matched` at a false 100% confidence."""
    _isolate_db(tmp_path, monkeypatch)
    with db.get_conn() as conn:
        conn.execute(
            "INSERT INTO player_snapshots (username, fetched_at, elix_balance, portfolio_elix) "
            "VALUES ('owner', '2026-01-01T00:00:00+00:00', 5000000.0, 5000000.0)"
        )
        conn.execute(
            "INSERT INTO player_snapshots (username, fetched_at, elix_balance, portfolio_elix) "
            "VALUES ('owner', '2026-01-01T00:03:00+00:00', 4000000.0, 4000000.0)"
        )
        for at in ("2026-01-01T00:01:00Z", "2026-01-01T00:02:00Z"):
            conn.execute(
                "INSERT INTO dex_feed (at, trader, anonymous, buyback, side, ticker, "
                "token_amount, elix_amount, price) "
                f"VALUES ('{at}', 'anonymous', 1, 0, 'buy', 'CLOAK', 4200.0, 1000000.0, 238.1)"
            )

    trade_a = {
        "at": "2026-01-01T00:01:00Z", "side": "buy", "ticker": "CLOAK",
        "token_amount": 4200.0, "elix_amount": 1000000.0,
    }

    # Only trade_a is on this page -- its sibling lives on the next one.
    result = anon_match.candidates_for_page([trade_a])

    assert result[anon_match.trade_key(trade_a)] == {"status": "ambiguous", "candidates": []}


def test_bracket_anchor_reaches_a_snapshot_older_than_the_window(tmp_path, monkeypatch):
    """Regression: a player whose previous balance change predated the
    padded window had no `before` point and was skipped entirely, so a
    trade they really did make came back no_match."""
    _isolate_db(tmp_path, monkeypatch)
    with db.get_conn() as conn:
        # 40 min before the trade == 30 min before the padded window's start.
        conn.execute(
            "INSERT INTO player_snapshots (username, fetched_at, elix_balance, portfolio_elix) "
            "VALUES ('owner', '2026-01-01T00:00:00+00:00', 5000000.0, 5000000.0)"
        )
        conn.execute(
            "INSERT INTO player_snapshots (username, fetched_at, elix_balance, portfolio_elix) "
            "VALUES ('owner', '2026-01-01T00:41:00+00:00', 4000000.0, 4000000.0)"
        )
        conn.execute(
            "INSERT INTO dex_feed (at, trader, anonymous, buyback, side, ticker, "
            "token_amount, elix_amount, price) "
            "VALUES ('2026-01-01T00:40:00Z', 'anonymous', 1, 0, 'buy', 'CLOAK', 4200.0, 1000000.0, 238.1)"
        )

    trade = {
        "at": "2026-01-01T00:40:00Z", "side": "buy", "ticker": "CLOAK",
        "token_amount": 4200.0, "elix_amount": 1000000.0,
    }
    result = anon_match.candidates_for_page([trade])

    key = anon_match.trade_key(trade)
    assert result[key]["status"] == "matched"
    assert result[key]["candidates"] == [{"username": "owner", "confidence_pct": 100.0}]


def test_anchor_lookback_is_bounded(tmp_path, monkeypatch):
    """The anchor deliberately does NOT reach back forever -- see
    ANCHOR_LOOKBACK_SECONDS. A player quiet for longer than that gets no
    anchor (so no bracket), which is what keeps the confound/ambiguity
    queries' reach bounded."""
    _isolate_db(tmp_path, monkeypatch)
    monkeypatch.setattr(anon_match, "ANCHOR_LOOKBACK_SECONDS", 1800)
    with db.get_conn() as conn:
        conn.execute(
            "INSERT INTO player_snapshots (username, fetched_at, elix_balance, portfolio_elix) "
            "VALUES ('owner', '2026-01-01T00:00:00+00:00', 5000000.0, 5000000.0)"
        )
        conn.execute(
            "INSERT INTO player_snapshots (username, fetched_at, elix_balance, portfolio_elix) "
            "VALUES ('owner', '2026-01-01T02:01:00+00:00', 4000000.0, 4000000.0)"
        )

    trade = {
        "at": "2026-01-01T02:00:00Z", "side": "buy", "ticker": "CLOAK",
        "token_amount": 4200.0, "elix_amount": 1000000.0,
    }
    result = anon_match.candidates_for_page([trade])

    assert result[anon_match.trade_key(trade)] == {"status": "no_match", "candidates": []}


def test_subset_sum_resolves_two_trades_sharing_one_bracket(tmp_path, monkeypatch):
    """owner's single observed drop (1,250,000) doesn't match either trade
    alone, but exactly matches the sum of both -- that's the only subset
    that fits, so both trades resolve to owner at full confidence."""
    _isolate_db(tmp_path, monkeypatch)
    with db.get_conn() as conn:
        conn.execute(
            "INSERT INTO player_snapshots (username, fetched_at, elix_balance, portfolio_elix) "
            "VALUES ('owner', '2026-01-01T00:00:00+00:00', 5000000.0, 5000000.0)"
        )
        conn.execute(
            "INSERT INTO player_snapshots (username, fetched_at, elix_balance, portfolio_elix) "
            "VALUES ('owner', '2026-01-01T00:03:00+00:00', 3750000.0, 3750000.0)"
        )

    trade_a = {
        "at": "2026-01-01T00:01:00Z", "side": "buy", "ticker": "CLOAK",
        "token_amount": 4200.0, "elix_amount": 1000000.0,
    }
    trade_b = {
        "at": "2026-01-01T00:02:00Z", "side": "buy", "ticker": "CLOAK",
        "token_amount": 1050.0, "elix_amount": 250000.0,
    }
    result = anon_match.candidates_for_page([trade_a, trade_b])

    for trade in (trade_a, trade_b):
        key = anon_match.trade_key(trade)
        assert result[key]["status"] == "matched"
        assert result[key]["candidates"] == [{"username": "owner", "confidence_pct": 100.0}]


def test_subset_sum_stays_ambiguous_when_multiple_subsets_tie(tmp_path, monkeypatch):
    """Three 500,000 trades share one bracket with a 1,000,000 residual --
    all three 2-of-3 subsets sum to exactly 1,000,000, so it's genuinely
    indistinguishable which pair (if either) actually happened."""
    _isolate_db(tmp_path, monkeypatch)
    with db.get_conn() as conn:
        conn.execute(
            "INSERT INTO player_snapshots (username, fetched_at, elix_balance, portfolio_elix) "
            "VALUES ('owner', '2026-01-01T00:00:00+00:00', 5000000.0, 5000000.0)"
        )
        conn.execute(
            "INSERT INTO player_snapshots (username, fetched_at, elix_balance, portfolio_elix) "
            "VALUES ('owner', '2026-01-01T00:04:00+00:00', 4000000.0, 4000000.0)"
        )

    trades = [
        {"at": f"2026-01-01T00:0{i}:00Z", "side": "buy", "ticker": "CLOAK",
         "token_amount": 2100.0, "elix_amount": 500000.0}
        for i in (1, 2, 3)
    ]
    result = anon_match.candidates_for_page(trades)

    for trade in trades:
        assert result[anon_match.trade_key(trade)] == {"status": "ambiguous", "candidates": []}


def test_confidence_reflects_match_closeness_not_auto_100(tmp_path, monkeypatch):
    """A residual 1% off the trade's own elix_amount (within the 2%
    tolerance, but not exact) should score below 100 -- confidence must
    convey match quality, not just 'this candidate survived'."""
    _isolate_db(tmp_path, monkeypatch)
    with db.get_conn() as conn:
        conn.execute(
            "INSERT INTO player_snapshots (username, fetched_at, elix_balance, portfolio_elix) "
            "VALUES ('owner', '2026-01-01T00:00:00+00:00', 5000000.0, 5000000.0)"
        )
        conn.execute(
            "INSERT INTO player_snapshots (username, fetched_at, elix_balance, portfolio_elix) "
            "VALUES ('owner', '2026-01-01T00:03:00+00:00', 4010000.0, 4010000.0)"
        )

    trade = {
        "at": "2026-01-01T00:01:00Z", "side": "buy", "ticker": "CLOAK",
        "token_amount": 4200.0, "elix_amount": 1000000.0,
    }
    result = anon_match.candidates_for_page([trade])

    key = anon_match.trade_key(trade)
    assert result[key]["status"] == "matched"
    assert result[key]["candidates"] == [{"username": "owner", "confidence_pct": 50.0}]


def test_two_candidates_are_independent_not_renormalized(tmp_path, monkeypatch):
    """One anonymous trade sits in two different players' brackets: alice's
    balance drop matches it exactly (100.0), bob's is 1% off but still
    within tolerance (50.0, same math as
    test_confidence_reflects_match_closeness_not_auto_100). The returned
    candidates must be independent scores, NOT a renormalized pair summing
    to 100 (e.g. NOT [66.7, 33.3])."""
    _isolate_db(tmp_path, monkeypatch)
    with db.get_conn() as conn:
        conn.execute(
            "INSERT INTO player_snapshots (username, fetched_at, elix_balance, portfolio_elix) "
            "VALUES ('alice', '2026-01-01T00:00:00+00:00', 5000000.0, 5000000.0)"
        )
        conn.execute(
            "INSERT INTO player_snapshots (username, fetched_at, elix_balance, portfolio_elix) "
            "VALUES ('alice', '2026-01-01T00:03:00+00:00', 4000000.0, 4000000.0)"
        )
        conn.execute(
            "INSERT INTO player_snapshots (username, fetched_at, elix_balance, portfolio_elix) "
            "VALUES ('bob', '2026-01-01T00:00:00+00:00', 5000000.0, 5000000.0)"
        )
        conn.execute(
            "INSERT INTO player_snapshots (username, fetched_at, elix_balance, portfolio_elix) "
            "VALUES ('bob', '2026-01-01T00:03:00+00:00', 4010000.0, 4010000.0)"
        )

    trade = {
        "at": "2026-01-01T00:01:00Z", "side": "buy", "ticker": "CLOAK",
        "token_amount": 4200.0, "elix_amount": 1000000.0,
    }
    result = anon_match.candidates_for_page([trade])

    key = anon_match.trade_key(trade)
    assert result[key]["status"] == "matched"
    assert result[key]["candidates"] == [
        {"username": "alice", "confidence_pct": 100.0},
        {"username": "bob", "confidence_pct": 50.0},
    ]


def test_bracket_occupant_cap_still_resolves_a_lone_singleton_match(tmp_path, monkeypatch):
    """With the cap lowered to 2, a bracket occupied by 3 trades skips
    multi-trade subset combinations entirely -- but the one trade whose
    OWN amount matches the residual alone still resolves."""
    _isolate_db(tmp_path, monkeypatch)
    monkeypatch.setattr(anon_match, "MAX_BRACKET_OCCUPANTS", 2)
    with db.get_conn() as conn:
        conn.execute(
            "INSERT INTO player_snapshots (username, fetched_at, elix_balance, portfolio_elix) "
            "VALUES ('owner', '2026-01-01T00:00:00+00:00', 5000000.0, 5000000.0)"
        )
        conn.execute(
            "INSERT INTO player_snapshots (username, fetched_at, elix_balance, portfolio_elix) "
            "VALUES ('owner', '2026-01-01T00:04:00+00:00', 4000000.0, 4000000.0)"
        )

    trade_match = {
        "at": "2026-01-01T00:01:00Z", "side": "buy", "ticker": "CLOAK",
        "token_amount": 4200.0, "elix_amount": 1000000.0,
    }
    trade_other_1 = {
        "at": "2026-01-01T00:02:00Z", "side": "buy", "ticker": "CLOAK",
        "token_amount": 2100.0, "elix_amount": 500000.0,
    }
    trade_other_2 = {
        "at": "2026-01-01T00:03:00Z", "side": "buy", "ticker": "CLOAK",
        "token_amount": 1260.0, "elix_amount": 300000.0,
    }
    result = anon_match.candidates_for_page([trade_match, trade_other_1, trade_other_2])

    key = anon_match.trade_key(trade_match)
    assert result[key]["status"] == "matched"
    assert result[key]["candidates"] == [{"username": "owner", "confidence_pct": 100.0}]
    assert result[anon_match.trade_key(trade_other_1)]["status"] == "no_match"
    assert result[anon_match.trade_key(trade_other_2)]["status"] == "no_match"


def test_bracket_occupant_cap_forgoes_multi_trade_resolution(tmp_path, monkeypatch):
    """Same residual-fits-a-pair-sum setup as
    test_subset_sum_resolves_two_trades_sharing_one_bracket, but a third
    unrelated trade pushes occupancy over a cap of 2 -- so the 2-trade
    combination that WOULD resolve cleanly is never tried, and all three
    trades come back unresolved."""
    _isolate_db(tmp_path, monkeypatch)
    monkeypatch.setattr(anon_match, "MAX_BRACKET_OCCUPANTS", 2)
    with db.get_conn() as conn:
        conn.execute(
            "INSERT INTO player_snapshots (username, fetched_at, elix_balance, portfolio_elix) "
            "VALUES ('owner', '2026-01-01T00:00:00+00:00', 5000000.0, 5000000.0)"
        )
        conn.execute(
            "INSERT INTO player_snapshots (username, fetched_at, elix_balance, portfolio_elix) "
            "VALUES ('owner', '2026-01-01T00:04:00+00:00', 4000000.0, 4000000.0)"
        )

    trade_a = {
        "at": "2026-01-01T00:01:00Z", "side": "buy", "ticker": "CLOAK",
        "token_amount": 2940.0, "elix_amount": 700000.0,
    }
    trade_b = {
        "at": "2026-01-01T00:02:00Z", "side": "buy", "ticker": "CLOAK",
        "token_amount": 1260.0, "elix_amount": 300000.0,
    }
    trade_c = {
        "at": "2026-01-01T00:03:00Z", "side": "buy", "ticker": "CLOAK",
        "token_amount": 3780.0, "elix_amount": 900000.0,
    }
    result = anon_match.candidates_for_page([trade_a, trade_b, trade_c])

    for trade in (trade_a, trade_b, trade_c):
        assert result[anon_match.trade_key(trade)]["status"] == "no_match"
