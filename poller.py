import logging
import random
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timezone
from urllib.parse import quote

import requests

import config
import upstream_budget
import db

EXPLORER_API_BASE = f"{config.UPSTREAM_BASE_URL}/explorer/api"
API_URL = f"{EXPLORER_API_BASE}/overview"
HEADERS = {"User-Agent": "market-terminal/1.0 (personal analytics bot)"}

# Every sweep/poll function below hits this same host, often 100+ times per
# cycle (sweep_token_details/sweep_player_details loop over every known
# ticker/player). A bare requests.get() opens a brand-new TCP+TLS
# connection per call -- confirmed live via py-spy against production
# (issue [perf-2026-08-03-cpu]): threads repeatedly caught in
# ssl_wrap_socket/do_handshake, not in any of this project's own code, and
# CPU stayed high even after fixing the unrelated dashboard-query issue in
# db.py. A shared Session reuses one pooled connection per host via HTTP
# keep-alive, eliminating the repeated TLS handshake cost.
_session = requests.Session()
# Default HTTPAdapter pool_maxsize (10) is smaller than the concurrent
# connection count sweep_token_details()/sweep_player_details() can produce
# once parallelized (SWEEP_FETCH_WORKERS threads each, both sweeps able to
# run concurrently on independent intervals) -- confirmed live post-deploy:
# "Connection pool is full, discarding connection" warnings, which silently
# defeated the whole reason this shared Session exists (keep-alive reuse,
# see the comment above).
#
# Must stay comfortably above the peak concurrent connections the sweeps
# can produce (both sweep_token_details/sweep_player_details can run at
# once, each up to SWEEP_FETCH_WORKERS concurrent fetches, plus
# fetch_and_store()/poll_watchlist()'s own incidental use of the same
# session) -- a hardcoded pool size here would silently re-break if
# SWEEP_FETCH_WORKERS is ever tuned up without a matching change here
# (this is the documented response to a sweep overrun warning -- see
# the internal design notes. Task 4
# Step 5). See the internal design notes.
_POOL_MAXSIZE = max(20, config.SWEEP_FETCH_WORKERS * 2 + 4)
_pool_adapter = upstream_budget.mount(_session, pool_maxsize=_POOL_MAXSIZE)  # paced: shared upstream budget

WATCHED_PLAYERS = config.WATCHED_PLAYERS
WATCHED_TOKENS = config.WATCHED_TOKENS

logger = logging.getLogger("poller")

# See issue #110: db.known_players() never forgets a username once seen, and
# a renamed player's old username starts 404ing upstream permanently (no
# stable player ID exists to detect the rename directly -- confirmed against
# the live API). Without this, sweep_player_details() would keep spending an
# outbound request and a log line on that dead username every single sweep
# cycle, forever. In-memory only (reset on process restart, which just
# re-learns the same usernames are gone within a few cycles) -- this doesn't
# need to survive a restart to do its job.
PLAYER_404_CONFIRM_THRESHOLD = 3
_player_404_streaks: dict[str, int] = {}
_player_confirmed_gone: set[str] = set()

# Fraction of a sweep's own configured interval past which its duration
# gets a WARNING logged -- an early-warning signal if the full-population
# sweeps start creeping back toward their interval as the token/player
# universe grows further (see the design doc's Fix 3).
SWEEP_OVERRUN_WARNING_FRACTION = 0.8


def fetch_player_live(username: str) -> dict:
    """GET /player/:username from the free public explorer API and return
    the parsed payload, without storing anything. Raises on network failure
    or a non-2xx status -- callers decide how to handle that (poll_watchlist
    logs and moves on to the next entity; app.py's on-demand player lookup
    turns a raised exception into a 404)."""
    resp = _session.get(f"{EXPLORER_API_BASE}/player/{quote(username, safe='')}", timeout=10, headers=HEADERS)
    resp.raise_for_status()
    return resp.json()


def _queue_overview_names(data) -> None:
    """Second names feed: overview names.recent -> registry refresh queue (not stored as events)."""
    if not config.NETWORK_POLLING_ENABLED:
        return
    try:
        import network_poller
        recent = ((data or {}).get("names") or {}).get("recent")
        network_poller.queue_names(e.get("name") for e in recent if isinstance(e, dict))
    except Exception as exc:  # noqa: BLE001 - must never break the overview poller
        logger.warning("overview names queue failed: %s", exc)


def fetch_and_store():
    try:
        resp = _session.get(API_URL, timeout=10, headers=HEADERS)
        resp.raise_for_status()
        data = resp.json()
        db.store_overview(data)
        _queue_overview_names(data)
        logger.debug("stored snapshot at %s (elixPrice=%s)", data.get("at"),
                     (data.get("stats") or {}).get("elixPrice"))
    except Exception as exc:  # noqa: BLE001 - poller must never crash the scheduler
        logger.error("poll failed: %s", exc)


def poll_watchlist():
    """Poll every configured player and token via the same free, public
    explorer API (no partner-API credentials needed). Controlled by the
    WATCHED_PLAYERS / WATCHED_TOKENS env vars; a no-op list for either
    just means nothing to do this cycle."""
    fetched_at = datetime.now(timezone.utc).isoformat()

    for username in WATCHED_PLAYERS:
        try:
            db.store_player(username, fetched_at, fetch_player_live(username))
            logger.debug("stored player snapshot for %s", username)
        except Exception as exc:  # noqa: BLE001
            logger.error("player poll failed for %s: %s", username, exc)

    for ticker in WATCHED_TOKENS:
        try:
            resp = _session.get(f"{EXPLORER_API_BASE}/token/{quote(ticker, safe='')}", timeout=10, headers=HEADERS)
            resp.raise_for_status()
            db.store_token_detail(ticker, fetched_at, resp.json())
            logger.debug("stored token detail for %s", ticker)
        except Exception as exc:  # noqa: BLE001
            logger.error("token detail poll failed for %s: %s", ticker, exc)


def _fetch_token_detail_payload(ticker: str) -> dict:
    resp = _session.get(
        f"{EXPLORER_API_BASE}/token/{quote(ticker, safe='')}", timeout=10, headers=HEADERS
    )
    resp.raise_for_status()
    return resp.json()


def sweep_token_details():
    """Sweep every known ticker (db.known_tickers() -- every ticker ever
    observed trading, not just WATCHED_TOKENS) through the same free,
    no-auth /token/:ticker endpoint poll_watchlist() already uses for
    watched tokens. Powers the market heatmap's per-ticker liquidity and
    (via store_token_detail's dex_feed side effect) deeper trade history
    for every ticker, not just what's explicitly watchlisted. Also
    backfills/records token_creation_events (see
    db.record_token_creation_if_new) -- the same per-ticker sweep this
    function already does is what discovers a ticker is new in the first
    place, so recording creation events here (rather than a separate
    pass) naturally backfills every already-known ticker on first run and
    catches genuinely new ones going forward. Runs on its own slower
    cadence (TOKEN_SWEEP_SECONDS, scheduled in app.py).

    Fetches run concurrently (config.SWEEP_FETCH_WORKERS-bounded thread
    pool) -- the per-ticker HTTP round-trip, not compute, is what made
    this sweep's duration creep toward its own interval as the ticker
    universe grew (see the design doc's Fix 2). DB writes stay on this
    (main) thread as each future completes, so there's no new concurrent-
    writer contention beyond what get_conn() already handles."""
    fetched_at = datetime.now(timezone.utc).isoformat()
    tickers = db.known_tickers()
    random.shuffle(tickers)  # a leftover miss lands on random tickers, not always the same tail
    stored = 0
    start = time.monotonic()
    with ThreadPoolExecutor(max_workers=config.SWEEP_FETCH_WORKERS) as executor:
        future_to_ticker = {executor.submit(_fetch_token_detail_payload, t): t for t in tickers}
        for future in as_completed(future_to_ticker):
            ticker = future_to_ticker[future]
            try:
                payload = future.result()
                db.store_token_detail(ticker, fetched_at, payload)
                created_at = (payload.get("token") or {}).get("createdAt")
                if created_at:
                    db.record_token_creation_if_new(ticker, created_at, fetched_at)
                stored += 1
            except Exception as exc:  # noqa: BLE001
                logger.error("token detail sweep failed for %s: %s", ticker, exc)
    elapsed = time.monotonic() - start
    logger.debug("token detail sweep: %d/%d tickers stored in %.0fs", stored, len(tickers), elapsed)
    if tickers and elapsed > SWEEP_OVERRUN_WARNING_FRACTION * config.TOKEN_SWEEP_SECONDS:
        logger.warning(
            "token detail sweep took %.1fs, over %.0f%% of its own %ds interval (%d/%d tickers stored)",
            elapsed, SWEEP_OVERRUN_WARNING_FRACTION * 100, config.TOKEN_SWEEP_SECONDS, stored, len(tickers),
        )


def sweep_player_details():
    """Sweep every known player (db.known_players() -- every player ever
    observed trading, not just WATCHED_PLAYERS) through the same free,
    no-auth /player/:username endpoint poll_watchlist() already uses for
    watched players. Stores via db.store_player(..., dedup_snapshot=True)
    -- unlike poll_watchlist()'s WATCHED_PLAYERS path, this dedups
    player_snapshots too, since most of this population isn't individually
    watched and storing an identical row every cycle forever would be
    wasteful. Runs on its own slower cadence (PLAYER_SWEEP_SECONDS,
    scheduled in app.py).

    Fetches run concurrently (config.SWEEP_FETCH_WORKERS-bounded thread
    pool), same rationale as sweep_token_details(). Only the per-player
    fetch_player_live() call happens inside a worker thread; every
    state mutation (_player_404_streaks, _player_confirmed_gone, the
    stored counter, the DB write) happens on this main thread as each
    future completes, so there's no race despite the concurrent fetches."""
    fetched_at = datetime.now(timezone.utc).isoformat()
    usernames = db.known_players()
    active_usernames = [u for u in usernames if u not in _player_confirmed_gone]
    random.shuffle(active_usernames)  # leftover misses spread out, not always the alphabet's tail
    stored = 0
    start = time.monotonic()
    with ThreadPoolExecutor(max_workers=config.SWEEP_FETCH_WORKERS) as executor:
        future_to_username = {executor.submit(fetch_player_live, u): u for u in active_usernames}
        for future in as_completed(future_to_username):
            username = future_to_username[future]
            try:
                payload = future.result()
                db.store_player(username, fetched_at, payload, dedup_snapshot=True)
                stored += 1
                _player_404_streaks.pop(username, None)
            except requests.HTTPError as exc:
                if exc.response is not None and exc.response.status_code == 404:
                    streak = _player_404_streaks.get(username, 0) + 1
                    if streak >= PLAYER_404_CONFIRM_THRESHOLD:
                        _player_404_streaks.pop(username, None)
                        _player_confirmed_gone.add(username)
                        logger.warning(
                            "player %s confirmed gone after %d consecutive 404s (likely renamed away) "
                            "-- no longer sweeping this process lifetime", username, streak,
                        )
                    else:
                        _player_404_streaks[username] = streak
                        logger.error("player detail sweep failed for %s: %s", username, exc)
                else:
                    logger.error("player detail sweep failed for %s: %s", username, exc)
            except Exception as exc:  # noqa: BLE001
                logger.error("player detail sweep failed for %s: %s", username, exc)
    elapsed = time.monotonic() - start
    logger.info(
        "player detail sweep: %d/%d players stored (%d confirmed gone, skipped) in %.0fs; "
        "lowest upstream ratelimit-remaining since last sweep: %s",
        stored, len(usernames), len(_player_confirmed_gone), elapsed, upstream_budget.low_remaining_and_reset(),
    )
    if usernames and elapsed > SWEEP_OVERRUN_WARNING_FRACTION * config.PLAYER_SWEEP_SECONDS:
        logger.warning(
            "player detail sweep took %.1fs, over %.0f%% of its own %ds interval (%d/%d players stored)",
            elapsed, SWEEP_OVERRUN_WARNING_FRACTION * 100, config.PLAYER_SWEEP_SECONDS, stored, len(usernames),
        )
