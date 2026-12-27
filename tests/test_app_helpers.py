"""Direct unit tests for the pure helpers extracted from app.py's
token_full/player_full route handlers (see issue #134) -- these test the
aggregation/merge/dedup logic in isolation from the HTTP layer."""

import time

import app as flaskapp


def test_aggregate_trade_totals_groups_and_sorts_by_volume():
    trades = [
        {"trader": "alice", "elix_amount": 10.0, "anonymous": 0},
        {"trader": "alice", "elix_amount": 5.0, "anonymous": 0},
        {"trader": "bob", "elix_amount": 100.0, "anonymous": 0},
    ]
    result = flaskapp._aggregate_trade_totals(
        trades, "trader", lambda t: "anonymous" if t["anonymous"] else t["trader"]
    )
    assert result[0] == {"trader": "bob", "trades": 1, "elix_volume": 100.0}
    assert result[1] == {"trader": "alice", "trades": 2, "elix_volume": 15.0}


def test_aggregate_trade_totals_respects_limit():
    trades = [{"trader": f"p{i}", "elix_amount": float(i), "anonymous": 0} for i in range(15)]
    result = flaskapp._aggregate_trade_totals(trades, "trader", lambda t: t["trader"], limit=10)
    assert len(result) == 10
    assert result[0]["trader"] == "p14"


def test_aggregate_trade_totals_none_elix_amount_treated_as_zero():
    trades = [{"trader": "alice", "elix_amount": None, "anonymous": 0}]
    result = flaskapp._aggregate_trade_totals(trades, "trader", lambda t: t["trader"])
    assert result[0]["elix_volume"] == 0


def test_holders_with_pct_supply_computes_percentage():
    holders = [{"holder": "alice", "balance": 50}, {"holder": "bob", "balance": 150}]
    result = flaskapp._holders_with_pct_supply(holders, circulating=200)
    assert result[0]["holder"] == "bob"
    assert result[0]["pct_supply"] == 75.0
    assert result[1]["pct_supply"] == 25.0


def test_holders_with_pct_supply_none_when_circulating_unknown():
    holders = [{"holder": "alice", "balance": 50}]
    assert flaskapp._holders_with_pct_supply(holders, circulating=None)[0]["pct_supply"] is None


def test_holders_with_pct_supply_none_when_circulating_zero():
    holders = [{"holder": "alice", "balance": 50}]
    assert flaskapp._holders_with_pct_supply(holders, circulating=0)[0]["pct_supply"] is None


def test_merge_live_trades_dedups_overlap_and_sorts_newest_first():
    stored = [{"at": "2026-01-01T00:00:00Z", "trader": "alice", "ticker": "ORBIT", "token_amount": 10, "side": "buy"}]
    live = [
        {"at": "2026-01-01T00:00:00Z", "trader": "alice", "ticker": "ORBIT", "token_amount": 10, "side": "buy"},
        {"at": "2026-01-02T00:00:00Z", "trader": "alice", "ticker": "ORBIT", "token_amount": 5, "side": "sell"},
    ]
    result = flaskapp._merge_live_trades(stored, live)
    assert len(result) == 2
    assert result[0]["at"] == "2026-01-02T00:00:00Z"


def test_apscheduler_routine_logging_suppressed():
    import logging

    assert logging.getLogger("apscheduler").level == logging.WARNING


def test_scheduler_does_not_eagerly_refresh_market_heatmap():
    callback_names = {args[0].__name__ for args, _ in flaskapp.scheduler.jobs}

    assert "_refresh_heatmap" not in callback_names
    assert "_fetch_and_store_and_refresh" not in callback_names
    assert "_poll_watchlist_and_refresh" not in callback_names
    assert "_sweep_token_details_and_refresh" not in callback_names
    assert "_refresh_stock_heatmap" not in callback_names


def test_ttl_cache_get_reuses_value_within_ttl():
    cache = flaskapp._TTLCache(ttl_seconds=60)
    calls = []

    assert cache.get(lambda: calls.append("first") or {"value": 1}) == {"value": 1}
    assert cache.get(lambda: calls.append("second") or {"value": 2}) == {"value": 1}
    assert calls == ["first"]


def test_ttl_cache_serves_stale_value_during_refresh_window():
    """get() should serve the last snapshot while a lock holder is actively
    recomputing -- not merely because the TTL has expired (regression: an
    earlier version returned stale data unconditionally, which meant the
    recompute branch below was unreachable and TTL never expired anything).
    Acquires the lock directly rather than via a real contending thread --
    .locked() doesn't care which thread holds it, and a prior version using
    a real thread + wall-clock wait occasionally failed on a slow CI runner
    that hadn't scheduled the thread yet within the wait's timeout."""
    cache = flaskapp._TTLCache(ttl_seconds=60)
    cache.get(lambda: {"value": 1})
    cache._computed_at = time.monotonic() - 3600  # expired; NOT 0 -- monotonic counts from boot, and a fresh CI runner can be <60s up

    cache._lock.acquire()
    try:
        assert cache.get(lambda: {"value": 3}) == {"value": 1}
    finally:
        cache._lock.release()

    # Lock released, TTL still expired -- next call recomputes normally.
    assert cache.get(lambda: {"value": 2}) == {"value": 2}


def test_ttl_cache_get_recomputes_once_ttl_expires_with_no_contention():
    """Regression test: get() must actually recompute past its very first
    call once the TTL expires, not just serve the initial snapshot forever
    (see #undocumented -- this exact bug froze the market heatmap cache from
    boot, unnoticed at the time)."""
    cache = flaskapp._TTLCache(ttl_seconds=60)
    cache.get(lambda: {"value": 1})
    cache._computed_at = time.monotonic() - 3600  # expired; NOT 0 -- monotonic counts from boot, and a fresh CI runner can be <60s up

    assert cache.get(lambda: {"value": 2}) == {"value": 2}


def test_keyed_ttl_cache_prunes_idle_locks_for_uncached_keys():
    """Keys are request-supplied (tickers/usernames, incl. 404s that never
    get cached) -- per-key locks must not grow without bound."""
    cache = flaskapp._KeyedTTLCache(ttl_seconds=60, max_entries=2)
    cache.set("kept", 1)
    held = cache.lock_for("held")
    held.acquire()
    try:
        for i in range(20):
            cache.lock_for(f"miss-{i}")
        assert len(cache._key_locks) <= 4
        assert cache.lock_for("held") is held
    finally:
        held.release()
