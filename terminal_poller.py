"""Fetch layer for the `/terminal/commodities` and `/terminal/economy`
endpoints found via traffic discovery (see
the internal design notes, ideas #22
and #24). Both are public -- no PlayFab auth needed, confirmed against
capture request headers, same as gem_poller.py's endpoints. Separate
module from gem_poller.py: a structurally distinct upstream path
(/terminal/... not /gems/...), same reasoning that already keeps
gem_poller.py separate from stock_poller.py."""

import logging
import time
from datetime import datetime, timedelta, timezone
from urllib.parse import quote

import requests

import config
import upstream_budget
import db

TERMINAL_API_BASE = config.UPSTREAM_BASE_URL
HEADERS = {"User-Agent": "Gemstone_Restore/3 CFNetwork/3860.100.1 Darwin/25.0.0"}

_session = requests.Session()
upstream_budget.mount(_session)  # paced: shared upstream budget (upstream_budget.py)

logger = logging.getLogger("terminal_poller")


def sweep_gem_commodities():
    """Poll GET /terminal/commodities (no auth) -- one call returns every
    gem type's upstream-computed summary (24h/7d/30d change, pool health,
    channel volume, period-volume comparisons, price/fair value, global supply). Scheduled every
    TERMINAL_SWEEP_SECONDS (app.py)."""
    fetched_at = datetime.now(timezone.utc).isoformat()
    try:
        resp = _session.get(f"{TERMINAL_API_BASE}/terminal/commodities", timeout=10, headers=HEADERS)
        resp.raise_for_status()
        payload = resp.json()
    except Exception as exc:  # noqa: BLE001
        logger.error("commodities sweep failed: %s", exc)
        return

    gems = payload.get("gems", {})
    stored = 0
    for gem_type, entry in gems.items():
        try:
            db.store_gem_commodities_snapshot(gem_type, fetched_at, entry)
            stored += 1
        except Exception as exc:  # noqa: BLE001
            logger.error("commodities store failed for %s: %s", gem_type, exc)
    supply = payload.get("supply")
    if isinstance(supply, dict) and supply:
        try:
            db.store_gem_supply_snapshot(fetched_at, supply, payload.get("snapshotTime"))
        except Exception as exc:  # noqa: BLE001
            logger.error("commodities supply store failed: %s", exc)
    logger.debug("commodities sweep: %d/%d gem types stored", stored, len(gems))


def sweep_economy():
    """Poll GET /terminal/economy (no auth) -- one server-wide macro
    snapshot per call (money supply, paperPremium, active players, volume,
    shorts, dividend pools). Scheduled every TERMINAL_SWEEP_SECONDS
    (app.py)."""
    fetched_at = datetime.now(timezone.utc).isoformat()
    try:
        resp = _session.get(f"{TERMINAL_API_BASE}/terminal/economy", timeout=10, headers=HEADERS)
        resp.raise_for_status()
        payload = resp.json()
    except Exception as exc:  # noqa: BLE001
        logger.error("economy sweep failed: %s", exc)
        return

    try:
        db.store_economy_snapshot(fetched_at, payload)
    except Exception as exc:  # noqa: BLE001
        logger.error("economy store failed: %s", exc)


MARKETS_SWEEP_SECONDS = 900


def sweep_markets():
    """Poll GET /terminal/markets (no auth): per-stock fair value, liquidity
    and short interest. Only `sectors[*].stocks` is read -- topGainers /
    topLosers / mostActive repeat the same stocks. One bad entry doesn't
    stop the rest."""
    fetched_at = datetime.now(timezone.utc).isoformat()
    try:
        resp = _session.get(f"{TERMINAL_API_BASE}/terminal/markets", timeout=10, headers=HEADERS)
        resp.raise_for_status()
        payload = resp.json()
    except Exception as exc:  # noqa: BLE001
        logger.error("markets sweep failed: %s", exc)
        return

    stored = 0
    sectors = payload.get("sectors") if isinstance(payload, dict) else None
    for sector, block in (sectors.items() if isinstance(sectors, dict) else []):
        stocks = block.get("stocks") if isinstance(block, dict) else None
        for entry in stocks if isinstance(stocks, list) else []:
            symbol = entry.get("symbol") if isinstance(entry, dict) else None
            if not isinstance(symbol, str) or not symbol:
                continue
            try:
                db.store_stock_fundamentals_snapshot(symbol, fetched_at, sector, entry)
                stored += 1
            except Exception as exc:  # noqa: BLE001
                logger.error("markets store failed for %s: %s", symbol, exc)
    logger.debug("markets sweep: %d stocks stored", stored)


OBSIDIAN_SWEEP_SECONDS = 900  # owner ruling 2026-12-09


def sweep_obsidian():
    """Poll GET /terminal/obsidian (no auth): bridge reserves, fee revenue,
    ELIX supply split, token market and airdrop totals -- one row per call."""
    fetched_at = datetime.now(timezone.utc).isoformat()
    try:
        resp = _session.get(f"{TERMINAL_API_BASE}/terminal/obsidian", timeout=10, headers=HEADERS)
        resp.raise_for_status()
        payload = resp.json()
    except Exception as exc:  # noqa: BLE001
        logger.error("obsidian sweep failed: %s", exc)
        return
    try:
        db.store_obsidian_macro_snapshot(fetched_at, payload)
    except Exception as exc:  # noqa: BLE001
        logger.error("obsidian store failed: %s", exc)


BARS_SWEEP_SECONDS = 3600
BAR_REFRESH_HOURS = 12          # re-fetch and overwrite this far behind the newest stored bar
BARS_BACKFILL_FROM = "2026-01-01T00:00:00Z"  # before upstream's ~30-day window: returns all of it
BARS_CALL_SPACING_SECONDS = 1.0


def sweep_hourly_bars():
    """Hourly OHLC + buy/sell volume + institutional/player net flow per stock
    from GET /terminal/history/{S}?interval=hourly (no auth). Symbols come
    from /prices each run, so a new listing is picked up automatically. A
    symbol with no stored bars is backfilled from BARS_BACKFILL_FROM; else
    from its newest bar minus BAR_REFRESH_HOURS (which also closes any gap
    left by downtime, up to upstream's ~30-day retention). One symbol's
    failure doesn't stop the rest."""
    try:
        resp = _session.get(f"{TERMINAL_API_BASE}/prices", timeout=10, headers=HEADERS)
        resp.raise_for_status()
        stocks = resp.json().get("stocks")
    except Exception as exc:  # noqa: BLE001
        logger.error("hourly bars: symbol list failed: %s", exc)
        return
    symbols = sorted({
        e["symbol"] for e in (stocks.values() if isinstance(stocks, dict) else [])
        if isinstance(e, dict) and isinstance(e.get("symbol"), str) and e["symbol"]
    })
    written = 0
    for i, symbol in enumerate(symbols):
        if i:
            time.sleep(BARS_CALL_SPACING_SECONDS)
        try:
            latest = db.latest_hourly_bar_start(symbol)
            if latest:
                since = (datetime.fromisoformat(latest.replace("Z", "+00:00"))
                         - timedelta(hours=BAR_REFRESH_HOURS)).strftime("%Y-%m-%dT%H:%M:%SZ")
            else:
                since = BARS_BACKFILL_FROM
            resp = _session.get(
                f"{TERMINAL_API_BASE}/terminal/history/{quote(symbol, safe='')}",
                params={"interval": "hourly", "from": since}, timeout=15, headers=HEADERS,
            )
            resp.raise_for_status()
            bars = resp.json().get("data")
            written += db.upsert_hourly_bars(symbol, bars, datetime.now(timezone.utc).isoformat())
        except Exception as exc:  # noqa: BLE001
            logger.error("hourly bars failed for %s: %s", symbol, exc)
    logger.info("hourly bars: %d rows written for %d symbols", written, len(symbols))
