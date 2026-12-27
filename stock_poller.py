"""Fetch layer for the stock-economy market data endpoints found via
traffic discovery (see
the internal design notes and
the internal design notes).
Both endpoints here are public -- no PlayFab auth needed, unlike the
portfolio/PnL/trading endpoints found in the same capture (out of scope
for now). Separate module from poller.py: a structurally distinct
upstream API surface (different base path, one call returns every
ticker instead of poller.py's per-ticker loop), same reasoning that
already keeps partner_api.py separate from poller.py."""

import logging
from datetime import datetime, timezone
from urllib.parse import quote

import requests

import config
import upstream_budget
import db
import notifications

STOCK_API_BASE = config.UPSTREAM_BASE_URL
HEADERS = {"User-Agent": "market-terminal/1.0 (personal analytics bot)"}

_session = requests.Session()
upstream_budget.mount(_session)  # paced: shared upstream budget (upstream_budget.py)

logger = logging.getLogger("stock_poller")


def sweep_stock_prices():
    """Poll GET /prices (no auth) -- one call returns every current stock
    ticker's snapshot. Scheduled every STOCK_SWEEP_SECONDS (app.py)."""
    fetched_at = datetime.now(timezone.utc).isoformat()
    try:
        resp = _session.get(f"{STOCK_API_BASE}/prices", timeout=10, headers=HEADERS)
        resp.raise_for_status()
        payload = resp.json()
    except Exception as exc:  # noqa: BLE001
        logger.error("stock price sweep failed: %s", exc)
        db.record_stock_poll("prices", fetched_at, False, error=str(exc))
        return

    stocks = payload.get("stocks", {})
    stored = 0
    for stock_id, entry in stocks.items():
        try:
            db.store_stock_price(stock_id, fetched_at, entry)
            stored += 1
        except Exception as exc:  # noqa: BLE001
            logger.error("stock price store failed for %s: %s", stock_id, exc)
    db.record_stock_poll("prices", fetched_at, True, len(stocks), stored)
    logger.debug("stock price sweep: %d/%d tickers stored", stored, len(stocks))
    if stored:
        try:
            check_index_delistings(fetched_at)
        except Exception:  # noqa: BLE001
            logger.exception("stock index delisting check failed")


def check_index_delistings(sweep_at: str) -> None:
    """db.detect_stock_index_delistings() after a sweep, belling the owner once
    per delisting and once per reappearance (which is NOT re-added)."""
    new, back = db.detect_stock_index_delistings(sweep_at)
    for d in new:
        notifications.notify_owner_once(
            f"stock_delisted:{d['symbol']}", "stock_delisted",
            f"{d['symbol']} has been missing from every /prices sweep for 24 hours (last seen "
            f"{d['last_seen_at']}). It has left the stock index as of that last price.",
        )
    for d in back:
        notifications.notify_owner_once(
            f"stock_relisted:{d['symbol']}:{d['last_seen_at']}", "stock_relisted",
            f"{d['symbol']} is back in /prices after leaving the stock index (last seen "
            f"{d['last_seen_at']}). It was not re-added to the index automatically.",
        )


# Tracks the newest stored trade id across sweeps within this process, for
# the drop-detection check below. None until the first successful sweep.
_last_newest_id = None


KNOWN_TRADER_TYPES = frozenset(db.PLAYER_TRADER_TYPES + db.AI_PERSONA_TRADER_TYPES + db.AI_PERSONA_EXCLUDED_TYPES)


def alert_unknown_trader_types(trades: list[dict]) -> None:
    """Bell the owner once per traderType outside KNOWN_TRADER_TYPES, with up
    to 3 sample trader names. Alert only: storage and classification are
    unchanged (an unknown type still counts as AI). Never breaks the sweep."""
    samples: dict[str, list[str]] = {}
    for t in trades:
        kind = t.get("traderType")
        if kind is None or kind in KNOWN_TRADER_TYPES:
            continue
        names = samples.setdefault(kind, [])
        name = t.get("traderName")
        if name and name not in names and len(names) < 3:
            names.append(name)
    for kind, names in samples.items():
        try:
            notifications.notify_owner_once(
                f"stock_trader_type:{kind}", "stock_trader_type_new",
                f"New stock trader type on the tape: {kind!r}"
                + (f" (e.g. {', '.join(names)})" if names else "") + ". Counted as AI for now.",
            )
        except Exception:  # noqa: BLE001
            logger.exception("unknown trader type alert failed for %r", kind)


def sweep_stock_trades():
    """Poll GET /trades/recent?limit=100 (no auth) -- a fixed-size rolling
    window of the most recent stock trades across all tickers, driven by
    the market's simulated trader population. Scheduled every
    STOCK_TRADE_SWEEP_SECONDS (app.py). Unlike sweep_stock_prices, this
    endpoint has no since/offset cursor, so a sweep interval that's too
    slow relative to real trade velocity silently loses trades -- see
    the internal design notes."""
    global _last_newest_id
    try:
        resp = _session.get(
            f"{STOCK_API_BASE}/trades/recent", params={"limit": 100},
            timeout=4, headers={**HEADERS, upstream_budget.PRIORITY_HEADER: "1"},  # cursorless tape: never wait
        )
        resp.raise_for_status()
        payload = resp.json()
    except Exception as exc:  # noqa: BLE001
        logger.error("stock trade sweep failed: %s", exc)
        db.record_stock_poll("trades", datetime.now(timezone.utc).isoformat(), False, error=str(exc))
        return

    trades = payload.get("trades", [])
    fetched_at = datetime.now(timezone.utc).isoformat()
    if not trades:
        db.record_stock_poll("trades", fetched_at, True, 0, 0)
        logger.debug("stock trade sweep: 0/0 trades stored")
        return

    if _last_newest_id is None:
        # First sweep since process start (deploy/crash/restart) -- seed
        # from the DB so the gap check below isn't blind to a gap that
        # opened up while this process was down. If the table is empty,
        # this is a genuine first-ever run and there's nothing to compare
        # against, so it stays None and the gap check below is skipped,
        # same as before.
        with db.get_conn() as conn:
            row = conn.execute("SELECT MAX(id) AS m FROM stock_trade_feed").fetchone()
        _last_newest_id = row["m"] if row is not None else None

    ids = [t["id"] for t in trades if t.get("id") is not None]
    oldest_id = min(ids) if ids else None
    newest_id = max(ids) if ids else None

    id_gap = _last_newest_id is not None and oldest_id is not None and oldest_id > _last_newest_id + 1
    truncated = len(trades) >= 100
    if id_gap:
        logger.warning(
            "stock trade sweep: possible gap -- previous newest id %d, this batch's oldest id %d",
            _last_newest_id, oldest_id,
        )

    stored = db.store_stock_trades(trades)
    alert_unknown_trader_types(trades)
    db.record_stock_poll(
        "trades", fetched_at, True, len(trades), stored, oldest_id, newest_id,
        id_gap, truncated,
    )
    logger.debug("stock trade sweep: %d/%d trades stored", stored, len(trades))

    if newest_id is not None:
        _last_newest_id = max(_last_newest_id, newest_id) if _last_newest_id is not None else newest_id


def backfill_stock_history(symbol: str) -> int:
    """Fetch and store the full available history (range=all) for one
    ticker. Raises on HTTP failure -- callers (run_stock_history_backfill)
    decide how to handle it. Returns the number of points stored."""
    resp = _session.get(
        f"{STOCK_API_BASE}/prices/history/{quote(symbol, safe='')}",
        params={"range": "all"}, timeout=10, headers=HEADERS,
    )
    resp.raise_for_status()
    payload = resp.json()
    points = payload.get("points", [])
    for point in points:
        db.store_stock_price_history(symbol, point)
    return len(points)


def run_stock_history_backfill() -> dict:
    """Discover the current symbol list from GET /prices, then backfill
    each via backfill_stock_history(), continuing past any single
    ticker's failure (mirrors sweep_token_details' per-ticker
    resilience). Returns {symbol: points_stored} for successfully
    backfilled tickers -- a symbol that failed is simply absent from the
    result, not present with 0. Used by
    scripts/backfill_stock_history.py; safe to call repeatedly since the
    underlying storage is INSERT OR IGNORE."""
    resp = _session.get(f"{STOCK_API_BASE}/prices", timeout=10, headers=HEADERS)
    resp.raise_for_status()
    symbols = [
        entry["symbol"] for entry in resp.json().get("stocks", {}).values()
        if entry.get("symbol")
    ]

    results = {}
    for symbol in symbols:
        try:
            results[symbol] = backfill_stock_history(symbol)
        except Exception as exc:  # noqa: BLE001
            logger.error("stock history backfill failed for %s: %s", symbol, exc)
    return results


def _fetch_earnings_for(symbol: str) -> dict:
    """GET /earnings/stock/{symbol} -- public (endpoint map 2026-11-27: 200
    without auth), so no PlayFab session is sent."""
    resp = _session.get(f"{STOCK_API_BASE}/earnings/stock/{quote(symbol, safe='')}", headers=HEADERS, timeout=10)
    resp.raise_for_status()
    return resp.json()


def sweep_stock_earnings():
    """For each ticker discovered via GET /prices, fetch GET
    /earnings/stock/{TICKER} and store its full reports[] history plus its
    nextReport into earnings_upcoming. Scheduled every
    EARNINGS_SWEEP_SECONDS (app.py) -- reports release monthly, so this is
    deliberately far less frequent than the price/trade sweeps. One
    ticker's failure doesn't stop the others, same resilience pattern as
    run_stock_history_backfill()."""
    fetched_at = datetime.now(timezone.utc).isoformat()
    try:
        resp = _session.get(f"{STOCK_API_BASE}/prices", timeout=10, headers=HEADERS)
        resp.raise_for_status()
        symbols = [
            entry["symbol"] for entry in resp.json().get("stocks", {}).values()
            if entry.get("symbol")
        ]
    except Exception as exc:  # noqa: BLE001
        logger.error("stock earnings sweep failed to discover tickers: %s", exc)
        return

    stored_reports, stored_symbols = 0, 0
    for symbol in symbols:
        try:
            payload = _fetch_earnings_for(symbol)
            for report in payload.get("reports", []):
                db.store_earnings_report(symbol, report)
                stored_reports += 1
            next_report = payload.get("nextReport")
            if next_report:
                db.store_earnings_upcoming(symbol, next_report, fetched_at)
            stored_symbols += 1
        except Exception as exc:  # noqa: BLE001
            logger.error("stock earnings sweep failed for %s: %s", symbol, exc)
    logger.debug(
        "stock earnings sweep: %d/%d tickers succeeded, %d report rows stored",
        stored_symbols, len(symbols), stored_reports,
    )
