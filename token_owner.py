"""Authenticated owner snapshot fetch for one token, plus the full-history
chart backfill (see docs/incident-report-2026-08-16-db-corruption.md
addendum -- token_prices lost its pre-incident history and this is
unrecoverable from data.db, but GET /obsidian/tokens/token/{ticker}/chart
independently exposes the same series from the upstream game server)."""

import logging
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timezone
from urllib.parse import quote

import requests

import config
import upstream_budget
import db
import playfab_auth

API_BASE = config.UPSTREAM_BASE_URL
HEADERS = {"User-Agent": "Gemstone_Restore/3 CFNetwork/3860.100.1 Darwin/25.0.0"}

_session = requests.Session()
# Sized pool: sweep_token_owner_snapshots fires SWEEP_FETCH_WORKERS concurrent
# requests through this one Session -- without a mounted adapter urllib3's
# default pool_maxsize=10 logs "Connection pool is full, discarding connection"
# and churns sockets. Same fix and rationale as poller.py:26-47.
# Budget adapter: paces this session's public calls (authed ones pass through).
_pool_adapter = upstream_budget.mount(_session, pool_maxsize=max(20, config.SWEEP_FETCH_WORKERS * 2 + 4))

logger = logging.getLogger("token_owner")


def _get_authed(path: str, **params) -> dict:
    """Shared PlayFab-authed GET, retrying once on 401."""
    return playfab_auth.authed_json(_session.get, f"{API_BASE}{path}", headers=HEADERS, params=params, timeout=10)


def _get_public(path: str, **params) -> dict:
    """Unauthenticated GET (public endpoints); errors propagate."""
    resp = _session.get(f"{API_BASE}{path}", headers=HEADERS, params=params, timeout=10)
    resp.raise_for_status()
    return resp.json()


def fetch_owner_snapshot(ticker: str) -> dict:
    """Fetch the PlayFab-authed owner/tokenomics payload, retrying once on 401."""
    return _get_authed(f"/obsidian/tokens/token/{quote(ticker, safe='')}")


# Measured 2026-11-27 (limit is capped at 100): trending/vetted/top/gainers/losers
# return 30 tokens each, `new` returns 100 (107 together); liveTokens was 355.
# market_poller.sweep_token_directory_extra stores these hourly.
DIRECTORY_EXTRA_SORTS = ("new",)


def discover_tickers() -> list[str]:
    """GET /obsidian/tokens/tokens?sort=trending&limit=100 -- a real
    directory endpoint (found in the 2026-08-10 traffic capture, see
    project_stock_economy_discovery memory), unlike the free public API
    which has none. Returns every currently-live ticker; used alongside
    db.known_tickers() so the backfill below also reaches tokens that
    haven't traded recently enough to show up in dex_feed/top_tokens.
    Also unions DIRECTORY_EXTRA_SORTS (trending alone returns only ~30)."""
    tickers = set()
    for sort in ("trending", *DIRECTORY_EXTRA_SORTS):
        try:
            payload = _get_authed("/obsidian/tokens/tokens", sort=sort, limit=100)
        except Exception:  # noqa: BLE001 -- an extra sort failing must not lose trending
            if sort == "trending":
                raise                      # trending alone decided it before: keep that contract
            logger.warning("token directory sort=%s failed; using the others", sort)
            continue
        tickers |= {t["ticker"] for t in payload.get("tokens", []) if t.get("ticker")}
    return sorted(tickers)


def sweep_token_universe() -> None:
    """Poll the /obsidian/tokens/tokens directory (one authed call returns
    the whole live universe with fields we cannot compute ourselves --
    effectiveHolders, activeTraders24h, health.score + pillars, momentum,
    realMcapElix, badges) and store one token_universe row per ticker.
    Scheduled every TOKEN_UNIVERSE_SWEEP_SECONDS from app.py. One call, no
    per-ticker loop -- cheap regardless of cadence."""
    fetched_at = datetime.now(timezone.utc).isoformat()
    try:
        payload = _get_authed("/obsidian/tokens/tokens", sort="trending", limit=100)
    except Exception as exc:  # noqa: BLE001 - a poller must never crash the scheduler
        logger.error("token universe sweep fetch failed: %s", exc)
        return
    stored = 0
    for row in payload.get("tokens", []):
        ticker = row.get("ticker")
        if not ticker:
            continue
        try:
            db.store_token_universe_snapshot(ticker, row, fetched_at)
            stored += 1
        except Exception as exc:  # noqa: BLE001
            logger.error("token universe store failed for %s: %s", ticker, exc)
    logger.debug("token universe sweep: %d tickers stored", stored)


def sweep_token_owner_snapshots() -> None:
    """Sweep every known ticker (db.known_tickers()) through the authed
    per-token owner endpoint and append a token_owner_snapshot row for
    each. This is the recurring feed that turns that table (8 rows,
    on-demand only, before this) into the tokenomics time series that
    powers extraction/vesting diagnostics and the token-detail event
    markers. Scheduled hourly from app.py.

    Fetches run concurrently (config.SWEEP_FETCH_WORKERS-bounded pool),
    same structure and rationale as poller.sweep_token_details; every DB
    write stays on this (main) thread as each future completes. One
    ticker's failure is logged and skipped, never aborts the sweep. The
    on-demand GET /api/token/<t>/owner route is unaffected -- it keeps its
    own 60s live-fetch cache; this sweep only builds history."""
    fetched_at = datetime.now(timezone.utc).isoformat()
    tickers = db.known_tickers()
    stored = 0
    with ThreadPoolExecutor(max_workers=config.SWEEP_FETCH_WORKERS) as executor:
        future_to_ticker = {executor.submit(fetch_owner_snapshot, t): t for t in tickers}
        for future in as_completed(future_to_ticker):
            ticker = future_to_ticker[future]
            try:
                payload = future.result()
                db.store_token_owner_snapshot(ticker, payload, fetched_at)
                stored += 1
            except Exception as exc:  # noqa: BLE001
                logger.error("token owner snapshot sweep failed for %s: %s", ticker, exc)
    logger.debug("token owner snapshot sweep: %d/%d tickers stored", stored, len(tickers))


def backfill_elix_price_history() -> int:
    """One-time-per-process-start gap-recovery backfill of chart_points from
    GET /obsidian/elix/chart?range=all -- the same hourly "all time" graph
    endpoint the in-game client itself uses to render ELIX's price history.
    Only inserts points strictly older than the earliest point our own live
    30s poll (poller.py via db.store_overview) has already recorded, so
    this never mixes the backfill's coarser hourly resolution into the
    live-polled range -- t is chart_points' primary key, but an exact
    timestamp collision between the two sources would be a coincidence, not
    a guarantee. Never raises -- called directly as a scheduler job in
    app.py, same convention as gem_poller.sweep_gem_price_history. Returns
    the number of points inserted."""
    try:
        earliest = db.earliest_chart_point_t()
        payload = _get_public("/obsidian/elix/chart", range="all")
    except Exception as exc:  # noqa: BLE001 - a startup job must never crash the scheduler
        logger.error("elix price history backfill fetch failed: %s", exc)
        return 0

    inserted = 0
    for point in payload.get("points", []):
        t = point.get("t")
        if t is None or (earliest is not None and t >= earliest):
            continue
        db.store_chart_point(t, point.get("price"))
        inserted += 1
    logger.debug("elix price history backfill: %d points inserted", inserted)
    return inserted


def backfill_token_price_history(ticker: str) -> int:
    """Fetch and store the full available history (range=all) plus the
    denser last-week window (range=1w) for one ticker. The two ranges
    overlap in time; token_prices' (ticker, fetched_at) INSERT OR IGNORE
    primary key makes a duplicate timestamp a no-op, so the union just
    gives better resolution for the last week than range=all alone
    provides. Raises on HTTP failure -- callers decide how to handle it,
    same convention as stock_poller.backfill_stock_history. Returns the
    number of points seen (not necessarily new rows written)."""
    points_seen = 0
    for history_range in ("all", "1w"):
        payload = _get_authed(f"/obsidian/tokens/token/{quote(ticker, safe='')}/chart", range=history_range)
        points = payload.get("points", [])
        for point in points:
            db.store_token_price_history_point(ticker, point)
        points_seen += len(points)
    return points_seen


def run_token_price_history_backfill() -> dict[str, int]:
    """Discover tickers via discover_tickers() union db.known_tickers(),
    then backfill_token_price_history() each -- one-time (but safe to
    re-run) deep seed, mirrors run_stock_history_backfill/
    run_gem_history_backfill exactly. Used by
    scripts/backfill_token_price_history.py, and also run once per process
    start via a one-time ("date"-trigger) APScheduler job in app.py.
    One ticker's failure is caught and logged, same per-ticker resilience
    as the stock/gem backfills -- a failed ticker is simply absent from the
    returned dict, not present with 0."""
    tickers = sorted(set(discover_tickers()) | set(db.known_tickers()))

    results = {}
    for ticker in tickers:
        try:
            results[ticker] = backfill_token_price_history(ticker)
        except Exception as exc:  # noqa: BLE001
            logger.error("token price history backfill failed for %s: %s", ticker, exc)
    return results
