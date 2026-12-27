"""Lightweight, dependency-free derived stats for the token/player detail
pages. Deliberately stdlib-only (statistics module, no pandas/numpy/sklearn)
-- the heavier offline analysis lives in analysis/analysis_starter.py, which
has its own requirements.txt. These are live, per-request computations for
a single entity's series, not the whole-economy analysis that script does."""

import statistics
from datetime import datetime, timedelta

# Mirrors frontend/src/lib/timeframe.ts's TIMEFRAMES keys/windows exactly,
# so a "7D" trade-stats window and a "7D" chart window describe the same
# slice. `None` means "no filtering" (the full fetched trade list).
TIMEFRAME_WINDOW_SECONDS: dict[str, int | None] = {
    "1H": 3600,
    "6H": 6 * 3600,
    "12H": 12 * 3600,
    "1D": 24 * 3600,
    "7D": 7 * 24 * 3600,
    "30D": 30 * 24 * 3600,
    "ALL": None,
}


def filter_trades_by_window(trades: list[dict], window_key: str, at_key: str = "at") -> list[dict]:
    """Filters a trade list (assumed ordered newest-first by `at`, e.g.
    db.py's dex_trades_for_ticker/dex_trades_for_trader/elix_trades_for_trader)
    to TIMEFRAME_WINDOW_SECONDS[window_key], relative to the *newest* trade's
    own timestamp rather than wall-clock time -- same idiom as
    filterByTimeframe on the frontend, so this still behaves sensibly for a
    stale/unwatched entity whose most recent trade isn't recent at all.
    Comparison is plain string comparison against `at`, valid because every
    `at` value upstream is ISO8601 UTC with a trailing "Z" (confirmed
    elsewhere, see db.py's feed_page docstring) -- the cutoff below is
    formatted the same way so the comparison stays apples-to-apples."""
    window_seconds = TIMEFRAME_WINDOW_SECONDS.get(window_key)
    if not trades or window_seconds is None:
        return trades
    latest_raw = trades[0].get(at_key)
    if not latest_raw:
        return trades
    latest = datetime.fromisoformat(latest_raw.replace("Z", "+00:00"))
    cutoff = (latest - timedelta(seconds=window_seconds)).strftime("%Y-%m-%dT%H:%M:%S") + "Z"
    return [t for t in trades if t.get(at_key) and t[at_key] >= cutoff]


DUST_PRICE_FLOOR = 1e-9  # ELIX -- three orders of magnitude below the
# smallest real economic unit seen in this game (the 0.0001 ELIX partner-API
# buy-in, see docs/engineering-notes.md), so nothing legitimate should ever fall under it.


def pct_change(series: list) -> float | None:
    """% change from the first to the last value in a chronological series."""
    values = [v for v in series if v is not None]
    # `not values[0]` is true for both a missing baseline and a genuine
    # zero baseline (e.g. a rug-pulled token) -- both report "no data"
    # here rather than a distinct "undefined %" state. Deliberate: this is
    # informational-only, and division by an actual zero has no sane %
    # value anyway. A baseline that's merely dust-close to zero (a token
    # briefly trading at ~1e-14 ELIX, not exactly 0) hits the same problem
    # in practice: the result is technically finite but astronomically
    # large enough that one degenerate token can swallow the entire market
    # heatmap's tile area (observed live: SLIME briefly traded at 2.4e-14
    # ELIX, producing a reported +1.5e17% 7D move). Treated the same as an
    # exact zero rather than picking an arbitrary "reasonable" percentage cap.
    if len(values) < 2 or not values[0] or abs(values[0]) < DUST_PRICE_FLOOR:
        return None
    return (values[-1] - values[0]) / values[0] * 100


_EARNINGS_PREV_FLOOR = 1.0
"""Below this magnitude a prior-period figure is treated as effectively
zero -- (actual - previous) / abs(previous) explodes otherwise (e.g. NEWZ's
prior earnings near zero producing a +1099% 'surprise'). Same reasoning as
pct_change's DUST_PRICE_FLOOR guard."""


def earnings_surprise(actual, previous):
    """Growth of an earnings figure vs. the prior period, as a fraction
    (0.2 == +20%). There is no upstream analyst consensus, so 'surprise'
    here is actual-vs-previous. None when either input is missing or the
    prior figure is too close to zero to divide by."""
    if actual is None or previous is None:
        return None
    if abs(previous) < _EARNINGS_PREV_FLOOR:
        return None
    return (actual - previous) / abs(previous)


def basic_stats(series: list) -> dict | None:
    values = [v for v in series if v is not None]
    if not values:
        return None
    return {
        "min": min(values),
        "max": max(values),
        "avg": statistics.mean(values),
        "stdev": statistics.stdev(values) if len(values) > 1 else 0.0,
    }


def zscore(series: list) -> dict | None:
    """How many stdevs the latest value in `series` sits from that same
    series' own mean -- the hero "stretch" badge's underlying stat (see
    frontend/src/lib/theme.ts's stretchState()). None when there's too
    little history to have a meaningful stdev, or the series is perfectly
    flat (stdev 0, division undefined)."""
    values = [v for v in series if v is not None]
    if len(values) < 2:
        return None
    mean = statistics.mean(values)
    stdev = statistics.stdev(values)
    if stdev == 0:
        return None
    return {"zscore": (values[-1] - mean) / stdev, "mean": mean, "stdev": stdev}


def linear_projection(series: list, steps_ahead: int = 1) -> dict | None:
    """Simple least-squares trend over a chronological series, projected
    `steps_ahead` points past the last observation. A naive signal, not a
    forecast -- treat it the same way docs/engineering-notes.md's predictive-analysis notes
    already ask for: informative once there's real history, not before."""
    values = [v for v in series if v is not None]
    n = len(values)
    if n < 2:
        return None
    xs = list(range(n))
    x_mean = statistics.mean(xs)
    y_mean = statistics.mean(values)
    denominator = sum((x - x_mean) ** 2 for x in xs)
    if denominator == 0:
        return None
    slope = sum((x - x_mean) * (y - y_mean) for x, y in zip(xs, values)) / denominator
    intercept = y_mean - slope * x_mean
    return {
        "slope": slope,
        "projected_next": intercept + slope * (n - 1 + steps_ahead),
    }


def trend_regression(series: list) -> dict | None:
    """Least-squares slope + R^2 of `series` against evenly-spaced integer
    steps (0, 1, 2, ...) -- same OLS math as linear_projection() above
    (kept separate rather than extending that function, since its existing
    callers only want `slope`/`projected_next`, not R^2), plus the
    goodness-of-fit measure idea #7
    (the internal design notes) needs to
    say how persistent/straight-line a trend is, independent of its
    direction. Closed-form (R^2 = 1 - SS_res/SS_tot), no numpy needed."""
    values = [v for v in series if v is not None]
    n = len(values)
    if n < 2:
        return None
    xs = list(range(n))
    x_mean = statistics.mean(xs)
    y_mean = statistics.mean(values)
    denominator = sum((x - x_mean) ** 2 for x in xs)
    if denominator == 0:
        return None
    slope = sum((x - x_mean) * (y - y_mean) for x, y in zip(xs, values)) / denominator
    ss_tot = sum((y - y_mean) ** 2 for y in values)
    if ss_tot == 0:
        return {"slope": slope, "r_squared": 0.0}
    ss_res = sum((y - (y_mean + slope * (x - x_mean))) ** 2 for x, y in zip(xs, values))
    return {"slope": slope, "r_squared": 1 - ss_res / ss_tot}


def avg_cost_apply(pos: dict, side: str, qty: float, price: float) -> tuple[float, float]:
    """Apply one "buy"/"sell" to an average-cost position ({"quantity",
    "avg_cost"}, mutated in place). Returns (matched_qty, realized_pnl):
    for a sell, the part of `qty` covered by a tracked position (quantity >
    0) and the P&L realized on it at the current avg cost; (0, 0) for a buy
    or for a sell with no tracked position behind it. Collection started
    mid-history, so a sell can exceed the tracked position: quantity goes
    negative ("net activity since we started watching") and the excess
    realizes nothing, since there's no known cost basis for it. A buy into
    a flat/negative position starts a fresh cost basis at its price.
    Shared by stock_trader_net_activity and obsidian_traders."""
    if side == "buy":
        if pos["quantity"] > 0:
            total_cost = pos["quantity"] * pos["avg_cost"] + qty * price
            pos["quantity"] += qty
            pos["avg_cost"] = total_cost / pos["quantity"]
        else:
            pos["quantity"] += qty
            pos["avg_cost"] = price
        return 0.0, 0.0
    matched = min(qty, pos["quantity"]) if pos["quantity"] > 0 else 0.0
    pos["quantity"] -= qty
    return matched, matched * (price - pos["avg_cost"])


def stock_trader_net_activity(trades: list[dict], current_prices: dict[str, float]) -> dict:
    """Replay one AI persona's buy/sell trades (`trades`, already ordered
    oldest to newest -- e.g. db.stock_trader_trades()'s own ordering) into
    per-symbol net quantity + average cost basis, using the average-cost
    method: a buy blends into the running average cost; a sell realizes
    P&L against the current average cost, but only while a tracked
    position exists (quantity > 0) -- our own trade history starts when
    this project began collecting, so a sell can arrive with no tracked
    opening buy behind it. When that happens, quantity still goes
    negative (this is "net activity since we started watching", not the
    persona's true position) but that sell contributes no realized P&L,
    since there's no known cost basis for it. AI personas only trade
    "buy"/"sell" (no shorts) -- confirmed against live data; rows missing
    symbol/side/quantity/price, or with any other side value, are
    skipped and don't count toward totals.trade_count. `current_prices`
    maps symbol -> latest price (db.latest_stock_prices(), keyed by the
    caller), used for unrealized P&L on the resulting net positions -- a
    symbol absent from current_prices (delisted or never polled) gets
    unrealized_pnl=None for that position, and totals.unrealized_pnl is
    None only when EVERY open position lacks a current price (a mix
    still sums the ones it has). A fully closed position (net quantity
    == 0) is omitted from `positions` entirely -- nothing to show.
    Returns {"positions": [{"symbol", "quantity", "avg_cost",
    "current_price", "unrealized_pnl"}], "totals": {"realized_pnl",
    "unrealized_pnl", "trade_count"}}, positions sorted by absolute
    position value (current_price or avg_cost as fallback) descending."""
    positions: dict[str, dict] = {}
    realized_pnl = 0.0
    trade_count = 0
    for t in trades:
        symbol, side = t.get("symbol"), t.get("side")
        qty, price = t.get("quantity"), t.get("price")
        if not symbol or side not in ("buy", "sell") or qty is None or price is None:
            continue
        trade_count += 1
        pos = positions.setdefault(symbol, {"quantity": 0.0, "avg_cost": 0.0})
        realized_pnl += avg_cost_apply(pos, side, qty, price)[1]

    positions_out = []
    total_unrealized = 0.0
    any_unrealized = False
    for symbol, pos in positions.items():
        if pos["quantity"] == 0:
            continue
        current_price = current_prices.get(symbol)
        unrealized = (current_price - pos["avg_cost"]) * pos["quantity"] if current_price is not None else None
        if unrealized is not None:
            total_unrealized += unrealized
            any_unrealized = True
        positions_out.append({
            "symbol": symbol,
            "quantity": pos["quantity"],
            "avg_cost": pos["avg_cost"],
            "current_price": current_price,
            "unrealized_pnl": unrealized,
        })
    positions_out.sort(key=lambda p: abs((p["current_price"] or p["avg_cost"]) * p["quantity"]), reverse=True)

    return {
        "positions": positions_out,
        "totals": {
            "realized_pnl": realized_pnl,
            "unrealized_pnl": total_unrealized if any_unrealized else None,
            "trade_count": trade_count,
        },
    }


def trader_impact_stats(trades: list[dict]) -> dict:
    """Who actually moves price -- idea #3,
    the internal design notes ("who's the
    market maker vs. the noise trader"). Repeats that doc's own Findings
    section (already run once manually: "Apex Capital, Sela Partners, and
    Ashford Partners average 2-3x the per-trade price impact... Market
    Maker has the smallest impact by a wide margin") as a live figure,
    per persona.

    `price_impact` is used directly as an upstream-supplied magnitude
    (confirmed always non-negative -- same finding #277's whale detection
    already relied on), simple average rather than a regression of
    changePercent against volume: that doc's Findings section explicitly
    flagged this class of result as too thin on history (~2 days) to
    trust a fitted coefficient over, and no existing code joins
    trade-level rows to a changePercent series at this granularity
    anyway. A ranked average is the same defensible-first-version call
    #278 (short interest) already made over a fragile running total.

    `net_flow` is notional-weighted buy-minus-sell as a fraction of total
    notional (-1..1, same bounded form as db.py's
    _order_flow_imbalance) -- direction is derived from price vs.
    price_after, NOT the trade feed's `side` column, same house-
    perspective-inversion fix #276 established for player trades (this
    dataset is 99.93% AI trades, so the inversion applies here too, not
    just to real players)."""
    impacts = [t["price_impact"] for t in trades if t.get("price_impact") is not None]
    avg_price_impact = statistics.mean(impacts) if impacts else None

    buy_notional = 0.0
    sell_notional = 0.0
    for t in trades:
        price, price_after, qty = t.get("price"), t.get("price_after"), t.get("quantity")
        if price is None or price_after is None or qty is None or price == price_after:
            continue
        notional = price * qty
        if price_after > price:
            buy_notional += notional
        else:
            sell_notional += notional

    total_notional = buy_notional + sell_notional
    net_flow = None if total_notional == 0 else (buy_notional - sell_notional) / total_notional

    return {"avg_price_impact": avg_price_impact, "net_flow": net_flow}
