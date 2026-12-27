"""Fetch layer for the gem-market price endpoints.
Both endpoints here are public -- no PlayFab auth needed. Separate module
from stock_poller.py: a structurally distinct upstream path (/gems/... not /prices), same reasoning that already keeps
stock_poller.py separate from poller.py."""

import logging
from datetime import datetime, timezone
from urllib.parse import quote

import requests

import config
import upstream_budget
import db

GEM_API_BASE = config.UPSTREAM_BASE_URL
HEADERS = {"User-Agent": "Gemstone_Restore/3 CFNetwork/3860.100.1 Darwin/25.0.0"}

_session = requests.Session()
upstream_budget.mount(_session)  # paced: shared upstream budget (upstream_budget.py)

logger = logging.getLogger("gem_poller")


def sweep_gem_prices():
    """Poll GET /gems/prices (no auth) -- one call returns all 3 gem
    types' current snapshot. Scheduled every GEM_SWEEP_SECONDS (app.py).
    This is now the primary source for gem_price_history too (not just
    gem_prices/the hero price): each snapshot point is stored into both
    tables, so the graph's resolution/cadence is exactly GEM_SWEEP_SECONDS
    and isn't limited by upstream's history endpoint. Snapshot payloads
    have no per-point high/low, so those columns are always NULL for
    rows stored from here -- confirmed unused by the frontend chart
    (gem-detail.tsx only reads `price`), so this is not a loss.
    sweep_gem_price_history() (below) is the *only* other writer, and it
    only ever runs once, at process startup, to backfill any gap left by
    downtime -- see its docstring."""
    fetched_at = datetime.now(timezone.utc).isoformat()
    try:
        resp = _session.get(f"{GEM_API_BASE}/gems/prices", timeout=10, headers=HEADERS)
        resp.raise_for_status()
        payload = resp.json()
    except Exception as exc:  # noqa: BLE001
        logger.error("gem price sweep failed: %s", exc)
        return

    prices = payload.get("prices", {})
    stored = 0
    for gem_type, entry in prices.items():
        try:
            db.store_gem_price(gem_type, fetched_at, entry)
            db.store_gem_price_history(gem_type, {
                "timestamp": fetched_at,
                "price": entry.get("currentPrice"),
                "high": None,
                "low": None,
                "reserveCash": entry.get("reserveCash"),
                "reserveGems": entry.get("reserveGems"),
                "volume": entry.get("volumeToday"),
            })
            stored += 1
        except Exception as exc:  # noqa: BLE001
            logger.error("gem price store failed for %s: %s", gem_type, exc)
    logger.debug("gem price sweep: %d/%d gem types stored", stored, len(prices))


def sweep_gem_price_history():
    """For each gem type discovered via GET /gems/prices, GET
    /gems/prices/history/{gemType}?range=1h and store every point.
    Called exactly once, at process startup (app.py) -- NOT on a
    recurring schedule. Its only job is gap recovery: backfilling
    whatever's missing since the last successful sweep_gem_prices() write
    before this process started (VM restart, deploy, brief outage),
    bounded by upstream's ~1h rolling window. Ongoing accumulation is
    sweep_gem_prices()'s job now, at GEM_SWEEP_SECONDS cadence -- this
    used to be the recurring/primary source (see git history), but
    upstream's wider `range`s (6h/8h/12h/24h/all, all tested 2026-08-11)
    turned out to serve a frozen, hours-stale snapshot; only `range=1h`
    stays live, and there's no reason to keep re-polling it on an
    interval once sweep_gem_prices() covers ongoing accumulation."""
    try:
        resp = _session.get(f"{GEM_API_BASE}/gems/prices", timeout=10, headers=HEADERS)
        resp.raise_for_status()
        gem_types = list(resp.json().get("prices", {}).keys())
    except Exception as exc:  # noqa: BLE001
        logger.error("gem price history backfill failed to discover gem types: %s", exc)
        return

    total_stored = 0
    for gem_type in gem_types:
        try:
            hist_resp = _session.get(
                f"{GEM_API_BASE}/gems/prices/history/{quote(gem_type, safe='')}",
                params={"range": "1h"}, timeout=10, headers=HEADERS,
            )
            hist_resp.raise_for_status()
            points = hist_resp.json().get("points", [])
            for point in points:
                db.store_gem_price_history(gem_type, point)
            total_stored += len(points)
        except Exception as exc:  # noqa: BLE001
            logger.error("gem price history backfill failed for %s: %s", gem_type, exc)
    logger.debug("gem price history backfill: %d points stored across %d gem types", total_stored, len(gem_types))


def backfill_gem_history(gem_type: str) -> int:
    """For one gem type, GET /terminal/chart/gem/{gemType}?range={r} for each
    of 1y/3m/1m/1w/1d and store every point via db.store_gem_price_history --
    unlike /gems/prices/history (see sweep_gem_price_history above), each
    range here genuinely returns a different window/resolution (confirmed
    2026-08-13 capture), so this actually reaches real depth. Ranges
    deliberately overlap in time window; `gem_price_history`'s
    (gem_type, timestamp) INSERT OR IGNORE primary key makes a duplicate
    timestamp from a coarser range a no-op, so the union of all 5 gives the
    best resolution available at every point in history. `range=all` is
    deliberately excluded -- captured data showed it covers less history
    than `range=1y` at far coarser resolution. No internal try/except, same
    as backfill_stock_history: raises on any HTTP failure so the caller
    (run_gem_history_backfill) handles it per gem type. Returns total points
    processed across all 5 ranges (including ones the DB ignored as
    duplicates), same "points seen" convention as backfill_stock_history's
    return value, not "new rows written". See
    the internal design notes."""
    points_stored = 0
    for history_range in ("1y", "3m", "1m", "1w", "1d"):
        resp = _session.get(
            f"{GEM_API_BASE}/terminal/chart/gem/{quote(gem_type, safe='')}",
            params={"range": history_range}, timeout=10, headers=HEADERS,
        )
        resp.raise_for_status()
        points = resp.json().get("points", [])
        for point in points:
            db.store_gem_price_history(gem_type, point)
        points_stored += len(points)
    return points_stored


def run_gem_history_backfill() -> dict[str, int]:
    """Discover current gem types via the same GET /gems/prices call
    sweep_gem_prices makes, then backfill_gem_history() each one --
    one-time (but safe to re-run) deep seed, mirrors
    run_stock_history_backfill exactly. Used by
    scripts/backfill_gem_history.py, not scheduled/called from app.py (a
    multi-month seed is a different operational concern than
    sweep_gem_price_history's recurring ~8h gap recovery, which is
    unaffected by this). One gem type's failure is caught here and logged,
    same per-type resilience as run_stock_history_backfill -- a failed type
    is simply absent from the returned dict, not present with 0. The outer
    discovery call is not wrapped: a failure there aborts the whole run,
    same as run_stock_history_backfill's outer GET /prices call."""
    resp = _session.get(f"{GEM_API_BASE}/gems/prices", timeout=10, headers=HEADERS)
    resp.raise_for_status()
    gem_types = list(resp.json().get("prices", {}).keys())

    results = {}
    for gem_type in gem_types:
        try:
            results[gem_type] = backfill_gem_history(gem_type)
        except Exception as exc:  # noqa: BLE001
            logger.error("gem history backfill failed for %s: %s", gem_type, exc)
    return results


