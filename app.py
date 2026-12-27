import logging
import math
import os
import re
import sqlite3
import tempfile
import threading
import time
from collections import OrderedDict
from datetime import datetime, timedelta, timezone

from flask import Flask, abort, jsonify, make_response, render_template, request, send_file, send_from_directory, after_this_request
from werkzeug.exceptions import NotFound
from werkzeug.middleware.proxy_fix import ProxyFix
from apscheduler.executors.pool import ThreadPoolExecutor
from apscheduler.schedulers.background import BackgroundScheduler

import anon_match
import auth
import config
import db
import notifications
import payments
import poller
import pro_pricing
import stats
import token_owner
from ratelimit import RateLimiter
from db import (
    init_db, get_conn, latest_token_prices,
    latest_player_snapshots, player_history, latest_player_holdings,
    latest_token_detail, latest_token_detail_for, latest_ticker_holders,
    elix_tiers_history, liquidity_security_history, data_collection_start,
    token_price_history, top_tokens_history, chart_points_history,
    dex_trades_for_ticker, dex_trades_for_trader, elix_trades_for_trader,
    feed_page, anonymous_trades_page, market_heatmap, token_creation_events,
    attribute_anonymous_buybacks, payment_transactions_page,
    known_tickers, known_players,
    latest_stock_prices, latest_stock_price_for, stock_price_history_for, stock_index_history,
    stock_market_heatmap, stock_structure, stock_market_situation, stock_returns_correlation, stock_volatility_regime, stock_player_order_flow,
    stock_poll_coverage, stock_whale_trades, stock_whale_trades_for, stock_short_interest, stock_trend_classification, stock_trade_feed_page,
    stock_impact_persistence, stock_price_anomalies, stock_price_anomaly_history_for,
    stock_ai_persona_list, stock_trader_trades, stock_trade_feed_earliest_at,
    stock_persona_drift_summary, stock_persona_drift_row, stock_persona_daily_activity, stock_persona_net_flow,
    stock_baseline_check, stock_baseline_recompute, stock_health,
    earnings_upcoming_all, earnings_history_for, earnings_history_all, stock_earnings_reaction_study,
    latest_gem_prices, latest_gem_price_for, gem_price_history_for, gem_event_history_for, gem_index_history,
    gem_market_structure, gem_reserve_ratio_identity, gem_stock_sector_correlation,
    latest_gem_commodities, latest_economy_snapshot,
    current_display_name, recent_login_events, refund_health,
    record_action, recent_action_log,
    registered_accounts, grant_admin, revoke_admin,
    grant_stock_access, revoke_stock_access, grant_gem_access, revoke_gem_access,
    add_starred, remove_starred, list_starred,
    has_secret_access, grant_secret_access, revoke_secret_access,
    get_user_settings, update_user_settings,
    list_notifications, unread_notification_count, mark_notification_read,
    mark_all_notifications_read, notifications_page,
)
from poller import fetch_and_store, poll_watchlist, sweep_token_details, sweep_player_details, WATCHED_PLAYERS, WATCHED_TOKENS
from stock_poller import sweep_stock_earnings, sweep_stock_prices, sweep_stock_trades
from gem_poller import sweep_gem_prices, sweep_gem_price_history
from terminal_poller import (
    sweep_gem_commodities, sweep_economy, sweep_markets, MARKETS_SWEEP_SECONDS,
    sweep_obsidian, OBSIDIAN_SWEEP_SECONDS, sweep_hourly_bars, BARS_SWEEP_SECONDS,
)
import market_poller

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")

# APScheduler logs a "Running job ..." + "... executed successfully" pair
# at INFO for every single job tick -- with sweep_stock_trades on a 5s
# interval, that's the single biggest contributor to journald volume.
# WARNING+ (misfires, executor errors) still comes through; this only
# silences the routine per-tick chatter. See
# the internal design notes.
logging.getLogger("apscheduler").setLevel(logging.WARNING)

logger = logging.getLogger("app")

app = Flask(__name__)
app.config["MAX_CONTENT_LENGTH"] = 5_000_000  # no route takes uploads; caps JSON bodies
# Caddy (see README.md) sits in front of gunicorn as the one reverse
# proxy hop in this deployment -- x_for=1 tells Werkzeug to trust exactly
# the rightmost X-Forwarded-For entry as the one Caddy itself appended
# (the real client IP it saw), regardless of anything a client tries to
# prepend into that header itself. Without this, request.remote_addr
# would see Caddy's own loopback connection for every request once TLS
# is live, silently defeating auth.py's per-IP login rate limiter.
app.wsgi_app = ProxyFix(app.wsgi_app, x_for=1)
init_db()

FRONTEND_DIST = os.path.join(os.path.dirname(__file__), "frontend", "dist")

POLL_SECONDS = config.POLL_SECONDS
TOKEN_SWEEP_SECONDS = config.TOKEN_SWEEP_SECONDS
PLAYER_SWEEP_SECONDS = config.PLAYER_SWEEP_SECONDS
SWEEP_STAGGER_SECONDS = 150
STOCK_SWEEP_SECONDS = config.STOCK_SWEEP_SECONDS
STOCK_TRADE_SWEEP_SECONDS = config.STOCK_TRADE_SWEEP_SECONDS
GEM_SWEEP_SECONDS = config.GEM_SWEEP_SECONDS
EARNINGS_SWEEP_SECONDS = config.EARNINGS_SWEEP_SECONDS
TERMINAL_SWEEP_SECONDS = config.TERMINAL_SWEEP_SECONDS
TOKEN_UNIVERSE_SWEEP_SECONDS = config.TOKEN_UNIVERSE_SWEEP_SECONDS
TOKEN_OWNER_SWEEP_SECONDS = config.TOKEN_OWNER_SWEEP_SECONDS
STOCK_BASELINE_CHECK_SECONDS = config.STOCK_BASELINE_CHECK_SECONDS
STOCK_BASELINE_RECOMPUTE_SECONDS = config.STOCK_BASELINE_RECOMPUTE_SECONDS
STOCK_SIGNAL_CHECK_SECONDS = config.STOCK_SIGNAL_CHECK_SECONDS


class _TTLCache:
    """Caches one no-argument compute_fn's result for ttl_seconds, so that N
    concurrent callers within the window cost at most one real computation
    instead of N. Only makes sense for a result that's identical for every
    caller (no per-request/per-user variation) -- see call sites below."""

    def __init__(self, ttl_seconds: float):
        self._ttl = ttl_seconds
        self._data = None
        self._computed_at = 0.0
        self._lock = threading.Lock()

    def get(self, compute_fn):
        now = time.monotonic()
        if self._data is not None and now - self._computed_at < self._ttl:
            return self._data
        # Someone else already holds the lock recomputing (an expensive
        # projection) -- serve the last snapshot while that finishes instead
        # of making every concurrent caller wait behind the same cold
        # computation. Checking the lock itself (rather than just "do we
        # have old data") is what makes this a stale-while-revalidate cache
        # instead of a permanently-frozen one -- an unconditional check here
        # previously meant the block below was unreachable after the first
        # call, so the TTL never actually expired anything (see #undocumented,
        # found investigating a heatmap tile stuck on a stale snapshot).
        if self._data is not None and self._lock.locked():
            return self._data
        with self._lock:
            now = time.monotonic()
            if self._data is not None and now - self._computed_at < self._ttl:
                return self._data
            self._data = compute_fn()
            self._computed_at = time.monotonic()
            return self._data

    def reset(self):
        with self._lock:
            self._data = None
            self._computed_at = 0.0


# Whole-market results are cached for request bursts. Pollers intentionally do
# not refresh them: the heatmap query is expensive enough to stay request-side.
HEATMAP_CACHE_SECONDS = 30
TOKEN_LIST_CACHE_SECONDS = 60
_heatmap_cache = _TTLCache(ttl_seconds=HEATMAP_CACHE_SECONDS)
_stock_heatmap_cache = _TTLCache(ttl_seconds=HEATMAP_CACHE_SECONDS)
_elix_holders_cache = _TTLCache(ttl_seconds=TOKEN_LIST_CACHE_SECONDS)
_elix_candles_cache = _TTLCache(ttl_seconds=TOKEN_LIST_CACHE_SECONDS)
# A separate instance, not a shared one: _TTLCache holds a single _data slot,
# so one instance can only ever cache one function's result. require_stock_access
# still runs per-request, so caching the payload doesn't widen access -- the
# cached value is identical for every caller who is allowed in, same as the
# crypto heatmap route.
_tokens_all_cache = _TTLCache(ttl_seconds=TOKEN_LIST_CACHE_SECONDS)


# Bare defaults are a 10-thread pool + misfire_grace_time=1s. With ~21 jobs and
# 12 of them armed to fire at process start, any tick that can't grab a thread
# within 1s is silently skipped ("run time was missed") -- including
# sweep_stock_trades's 5s cadence, which exists specifically because upstream
# /trades/recent is a cursorless rolling window, so a skipped tick there is
# unrecoverable trade loss, not just a late poll.
scheduler = BackgroundScheduler(
    job_defaults={"misfire_grace_time": 30, "coalesce": True},
    # "payments": refund/login/Pro reconciles get their own threads, so jobs
    # waiting out a upstream_budget pause can never starve them of the default pool.
    executors={"default": ThreadPoolExecutor(20), "payments": ThreadPoolExecutor(4)},
)
# First run right away but in the background (not synchronously at import):
# a upstream_budget pause can wait up to 60 s, longer than gunicorn's boot timeout.
scheduler.add_job(fetch_and_store, "interval", seconds=POLL_SECONDS, next_run_time=datetime.now())
scheduler.start()

if WATCHED_PLAYERS or WATCHED_TOKENS:
    scheduler.add_job(poll_watchlist, "interval", seconds=POLL_SECONDS, next_run_time=datetime.now())


# Unlike the other pollers above, don't also call sweep_token_details()
# synchronously right after scheduling it -- sweeping the full known-ticker
# universe serially (measured ~100-300ms/ticker upstream) risks exceeding
# gunicorn's default 30s worker boot timeout as that universe keeps growing
# (see docs/engineering-notes.md/the design spec), causing crash-loops on deploy. Instead,
# let APScheduler fire the first run immediately in the *background* via
# next_run_time, same interval cadence either way.
# Starts SWEEP_STAGGER_SECONDS after the player sweep so the two full-universe
# sweeps never begin together on the game's shared public budget (upstream_budget.py).
scheduler.add_job(
    sweep_token_details, "interval", seconds=TOKEN_SWEEP_SECONDS,
    next_run_time=datetime.now() + timedelta(seconds=SWEEP_STAGGER_SECONDS),
)

# Same reasoning as sweep_token_details() above -- let APScheduler fire the
# first run immediately in the background via next_run_time rather than
# calling this synchronously at import time.
scheduler.add_job(
    sweep_player_details, "interval", seconds=PLAYER_SWEEP_SECONDS, next_run_time=datetime.now()
)

# New economy, unrelated to sweep_token_details/sweep_player_details's
# per-item loop -- GET /prices returns every ticker in one call, so this
# is cheap regardless of cadence. Still uses next_run_time (background,
# not synchronous-at-import) for consistency with the sweep_* jobs
# above, rather than mixing scheduling styles without a real reason.
scheduler.add_job(
    sweep_stock_prices, "interval", seconds=STOCK_SWEEP_SECONDS, next_run_time=datetime.now()
)

# Trade-tape sweep -- a fixed-size 50-row rolling window with no cursor,
# so this needs a much tighter cadence than the price sweep to avoid
# losing trades between polls. See STOCK_TRADE_SWEEP_SECONDS in
# config.py and the internal design notes.
scheduler.add_job(
    sweep_stock_trades, "interval", seconds=STOCK_TRADE_SWEEP_SECONDS, next_run_time=datetime.now()
)

# Earnings release monthly, so this runs far less often than the price/
# trade sweeps -- see EARNINGS_SWEEP_SECONDS in config.py and
# the internal design notes.
scheduler.add_job(
    sweep_stock_earnings, "interval", seconds=EARNINGS_SWEEP_SECONDS, next_run_time=datetime.now()
)

# Gem market -- another single-call-covers-everything economy, same
# reasoning as sweep_stock_prices above. See
# the internal design notes.
scheduler.add_job(
    sweep_gem_prices, "interval", seconds=GEM_SWEEP_SECONDS, next_run_time=datetime.now()
)

# One-time-per-process-start gap-recovery backfill, NOT a recurring job --
# sweep_gem_prices() (above) is the ongoing/primary source of
# gem_price_history now. This just fills whatever gap opened up while
# this process wasn't running, bounded by upstream's ~1h history window.
# See sweep_gem_price_history()'s docstring for why this changed from a
# recurring job.
scheduler.add_job(sweep_gem_price_history, "date", run_date=datetime.now())

# One-time-per-process-start deep seed of token_prices from the authed
# chart endpoint (range=all + range=1w per ticker). NOT recurring:
# sweep_token_details() already keeps token_detail (and thus
# db.token_price_history) current going forward -- this only backfills the
# deep history that table can't reconstruct, and is idempotent
# (INSERT OR IGNORE on (ticker, fetched_at)) so a restart re-running it is a
# harmless no-op. Same "date" trigger idiom as sweep_gem_price_history above.
scheduler.add_job(token_owner.run_token_price_history_backfill, "date", run_date=datetime.now())

# One-time-per-process-start backfill of ELIX's own price history
# (chart_points) from GET /obsidian/elix/chart?range=all -- the same
# endpoint the in-game client uses for its all-time graph. Only reaches
# further back than data_collection_start() (poller.store_overview's live
# 30s poll is the ongoing/primary source and stays untouched); see
# backfill_elix_price_history()'s docstring for the earliest-point bound.
# Same "date" trigger idiom, and same reason it isn't a recurring job, as
# sweep_gem_price_history/run_token_price_history_backfill above.
scheduler.add_job(token_owner.backfill_elix_price_history, "date", run_date=datetime.now())

# Upstream-computed summary endpoints, not a trade tape -- see
# TERMINAL_SWEEP_SECONDS in config.py and
# the internal design notes ideas
# #22/#24.
scheduler.add_job(
    sweep_gem_commodities, "interval", seconds=TERMINAL_SWEEP_SECONDS, next_run_time=datetime.now()
)
scheduler.add_job(
    sweep_economy, "interval", seconds=TERMINAL_SWEEP_SECONDS, next_run_time=datetime.now()
)
scheduler.add_job(
    sweep_markets, "interval", seconds=MARKETS_SWEEP_SECONDS,
    next_run_time=datetime.now() + timedelta(seconds=60),
)
scheduler.add_job(
    sweep_obsidian, "interval", seconds=OBSIDIAN_SWEEP_SECONDS,
    next_run_time=datetime.now() + timedelta(seconds=75),
)
def _register_network_jobs(sched):
    """Obsidian Network boards collection jobs; no-op under the kill switch."""
    if not config.NETWORK_POLLING_ENABLED:
        return
    import network_poller as npl
    base = {"max_instances": 1, "coalesce": True}
    cron = {**base, "timezone": "UTC", "misfire_grace_time": 3600}
    boot = datetime.now(timezone.utc) + timedelta(seconds=120)
    # Hourly jobs: staggered first runs so a boot isn't a 1 h blind spot (and calls never burst).
    first = {"network_names_market": 150, "network_relay_map": 180,
             "network_names_new_players": 210, "network_names_head_start": 240}
    for fn, jid, kind, kw in (
        (npl.run_names_feed, "network_names_feed", "interval", {"seconds": 60}),  # self-paces via _feed_due
        (npl.refresh_names_queue, "network_names_queue", "interval", {"seconds": 60}),
        (npl.queue_new_player_names, "network_names_new_players", "interval", {"hours": 1}),
        (npl.poll_names_market, "network_names_market", "interval", {"hours": 1}),
        (npl.poll_relay_map, "network_relay_map", "interval", {"hours": 1}),
        (npl.run_names_head_start, "network_names_head_start", "interval", {"hours": 1}),
        (npl.sweep_relays, "network_relay_sweep_0030", "cron", {"hour": 0, "minute": 30, **cron}),
        (npl.sweep_relays, "network_relay_sweep_0600", "cron", {"hour": 6, "minute": 0, **cron}),
        (npl.daily_names_pass, "network_names_daily", "cron", {"hour": 1, "minute": 0, **cron}),
        (npl.seed_names_registry, "network_names_seed", "date", {"run_date": boot}),
        (npl.sweep_relays_if_overdue, "network_relay_sweep_overdue", "date", {"run_date": boot}),
    ):
        if jid in first:
            kw = {**kw, "next_run_time": datetime.now() + timedelta(seconds=first[jid])}
        sched.add_job(fn, kind, id=jid, **{**base, **kw})


_register_network_jobs(scheduler)

# ~22 spaced calls (~25s) per run; the first run backfills upstream's
# ~30-day hourly window, so it starts soon after boot.
scheduler.add_job(
    sweep_hourly_bars, "interval", seconds=BARS_SWEEP_SECONDS,
    next_run_time=datetime.now() + timedelta(seconds=90),
)

# Authed market polls (owner's account) -- see market_poller's call budget.
# Staggered first runs + jitter so authed traffic never bursts.
scheduler.add_job(market_poller.sweep_pawn_rate, "interval", seconds=market_poller.PAWN_RATE_SECONDS,
                  jitter=market_poller.JITTER_SECONDS, next_run_time=datetime.now() + timedelta(seconds=20))
scheduler.add_job(market_poller.sweep_commission_pool, "interval", seconds=market_poller.COMMISSION_POOL_SECONDS,
                  jitter=market_poller.JITTER_SECONDS, next_run_time=datetime.now() + timedelta(seconds=140))
scheduler.add_job(market_poller.backfill_pawn_sales_chunk, "interval", seconds=market_poller.LEDGER_BACKFILL_SECONDS,
                  jitter=market_poller.JITTER_SECONDS, next_run_time=datetime.now() + timedelta(minutes=5))
scheduler.add_job(market_poller.poll_pawn_sales, "interval", seconds=market_poller.PAWN_SALES_POLL_SECONDS,
                  jitter=market_poller.JITTER_SECONDS, next_run_time=datetime.now() + timedelta(minutes=7))
scheduler.add_job(market_poller.sweep_hall_of_tape_ids, "interval", seconds=market_poller.HALL_OF_TAPE_SECONDS,
                  jitter=market_poller.JITTER_SECONDS, next_run_time=datetime.now() + timedelta(minutes=9))
scheduler.add_job(market_poller.sweep_player_lookups, "interval", seconds=market_poller.PLAYER_LOOKUP_SECONDS,
                  jitter=market_poller.JITTER_SECONDS, next_run_time=datetime.now() + timedelta(minutes=13))
scheduler.add_job(market_poller.sweep_media_feed_ids, "interval", seconds=market_poller.MEDIA_FEED_SECONDS,
                  jitter=market_poller.JITTER_SECONDS, next_run_time=datetime.now() + timedelta(minutes=15))
scheduler.add_job(market_poller.sweep_token_directory_extra, "interval", seconds=market_poller.TOKEN_DIRECTORY_SECONDS,
                  jitter=market_poller.JITTER_SECONDS, next_run_time=datetime.now() + timedelta(minutes=11))
scheduler.add_job(market_poller.sweep_token_search_universe, "interval", seconds=market_poller.TOKEN_SEARCH_SECONDS,
                  jitter=market_poller.JITTER_SECONDS, next_run_time=datetime.now() + timedelta(minutes=17))
# Public data-only collectors (no UI): admin DB export buckets only, never EXPORTABLE_TABLES.
scheduler.add_job(market_poller.sweep_companies, "interval", seconds=market_poller.COMPANIES_SECONDS,
                  jitter=market_poller.JITTER_SECONDS, next_run_time=datetime.now() + timedelta(minutes=19))
scheduler.add_job(market_poller.sweep_stock_flow, "interval", seconds=market_poller.STOCK_FLOW_SECONDS,
                  jitter=market_poller.JITTER_SECONDS, next_run_time=datetime.now() + timedelta(minutes=21))
scheduler.add_job(market_poller.sweep_dividends_cards_fortune, "interval", seconds=market_poller.DAILY_PUBLIC_SECONDS,
                  jitter=market_poller.JITTER_SECONDS, next_run_time=datetime.now() + timedelta(minutes=23))

# Obsidian token-universe directory poll -- one authed call per cycle, same
# background-first-run rationale as the sweep_* jobs above. See
# the internal design notes.
scheduler.add_job(
    token_owner.sweep_token_universe, "interval",
    seconds=TOKEN_UNIVERSE_SWEEP_SECONDS, next_run_time=datetime.now(),
)

# Hourly per-token owner/tokenomics snapshot sweep -- full known-ticker
# universe, thread-pooled fetch, so background-first-run like the other
# sweeps.
scheduler.add_job(
    token_owner.sweep_token_owner_snapshots, "interval",
    seconds=TOKEN_OWNER_SWEEP_SECONDS, next_run_time=datetime.now(),
)

# Statistical process control over the stock economy -- reads only data
# already collected, no upstream calls. next_run_time bootstraps a fresh
# deploy in order: the first check writes observations with a null baseline,
# the first recompute turns them into seed baselines. See
# the internal design notes.
scheduler.add_job(
    stock_baseline_check, "interval", seconds=STOCK_BASELINE_CHECK_SECONDS,
    next_run_time=datetime.now(),
)
scheduler.add_job(
    stock_baseline_recompute, "interval", seconds=STOCK_BASELINE_RECOMPUTE_SECONDS,
    next_run_time=datetime.now() + timedelta(minutes=1),
)



scheduler.add_job(auth.retry_pending_refunds, "interval", seconds=60, executor="payments")
scheduler.add_job(auth.reconcile_stale_pending_logins, "interval", seconds=60, executor="payments")
scheduler.add_job(auth.reconcile_pending_pro_purchases, "interval", seconds=60, executor="payments")
scheduler.add_job(
    auth.check_pro_expiring_notifications, "interval", seconds=60 * 60 * 24,
    next_run_time=datetime.now() + timedelta(minutes=3),
)


def _evict_rate_limit_entries() -> None:
    """See issue #145 -- purges empty per-IP entries from every in-memory
    rate limiter in the process so they don't grow unbounded over the life
    of the long-running single worker."""
    auth.evict_stale_rate_limit_entries()
    _player_live_lookup_limiter.evict_stale()
    _feed_limiter.evict_stale()
    _export_limiter.evict_stale()


scheduler.add_job(_evict_rate_limit_entries, "interval", seconds=60)
scheduler.add_job(auth.prune_old_records, "interval", seconds=60 * 60)

# Daily heuristic scan for in-game player renames -- reads only
# player_snapshots + player_identity_links, no upstream calls, and only
# ever inserts 'pending' rows for owner review (never auto-merges). See
# the internal design notes.
scheduler.add_job(
    db.detect_rename_candidates, "interval", seconds=60 * 60 * 24,
    next_run_time=datetime.now() + timedelta(minutes=2),
)
# Same, but from PlayFab-id sightings (player_ids): renames an id confirms, queued
# as pending for the owner too. No upstream calls.
scheduler.add_job(
    db.link_renames_from_player_ids, "interval", seconds=60 * 60 * 24,
    next_run_time=datetime.now() + timedelta(minutes=4),
)
# Re-derives every link's id verdict from what the lookups have stored since (flags an
# approved link whose old name was reused; never changes a link). No upstream calls.
scheduler.add_job(
    db.refresh_link_evidence, "interval", seconds=60 * 60 * 24,
    next_run_time=datetime.now() + timedelta(minutes=6),
)


# Everything the data UI shows is now behind a session: one chokepoint here
# 401s any unauthenticated /api/* request rather than decorating ~40 routes
# individually (and forgetting the next one added). The finer-grained
# auth.require_admin/require_owner/require_stock_access decorators still sit
# on top of this as the next floor. Only /api/auth/* stays open -- the
# landing page needs /api/auth/me and the login endpoints to let anyone in.
# The SPA HTML and built assets are served by the catch-all below (not under
# /api/), so the logged-out landing page still loads.
#
# /api/public/ is the second, deliberately narrow exception: a small,
# explicitly curated marketing teaser for the logged-out landing page (see
# public_landing_stats below). It is NOT a reopening of the general gate --
# anything added under this prefix has to be hand-audited as public, field
# by field, which is exactly why /api/status (payments-ops internals) was
# not simply re-exposed instead.
_PUBLIC_API_PREFIXES = ("/api/auth/", "/api/public/")


@app.before_request
def _require_login_for_api():
    path = request.path
    if not path.startswith("/api/") or path.startswith(_PUBLIC_API_PREFIXES):
        return None
    if auth.current_session(request) is None:
        return jsonify({"error": "not_logged_in"}), 401
    return None


_ACTION_LOG_METHODS = {"POST", "PUT", "PATCH", "DELETE"}


@app.after_request
def _log_mutating_action(response):
    """Owner-only bug-fixing/error-deciphering trail of who did what -- not
    a general request log. Scoped to mutating calls; /api/auth/* is skipped
    since logins/logouts already land in login_events. Never blocks or
    fails the response."""
    path = request.path
    if request.method in _ACTION_LOG_METHODS and path.startswith("/api/") and not path.startswith("/api/auth/"):
        try:
            session = auth.current_session(request)
            if session is not None:
                record_action(
                    session["playfab_id"],
                    session.get("real_playfab_id"),
                    bool(session["is_owner"]),
                    request.method,
                    path,
                    response.status_code,
                    datetime.now(timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z"),
                )
        except Exception:
            logger.exception("failed to record action_log entry for %s %s", request.method, path)
    return response


@app.route("/api/history/price")
def history_price():
    return jsonify(chart_points_history())


@app.route("/api/history/elix-candles")
def history_elix_candles():
    """Hourly ELIX candles; the browser groups them. Not Pro."""
    return jsonify({"candles": _elix_candles_cache.get(db.elix_candles)})


@app.route("/api/tokens/latest")
def tokens_latest():
    with get_conn() as conn:
        latest = conn.execute("SELECT MAX(snapshot_at) AS m FROM top_tokens").fetchone()["m"]
        if not latest:
            return jsonify([])
        rows = conn.execute(
            "SELECT * FROM top_tokens WHERE snapshot_at = ? ORDER BY volume_elix DESC",
            (latest,),
        ).fetchall()
    return jsonify([dict(r) for r in rows])


@app.route("/api/elix-holders")
def elix_holders():
    """Top 10 ELIX holders, ranked by raw ELIX and by total portfolio value
    (#524). Both rankings in one response so the dashboard toggle is
    instant. Free tier: same public data the player pages already show."""
    return jsonify(_elix_holders_cache.get(db.top_elix_holders))


@app.route("/api/history/elix-tiers")
def history_elix_tiers():
    """Wealth distribution over time: top holder, top 2-10, top 11-50, everyone
    else. Free data from the overview payload that was previously dropped."""
    return jsonify(elix_tiers_history())


@app.route("/api/history/liquidity-security")
def history_liquidity_security():
    """Economy-wide health over time: pooled vs secured elix, and how many
    tokens are live/vaulted/timelocked. Also previously-dropped free data."""
    return jsonify(liquidity_security_history())


@app.route("/api/meta")
def meta():
    return jsonify({"data_since": data_collection_start()})


@app.route("/api/public/landing-stats")
def public_landing_stats():
    """Small, curated public teaser for the logged-out landing page.
    Deliberately NOT /api/status's payload -- that carries payments-ops
    internals (refund_health()) plus a whole raw snapshot row, none of which
    belong on a public marketing page. Top tokens reuse the same cached
    heatmap list the (authed) dashboard heatmap already computes
    (db.market_heatmap() via _heatmap_cache), trimmed to the three fields a
    teaser needs. Every field here is hand-audited as public; keep it that
    way if this ever grows."""
    tokens = _heatmap_cache.get(market_heatmap)
    top = sorted(tokens, key=lambda t: t.get("liquidity_elix") or 0, reverse=True)[:5]
    # Landing-only: a token whose latest trade is at/before the 24h cutoff
    # (none since) shows 0.0 instead of null -- its price hasn't moved. No
    # trade at/before the cutoff (younger than 24h, or none) stays null.
    cutoff = (datetime.now(timezone.utc) - timedelta(hours=24)).isoformat(timespec="milliseconds").replace("+00:00", "Z")
    with get_conn() as conn:
        count = conn.execute("SELECT COUNT(*) AS c FROM snapshots").fetchone()["c"]
        last_trade_at = {
            t["ticker"]: conn.execute("SELECT MAX(at) AS m FROM dex_feed WHERE ticker = ?", (t["ticker"],)).fetchone()["m"]
            for t in top
            if t.get("pct_change_1d") is None
        }

    def pct_1d(t):
        if t.get("pct_change_1d") is not None:
            return t["pct_change_1d"]
        last = last_trade_at.get(t["ticker"])
        return 0.0 if last is not None and last <= cutoff else None

    return jsonify({
        "data_since": data_collection_start(),
        "snapshots_collected": count,
        "top_tokens": [
            {
                "ticker": t["ticker"],
                "price": t.get("price"),
                "pct_change_1d": pct_1d(t),
            }
            for t in top
        ],
    })


@app.route("/api/search")
def search():
    """Backs the header's search pill. Case-insensitive substring match
    over known_tickers()/known_players() -- there's no upstream directory
    endpoint for either (confirmed, see docs/engineering-notes.md), so this can only ever
    find a coin/player that's been observed trading at least once, not
    every coin/player that exists in the game. Capped at 8 results each so
    a short, common query (e.g. a single letter) doesn't return everything
    the app has ever seen."""
    q = request.args.get("q", "").strip().lower()
    if not q:
        return jsonify({"tokens": [], "players": []})
    tokens = [t for t in known_tickers() if q in t.lower()][:8]
    players = [p for p in known_players() if q in p.lower()][:8]
    return jsonify({"tokens": tokens, "players": players})


@app.route("/api/tokens/<ticker>/price-history")
def tokens_price_history(ticker):
    """Time series for one ticker, preferring per-trade dex_feed history
    (covers any ticker, real trade timestamps) and falling back to top-5
    leaderboard history (only covers periods where it was in the top 5)."""
    ticker = ticker.upper()
    partner_hist = token_price_history(ticker)
    if partner_hist:
        return jsonify({"source": "dex_feed", "history": partner_hist})
    return jsonify({"source": "top_tokens", "history": top_tokens_history(ticker)})


class _KeyedTTLCache:
    """Same idea as _TTLCache, but keyed (e.g. by ticker/username) for
    endpoints whose expensive result is only identical for callers asking
    about the *same* entity -- a shared link to one popular token/player
    page shouldn't cost N concurrent full computations. Capped at
    max_entries with simple oldest-first eviction so a long-running process
    that's queried many distinct entities over time doesn't grow this
    unboundedly. The per-key locks are pruned too (lock_for), since keys
    are request-supplied tickers/usernames.

    peek()/set() are exposed separately, rather than a single
    get(compute_fn), because the call sites below have early-return
    branches (rate limiting, 404s) that must never be cached. But a plain
    peek-then-compute-then-set on a miss (no locking around the compute)
    let concurrent misses on the *same* key all recompute independently
    before the first one finishes and calls set() -- confirmed via load
    test: still ~7s mean/29s max at 20 concurrent requests to one ticker,
    barely better than no cache at all, because every 15s TTL cycle
    re-triggered the same stampede. lock_for(key) fixes that: only the
    first thread to miss actually computes, everyone else waiting on that
    key's lock re-checks the cache once it's free. Locks are per-key (not
    one global lock) so a burst of requests to *different* entities doesn't
    serialize behind each other -- only concurrent requests to the same
    entity do, which is exactly the scenario being defended against."""

    def __init__(self, ttl_seconds: float, max_entries: int = 200):
        self._ttl = ttl_seconds
        self._max_entries = max_entries
        self._entries: "OrderedDict[str, tuple[float, object]]" = OrderedDict()
        self._entries_lock = threading.Lock()
        self._key_locks: dict[str, threading.Lock] = {}
        self._key_locks_lock = threading.Lock()

    def peek(self, key: str):
        with self._entries_lock:
            entry = self._entries.get(key)
            if entry is None:
                return None
            computed_at, data = entry
            if time.monotonic() - computed_at >= self._ttl:
                return None
            return data

    def set(self, key: str, data) -> None:
        with self._entries_lock:
            self._entries[key] = (time.monotonic(), data)
            self._entries.move_to_end(key)
            while len(self._entries) > self._max_entries:
                self._entries.popitem(last=False)

    def lock_for(self, key: str) -> threading.Lock:
        """A lock scoped to this one key -- hold it for the whole
        peek-check / compute / set sequence on a cache miss (see call
        sites) so concurrent misses on the same key serialize instead of
        stampeding."""
        with self._key_locks_lock:
            lock = self._key_locks.get(key)
            if lock is None:
                if len(self._key_locks) >= 2 * self._max_entries:
                    # Drop idle locks for keys no longer cached; worst case a
                    # dropped-then-recreated lock lets one duplicate compute through.
                    with self._entries_lock:
                        cached = set(self._entries)
                    self._key_locks = {
                        k: v for k, v in self._key_locks.items() if k in cached or v.locked()
                    }
                lock = threading.Lock()
                self._key_locks[key] = lock
            return lock

    def invalidate(self, key: str) -> None:
        with self._entries_lock:
            self._entries.pop(key, None)

    def reset(self) -> None:
        with self._entries_lock:
            self._entries.clear()
        with self._key_locks_lock:
            self._key_locks.clear()


# market_heatmap() runs six full-table GROUP BY/MAX queries and is the same
# result for every caller -- under concurrent dashboard loads that made it
# the app's real bottleneck (confirmed via load test: 5 concurrent requests
# -> ~1s mean, 10 -> ~2s mean, single gunicorn process/4 threads all backed
# up behind it).
# latest_token_prices() is the same shape (no-arg, whole-market, identical
# for every caller) with one real GROUP BY/JOIN query -- cheaper than the
# heatmap but unbounded by ticker count, so the same fix applies.


@app.route("/api/tokens/all")
def tokens_all():
    """Full per-ticker price/liquidity/circulating list (every ticker ever
    observed trading), not just the top 5 the free feed's leaderboard
    surfaces. Sourced from the free-API token_detail sweep (see
    db.latest_token_prices()) -- used to require the authenticated partner
    API and a separate recurring sweep of the same ticker universe; that
    sweep was redundant with sweep_token_details(), which already covers
    every ticker. Populated as soon as the first token detail sweep runs,
    no credentials required."""
    return jsonify(_tokens_all_cache.get(latest_token_prices))


@app.route("/api/market/heatmap")
def market_heatmap_route():
    """Powers the dashboard's market heatmap (one row per swept ticker,
    price % change for tile color, liquidity for tile size) plus the
    advance/decline breadth strip under the hero. `_heatmap_cache` still
    caches the (expensive) per-ticker list; breadth is a cheap in-Python
    pass over that same list, so the cached list is handed straight to
    obsidian_market_breadth() rather than letting it recompute the heatmap."""
    tokens = _heatmap_cache.get(market_heatmap)
    return jsonify({"tokens": tokens, "breadth": db.obsidian_market_breadth(tokens)})


@app.route("/api/auth/login/start", methods=["POST"])
def auth_login_start():
    try:
        result = auth.start_login(request.remote_addr)
    except auth.RateLimited:
        return jsonify({"error": "rate_limited"}), 429
    except auth.UpstreamUnavailable:
        return jsonify({"error": "upstream_unavailable"}), 502

    nonce = result.pop("nonce")
    resp = jsonify(result)
    resp.set_cookie(
        auth.PRELOGIN_COOKIE, nonce, max_age=auth.PRELOGIN_TTL_SECONDS,
        httponly=True, samesite="Lax", secure=config.COOKIE_SECURE,
    )
    return resp


@app.route("/api/auth/login/status")
def auth_login_status():
    nonce = request.cookies.get(auth.PRELOGIN_COOKIE)
    result = auth.check_login_status(nonce)
    session_id = result.pop("_session_id", None)
    resp = jsonify(result)
    if session_id:
        resp.set_cookie(
            auth.SESSION_COOKIE, session_id, max_age=auth.SESSION_TTL_SECONDS,
            httponly=True, samesite="Lax", secure=config.COOKIE_SECURE,
        )
    return resp


@app.route("/api/pro/checkout", methods=["POST"])
def pro_checkout_route():
    if auth.current_session(request) is None:
        return jsonify({"error": "not_logged_in"}), 401
    session = auth.current_session(request)
    body = request.get_json(silent=True) or {}
    plan = body.get("plan")
    try:
        return jsonify(auth.start_pro_checkout(session["playfab_id"], request.remote_addr, plan))
    except ValueError:
        return jsonify({"error": "unknown_plan"}), 400
    except pro_pricing.PriceUnavailable:
        return jsonify({"error": "price_unavailable"}), 503
    except auth.RateLimited:
        return jsonify({"error": "rate_limited"}), 429
    except auth.UpstreamUnavailable:
        return jsonify({"error": "partner_unavailable"}), 502


@app.route("/api/pro/checkout/status")
def pro_checkout_status_route():
    session = auth.current_session(request)
    if session is None:
        return jsonify({"error": "not_logged_in"}), 401
    request_id = request.args.get("request_id")
    if not request_id:
        return jsonify({"error": "missing_request_id"}), 400
    try:
        return jsonify(auth.check_pro_checkout(session["playfab_id"], request_id))
    except auth.PurchaseNotFound:
        return jsonify({"error": "unknown_request"}), 404
    except auth.PurchaseForbidden:
        return jsonify({"error": "forbidden"}), 403


@app.route("/api/pro/checkout/demo", methods=["POST"])
def pro_checkout_demo():
    session = auth.current_session(request)
    if not (session
            and session["playfab_id"] == auth.DEMO_SESSION_PLAYFAB_ID
            and auth.is_real_owner(session)):
        return jsonify({"error": "not_demo"}), 403
    body = request.get_json(silent=True) or {}
    try:
        return jsonify(auth.start_demo_pro_checkout(body.get("plan")))
    except ValueError:
        return jsonify({"error": "unknown_plan"}), 400
    except pro_pricing.PriceUnavailable:
        return jsonify({"error": "price_unavailable"}), 503


@app.route("/api/pro/plans")
def pro_plans_route():
    """Cash-anchored plan prices with their live ELIX equivalents (behind
    the login gate like every non-auth /api route)."""
    now = auth._now_iso()
    try:
        plans = [pro_pricing.quote(plan, now) for plan in config.PRO_PLANS]
    except pro_pricing.PriceUnavailable:
        return jsonify({"error": "price_unavailable"}), 503
    return jsonify({
        "plans": [{k: q[k] for k in ("plan", "cash", "days", "elix")} for q in plans],
        "elix_price": plans[0]["elix_price"],
        "as_of": now,
    })


@app.route("/api/auth/admin-login", methods=["POST"])
def auth_admin_login():
    body = request.get_json(silent=True) or {}
    code = body.get("code")
    password = body.get("password")
    if not (isinstance(code, str) and code and isinstance(password, str) and password):
        return jsonify({"error": "missing_credentials"}), 400

    try:
        session_id = auth.admin_login(request.remote_addr, password, code)
    except auth.RateLimited:
        return jsonify({"error": "rate_limited"}), 429

    if session_id is None:
        return jsonify({"error": "invalid_credentials"}), 401

    resp = jsonify({"logged_in": True, "is_owner": True})
    resp.set_cookie(
        auth.SESSION_COOKIE, session_id, max_age=auth.SESSION_TTL_SECONDS,
        httponly=True, samesite="Lax", secure=config.COOKIE_SECURE,
    )
    return resp


@app.route("/api/auth/logout", methods=["POST"])
def auth_logout_route():
    auth.logout(request)
    resp = jsonify({"ok": True})
    resp.delete_cookie(auth.SESSION_COOKIE)
    return resp


@app.route("/api/auth/demo-view", methods=["POST"])
def auth_demo_view_enter():
    session = auth.current_session(request)
    if not auth.is_real_owner(session):
        return jsonify({"error": "not_owner"}), 403
    db.set_session_view_as_demo(session["session_id"], True)
    db.ensure_demo_login_event(auth.DEMO_SESSION_PLAYFAB_ID, auth._now_iso())
    return jsonify({"viewing_as_demo": True})


@app.route("/api/auth/demo-view", methods=["DELETE"])
def auth_demo_view_exit():
    session = auth.current_session(request)
    if not auth.is_real_owner(session):
        return jsonify({"error": "not_owner"}), 403
    db.set_session_view_as_demo(session["session_id"], False)
    return jsonify({"viewing_as_demo": False})


@app.route("/api/auth/me")
def auth_me():
    session = auth.current_session(request)
    if session is None:
        return jsonify({"logged_in": False})
    pid = session["playfab_id"]
    return jsonify({
        "logged_in": True,
        "is_owner": bool(session["is_owner"]),
        "is_admin": bool(session["is_owner"]) or auth.is_admin(pid),
        "is_pro": auth.has_pro(pid),
        "pro_expires_at": db.pro_subscription_expires_at(pid),
        "has_stock_access": auth.has_stock_access(pid),
        "has_gem_access": auth.has_gem_access(pid),
        "has_secret_access": bool(session["is_owner"]) or has_secret_access(pid),
        "playfab_id": pid,
        "display_name": current_display_name(pid),
        "viewing_as_demo": session.get("viewing_as_demo", False),
        "can_demo_view": auth.is_real_owner(session),
    })


@app.route("/api/auth/display-name", methods=["POST"])
def auth_display_name_route():
    session = auth.current_session(request)
    if session is None:
        return jsonify({"error": "not_logged_in"}), 401

    body = request.get_json(silent=True) or {}
    raw_name = body.get("name", "")
    try:
        name = auth.set_display_name(session["playfab_id"], raw_name)
    except auth.InvalidDisplayName:
        return jsonify({"error": "invalid_name"}), 400
    except auth.DisplayNameTaken:
        return jsonify({"error": "name_taken"}), 409
    except auth.DisplayNameRateLimited as exc:
        return jsonify({"error": "rate_limited", "next_allowed_at": exc.next_allowed_at}), 429

    return jsonify({"display_name": name})


VALID_DEFAULT_MODES = {"obsidian", "stocks", "gems", "secret"}
# Every valid timeframe key -- the allowlist for BOTH default_chart_timeframe
# and each member of enabled_chart_timeframes. Mirrors TIMEFRAMES
# (frontend/src/lib/timeframe.ts).
VALID_CHART_TIMEFRAMES = {
    "10MIN", "30MIN", "1H", "3H", "6H", "12H", "1D",
    "7D", "30D", "60D", "3M", "6M", "1Y", "ALL",
}


@app.route("/api/settings")
def settings_route():
    session = auth.current_session(request)
    if session is None:
        return jsonify({"error": "not_logged_in"}), 401
    return jsonify(get_user_settings(session["playfab_id"]))


@app.route("/api/settings", methods=["POST"])
def update_settings_route():
    session = auth.current_session(request)
    if session is None:
        return jsonify({"error": "not_logged_in"}), 401

    body = request.get_json(silent=True) or {}
    default_mode = body.get("default_mode")
    default_chart_timeframe = body.get("default_chart_timeframe")
    show_event_markers = body.get("show_event_markers")
    enabled_chart_timeframes = body.get("enabled_chart_timeframes")

    if default_mode is not None:
        if default_mode not in VALID_DEFAULT_MODES:
            return jsonify({"error": "invalid_default_mode"}), 400
        if default_mode == "secret" and not session["is_owner"] and not has_secret_access(session["playfab_id"]):
            return jsonify({"error": "no_secret_access"}), 403

    if default_chart_timeframe is not None and default_chart_timeframe not in VALID_CHART_TIMEFRAMES:
        return jsonify({"error": "invalid_default_chart_timeframe"}), 400

    if show_event_markers is not None and not isinstance(show_event_markers, bool):
        return jsonify({"error": "invalid_show_event_markers"}), 400

    # One error code for all three failure shapes (non-list, unknown key,
    # empty) -- the route's convention is one invalid_<field> code per
    # field, and nothing in the frontend branches on the string. An empty
    # set is rejected here as well as guarded in the Settings UI: the UI
    # rule is UX, this is the trust boundary. No cross-validation against
    # default_chart_timeframe -- the two stay independently validated, and a
    # stored default that falls out of the enabled set is resolved
    # client-side by resolveTimeframe().
    if enabled_chart_timeframes is not None:
        if (
            not isinstance(enabled_chart_timeframes, list)
            or not enabled_chart_timeframes
            or any(t not in VALID_CHART_TIMEFRAMES for t in enabled_chart_timeframes)
        ):
            return jsonify({"error": "invalid_enabled_chart_timeframes"}), 400

    updated_at = datetime.now(timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z")
    update_user_settings(
        session["playfab_id"], updated_at,
        default_mode=default_mode, default_chart_timeframe=default_chart_timeframe,
        show_event_markers=show_event_markers, enabled_chart_timeframes=enabled_chart_timeframes,
    )
    return jsonify(get_user_settings(session["playfab_id"]))


@app.route("/api/admin/logins")
@auth.require_owner
def admin_logins_route():
    return jsonify(recent_login_events())


@app.route("/api/admin/action-log")
@auth.require_owner
def admin_action_log_route():
    return jsonify(recent_action_log())


@app.route("/api/admin/tracking")
@auth.require_admin_or_owner
def admin_tracking():
    """Backs the owner-or-granted-admin /admin/tracking page: every player and token
    poller.sweep_player_details()/sweep_token_details() has ever swept --
    deliberately unscoped (unlike the old /api/watchlist/* routes this
    replaces), since showing the full tracked universe is the point."""
    return jsonify({
        "players": latest_player_snapshots(),
        "tokens": latest_token_detail(),
    })


@app.route("/api/admin/stocks")
@auth.require_stock_access
def admin_stocks():
    """Backs the owner/admin/page-granted Stock Terminal overview page.
    Deliberate exception to this project's usual "gating is UI-scoping,
    not confidentiality" stance (see docs/engineering-notes.md) -- the owner asked for
    the stock side to be access-gated explicitly, unlike almost
    everything else in this app. `in_index`: the row is a current stock
    index member (db.stock_index_members()), so the overview hero's total
    market cap and gainers/losers match the index."""
    members = db.stock_index_members()
    return jsonify([{**r, "in_index": r["symbol"] in members} for r in latest_stock_prices()])


@app.route("/api/admin/stocks/<symbol>")
@auth.require_stock_access
def admin_stock_detail(symbol):
    symbol = symbol.upper()
    latest = latest_stock_price_for(symbol)
    if latest is None:
        return jsonify({"error": "unknown_symbol"}), 404
    history = stock_price_history_for(symbol)
    price_series = [h["price"] for h in history]
    return jsonify({
        "latest": latest,
        "history": history,
        "stats": {"price_zscore": stats.zscore(price_series)},
    })


@app.route("/api/admin/stocks/index")
@auth.require_stock_access
def admin_stocks_index():
    """Backs the Stock dashboard's hero + history chart -- aggregate
    total market cap over time. Same admin-gating rationale as
    /api/admin/stocks."""
    return jsonify(stock_index_history())


@app.route("/api/admin/stocks/heatmap")
@auth.require_stock_access
def admin_stocks_heatmap():
    """Backs the Stock dashboard's MarketHeatmap panel. Same admin-gating
    rationale as /api/admin/stocks."""
    return jsonify(_stock_heatmap_cache.get(stock_market_heatmap))


@app.route("/api/admin/stocks/correlation")
@auth.require_stock_access
def admin_stocks_correlation():
    """Backs the Stock Terminal's sector-correlation matrix panel. Same
    admin-gating rationale as /api/admin/stocks. Optional ?days= narrows
    the lookback window (see db.STOCK_CORRELATION_WINDOWS_DAYS); optional
    ?regime=calm|turbulent restricts to hours each ticker was itself quiet
    / unusually volatile (D3). Omitted or invalid values are ignored."""
    days = request.args.get("days", type=int)
    if days not in db.STOCK_CORRELATION_WINDOWS_DAYS:
        days = None
    regime = request.args.get("regime")
    if regime not in ("calm", "turbulent"):
        regime = None
    return jsonify(stock_returns_correlation(days=days, regime=regime))


@app.route("/api/admin/stocks/structure")
@auth.require_stock_access
def admin_stocks_structure():
    """Backs the Stock Terminal Structure tab with one shared analysis read."""
    return jsonify(stock_structure())


@app.route("/api/admin/stocks/situation")
@auth.require_stock_access
def admin_stocks_situation():
    """Backs the Market Situation summary panel on the Stock Terminal
    Overview -- breadth, volatility regime, quote alerts, short-interest
    posture, market-cap trend, concentration, and a rule-based verdict.
    Same admin-gating rationale as /api/admin/stocks."""
    return jsonify(stock_market_situation())


@app.route("/api/admin/stocks/volatility")
@auth.require_stock_access
def admin_stocks_volatility():
    """Backs the Stock Terminal's volatility-regime panel. Same
    admin-gating rationale as /api/admin/stocks."""
    return jsonify(stock_volatility_regime())


@app.route("/api/admin/stocks/status")
@auth.require_stock_access
def admin_stocks_status():
    """Mode-aware counterpart to /api/status for the Footer's "N
    snapshots" readout while in Stock Terminal mode (issue #309) --
    access-gated like every other /api/admin/stocks/* route since Stock
    Terminal stays protected end-to-end (docs/engineering-notes.md)."""
    with get_conn() as conn:
        count = conn.execute("SELECT COUNT(*) AS c FROM stock_prices").fetchone()["c"]
    return jsonify({"snapshots_collected": count, "poll_interval_seconds": config.STOCK_SWEEP_SECONDS})


@app.route("/api/admin/stocks/coverage")
@auth.require_stock_access
def admin_stocks_coverage():
    """Per-day sweep completeness from stock_poll_runs -- backs the
    Collection Coverage strip on the Structure tab, so the other analysis
    panels aren't silently trusting a best-effort feed. Same admin-gating
    rationale as /api/admin/stocks."""
    days = request.args.get("days", type=int)
    if days not in (7, 30):
        days = 30
    return jsonify(stock_poll_coverage(days))


@app.route("/api/admin/stocks/order-flow")
@auth.require_stock_access
def admin_stocks_order_flow():
    """Backs the Stock Terminal's player order-flow panel. Same
    admin-gating rationale as /api/admin/stocks."""
    return jsonify(stock_player_order_flow())


FREE_FLOW_HOURS = 24


@app.route("/api/admin/stocks/<symbol>/hourly-flow")
@auth.require_stock_access
def admin_stock_hourly_flow(symbol):
    """Game-reported players vs institutions net per hour (stock_hourly_bars).
    Teaser + Pro: non-Pro get only the last FREE_FLOW_HOURS bars."""
    bars = db.stock_hourly_flow(symbol.upper())
    is_pro = _request_is_pro()
    return jsonify({
        "bars": bars if is_pro else bars[-FREE_FLOW_HOURS:],
        "locked": not is_pro and len(bars) > FREE_FLOW_HOURS,
    })


@app.route("/api/admin/stocks/<symbol>/candles")
@auth.require_stock_access
def admin_stock_candles(symbol):
    """Hourly candles for the stock page; the browser groups them. Not Pro."""
    return jsonify({"candles": db.stock_candles(symbol.upper())})


@app.route("/api/admin/stocks/flow-split")
@auth.require_stock_access
def admin_stocks_flow_split():
    """Flow tab: index-wide hourly split, per-stock 24h/7d nets, and the
    game-vs-tape player net comparison. Teaser + Pro: non-Pro keep the
    current 24h figures; hourly history beyond 24h, the 7d columns and the
    comparison are withheld server-side."""
    data = db.stock_flow_split()
    if not _request_is_pro():
        data["index_hourly"] = data["index_hourly"][-FREE_FLOW_HOURS:]
        for row in data["by_symbol"]:
            row["player_net_7d"] = row["institutional_net_7d"] = None
        data["comparison"]["rows"] = []
        data["locked"] = True
    else:
        data["locked"] = False
    return jsonify(data)


@app.route("/api/admin/stocks/whale-trades")
@auth.require_stock_access
def admin_stocks_whale_trades():
    """Backs the Stock Terminal's whale-trade panel. Same admin-gating
    rationale as /api/admin/stocks."""
    return jsonify(stock_whale_trades())


@app.route("/api/admin/stocks/<symbol>/whale-trades-history")
@auth.require_stock_access
def admin_stock_whale_trades_history(symbol):
    """Backs a single stock's own detail-page chart markers -- distinct
    from admin_stocks_whale_trades above, which stays market-wide for the
    Flow tab's panel. See stock_whale_trades_for's docstring for why this
    one is per-symbol, unbounded, and percentile- rather than dollar-
    thresholded."""
    return jsonify(stock_whale_trades_for(symbol.upper()))


@app.route("/api/admin/stocks/short-interest")
@auth.require_stock_access
def admin_stocks_short_interest():
    """Backs the Stock Terminal's observed short-activity panel. Same admin-gating
    rationale as /api/admin/stocks."""
    return jsonify(stock_short_interest())


@app.route("/api/admin/stocks/trend")
@auth.require_stock_access
def admin_stocks_trend():
    """Backs the Stock Terminal's mean-reversion/momentum panel. Same
    admin-gating rationale as /api/admin/stocks."""
    return jsonify(stock_trend_classification())


@app.route("/api/admin/stocks/anomalies")
@auth.require_stock_access
def admin_stocks_anomalies():
    """Backs the Stock Terminal's price anomaly panel. Same admin-gating
    rationale as /api/admin/stocks."""
    return jsonify(stock_price_anomalies())


@app.route("/api/admin/stocks/health")
@auth.require_stock_access
def admin_stocks_health():
    """Backs the Stock Terminal Health tab -- quote health plus the stock
    economy's statistical process control (see
    the internal design notes). Both
    answer "is anything broken", as opposed to the Structure tab's analysis
    panels. Same admin-gating rationale as /api/admin/stocks."""
    return jsonify(stock_health())


@app.route("/api/admin/stocks/trades")
@auth.require_stock_access
def admin_stocks_trades():
    """Backs the Stock Terminal trade-tape panel. Same admin-gating
    rationale as /api/admin/stocks -- see
    the internal design notes.
    Query params: symbol=<text> (optional, case-insensitive substring
    match against either the ticker or trader name -- issue #249),
    traderType=<archetype> (optional, exact case-insensitive match),
    traderClass=player|ai (optional, exact match against
    db.PLAYER_TRADER_TYPES -- issue #227's players-vs-AI filter),
    since=<ISO8601>/until=<ISO8601> (optional, inclusive `at`
    bounds), totalMin=<n>/totalMax=<n> (optional, inclusive bounds on
    total trade value, price * quantity -- issue #258), page=<n>
    (default 1), limit=<n> (default 50, capped 1-500)."""
    symbol = request.args.get("symbol") or None
    trader_type = request.args.get("traderType") or None
    trader_class = request.args.get("traderClass") or None
    since = request.args.get("since") or None
    until = request.args.get("until") or None

    def _int_arg(name, default):
        try:
            return int(request.args.get(name, default))
        except (TypeError, ValueError):
            return default

    def _float_arg(name):
        raw = request.args.get(name)
        if not raw:
            return None
        try:
            return float(raw)
        except ValueError:
            return None

    page = min(max(_int_arg("page", 1), 1), 10**9)
    limit = min(max(_int_arg("limit", 50), 1), 500)
    total_min = _float_arg("totalMin")
    total_max = _float_arg("totalMax")

    rows, total = stock_trade_feed_page(
        symbol, trader_type, page, limit, since, until, trader_class, total_min, total_max,
    )
    return jsonify({
        "rows": rows, "total": total, "page": page, "limit": limit,
        "data_quality": db.stock_poll_quality("trades"),
    })


@app.route("/api/admin/stocks/traders/drift")
@auth.require_stock_access
def admin_stocks_traders_drift():
    """Per-persona behaviour-drift summary: latest complete day vs. the
    persona's own trailing band, per metric. Backs the Persona Drift panel
    on /stocks/traders (B1). Registered before /traders/<trader_type> so
    the literal 'drift' segment doesn't fall into that converter."""
    return jsonify({
        "personas": stock_persona_drift_summary(),
        "since": stock_trade_feed_earliest_at(),
        "incomplete_days": sorted(db.stock_incomplete_days("trades", 30)),
    })


@app.route("/api/admin/stocks/persona-flow")
@auth.require_stock_access
def admin_stocks_persona_flow():
    """Net signed order flow by AI persona (percent of outstanding
    shares) over a rolling window, aggregate and per-symbol -- backs the
    Net Persona Flow panel on /stocks/traders. Same admin-gating
    rationale as /api/admin/stocks."""
    return jsonify(stock_persona_net_flow())


@app.route("/api/admin/stocks/traders")
@auth.require_stock_access
def admin_stocks_traders():
    """List of AI trading personas with summary stats -- backs the
    /stocks/traders index page. Same admin-gating rationale as
    /api/admin/stocks. Each persona exposes descriptive price-associated
    activity only; actor-side book metrics remain suppressed until the
    upstream direction contract is verified -- see
    the internal design notes."""
    persistence = stock_impact_persistence()
    persistence_by_trader = {e["trader_type"]: e for e in persistence["by_trader"]}
    personas = []
    for p in stock_ai_persona_list():
        buy_notional = p["buy_notional"] or 0.0
        sell_notional = p["sell_notional"] or 0.0
        total_notional = buy_notional + sell_notional
        persistence_entry = persistence_by_trader.get(p["trader_type"])
        personas.append({
            "trader_type": p["trader_type"],
            "trader_name": p["trader_name"],
            "trade_count": p["trade_count"],
            "avg_price_impact": p["avg_price_impact"],
            "net_flow": None if total_notional == 0 else (buy_notional - sell_notional) / total_notional,
            "median_frac_retained": persistence_entry["median_frac_retained"] if persistence_entry else None,
            "impact_event_count": persistence_entry["event_count"] if persistence_entry else 0,
        })
    return jsonify({
        "traders": personas,
        "since": stock_trade_feed_earliest_at(),
        "impact_persistence_since": persistence["since"],
        "data_quality": db.stock_poll_quality("trades"),
    })


@app.route("/api/admin/stocks/traders/<trader_type>")
@auth.require_stock_access
def admin_stock_trader_detail(trader_type):
    """One AI persona's derived net-activity breakdown + recent trades --
    backs /stocks/traders/:traderType. Same admin-gating rationale as
    /api/admin/stocks. 404s for anything not currently in
    stock_ai_persona_list() -- an unknown trader_type, a real-player type,
    or the excluded 'liquidation' type all get the same 404 rather than
    silently returning data for a non-persona."""
    personas = {p["trader_type"]: p for p in stock_ai_persona_list()}
    persona = personas.get(trader_type)
    if persona is None:
        return jsonify({"error": "unknown_trader"}), 404
    trades = stock_trader_trades(trader_type)
    impact = stats.trader_impact_stats(trades)
    recent_rows, _ = stock_trade_feed_page(None, trader_type, page=1, limit=50)
    persistence = stock_impact_persistence()
    persistence_entry = next((e for e in persistence["by_trader"] if e["trader_type"] == trader_type), None)
    drift_history = stock_persona_daily_activity(trader_type)
    # Single-persona drift row (bounded) rather than the full 11-persona
    # stock_persona_drift_summary() scan -- the detail page only needs this
    # one persona's trailing band for its sparkline ±2σ overlay (FR6/FR7).
    drift_row = stock_persona_drift_row(trader_type, persona["trader_name"])
    return jsonify({
        "trader_type": trader_type,
        "trader_name": persona["trader_name"],
        "trade_count": len(trades),
        "avg_price_impact": impact["avg_price_impact"],
        "net_flow": impact["net_flow"],
        "median_frac_retained": persistence_entry["median_frac_retained"] if persistence_entry else None,
        "impact_event_count": persistence_entry["event_count"] if persistence_entry else 0,
        "impact_persistence_since": persistence["since"],
        "recent_trades": recent_rows,
        "drift_history": drift_history,
        "drift": drift_row,
        "since": stock_trade_feed_earliest_at(),
        "data_quality": db.stock_poll_quality("trades"),
    })


@app.route("/api/admin/stocks/earnings/upcoming")
@auth.require_stock_access
def admin_stocks_earnings_upcoming():
    """Backs the Stock Terminal dashboard's upcoming-earnings widget. Same
    admin-gating rationale as /api/admin/stocks. See
    the internal design notes."""
    return jsonify(earnings_upcoming_all())


@app.route("/api/admin/stocks/earnings/history")
@auth.require_stock_access
def admin_stocks_earnings_history():
    """Backs the Stock Terminal's aggregate market-cap chart's earnings
    markers -- every ticker's reports, not just one symbol's (see
    admin_stock_earnings_history below for the per-symbol version used by
    a stock's own detail page)."""
    return jsonify(earnings_history_all())


@app.route("/api/admin/stocks/earnings/study")
@auth.require_stock_access
def admin_stocks_earnings_study():
    """Backs the Structure tab's Earnings Reaction panel -- aggregate
    event study (surprise vs. +1h/+24h/+72h return, negative/positive
    asymmetry, volume ratio, scatter points) across every released
    report. Same admin-gating rationale as /api/admin/stocks."""
    return jsonify(stock_earnings_reaction_study())


@app.route("/api/admin/stocks/<symbol>/earnings")
@auth.require_stock_access
def admin_stock_earnings_history(symbol):
    """Backs a stock detail page's earnings-history section. Unlike
    /api/admin/stocks/<symbol>, this doesn't 404 on an unknown symbol --
    an empty list is a valid, unambiguous "no earnings data yet" response,
    and this route has no "latest" field that would otherwise be null."""
    symbol = symbol.upper()
    return jsonify(earnings_history_for(symbol))


@app.route("/api/admin/stocks/<symbol>/anomalies")
@auth.require_stock_access
def admin_stock_anomaly_history(symbol):
    """Backs a stock detail chart's historical observed-anomaly markers."""
    return jsonify(stock_price_anomaly_history_for(symbol.upper()))


@app.route("/api/admin/gems")
@auth.require_gem_access
def admin_gems():
    """Backs the owner/admin/page-granted Gem Terminal overview page."""
    return jsonify(latest_gem_prices())


@app.route("/api/admin/gems/index")
@auth.require_gem_access
def admin_gems_index():
    """Backs the Gem Market dashboard's hero -- an equal-weighted price
    index (base 100) alongside total reserve cash, over time; see
    gem_index_history's docstring for why price, not reserve cash, is the
    hero series. Same admin-gating rationale as /api/admin/gems. Must be
    registered before /api/admin/gems/<gem_type> so Flask doesn't route
    "index" into that route's gem_type param."""
    return jsonify(gem_index_history())


@app.route("/api/admin/gems/status")
@auth.require_gem_access
def admin_gems_status():
    """Mode-aware counterpart to /api/status for the Footer's "N
    snapshots" readout while in Gem Market mode (issue #309) --
    access-gated like every other /api/admin/gems/* route, same rationale
    as admin_stocks_status."""
    with get_conn() as conn:
        count = conn.execute("SELECT COUNT(*) AS c FROM gem_prices").fetchone()["c"]
    return jsonify({"snapshots_collected": count, "poll_interval_seconds": config.GEM_SWEEP_SECONDS})


@app.route("/api/admin/gems/structure")
@auth.require_gem_access
def admin_gems_structure():
    """Backs the protected Gem Market Structure page with aggregate
    metrics. It is registered before the dynamic gem detail route so
    ``structure`` cannot be interpreted as a gem type."""
    return jsonify(gem_market_structure())


@app.route("/api/admin/gems/commodities")
@auth.require_gem_access
def admin_gems_commodities():
    """Backs a commodities summary panel with upstream's own already-
    computed 24h/7d/30d change, pool health, and channel-volume figures --
    see terminal_poller.sweep_gem_commodities. Registered before the
    dynamic gem detail route so "commodities" cannot be interpreted as a
    gem type."""
    return jsonify(latest_gem_commodities())


@app.route("/api/admin/gems/pawn-history")
@auth.require_gem_access
def admin_gems_pawn_history():
    """Pawn rate (as seen by the owner's account), gem supply and the
    economy pawnPool block over the last `hours` (default 168, clamped to
    [1, 2160]). Input for a later processing-page "pawn rate is SOFT"
    warning; no UI yet. Registered before the dynamic gem detail route."""
    try:
        hours = int(request.args.get("hours", 168))
    except ValueError:
        return jsonify({"error": "invalid_hours"}), 400
    hours = max(1, min(hours, 2160))
    since = (datetime.now(timezone.utc) - timedelta(hours=hours)).isoformat()
    return jsonify(db.pawn_history(since))


@app.route("/api/admin/gems/economy")
@auth.require_gem_access
def admin_gems_economy():
    """Backs a macro-backdrop panel (money supply, paperPremium, active
    players) for the gem-market macro ideas -- see
    terminal_poller.sweep_economy. Registered before the dynamic gem
    detail route so "economy" cannot be interpreted as a gem type."""
    return jsonify(latest_economy_snapshot())


@app.route("/api/admin/gems/reserve-identity")
@auth.require_gem_access
def admin_gems_reserve_identity():
    """Backs the reserve-ratio AMM identity check (idea #1) -- see
    db.gem_reserve_ratio_identity. Registered before the dynamic gem
    detail route so "reserve-identity" cannot be interpreted as a gem
    type."""
    return jsonify(gem_reserve_ratio_identity())


@app.route("/api/admin/gems/stock-sector-correlation")
@auth.require_gem_access
def admin_gems_stock_sector_correlation():
    """Backs the gem-vs-`gem_mining`-stock-sector lead-lag check (idea
    #23) -- see db.gem_stock_sector_correlation. Registered before the
    dynamic gem detail route so "stock-sector-correlation" cannot be
    interpreted as a gem type."""
    return jsonify(gem_stock_sector_correlation())


@app.route("/api/admin/gems/<gem_type>")
@auth.require_gem_access
def admin_gem_detail(gem_type):
    """gem_type is used exactly as passed (e.g. "Diamond") -- unlike
    admin_stock_detail, no case normalization, since upstream's own gem
    type strings are title-case, not uppercase ticker symbols."""
    latest = latest_gem_price_for(gem_type)
    if latest is None:
        return jsonify({"error": "unknown_gem_type"}), 404
    history = gem_price_history_for(gem_type)
    price_series = [h["price"] for h in history]
    return jsonify({
        "latest": latest,
        "history": history,
        "stats": {"price_zscore": stats.zscore(price_series)},
    })


@app.route("/api/admin/gems/<gem_type>/events")
@auth.require_gem_access
def admin_gem_event_history(gem_type):
    """Backs a gem detail chart's derived observed-event markers."""
    return jsonify(gem_event_history_for(gem_type))


_STATS_RANGES = {"all": None, "30d": 30, "7d": 7, "today": 1}


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)   # one seam so tests can freeze "now"


def _stats_since() -> str | None:
    """?range=today|7d|30d|all&tz= -> the cutoff. 7d/30d: UTC midnight that
    many days back (whole days, so a range's totals and its daily curve cover
    the same rows). today: the viewer's local midnight, tz = JS
    getTimezoneOffset() minutes (UTC - local), an int in [-840, 840] else 400."""
    rng = request.args.get("range") or "all"
    days = _STATS_RANGES.get(rng)
    if days is None:
        return None
    now = _utc_now()
    if rng != "today":
        return (now.replace(hour=0, minute=0, second=0, microsecond=0) - timedelta(days=days - 1)).isoformat()
    try:
        raw = request.args.get("tz", "0")
        if not re.fullmatch(r"-?[0-9]+", raw) or not -840 <= (tz := int(raw)) <= 840:   # ASCII only: no "1_0", no Unicode digits
            raise ValueError
    except ValueError:
        abort(make_response(jsonify({"error": "invalid_tz"}), 400))
    offset = timedelta(minutes=tz)   # the viewer's *current* offset, so DST-change days may be off by 1h
    local = now - offset
    return (local.replace(hour=0, minute=0, second=0, microsecond=0) + offset).isoformat()


def _page_limit(default: int) -> int:
    try:
        return min(max(int(request.args.get("limit", default)), 1), 200)
    except (TypeError, ValueError):
        return default


@app.route("/api/admin/users")
@auth.require_owner
def admin_users_route():
    """Owner-only: every account that has ever logged in, with its
    current admin_grants and secret_access_grants status -- backs the
    /admin/users management page. See
    the internal design notes."""
    accounts = registered_accounts()
    for a in accounts:
        a["is_owner"] = auth.is_owner_playfab_id(a["playfab_id"])
    return jsonify(accounts)


@app.route("/api/admin/users/<playfab_id>/admin", methods=["PUT"])
@auth.require_owner
def admin_grant_route(playfab_id):
    if auth.is_owner_playfab_id(playfab_id):
        return jsonify({"error": "cannot_modify_owner"}), 400
    session = auth.current_session(request)
    granted_at = datetime.now(timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z")
    grant_admin(playfab_id, session["playfab_id"], granted_at)
    notifications.notify(playfab_id, "admin_granted", "An owner granted you admin access.")
    return jsonify({"ok": True})


@app.route("/api/admin/users/<playfab_id>/admin", methods=["DELETE"])
@auth.require_owner
def admin_revoke_route(playfab_id):
    if auth.is_owner_playfab_id(playfab_id):
        return jsonify({"error": "cannot_modify_owner"}), 400
    revoke_admin(playfab_id)
    notifications.notify(playfab_id, "admin_revoked", "Your admin access was revoked.")
    return jsonify({"ok": True})


@app.route("/api/admin/users/<playfab_id>/secret-access", methods=["PUT"])
@auth.require_owner
def secret_access_grant_route(playfab_id):
    if auth.is_owner_playfab_id(playfab_id):
        return jsonify({"error": "cannot_modify_owner"}), 400
    session = auth.current_session(request)
    granted_at = datetime.now(timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z")
    grant_secret_access(playfab_id, session["playfab_id"], granted_at)
    notifications.notify(playfab_id, "secret_granted", "An owner granted you secret access.")
    return jsonify({"ok": True})


@app.route("/api/admin/users/<playfab_id>/secret-access", methods=["DELETE"])
@auth.require_owner
def secret_access_revoke_route(playfab_id):
    if auth.is_owner_playfab_id(playfab_id):
        return jsonify({"error": "cannot_modify_owner"}), 400
    revoke_secret_access(playfab_id)
    notifications.notify(playfab_id, "secret_revoked", "Your secret access was revoked.")
    return jsonify({"ok": True})


@app.route("/api/admin/users/<playfab_id>/stock-access", methods=["PUT"])
@auth.require_owner
def stock_access_grant_route(playfab_id):
    if auth.is_owner_playfab_id(playfab_id):
        return jsonify({"error": "cannot_modify_owner"}), 400
    session = auth.current_session(request)
    granted_at = datetime.now(timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z")
    grant_stock_access(playfab_id, session["playfab_id"], granted_at)
    notifications.notify(playfab_id, "stock_granted", "An owner granted you stock market access.")
    return jsonify({"ok": True})


@app.route("/api/admin/users/<playfab_id>/stock-access", methods=["DELETE"])
@auth.require_owner
def stock_access_revoke_route(playfab_id):
    if auth.is_owner_playfab_id(playfab_id):
        return jsonify({"error": "cannot_modify_owner"}), 400
    revoke_stock_access(playfab_id)
    notifications.notify(playfab_id, "stock_revoked", "Your stock market access was revoked.")
    return jsonify({"ok": True})


@app.route("/api/admin/users/<playfab_id>/gem-access", methods=["PUT"])
@auth.require_owner
def gem_access_grant_route(playfab_id):
    if auth.is_owner_playfab_id(playfab_id):
        return jsonify({"error": "cannot_modify_owner"}), 400
    session = auth.current_session(request)
    granted_at = datetime.now(timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z")
    grant_gem_access(playfab_id, session["playfab_id"], granted_at)
    notifications.notify(playfab_id, "gem_granted", "An owner granted you gem market access.")
    return jsonify({"ok": True})


STARRED_KINDS = {"token", "player"}
STARRED_LIMIT = 50


def _normalize_starred_ref(kind: str, ref: str) -> str:
    return ref.upper() if kind == "token" else db.canonical_username(ref)




def _is_int(v, lo, hi) -> bool:
    return isinstance(v, int) and not isinstance(v, bool) and lo <= v <= hi


@app.route("/api/starred")
@auth.require_pro
def starred_list_route():
    session = auth.current_session(request)
    rows = list_starred(session["playfab_id"])
    return jsonify({
        "tokens": [r["ref"] for r in rows if r["kind"] == "token"],
        "players": [r["ref"] for r in rows if r["kind"] == "player"],
    })


@app.route("/api/starred/<kind>/<ref>", methods=["PUT"])
@auth.require_pro
def starred_add_route(kind, ref):
    if kind not in STARRED_KINDS:
        return jsonify({"error": "invalid_kind"}), 400
    if len(ref) > 64:
        return jsonify({"error": "invalid_ref"}), 400
    session = auth.current_session(request)
    playfab_id = session["playfab_id"]
    normalized = _normalize_starred_ref(kind, ref)
    existing = list_starred(playfab_id)
    already = any(r["kind"] == kind and r["ref"] == normalized for r in existing)
    if not already and len(existing) >= STARRED_LIMIT:
        return jsonify({"error": "starred_full"}), 409
    added_at = datetime.now(timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z")
    add_starred(playfab_id, kind, normalized, added_at)
    _starred_dashboard_cache.invalidate(playfab_id)
    return jsonify({"ok": True, "starred": True})


@app.route("/api/starred/<kind>/<ref>", methods=["DELETE"])
@auth.require_pro
def starred_remove_route(kind, ref):
    if kind not in STARRED_KINDS:
        return jsonify({"error": "invalid_kind"}), 400
    session = auth.current_session(request)
    playfab_id = session["playfab_id"]
    normalized = _normalize_starred_ref(kind, ref)
    remove_starred(playfab_id, kind, normalized)
    _starred_dashboard_cache.invalidate(playfab_id)
    return jsonify({"ok": True, "starred": False})


_starred_dashboard_cache = _KeyedTTLCache(ttl_seconds=15)


@app.route("/api/starred/dashboard")
@auth.require_pro
def starred_dashboard_route():
    """Assembled from already-cached/cheap-per-entity reads only -- see
    docs/engineering-notes.md: a single gunicorn worker can't absorb N concurrent full-detail
    computations, so this never calls token_full()/player_full()."""
    session = auth.current_session(request)
    playfab_id = session["playfab_id"]
    cached = _starred_dashboard_cache.peek(playfab_id)
    if cached is not None:
        return jsonify(cached)
    with _starred_dashboard_cache.lock_for(playfab_id):
        cached = _starred_dashboard_cache.peek(playfab_id)
        if cached is not None:
            return jsonify(cached)

        rows = list_starred(playfab_id)
        tickers = [r["ref"] for r in rows if r["kind"] == "token"]
        usernames = [r["ref"] for r in rows if r["kind"] == "player"]

        heatmap_by_ticker = {t["ticker"]: t for t in _heatmap_cache.get(market_heatmap)}
        detail_by_ticker = {d["ticker"]: d for d in latest_token_detail(tickers=tickers)} if tickers else {}

        token_rows = []
        for ticker in tickers:
            heat = heatmap_by_ticker.get(ticker)
            detail = detail_by_ticker.get(ticker)
            history = token_price_history(ticker)[-60:]
            recent = dex_trades_for_ticker(ticker, limit=6)
            token_rows.append({
                "ticker": ticker,
                "name": heat["name"] if heat else ticker,
                "price": heat["price"] if heat else (detail["price"] if detail else None),
                "pct_change_1h": heat["pct_change_1h"] if heat else None,
                "pct_change_1d": heat["pct_change_1d"] if heat else None,
                "pct_change_7d": heat["pct_change_7d"] if heat else None,
                "pct_change_30d": heat["pct_change_30d"] if heat else None,
                "liquidity_elix": heat["liquidity_elix"] if heat else None,
                "price_history": [{"at": h["fetched_at"], "price": h["price"]} for h in history],
                "recent_trades": [
                    {
                        "at": t["at"], "trader": t["trader"] or "anonymous", "side": t["side"],
                        "token_amount": t["token_amount"], "price": t["price"],
                    }
                    for t in recent
                ],
            })

        player_rows = []
        for username in usernames:
            portfolio_hist = player_history(username)
            holdings = latest_player_holdings(username)
            portfolio_series = [p["portfolio_elix"] for p in portfolio_hist]
            current = portfolio_hist[-1] if portfolio_hist else None
            current_portfolio_elix = current["portfolio_elix"] if current else None

            def _windowed_pct_change(window_key):
                newest_first = list(reversed(portfolio_hist))
                windowed = stats.filter_trades_by_window(newest_first, window_key, at_key="fetched_at")
                series = [p["portfolio_elix"] for p in reversed(windowed)]
                return stats.pct_change(series) if series else None

            top_holdings = holdings[:5]
            player_rows.append({
                "username": username,
                "portfolio_elix": current_portfolio_elix,
                "portfolio_pct_change_1h": _windowed_pct_change("1H") if portfolio_hist else None,
                "portfolio_pct_change": stats.pct_change(portfolio_series) if portfolio_series else None,
                "portfolio_pct_change_7d": _windowed_pct_change("7D") if portfolio_hist else None,
                "top_holdings": [
                    {
                        "ticker": h["ticker"], "name": h["name"], "value_elix": h["value_elix"],
                        "pct_change_1d": (heatmap_by_ticker.get(h["ticker"]) or {}).get("pct_change_1d"),
                        "pct_of_portfolio": (
                            (h["value_elix"] / current_portfolio_elix * 100)
                            if h["value_elix"] is not None and current_portfolio_elix else None
                        ),
                    }
                    for h in top_holdings
                ],
                "portfolio_history": [
                    {"at": p["fetched_at"], "portfolio_elix": p["portfolio_elix"]} for p in portfolio_hist[-60:]
                ],
            })

        result = {
            "tokens": token_rows, "players": player_rows,
            "as_of": datetime.now(timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z"),
        }
        _starred_dashboard_cache.set(playfab_id, result)
    return jsonify(result)


@app.route("/api/admin/users/<playfab_id>/gem-access", methods=["DELETE"])
@auth.require_owner
def gem_access_revoke_route(playfab_id):
    if auth.is_owner_playfab_id(playfab_id):
        return jsonify({"error": "cannot_modify_owner"}), 400
    revoke_gem_access(playfab_id)
    notifications.notify(playfab_id, "gem_revoked", "Your gem market access was revoked.")
    return jsonify({"ok": True})


@app.route("/api/admin/users/<playfab_id>/pro/adjust", methods=["POST"])
@auth.require_owner
def admin_pro_adjust_route(playfab_id):
    if auth.is_owner_playfab_id(playfab_id):
        return jsonify({"error": "cannot_modify_owner"}), 400
    body = request.get_json(silent=True) or {}
    days = body.get("days")
    if not isinstance(days, int) or isinstance(days, bool) or days == 0:
        return jsonify({"error": "invalid_days"}), 400
    note = body.get("note")
    session = auth.current_session(request)
    now = auth._now_iso()
    if days > 0:
        db.extend_pro_subscription(playfab_id, days, now)
    else:
        db.reduce_pro_subscription(playfab_id, -days, now)
    db.log_pro_grant(playfab_id, days, session["playfab_id"], now, note)
    if days > 0:
        notifications.notify(playfab_id, "pro_adjusted", f"An admin extended your Pro by {days} days.")
    else:
        notifications.notify(playfab_id, "pro_adjusted", f"An admin reduced your Pro by {-days} days.")
    return jsonify({"pro_expires_at": db.pro_subscription_expires_at(playfab_id)})


@app.route("/api/admin/users/<playfab_id>/pro", methods=["DELETE"])
@auth.require_owner
def admin_pro_revoke_route(playfab_id):
    if auth.is_owner_playfab_id(playfab_id):
        return jsonify({"error": "cannot_modify_owner"}), 400
    session = auth.current_session(request)
    db.revoke_pro_subscription(playfab_id)
    db.log_pro_grant(playfab_id, 0, session["playfab_id"], auth._now_iso(), "revoked")
    notifications.notify(playfab_id, "pro_revoked", "An admin revoked your Pro subscription.")
    return jsonify({"pro_expires_at": None})


@app.route("/api/notifications")
def notifications_list_route():
    session = auth.current_session(request)
    return jsonify({
        "items": list_notifications(session["playfab_id"]),
        "unread_count": unread_notification_count(session["playfab_id"]),
    })


@app.route("/api/notifications/<int:notification_id>/read", methods=["POST"])
def notifications_mark_read_route(notification_id):
    session = auth.current_session(request)
    mark_notification_read(session["playfab_id"], notification_id, auth._now_iso())
    return jsonify({"ok": True})


@app.route("/api/notifications/read-all", methods=["POST"])
def notifications_mark_all_read_route():
    session = auth.current_session(request)
    mark_all_notifications_read(session["playfab_id"], auth._now_iso())
    return jsonify({"ok": True})


@app.route("/api/notifications/all")
def notifications_page_route():
    session = auth.current_session(request)

    def _int_arg(name, default):
        try:
            return int(request.args.get(name, default))
        except (TypeError, ValueError):
            return default

    page = min(max(_int_arg("page", 1), 1), 10**9)
    limit = min(max(_int_arg("limit", 20), 1), 100)

    rows, total = notifications_page(session["playfab_id"], page, limit)
    return jsonify({"rows": rows, "total": total, "page": page, "limit": limit})


@app.route("/api/admin/player-renames")
@auth.require_owner
def admin_player_renames_list_route():
    status = request.args.get("status", "pending")
    if status not in ("pending", "approved", "rejected"):
        return jsonify({"error": "invalid_status"}), 400
    return jsonify({"candidates": db.list_rename_candidates(status)})


@app.route("/api/admin/player-ids")
@auth.require_owner
def admin_player_ids_route():
    """Owner-only: PlayFab id -> current and past names (player_ids). Ids never leave this route."""
    return jsonify({"players": db.player_id_directory()})


@app.route("/api/admin/player-renames/<old_username>/approve", methods=["POST"])
@auth.require_owner
def admin_player_renames_approve_route(old_username):
    session = auth.current_session(request)
    try:
        canon = db.approve_rename(old_username, session["playfab_id"], auth._now_iso())
    except db.RenameGroupError as e:
        return jsonify({"error": e.code}), 409
    if canon is None:
        return jsonify({"error": "no_pending_candidate"}), 404
    return jsonify({"canonical_username": canon})


@app.route("/api/admin/player-renames/<old_username>/reject", methods=["POST"])
@auth.require_owner
def admin_player_renames_reject_route(old_username):
    session = auth.current_session(request)
    if not db.reject_rename(old_username, session["playfab_id"], auth._now_iso()):
        return jsonify({"error": "no_pending_candidate"}), 404
    return jsonify({"ok": True})


@app.route("/api/admin/player-renames/cutover", methods=["POST"])
@auth.require_owner
def admin_player_renames_cutover_route():
    """Owner-only: apply (or clear, with null) a cut-over on an approved link: after
    `valid_until` (YYYY-MM-DDTHH:MM:SS, UTC) the old name belongs to its new holder.
    Never called by a job. Names go in the body, not the path."""
    data = request.get_json(silent=True) or {}
    old = (data.get("old_username") or "").strip() if isinstance(data.get("old_username"), str) else ""
    if not old:
        return jsonify({"error": "missing_username"}), 400
    session = auth.current_session(request)
    result = db.set_link_cutover(old, data.get("valid_until"), session["playfab_id"], auth._now_iso())
    if result == "ok":
        return jsonify({"ok": True})
    if result == "not_found":
        return jsonify({"error": result}), 404
    if result == "bad_time":
        return jsonify({"error": result}), 400
    return jsonify({"error": result}), 409


def _group_action(fn):
    """Shared body of the owner-only group routes: {group, name} -> canonical name."""
    data = request.get_json(silent=True) or {}
    group, name = (data.get(k) for k in ("group", "name"))
    group = group.strip() if isinstance(group, str) else ""
    name = name.strip() if isinstance(name, str) else ""
    if not group or not name:
        return jsonify({"error": "missing_username"}), 400
    session = auth.current_session(request)
    try:
        canon = fn(group, name, session["playfab_id"], auth._now_iso())
    except db.RenameGroupError as e:
        return jsonify({"error": e.code}), 409
    return jsonify({"canonical_username": canon})


@app.route("/api/admin/player-renames/group/current", methods=["POST"])
@auth.require_owner
def admin_player_renames_group_current_route():
    """Owner-only: make `name` the current name of `group`'s player (an existing member, or
    a new name sharing a player id with the group)."""
    return _group_action(db.set_group_current_name)


@app.route("/api/admin/player-renames/group/add", methods=["POST"])
@auth.require_owner
def admin_player_renames_group_add_route():
    """Owner-only: add `name` to `group` as an old name; a shared player id is required."""
    return _group_action(db.add_group_name)


@app.route("/api/admin/player-renames/check", methods=["POST"])
@auth.require_owner
def admin_player_renames_check_route():
    """Owner-submitted pair, scored the same way detect_rename_candidates()
    scores its own candidates but without that job's gone/fresh timing
    windows -- the owner is already naming the pair. Inserts a pending
    candidate (so it shows up in the normal Approve/Reject table) unless
    old_username already has a link of its own, in which case that link is
    returned instead of silently no-op'ing on the insert."""
    data = request.get_json(silent=True) or {}
    old = (data.get("old_username") or "").strip()
    new = (data.get("canonical_username") or "").strip()
    if not old or not new:
        return jsonify({"error": "missing_username"}), 400
    if old.lower() == new.lower():
        return jsonify({"error": "same_username"}), 400
    if db.is_placeholder_name(old) or db.is_placeholder_name(new):
        return jsonify({"error": "placeholder_name"}), 400

    result = db.check_rename_candidate(old, new)
    inserted = False
    if result["existing_link"] is None:
        inserted = db.record_rename_candidate(
            old, new, result["confidence_pct"], result["balance_match_pct"],
            result["name_similarity_pct"], detected_at=auth._now_iso(),
        )
    result["inserted"] = inserted
    return jsonify(result)


@app.route("/api/admin/anonymous-trades")
@auth.require_admin_or_owner
def admin_anonymous_trades():
    """Backs the /admin/anonymous-trades page, reachable by the owner OR a
    granted delegated admin (see
    the internal design notes). Unlike
    most owner-gated routes in this app (a UI-scoping choice, not a
    confidentiality boundary -- see docs/engineering-notes.md), this route's OUTPUT is
    genuinely sensitive inference about real players and has no public
    equivalent -- delegated admins are trusted with that inference too,
    same as /api/admin/tracking -- see
    the internal design notes."""
    def _int_arg(name, default):
        try:
            return int(request.args.get(name, default))
        except (TypeError, ValueError):
            return default

    page = min(max(_int_arg("page", 1), 1), 10**9)
    limit = min(max(_int_arg("limit", 50), 1), 200)

    rows, total = anonymous_trades_page(page, limit)
    match_info = anon_match.candidates_for_page(rows)
    for row in rows:
        info = match_info[anon_match.trade_key(row)]
        row["status"] = info["status"]
        row["candidates"] = info["candidates"]

    return jsonify({"rows": rows, "total": total, "page": page, "limit": limit})


@app.route("/api/admin/payments")
@auth.require_owner
def admin_payments():
    """Owner-only chronological ledger of every in-game partner-API money
    movement (login buy-ins + refunds, Pro purchases) -- see
    the internal design notes."""
    def _int_arg(name, default):
        try:
            return int(request.args.get(name, default))
        except (TypeError, ValueError):
            return default

    page = min(max(_int_arg("page", 1), 1), 10**9)
    limit = min(max(_int_arg("limit", 50), 1), 200)
    direction = request.args.get("direction")
    purpose = request.args.get("purpose")
    playfab_id = request.args.get("playfab_id")
    if (direction is not None and direction not in ("in", "out")) or \
       (purpose is not None and purpose not in ("login_buyin", "login_refund", "pro_purchase", "owner_payout")):
        return jsonify({"error": "bad_filter"}), 400

    rows, total = payment_transactions_page(
        page=page, limit=limit, direction=direction, purpose=purpose, playfab_id=playfab_id,
    )
    return jsonify({"rows": rows, "total": total, "page": page, "limit": limit})


@app.route("/api/admin/payouts", methods=["POST"])
@auth.require_owner
def admin_payout_route():
    """Owner-only manual send from the app's partner account: one currency
    (ELIX or a token ticker), one recipient PlayFab ID, one amount. Every
    attempt is logged to payment_transactions as purpose=owner_payout by
    payments.pay_out. The client-generated idempotency_key makes a retried
    or double-submitted send pay at most once upstream."""
    body = request.get_json(silent=True) or {}
    kind = body.get("kind")
    ticker = str(body.get("ticker") or "").strip().upper() if kind == "token" else None
    playfab_id = str(body.get("playfab_id") or "").strip()
    amount = body.get("amount")
    key = str(body.get("idempotency_key") or "").strip()
    memo = str(body.get("memo") or "").strip()[:200] or None

    if kind not in ("elix", "token") or (kind == "token" and not ticker.isalnum()):
        return jsonify({"error": "invalid_currency"}), 400
    if not playfab_id.isalnum() or len(playfab_id) > 64:
        return jsonify({"error": "invalid_recipient"}), 400
    if isinstance(amount, bool) or not isinstance(amount, (int, float)) \
            or not math.isfinite(amount) or amount <= 0:
        return jsonify({"error": "invalid_amount"}), 400
    if not 8 <= len(key) <= 64:
        return jsonify({"error": "invalid_idempotency_key"}), 400
    if not payments.configured():
        return jsonify({"error": "partner_api_not_configured"}), 503

    result = payments.pay_out(
        "owner_payout", playfab_id, amount, kind=kind, ticker=ticker, memo=memo,
        external_ref=f"owner_payout_{key}", idempotency_key=key,
    )
    if result is None:
        # Same meaning as the ledger's `error` status: no success response,
        # outcome indeterminate -- the money may still have moved.
        return jsonify({"error": "payout_indeterminate"}), 502
    return jsonify({"ok": True, "result": result})


def _aggregate_trade_totals(trades, label_key, label_fn, limit=10):
    """Group `trades` by label_fn(trade), summing trade count and ELIX
    volume per label, and return the top `limit` labels by volume. Shared
    by token_full's top_traders and player_full's favorite_tokens -- same
    aggregation, different label."""
    totals = {}
    for t in trades:
        label = label_fn(t)
        entry = totals.setdefault(label, {"trades": 0, "elix_volume": 0.0})
        entry["trades"] += 1
        entry["elix_volume"] += t["elix_amount"] or 0
    return sorted(
        ({label_key: k, **v} for k, v in totals.items()),
        key=lambda x: -x["elix_volume"],
    )[:limit]


def _holders_with_pct_supply(holders, circulating):
    """Attach pct_supply (None if circulating supply is unknown/zero) to
    each holder row and sort by balance descending."""
    return sorted(
        (
            {**h, "pct_supply": (h["balance"] / circulating * 100) if circulating and circulating > 0 else None}
            for h in holders
        ),
        key=lambda h: -(h["balance"] or 0),
    )


_token_full_cache = _KeyedTTLCache(ttl_seconds=15)


def _token_chart_events(ticker: str) -> list[dict]:
    """Assemble the token-detail price chart's event markers from three
    sources: the ticker's creation, its buyback-flagged dex trades, and
    derived vest-claim events. Each dict matches the frontend ChartEvent
    shape (timestamp/kind/label/detail); sorted ascending by timestamp."""
    events = []

    creation = db.token_creation_event(ticker)
    if creation and creation.get("created_at"):
        events.append({
            "timestamp": creation["created_at"],
            "kind": "token-creation",
            "label": "Token created",
            "detail": f"{ticker} deployed",
        })

    # Cap at 200: each event costs an O(price-points) scan per chart render
    # plus an sr-only <li> -- newest-first query, so limit= keeps the most
    # recent (cf. the stock whale-trade marker cap).
    for trade in db.dex_trades_for_ticker_buyback(ticker, limit=200):
        events.append({
            "timestamp": trade["at"],
            "kind": "buyback",
            "label": "Buyback",
            "detail": f"{trade['elix_amount']:.2f} elix" if trade.get("elix_amount") is not None else "buyback trade",
        })

    for claim in db.token_vest_claim_events(ticker):
        events.append({
            "timestamp": claim["at"],
            "kind": "vest-claim",
            "label": "Vest claim",
            "detail": f"+{claim['delta']:.2f} claimed",
        })

    # str() the key: the three sources' timestamps come from different
    # upstreams; a non-string slipping through would TypeError and 500 here.
    return sorted(events, key=lambda e: str(e["timestamp"]))


def _free_token_view(payload: dict) -> dict:
    """Non-Pro teaser view of a token_full payload: keep only what the
    detail page's hero renders (current price + stretch/delta stats), drop
    every detail panel's data so it's never sent to a free client. Mirrors
    _free_player_view. The frontend blurs the panels behind a Pro CTA."""
    stats = payload.get("stats", {})
    return {
        "ticker": payload["ticker"],
        "price_source": payload["price_source"],
        "locked": True,
        "current_price": payload["current_price"],
        "partner_price_history": [],
        "leaderboard_history": [],
        "latest_detail": None,
        "events": [],
        "recent_trades": [],
        "holders": [],
        "stats": {
            "price_pct_change": stats.get("price_pct_change"),
            "price_stats": None,
            "price_zscore": stats.get("price_zscore"),
            "price_projection": None,
            "trade_counts": {"buys": 0, "sells": 0, "total": 0},
            "avg_trade_size_elix": None,
            "trade_stats_by_window": {},
            "top_traders": [],
        },
    }


@app.route("/api/token/<ticker>/full")
def token_full(ticker):
    """Everything the /token/<ticker> detail page shows: price history from
    whichever source has it, the latest watchlist detail snapshot, recent
    trades, current top holders, and a handful of derived stats (see
    stats.py). Several queries plus up to 500 trades worth of in-Python
    aggregation -- confirmed via load test to be an even worse concurrency
    bottleneck than the market heatmap (a shared link to one popular ticker
    concentrates load on this single entity), hence the cache. Gated behind
    Pro the same way player_full is (see _free_token_view)."""
    ticker = ticker.upper()
    session = auth.current_session(request)
    locked = not auth.has_pro(session["playfab_id"] if session else None)

    def _view(payload):
        return jsonify(_free_token_view(payload) if locked else payload)

    cached = _token_full_cache.peek(ticker)
    if cached is not None:
        return _view(cached)

    with _token_full_cache.lock_for(ticker):
        cached = _token_full_cache.peek(ticker)
        if cached is not None:
            return _view(cached)

        partner_hist = token_price_history(ticker)
        leaderboard_hist = top_tokens_history(ticker)
        trades = attribute_anonymous_buybacks(dex_trades_for_ticker(ticker, limit=500))
        latest_detail = latest_token_detail_for(ticker)

        price_series = [p["price"] for p in partner_hist] or [p["price"] for p in leaderboard_hist]

        buys = sum(1 for t in trades if t["side"] == "buy")
        sells = sum(1 for t in trades if t["side"] == "sell")
        elix_amounts = [t["elix_amount"] for t in trades if t["elix_amount"] is not None]

        # Per-timeframe Buys/Sells/Avg trade size for the Trade Stats card's
        # pill selector (issue #200) -- computed over the same up-to-500
        # `trades` already fetched above, windowed via stats.py's
        # filter_trades_by_window (mirrors the frontend's own
        # filterByTimeframe). "ALL" always equals the lifetime `trade_counts`/
        # `avg_trade_size_elix` fields below, kept alongside for existing
        # consumers.
        trade_stats_by_window = {}
        for window_key in stats.TIMEFRAME_WINDOW_SECONDS:
            window_trades = stats.filter_trades_by_window(trades, window_key)
            window_elix_amounts = [t["elix_amount"] for t in window_trades if t["elix_amount"] is not None]
            trade_stats_by_window[window_key] = {
                "trade_counts": {
                    "buys": sum(1 for t in window_trades if t["side"] == "buy"),
                    "sells": sum(1 for t in window_trades if t["side"] == "sell"),
                    "total": len(window_trades),
                },
                "avg_trade_size_elix": (sum(window_elix_amounts) / len(window_elix_amounts)) if window_elix_amounts else None,
            }

        top_traders = _aggregate_trade_totals(
            trades, "trader", lambda t: "anonymous" if t["anonymous"] else (t["trader"] or "unknown")
        )

        supply = latest_detail.get("supply") if latest_detail else None
        burned = latest_detail.get("burned") if latest_detail else None
        circulating = (supply - burned) if (supply is not None and burned is not None) else None
        holders = _holders_with_pct_supply(latest_ticker_holders(ticker), circulating)

        result = {
            "ticker": ticker,
            "price_source": "dex_feed" if partner_hist else "top_tokens",
            "locked": False,
            "current_price": price_series[-1] if price_series else None,
            "partner_price_history": partner_hist,
            "leaderboard_history": leaderboard_hist,
            "latest_detail": latest_detail,
            "events": _token_chart_events(ticker),
            "recent_trades": trades[:100],
            "holders": holders,
            "stats": {
                "price_pct_change": stats.pct_change(price_series),
                "price_stats": stats.basic_stats(price_series),
                "price_zscore": stats.zscore(price_series),
                "price_projection": stats.linear_projection(price_series),
                "trade_counts": {"buys": buys, "sells": sells, "total": len(trades)},
                "avg_trade_size_elix": (sum(elix_amounts) / len(elix_amounts)) if elix_amounts else None,
                "trade_stats_by_window": trade_stats_by_window,
                "top_traders": top_traders,
            },
        }
        _token_full_cache.set(ticker, result)
    return _view(result)


_token_owner_cache = _KeyedTTLCache(ttl_seconds=60)


def _owner_trade_key(trade):
    return (
        trade.get("at"), trade.get("ticker"), trade.get("side"),
        trade.get("token_amount"), trade.get("elix_amount"),
    )


def _owner_numeric_rate(token, key):
    value = token.get(key)
    return value if isinstance(value, (int, float)) and not isinstance(value, bool) else None


def _decorate_owner_trade(trade, attribution, swap_tax_bps, burn_bps):
    amount = trade.get("elix_amount")
    rates_available = swap_tax_bps is not None and burn_bps is not None
    basis = "current_rate" if rates_available and amount is not None else "unavailable"
    return {
        **trade,
        "attribution": attribution,
        "est_burn_elix": amount * burn_bps / 10000 if amount is not None and rates_available else None,
        "est_tax_elix": amount * swap_tax_bps / 10000 if amount is not None and rates_available else None,
        "est_basis": basis,
    }


def _sum_owner_estimates(trades, key):
    values = [trade[key] for trade in trades]
    return sum(values) if all(value is not None for value in values) else None


def _owner_snapshot_history(ticker, fetched_at):
    # One bulk query (db.token_owner_snapshot_history), not a loop of
    # previous_token_owner_snapshot() calls -- that was an O(n) N+1 query
    # pattern that grew forever for a frequently-viewed ticker, found in
    # review of #373. The row for `fetched_at` is already stored by the
    # time this runs (store_token_owner_snapshot happens first), so it's
    # naturally included as the last entry -- no special-casing needed.
    return db.token_owner_snapshot_history(ticker)


def _owner_cost_basis(ticker, token, named_trades, snapshots, fetched_at):
    collection_start = db.dex_feed_collection_start()
    created_at = token.get("createdAt")
    if not collection_start or not created_at or created_at < collection_start:
        return None

    replay = []
    if snapshots:
        first = snapshots[0]
        first_claimed = first.get("vest_claimed") or 0
        if first_claimed > 0:
            replay.append({
                "at": first.get("vest_start") or token.get("vestStart") or fetched_at,
                "symbol": ticker,
                "side": "buy",
                "quantity": first_claimed,
                "price": 0.0,
                "synthetic": "vest_claim",
            })
        previous_claimed = first_claimed
        for snapshot in snapshots[1:]:
            claimed = snapshot.get("vest_claimed") or 0
            claim_delta = claimed - previous_claimed
            if claim_delta > 0:
                replay.append({
                    "at": snapshot["fetched_at"],
                    "symbol": ticker,
                    "side": "buy",
                    "quantity": claim_delta,
                    "price": 0.0,
                    "synthetic": "vest_claim",
                })
            previous_claimed = claimed

    replay.extend(
        {
            "at": trade.get("at"),
            "symbol": trade.get("ticker"),
            "side": trade.get("side"),
            "quantity": trade.get("token_amount"),
            "price": trade.get("price"),
        }
        for trade in named_trades
    )
    replay.sort(key=lambda trade: trade.get("at") or "")
    latest_detail = db.latest_token_detail_for(ticker)
    current_price = latest_detail.get("price") if latest_detail else None
    return stats.stock_trader_net_activity(replay, {ticker: current_price})


def _build_owner_activity(ticker, raw):
    token = raw.get("token", {}) or {}
    fetched_at = datetime.now(timezone.utc).isoformat(timespec="microseconds").replace("+00:00", "Z")
    db.store_token_owner_snapshot(ticker, raw, fetched_at)
    previous = db.previous_token_owner_snapshot(ticker, fetched_at)

    owner = token.get("deployedBy")
    if token.get("cloak") or not isinstance(owner, str) or not owner.strip():
        return {"available": False, "reason": "cloaked" if token.get("cloak") else "unknown"}
    owner = owner.strip()
    ownership = token.get("ownership", {}) or {}
    swap_tax_bps = _owner_numeric_rate(token, "swapTaxBps")
    burn_bps = _owner_numeric_rate(token, "burnBps")
    named_trades = db.dex_trades_for_ticker_and_trader(ticker, owner)
    buyback_trades = db.dex_trades_for_ticker_buyback(ticker)

    merged = {}
    for source, attribution in ((named_trades, "named"), (buyback_trades, "buyback_mechanic")):
        for trade in source:
            decorated = _decorate_owner_trade(trade, attribution, swap_tax_bps, burn_bps)
            merged.setdefault(_owner_trade_key(trade), decorated)
    # Newest first, same as the regular feed (mergeFeed sorts descending) --
    # not the ascending order dex_trades_for_ticker_and_trader/
    # dex_trades_for_ticker_buyback return their inputs in, which exists
    # only for _owner_cost_basis's FIFO replay elsewhere in this function.
    trades = sorted(merged.values(), key=lambda trade: trade.get("at") or "", reverse=True)

    recent_buybacks = []
    if previous is not None:
        recent_buybacks = sorted(
            (
                trade for trade in (
                    _decorate_owner_trade(t, "buyback_mechanic", swap_tax_bps, burn_bps)
                    for t in buyback_trades
                )
                if trade.get("at") and trade["at"] > previous["fetched_at"]
            ),
            key=lambda trade: trade.get("at") or "",
            reverse=True,
        )

    buyback_count_delta = int(token.get("buybackCount") or 0) - int(previous.get("buyback_count") or 0) if previous else 0
    burned_delta = float(token.get("creatorBurned") or 0) - float(previous.get("creator_burned") or 0) if previous else 0.0
    if previous is not None and (recent_buybacks or buyback_count_delta or burned_delta):
        recent_burned = sum(trade.get("token_amount") or 0 for trade in recent_buybacks)
        buybacks_since_last_view = {
            "recent_buybacks": recent_buybacks,
            "unaccounted": {
                "count": max(0, buyback_count_delta - len(recent_buybacks)),
                "burned": max(0, burned_delta - recent_burned),
            },
            "since": previous["fetched_at"],
        }
    else:
        buybacks_since_last_view = None

    fees = {
        "est_tax_generated_elix": _sum_owner_estimates(trades, "est_tax_elix") if swap_tax_bps is not None and burn_bps is not None else None,
        "est_burn_generated_elix": _sum_owner_estimates(trades, "est_burn_elix") if swap_tax_bps is not None and burn_bps is not None else None,
        "basis": "current_rate" if swap_tax_bps is not None and burn_bps is not None else "unavailable",
        "swap_tax_bps": swap_tax_bps,
        "burn_bps": burn_bps,
    }
    result = {
        "available": True,
        "owner": owner,
        "coverage": {"since": db.earliest_dex_trade_at(ticker), "trade_count": len(trades)},
        "trades": trades,
        "buyback_spend_elix": sum(trade.get("elix_amount") or 0 for trade in buyback_trades),
        "vested_allocation": {
            "total": token.get("vestTotal"),
            "claimed": token.get("vestClaimed"),
            "claimable": token.get("claimable"),
            "vest_start": token.get("vestStart"),
            "vest_days": token.get("vestDays"),
            "vested_now": token.get("vestedNow"),
        },
        "creator_stats": {
            "creator_pct": ownership.get("creatorPct"),
            "creator_burned": token.get("creatorBurned"),
            "buyback_count": token.get("buybackCount"),
            "last_buyback_at": token.get("lastBuybackAt"),
        },
        "fees": fees,
    }
    cost_basis = _owner_cost_basis(
        ticker, token, named_trades, _owner_snapshot_history(ticker, fetched_at), fetched_at
    )
    if cost_basis is None:
        result["pnl_unavailable_reason"] = "predates_collection"
    else:
        result["cost_basis"] = cost_basis
    if buybacks_since_last_view is not None:
        result["buybacks_since_last_view"] = buybacks_since_last_view
    return result


@app.route("/api/token/<ticker>/candles")
@auth.require_pro
def token_candles(ticker):
    """Hourly candles for the token page; Pro, like the page's line chart."""
    return jsonify({"candles": db.token_candles(ticker.upper())})


@app.route("/api/token/<ticker>/owner")
def token_owner_activity(ticker):
    ticker = ticker.upper()
    cached = _token_owner_cache.peek(ticker)
    if cached is not None:
        return jsonify(cached)
    # Unlike /api/feed and /api/player/<u>/full, this route drives the
    # shared PlayFab credential on every cache miss and the cache only holds
    # 200 tickers -- a logged-in-only, unthrottled route otherwise lets an
    # attacker-chosen ticker loop exhaust the worker's threads and burn the
    # owner's PlayFab session against upstream rate limits, which also feeds
    # sweep_token_owner_snapshots/sweep_stock_earnings/the gem pipeline since
    # they all share playfab_auth's session cache.
    if ticker not in known_tickers():
        return jsonify({"available": False, "reason": "unknown_ticker"}), 404
    if _feed_limiter.check(request.remote_addr):
        return jsonify({"error": "rate_limited"}), 429
    with _token_owner_cache.lock_for(ticker):
        cached = _token_owner_cache.peek(ticker)
        if cached is not None:
            return jsonify(cached)
        try:
            raw = token_owner.fetch_owner_snapshot(ticker)
        except Exception:
            result = {"available": False, "reason": "fetch_failed"}
            _token_owner_cache.set(ticker, result)
            return jsonify(result)
        result = _build_owner_activity(ticker, raw)
        _token_owner_cache.set(ticker, result)
    return jsonify(result)


# See issue #143: an unauthenticated request for any username with no
# stored history triggers a synchronous 10s outbound HTTP GET to upstream.
# Three layers guard against a script tying up all 4 gunicorn request
# threads / proxying abuse against upstream through this server:
# - a per-IP rate limit on how often the live-lookup branch can run at all
# - a semaphore capping how many of those outbound calls can be in flight
#   at once, so a burst of distinct nonexistent usernames can't occupy
#   every request thread simultaneously
# - a short TTL cache of "just looked up, not found" usernames, so repeat
#   lookups of the same nonexistent username don't re-hit upstream
_player_live_lookup_limiter = RateLimiter(max_attempts=20, window_seconds=60)
_player_live_lookup_semaphore = threading.BoundedSemaphore(2)
PLAYER_NOT_FOUND_CACHE_TTL_SECONDS = 60
_player_not_found_cache = _KeyedTTLCache(ttl_seconds=PLAYER_NOT_FOUND_CACHE_TTL_SECONDS)


def _player_recently_not_found(username: str) -> bool:
    return _player_not_found_cache.peek(username.lower()) is not None


def _mark_player_not_found(username: str) -> None:
    _player_not_found_cache.set(username.lower(), True)


def _merge_live_trades(dex_trades, live_dex_trades):
    """Dedup stored dex trades against a live upstream fetch (same trade
    can appear in both) and return them newest-first."""
    merged_trades = []
    seen = set()
    for t in dex_trades + live_dex_trades:
        key = (t["at"], t["trader"], t["ticker"], t["token_amount"], t["side"])
        if key in seen:
            continue
        seen.add(key)
        merged_trades.append(t)
    return sorted(merged_trades, key=lambda t: t["at"] or "", reverse=True)


_player_full_cache = _KeyedTTLCache(ttl_seconds=15)


def _free_player_view(payload: dict) -> dict:
    """Non-Pro teaser view of a player_full payload: keep only what the
    detail page's hero renders (current portfolio value + the two hero
    stats), drop every detail panel's data so it's never sent to a free
    client. The frontend blurs the panels behind a Pro CTA."""
    stats = payload.get("stats", {})
    return {
        "username": payload["username"],
        "live": payload["live"],
        "locked": True,
        "current": payload["current"],
        "portfolio_history": [],
        "holdings": [],
        "recent_dex_trades": [],
        "recent_elix_trades": [],
        "realized_pnl": None,
        "stats": {
            "portfolio_pct_change": stats.get("portfolio_pct_change"),
            "portfolio_stats": None,
            "portfolio_zscore": stats.get("portfolio_zscore"),
            "portfolio_projection": None,
            "balance_pct_change": None,
            "trade_counts": {"dex": 0, "elix": 0},
            "elix_in": 0,
            "elix_out": 0,
            "net_elix_flow": 0,
            "favorite_tokens": [],
        },
    }


@app.route("/api/player/<username>/full")
def player_full(username):
    """Everything the /player/<username> detail page shows: portfolio
    history, current holdings, recent trades (dex + elix), and derived
    stats (see stats.py). Falls back to a live, unstored upstream lookup
    (`live: true`, `current` built from the live payload) when there's no
    stored history for this username -- i.e. it isn't on the watchlist.
    See the internal design notes.

    Checked before any of that (including the not-found-cache/rate-limit/
    semaphore checks below) -- confirmed via load test to be an even worse
    concurrency bottleneck than the market heatmap, and for the live-lookup
    branch a cache hit here also means concurrent viewers of the same
    unstored username no longer compete for the 2-slot semaphore. Only a
    successful result is ever cached -- the 404/429/503 branches return
    directly without touching the cache."""
    session = auth.current_session(request)
    locked = not auth.has_pro(session["playfab_id"] if session else None)

    def _view(payload):
        return jsonify(_free_player_view(payload) if locked else payload)

    cache_key = username.lower()
    cached = _player_full_cache.peek(cache_key)
    if cached is not None:
        return _view(cached)

    with _player_full_cache.lock_for(cache_key):
        cached = _player_full_cache.peek(cache_key)
        if cached is not None:
            return _view(cached)

        portfolio_hist = player_history(username)
        holdings = latest_player_holdings(username)
        dex_trades = dex_trades_for_trader(username, limit=500)
        elix_trades = elix_trades_for_trader(username, limit=500)

        live = False
        if portfolio_hist:
            current = {
                "elix_balance": portfolio_hist[-1]["elix_balance"],
                "portfolio_elix": portfolio_hist[-1]["portfolio_elix"],
                "fetched_at": portfolio_hist[-1]["fetched_at"],
            }
        else:
            if _player_recently_not_found(username):
                return jsonify({"error": "player not found"}), 404
            if _player_live_lookup_limiter.check(request.remote_addr):
                return jsonify({"error": "rate_limited"}), 429
            if not _player_live_lookup_semaphore.acquire(timeout=10):
                return jsonify({"error": "upstream_busy"}), 503
            try:
                payload = poller.fetch_player_live(username)
            except Exception:
                _mark_player_not_found(username)
                return jsonify({"error": "player not found"}), 404
            finally:
                _player_live_lookup_semaphore.release()

            live = True
            fetched_at = datetime.now(timezone.utc).isoformat()
            player = payload.get("player", {}) or {}
            current = {
                "elix_balance": player.get("elixBalance"),
                "portfolio_elix": payload.get("portfolioElix"),
                "fetched_at": fetched_at,
            }
            holdings = [
                {
                    "username": username,
                    "fetched_at": fetched_at,
                    "ticker": h.get("ticker"),
                    "name": h.get("name"),
                    "balance": h.get("balance"),
                    "price": h.get("price"),
                    "value_elix": h.get("valueElix"),
                }
                for h in (payload.get("holdings") or [])
            ]
            live_dex_trades = [
                {
                    "at": t.get("at"),
                    "trader": t.get("trader") or "anonymous",
                    "anonymous": int(bool(t.get("anonymous"))),
                    "buyback": int(bool(t.get("buyback"))),
                    "side": t.get("side"),
                    "ticker": t.get("ticker"),
                    "token_amount": t.get("tokenAmount"),
                    "elix_amount": t.get("elixAmount"),
                    "price": t.get("price"),
                }
                for t in (payload.get("trades") or [])
            ]
            dex_trades = _merge_live_trades(dex_trades, live_dex_trades)

        portfolio_series = [p["portfolio_elix"] for p in portfolio_hist]
        balance_series = [p["elix_balance"] for p in portfolio_hist]

        favorite_tokens = _aggregate_trade_totals(dex_trades, "ticker", lambda t: t["ticker"])

        elix_in = sum(t["elix"] for t in elix_trades if t["side"] == "buy")
        elix_out = sum(t["elix"] for t in elix_trades if t["side"] == "sell")

        canon = db.canonical_username(username)
        realized_pnl = _obsidian_traders_data()["by_trader"].get(canon.lower())
        result = {
            # An old-name URL displays the current identity -- the point of
            # the rename-merge feature.
            "username": canon,
            "live": live,
            "locked": False,
            "past_usernames": sorted(
                n for n in db.resolve_alias_set(canon) if n not in (canon, username)
            ),
            "current": current,
            "portfolio_history": portfolio_hist,
            "holdings": holdings,
            "recent_dex_trades": dex_trades[:100],
            "recent_elix_trades": elix_trades[:100],
            "realized_pnl": realized_pnl,
            "stats": {
                "portfolio_pct_change": stats.pct_change(portfolio_series),
                "portfolio_stats": stats.basic_stats(portfolio_series),
                "portfolio_zscore": stats.zscore(portfolio_series),
                "portfolio_projection": stats.linear_projection(portfolio_series),
                "balance_pct_change": stats.pct_change(balance_series),
                "trade_counts": {"dex": len(dex_trades), "elix": len(elix_trades)},
                "elix_in": elix_in,
                "elix_out": elix_out,
                "net_elix_flow": elix_in - elix_out,
                "favorite_tokens": favorite_tokens,
            },
        }
        _player_full_cache.set(cache_key, result)
    return _view(result)


# See issue #144: these read-only feed/export routes had no rate limiting
# at all. Generous per-IP limits (well above normal UI polling cadence --
# the dashboard's own 20s refetchInterval, see issue #139) that still bound
# a scripted burst.
_feed_limiter = RateLimiter(max_attempts=60, window_seconds=60)
_export_limiter = RateLimiter(max_attempts=10, window_seconds=60)


@app.route("/api/feed/dex")
def feed_dex():
    if _feed_limiter.check(request.remote_addr):
        return jsonify({"error": "rate_limited"}), 429
    with get_conn() as conn:
        rows = conn.execute("SELECT * FROM dex_feed ORDER BY at DESC LIMIT 200").fetchall()
    return jsonify(attribute_anonymous_buybacks([dict(r) for r in rows]))


@app.route("/api/feed/elix")
def feed_elix():
    if _feed_limiter.check(request.remote_addr):
        return jsonify({"error": "rate_limited"}), 429
    with get_conn() as conn:
        rows = conn.execute("SELECT * FROM elix_feed ORDER BY at DESC LIMIT 200").fetchall()
    return jsonify([dict(r) for r in rows])


@app.route("/api/feed/creations")
def feed_creations():
    if _feed_limiter.check(request.remote_addr):
        return jsonify({"error": "rate_limited"}), 429
    return jsonify(token_creation_events())


# Non-Pro viewers get only this many feed rows as a paywall teaser; the rest
# is never sent to the client (see the /api/feed route below).
FREE_FEED_PREVIEW_ROWS = 8

# #472 Obsidian analytics pages (Structure/Health/Traders) are teaser + Pro:
# non-Pro viewers get the first N rows of each ranked list; the rest is never
# sent (same server-side boundary as FREE_FEED_PREVIEW_ROWS).
FREE_ANALYTICS_PREVIEW_ROWS = 5


def _request_is_pro() -> bool:
    session = auth.current_session(request)
    return auth.has_pro(session["playfab_id"] if session else None)


def _pro_teaser(rows: list, is_pro: bool) -> dict:
    """{rows, total, locked} for one ranked list: full for Pro, the first
    FREE_ANALYTICS_PREVIEW_ROWS otherwise. `total` is always the full count
    so the UI can say "5 of 83"."""
    return {
        "rows": rows if is_pro else rows[:FREE_ANALYTICS_PREVIEW_ROWS],
        "total": len(rows),
        "locked": not is_pro and len(rows) > FREE_ANALYTICS_PREVIEW_ROWS,
    }


# --- #472 SLICE: structure (routes below owned by the structure slice) ---
# Full (Pro) result computed once per 10 min for everyone; the teaser is
# applied per request, so the cached value never varies by viewer.
_obsidian_structure_cache = _TTLCache(ttl_seconds=600)


@app.route("/api/obsidian/structure")
def obsidian_structure():
    import obsidian_structure as structure

    full = _obsidian_structure_cache.get(structure.compute)
    is_pro = _request_is_pro()
    total = full["correlation_total"]
    return jsonify({
        "correlation": {
            **(full["correlation"] if is_pro else full["correlation_teaser"]),
            "total": total,
            "locked": not is_pro and total > structure.TEASER_MATRIX_TICKERS,
        },
        "anomalies": _pro_teaser(full["anomalies"], is_pro),
        "volatility": _pro_teaser(full["volatility"], is_pro),
        "metadata": full["metadata"],
    })
# --- END SLICE: structure ---


# --- #472 SLICE: health (routes below owned by the health slice) ---
import obsidian_health  # noqa: E402 -- kept inside the slice markers on purpose

# The board is identical for every caller, so compute once per ~5 min; the
# Pro teaser is applied per request on top of the shared cached value.
_obsidian_health_cache = _TTLCache(ttl_seconds=300)


@app.route("/api/obsidian/health")
def obsidian_health_board():
    """Rug/abandonment risk board (#472): heuristic rules, not predictions.
    summary/rules are free; the ranked token board is teaser + Pro."""
    board = _obsidian_health_cache.get(obsidian_health.compute_board)
    return jsonify({
        "generated_at": board["generated_at"],
        "summary": board["summary"],
        "rules": board["rules"],
        "board": _pro_teaser(board["tokens"], _request_is_pro()),
    })


@app.route("/api/obsidian/protocol")
def obsidian_protocol():
    """Health tab 'Protocol' section from /terminal/obsidian + vitrineTreasury.
    Current figures are free; the history is Pro (withheld server-side)."""
    is_pro = _request_is_pro()
    data = db.obsidian_protocol(include_history=is_pro)
    data["locked"] = not is_pro and data["latest"] is not None
    return jsonify(data)
# --- END SLICE: health ---


# --- #472 SLICE: traders (routes below owned by the traders slice) ---
# Whole-dex_feed average-cost replay (obsidian_traders.py): identical for
# every caller, so compute once per window and apply the Pro teaser per
# request. Also backs player_full's realized_pnl summary. Imported here (not
# at the top) to keep this slice self-contained; the module name is aliased
# because the route function below is also called obsidian_traders.
import obsidian_traders as obsidian_traders_mod  # noqa: E402

_obsidian_traders_cache = _TTLCache(ttl_seconds=300)


def _obsidian_traders_data() -> dict:
    return _obsidian_traders_cache.get(obsidian_traders_mod.compute)


@app.route("/api/obsidian/traders")
def obsidian_traders():
    """Realized-P&L leaderboard (#472). `gainers` is realized P&L
    descending, `losers` ascending -- the same cached ranking, each through
    _pro_teaser so non-Pro viewers only ever receive the top rows."""
    data = _obsidian_traders_data()
    is_pro = _request_is_pro()
    ranked = data["ranked"]
    return jsonify({
        "since": data["since"],
        "gainers": _pro_teaser(ranked, is_pro),
        "losers": _pro_teaser(ranked[::-1], is_pro),
    })
# --- END SLICE: traders ---


# --- Obsidian Network boards: relays + names (obsidian_network.py) ---
import obsidian_network  # noqa: E402

_NETWORK_PRO_KEYS = ("player", "player_as_of", "owner_paid_elix", "earned_since_elix")
# board -> (compute, {Pro-only list -> strip identity keys}, {list -> withheld wholesale})
_NETWORK_BOARDS = {
    "relays": (obsidian_network.compute_relays, {"top_earners"}, {"best_buys"}),
    "names": (obsidian_network.compute_names, {"coming_free", "holders", "sales"}, {"asks"}),
}
_network_caches = {k: _TTLCache(ttl_seconds=300) for k in _NETWORK_BOARDS}


def _network_view(board: str, is_pro: bool) -> dict:
    """Cached full result is shared by every caller; the free view is built
    from copies (never mutate the cached dict or its rows)."""
    compute, teased, withheld = _NETWORK_BOARDS[board]

    def build():
        with db.get_conn() as conn:
            return compute(conn, auth._now_iso())

    full = _network_caches[board].get(build)
    out = dict(full)
    for key in teased:
        t = _pro_teaser(full[key], is_pro)
        if not is_pro:
            t["rows"] = [{k: v for k, v in r.items() if k not in _NETWORK_PRO_KEYS} for r in t["rows"]]
        out[key] = t
    for key in withheld:
        out[key] = {"rows": full[key] if is_pro else [], "total": len(full[key]), "locked": not is_pro}
    return out


@app.route("/api/obsidian/network/<board>")
def obsidian_network_board(board):
    if board not in _NETWORK_BOARDS:
        abort(404)
    return jsonify(_network_view(board, _request_is_pro()))


@app.route("/api/player/<username>/names")
def player_elix_names(username):
    """Known .elix names of one player (Pro: who holds which names is Pro-only, like the board's Player column)."""
    if not _request_is_pro():
        return jsonify({"locked": True, "primary_name": None, "as_of": None, "names": []})
    with db.get_conn() as conn:
        return jsonify({"locked": False, **obsidian_network.player_names(conn, username)})
# --- END: Obsidian Network boards ---


# --- Obsidian reports: smart money, flow, launches, whales ---
# One cache per
# (report, allowed param value): _TTLCache holds a single slot.
import obsidian_reports  # noqa: E402

_LAUNCH_DAYS = (1, 3, 7)
_WHALE_MINS = (1_000_000, 5_000_000, 10_000_000)
_obsidian_reports_caches = {
    key: _TTLCache(ttl_seconds=300)
    for key in [("smart-money", None), ("flow", None),
                *(("launches", d) for d in _LAUNCH_DAYS), *(("whales", m) for m in _WHALE_MINS)]
}


def _obsidian_reports_reset():
    for cache in _obsidian_reports_caches.values():
        cache.reset()


def _obsidian_report(name, param, report):
    """report(conn, now_iso) -> rows; cached for everyone, teaser per request."""
    def compute():
        now_iso = auth._now_iso()
        with db.get_conn() as conn:
            return {"generated_at": now_iso, "rows": report(conn, now_iso)}

    data = _obsidian_reports_caches[(name, param)].get(compute)
    return jsonify({"generated_at": data["generated_at"], **_pro_teaser(data["rows"], _request_is_pro())})


def _allowed_int_arg(name, allowed, default):
    try:
        value = int(request.args.get(name, default))
    except ValueError:
        return None
    return value if value in allowed else None


@app.route("/api/obsidian/smart-money")
def obsidian_smart_money():
    return _obsidian_report("smart-money", None, lambda conn, now: obsidian_reports.smart_money(
        conn, now, ranked=_obsidian_traders_data()["ranked"]))


@app.route("/api/obsidian/flow")
def obsidian_flow():
    return _obsidian_report("flow", None, obsidian_reports.flow)


@app.route("/api/obsidian/launches")
def obsidian_launches():
    days = _allowed_int_arg("days", _LAUNCH_DAYS, 1)
    if days is None:
        return jsonify({"error": "days must be one of 1, 3, 7"}), 400
    return _obsidian_report("launches", days, lambda conn, now: obsidian_reports.launches(conn, now, days=days))


@app.route("/api/obsidian/whales")
def obsidian_whales():
    min_elix = _allowed_int_arg("min", _WHALE_MINS, 1_000_000)
    if min_elix is None:
        return jsonify({"error": "min must be one of 1000000, 5000000, 10000000"}), 400
    return _obsidian_report("whales", min_elix, lambda conn, now: obsidian_reports.whales(conn, now, min_elix=min_elix))
# --- END Obsidian reports ---


@app.route("/api/feed")
def feed():
    """Paginated, filterable merge of dex trades + elix transfers for the
    /feed page. Query params: ticker=<ticker or ELIX> (optional, exact
    case-insensitive match -- ELIX selects elix_feed rows, any other value
    selects dex_feed rows for that ticker), trader=<username> (optional,
    exact case-insensitive match, applies to whichever table(s) `ticker`
    already selected), since=<ISO8601>/until=<ISO8601> (optional, inclusive
    `at` bounds -- the frontend's timeframe picker), page=<n> (default 1),
    limit=<n> (default 50, capped 1-500)."""
    ticker = request.args.get("ticker") or None
    trader = request.args.get("trader") or None
    since = request.args.get("since") or None
    until = request.args.get("until") or None

    def _int_arg(name, default):
        try:
            return int(request.args.get(name, default))
        except (TypeError, ValueError):
            return default

    page = min(max(_int_arg("page", 1), 1), 10**9)
    limit = min(max(_int_arg("limit", 50), 1), 500)

    if _feed_limiter.check(request.remote_addr):
        return jsonify({"error": "rate_limited"}), 429

    session = auth.current_session(request)
    locked = not auth.has_pro(session["playfab_id"] if session else None)
    if locked:
        page = 1
        limit = min(limit, FREE_FEED_PREVIEW_ROWS)

    rows, total = feed_page(ticker, trader, page, limit, since, until)
    return jsonify({"rows": rows, "total": total, "page": page, "limit": limit, "locked": locked})


EXPORTABLE_TABLES = {
    "snapshots": "at",
    "chart_points": "t",
    "top_tokens": "snapshot_at",
    "dex_feed": "at",
    "elix_feed": "at",
    "token_prices": "fetched_at",
    "player_snapshots": "fetched_at",
    "player_holdings": "fetched_at",
    "token_detail": "fetched_at",
    "token_owner_snapshot": "fetched_at",
    "elix_tiers": "at",
    "liquidity_security": "at",
    "token_creation_events": "created_at",
    "token_universe": "fetched_at",
}


# Table buckets for /api/admin/export-db -- see
# the internal design notes.
CRYPTO_EXPORT_TABLES = {
    "snapshots", "chart_points", "top_tokens", "dex_feed", "elix_feed",
    "token_prices", "player_snapshots", "player_holdings", "token_detail",
    "token_creation_events", "elix_tiers", "liquidity_security",
    "token_owner_snapshot", "token_universe",
    "player_display_names",
    "obsidian_macro_snapshots", "vitrine_treasury_snapshots",
    "names_events", "names_registry", "names_market_snapshots", "names_listings",
    "relay_map_snapshots", "relay_hub_snapshots", "relay_days", "relay_sales", "network_job_state",
    "network_overview_snapshots", "player_primary_names",
}
STOCK_EXPORT_TABLES = {"stock_prices", "stock_price_history", "stock_trade_feed", "earnings_reports", "earnings_upcoming",
                       "stock_baselines", "baseline_checks", "stock_fundamentals_snapshots",
                       "stock_index_delistings",
                       "company_snapshots", "company_ipo_snapshots", "stock_flow_snapshots", "stock_flow_totals",
                       "dividend_distributions", "dividend_pool_snapshots", "dividend_totals_snapshots",
                       "stock_hourly_bars"}
GEM_EXPORT_TABLES = {"gem_prices", "gem_price_history", "gem_commodities_snapshots", "economy_snapshots",
                    "gem_supply_snapshots", "pawn_rate_snapshots", "commission_pool_snapshots",
                    "card_utility_floors", "card_floors", "richest_fortune"}
# Never economy data -- only ever candidates when scope=full, and even then
# only for the real owner (matches /api/admin/logins and /api/admin/users
# staying strictly owner-only elsewhere in this app).
OWNER_ONLY_EXPORT_TABLES = {
    "admin_grants", "stock_access_grants", "gem_access_grants", "secret_access_grants",
    "login_events", "login_requests", "action_log",
    "pro_subscriptions", "pro_purchases", "pro_grant_log",
    "payment_transactions",
    "pawn_sales",
    "player_ids",
    "player_lookup_state",
    "player_reputation",
    "player_identity_links",
    "starred",
    "notifications",
    "owner_alerts_sent",
}
# Tables in none of the buckets above (notably auth_sessions, whose
# session_id is a live bearer token) are never exported: admin_export_db()
# only ever copies tables it finds in a requested bucket.

_db_export_limiter = RateLimiter(max_attempts=3, window_seconds=60)
_EXPORT_CHUNK_ROWS = 20_000
_EXPORT_CHUNK_SLEEP_SECONDS = 0.05


def _copy_table_chunked(dest, table, chunk_rows=_EXPORT_CHUNK_ROWS, sleep_seconds=_EXPORT_CHUNK_SLEEP_SECONDS):
    """Copy one table from the attached `src` database into `dest` in rowid-keyset
    batches, sleeping briefly between batches on large tables -- same idea as
    sqlite3.Connection.backup()'s pages=/sleep= chunking (still used elsewhere in
    this app), so a big table doesn't run as one long uninterrupted write burst
    that starves the VM's shared vCPU for everyone else (see
    the internal design notes)."""
    last_rowid = 0
    while True:
        batch = dest.execute(
            f"SELECT rowid FROM src.{table} WHERE rowid > ? ORDER BY rowid LIMIT ?",  # noqa: S608 - table is from the fixed *_EXPORT_TABLES buckets, never request input
            (last_rowid, chunk_rows),
        ).fetchall()
        if not batch:
            break
        first_rowid, last_rowid = batch[0][0], batch[-1][0]
        dest.execute(
            f"INSERT INTO {table} SELECT * FROM src.{table} WHERE rowid >= ? AND rowid <= ?",  # noqa: S608 - see above
            (first_rowid, last_rowid),
        )
        if len(batch) == chunk_rows:
            time.sleep(sleep_seconds)


@app.route("/api/export/<table>.csv")
@auth.require_pro
def export_csv(table):
    """Full dump of any table as CSV, for real analysis (pandas.read_csv can
    hit this URL directly). Unlike the live-feed endpoints, this isn't capped
    at 200 rows by default -- it's everything collected so far, ordered
    chronologically. Optional `limit`/`offset` query params (see issue #144)
    let a caller page through a table that's grown large, but omitting them
    keeps the documented full-dump behavior unchanged."""
    if table not in EXPORTABLE_TABLES:
        return jsonify({"error": "unknown_table", "available": list(EXPORTABLE_TABLES)}), 404
    if _export_limiter.check(request.remote_addr):
        return jsonify({"error": "rate_limited"}), 429

    order_col = EXPORTABLE_TABLES[table]
    import csv

    limit_sql, params = "", []
    limit_arg = request.args.get("limit")
    if limit_arg is not None:
        try:
            limit = min(max(int(limit_arg), 1), 1_000_000)
        except ValueError:
            return jsonify({"error": "invalid_limit"}), 400
        offset_arg = request.args.get("offset", "0")
        try:
            offset = max(int(offset_arg), 0)
        except ValueError:
            return jsonify({"error": "invalid_offset"}), 400
        limit_sql = " LIMIT ? OFFSET ?"
        params = [limit, offset]

    class _EchoBuffer:
        """csv.writer target that returns each written line instead of
        buffering it, so rows can be yielded to the WSGI server one at a
        time -- a full table (dex_feed etc. can run millions of rows) never
        sits in memory all at once as a row list, a CSV string, and a
        response body simultaneously. That combination is what could OOM
        gunicorn's single worker (a 4GB box, one process) and take the
        in-process scheduler down with it -- the same risk stock_trade_feed
        stays unexported for."""

        def write(self, value):
            return value

    def _generate():
        writer = csv.writer(_EchoBuffer())
        with get_conn() as conn:
            cursor = conn.execute(
                f"SELECT * FROM {table} ORDER BY {order_col} ASC{limit_sql}",  # noqa: S608 - table is allowlisted above, limit_sql has no interpolated values
                params,
            )
            first = cursor.fetchone()
            if first is None:
                return
            yield writer.writerow(first.keys())
            yield writer.writerow(list(first))
            for row in cursor:
                yield writer.writerow(list(row))

    return app.response_class(_generate(), mimetype="text/csv")


@app.route("/api/admin/export-db")
@auth.require_admin_or_owner
def admin_export_db():
    """Full-database (or domain-scoped) export for a trusted collaborator --
    see the internal design notes. Built by
    attaching the live DB and copying only the *kept* tables' schema+rows
    into a fresh file, table by table, in rowid-keyset batches
    (_copy_table_chunked) -- excluded tables (auth_sessions, and
    owner-only/domain tables outside the requested scope) are never written
    into the destination file at all, so there's nothing to scrub afterward.
    This replaced an earlier backup-the-whole-file-then-DROP+VACUUM approach
    (issue: a single unbatched VACUUM on the full DB pegged the VM's shared
    vCPU and froze the site for other users) -- do not reintroduce a
    whole-database VACUUM here."""
    scope = request.args.get("scope", "full")
    if scope not in ("full", "crypto", "stock", "gem"):
        return jsonify({"error": "invalid_scope"}), 400

    if _db_export_limiter.check(request.remote_addr):
        return jsonify({"error": "rate_limited"}), 429

    session = auth.current_session(request)
    is_owner = bool(session and session["is_owner"])

    if scope == "full":
        keep_tables = CRYPTO_EXPORT_TABLES | STOCK_EXPORT_TABLES | GEM_EXPORT_TABLES
        if is_owner:
            keep_tables |= OWNER_ONLY_EXPORT_TABLES
    else:
        keep_tables = {"crypto": CRYPTO_EXPORT_TABLES, "stock": STOCK_EXPORT_TABLES, "gem": GEM_EXPORT_TABLES}[scope]

    # db.DB_PATH, not config.DB_PATH -- tests monkeypatch only the former
    # (db.py's get_conn() resolves it dynamically per-call), so reading
    # config.DB_PATH here would silently attach the wrong file under test.
    # In production the two are always the same value.
    live_db_path = os.path.abspath(db.DB_PATH)
    tmp = tempfile.NamedTemporaryFile(suffix=".db", delete=False, dir=os.path.dirname(live_db_path))
    tmp.close()
    try:
        dest = sqlite3.connect(tmp.name)
        try:
            dest.execute("ATTACH DATABASE ? AS src", (live_db_path,))
            schema_rows = dest.execute(
                "SELECT type, sql, tbl_name FROM src.sqlite_master WHERE type IN ('table', 'index') AND sql IS NOT NULL"
            ).fetchall()
            # Tables must exist before their indexes -- sort stably so each
            # table's own CREATE TABLE runs ahead of any CREATE INDEX on it.
            wanted_schema = sorted(
                (row for row in schema_rows if row[2] in keep_tables),
                key=lambda row: row[0] != "table",
            )
            for _type, sql, _tbl_name in wanted_schema:
                dest.execute(sql)
            # Only tables that actually exist in the live DB -- a bucketed
            # table missing there (older DB, dropped table) is skipped, not a 500.
            live_tables = {tbl for type_, _sql, tbl in schema_rows if type_ == "table"}
            for table in keep_tables & live_tables:
                _copy_table_chunked(dest, table)
            dest.commit()
            dest.execute("DETACH DATABASE src")
        finally:
            dest.close()
    except Exception:
        try:
            os.unlink(tmp.name)
        except OSError:
            pass
        raise

    timestamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    filename = f"market-terminal-export-{scope}-{timestamp}.db"

    @after_this_request
    def _cleanup_temp_export(response):
        try:
            os.unlink(tmp.name)
        except OSError:
            pass
        return response

    response = send_file(tmp.name, as_attachment=True, download_name=filename, mimetype="application/x-sqlite3")
    response.headers["Cache-Control"] = "no-store"
    return response


@app.route("/api/status")
def status():
    """Login-gated (not under /api/public/) -- deliberately does not include watched_players/
    watched_tokens (see issue #146): that list is only meant to be
    UI-scoped behind auth.require_owner elsewhere, not exposed here too."""
    with get_conn() as conn:
        count = conn.execute("SELECT COUNT(*) AS c FROM snapshots").fetchone()["c"]
        latest = conn.execute("SELECT * FROM snapshots ORDER BY at DESC LIMIT 1").fetchone()
    return jsonify({
        "snapshots_collected": count,
        "poll_interval_seconds": POLL_SECONDS,
        "latest": dict(latest) if latest else None,
        "partner_api_configured": payments.configured(),
        **refund_health(),
    })


@app.route("/", defaults={"path": ""})
@app.route("/<path:path>")
def spa(path):
    """Serve the built React SPA for everything that isn't /api/* -- React
    Router owns client-side routing from here (including deep links like
    /token/ORBIT hitting the server directly). Every real /api/* route is
    registered above with a static path, which Werkzeug always matches
    ahead of this catch-all regardless of registration order; the
    startswith check below only catches /api/* paths that don't match any
    of them, so those still 404 as JSON instead of falling through to the
    SPA shell."""
    if path.startswith("api/"):
        return jsonify({"error": "not_found"}), 404
    if path:
        try:
            return send_from_directory(FRONTEND_DIST, path)
        except NotFound:
            pass  # not a built asset -- a client-side route; serve the shell
    index_path = os.path.join(FRONTEND_DIST, "index.html")
    if not os.path.exists(index_path):
        return "frontend not built. Run `npm run build` in frontend/ first", 501
    return send_from_directory(FRONTEND_DIST, "index.html")


@app.errorhandler(404)
def not_found(e):
    return render_template("error.html", code=404, message="Page not found."), 404


@app.errorhandler(500)
def server_error(e):
    return render_template("error.html", code=500, message="Something broke."), 500


if __name__ == "__main__":
    app.run(host="0.0.0.0", port=config.PORT)
