"""Obsidian Structure page (#472): daily OHLCV bars per token built from
dex_feed, plus cross-token correlation, price anomalies and volatility on
those bars. The math is the Stock Terminal's -- db.stock_returns_correlation,
db._cluster_by_correlation and db.stock_price_anomalies all take an injected
(sectors, histories) context, so this module only builds that context from
dex_feed. The DEX tape is thin (~1.5 trades/ticker/day median), hence the
eligibility cutoffs below, which are echoed in every response's metadata."""

import math
from datetime import date

import db
import stats

MIN_TRADES = 20            # lifetime dex_feed trades before a ticker is analysed at all
MIN_TRADED_DAYS = 10       # distinct traded days before a ticker enters the correlation matrix
MAX_MATRIX_TICKERS = 25    # matrix legibility cap, highest lifetime ELIX volume first
TEASER_MATRIX_TICKERS = 5  # non-Pro matrix: the top-5-volume eligible tickers only
MIN_VOL_RETURNS = 10       # day-over-day returns before a realized vol is reported
VOL_RECENT_DAYS = 14
VOL_BASELINE_DAYS = 30
VOL_MIN_WINDOW_RETURNS = 5  # per window, before a calm/turbulent call is made
DAY_SECONDS = 86400


def daily_bars(trades) -> dict[str, list[dict]]:
    """UTC-day OHLCV bars per ticker from (at, ticker, price, elix_amount,
    token_amount) rows. Rows must arrive in `at` order; non-positive prices
    are skipped. Only days with at least one trade get a bar."""
    bars: dict[str, dict[str, dict]] = {}
    for at, ticker, price, elix, tokens in trades:
        if not ticker or not at or price is None or price <= 0:
            continue
        day = at[:10]
        bar = bars.setdefault(ticker, {}).get(day)
        if bar is None:
            bars[ticker][day] = {
                "day": day, "open": price, "high": price, "low": price, "close": price,
                "close_at": at, "volume_elix": elix or 0.0, "volume_tokens": tokens or 0.0, "trades": 1,
            }
            continue
        bar["high"] = max(bar["high"], price)
        bar["low"] = min(bar["low"], price)
        bar["close"], bar["close_at"] = price, at
        bar["volume_elix"] += elix or 0.0
        bar["volume_tokens"] += tokens or 0.0
        bar["trades"] += 1
    return {t: [days[d] for d in sorted(days)] for t, days in bars.items()}


def load_daily_bars() -> dict[str, list[dict]]:
    with db.get_conn() as conn:
        rows = conn.execute(
            "SELECT at, ticker, price, elix_amount, token_amount FROM dex_feed ORDER BY at"
        ).fetchall()
    return daily_bars(tuple(r) for r in rows)


def _carried_closes(bars: list[dict]) -> list[dict]:
    """One close per calendar day from first to last traded day, carrying the
    last traded price over no-trade days (a zero return) so two thin tickers
    still share a daily grid to correlate on."""
    by_day = {b["day"]: b["close"] for b in bars}
    start, end = date.fromisoformat(bars[0]["day"]), date.fromisoformat(bars[-1]["day"])
    out, close = [], None
    for offset in range((end - start).days + 1):
        day = date.fromordinal(start.toordinal() + offset).isoformat()
        close = by_day.get(day, close)
        out.append({"timestamp": f"{day}T00:00:00Z", "price": close})
    return out


def correlation(bars: dict[str, list[dict]], tickers: list[str]) -> dict:
    context = ({t: None for t in tickers}, {t: _carried_closes(bars[t]) for t in tickers})
    result = db.stock_returns_correlation(context, interval_seconds=DAY_SECONDS)
    # No sectors to cut at, so recluster at a size-derived k.
    # ponytail: sqrt(n/2) rule-of-thumb k; pick by silhouette if clusters start mattering.
    k = max(1, round(math.sqrt(len(tickers) / 2)))
    result["cluster_order"], result["clusters"] = db._cluster_by_correlation(result["symbols"], result["matrix"], k)
    return result


def anomalies(bars: dict[str, list[dict]], tickers: list[str]) -> list[dict]:
    """db.stock_price_anomalies on traded-day closes; rows without enough
    consecutive-day baseline (z_score None) are dropped, not shown as blanks."""
    context = (
        {t: None for t in tickers},
        {t: [{"timestamp": b["close_at"], "price": b["close"]} for b in bars[t]] for t in tickers},
    )
    return [r for r in db.stock_price_anomalies(context) if r["z_score"] is not None]


def volatility(bars: dict[str, list[dict]], tickers: list[str], as_of: date) -> list[dict]:
    """Realized daily volatility per ticker: stdev of log returns between
    consecutive traded days (DEX tokens do 1000x moves off dust prices,
    which simple returns turn into meaningless 1e14 figures), each scaled
    by 1/sqrt(gap in days) -- the same uneven-sampling correction stock_volatility_regime() uses (#312) -- so
    the thin tape's multi-day gaps don't read as extra volatility. The regime
    compares the last VOL_RECENT_DAYS against the VOL_BASELINE_DAYS before
    that, with the stock page's VOLATILITY_TURBULENT_RATIO."""
    rows = []
    for t in tickers:
        returns = []
        for prev, cur in zip(bars[t], bars[t][1:]):
            day = date.fromisoformat(cur["day"])
            gap = (day - date.fromisoformat(prev["day"])).days
            returns.append((day, math.log(cur["close"] / prev["close"]) / math.sqrt(gap), cur["close_at"]))
        if len(returns) < MIN_VOL_RETURNS:
            continue
        recent = [(r, at) for d, r, at in returns if (as_of - d).days < VOL_RECENT_DAYS]
        baseline = [(r, at) for d, r, at in returns if VOL_RECENT_DAYS <= (as_of - d).days < VOL_RECENT_DAYS + VOL_BASELINE_DAYS]
        recent_sd = stats.basic_stats([r for r, _ in recent])
        base_sd = stats.basic_stats([r for r, _ in baseline])
        recent_stdev = recent_sd["stdev"] if recent_sd and len(recent) > 1 else None
        baseline_stdev = base_sd["stdev"] if base_sd and len(baseline) > 1 else None
        ratio = recent_stdev / baseline_stdev if recent_stdev is not None and baseline_stdev else None
        regime = None
        if ratio is not None and min(len(recent), len(baseline)) >= VOL_MIN_WINDOW_RETURNS:
            regime = "turbulent" if ratio >= db.VOLATILITY_TURBULENT_RATIO else "calm"

        def meta(window, expected):
            return db._stock_analysis_metadata(
                len(window), expected, VOL_MIN_WINDOW_RETURNS, "1d", [],
                window[0][1] if window else None, window[-1][1] if window else None,
            )

        rows.append({
            "symbol": t,
            "sector": None,
            "realized_vol": round(stats.basic_stats([r for _, r, _ in returns])["stdev"], 5),
            "recent_stdev": recent_stdev,
            "baseline_stdev": baseline_stdev,
            "ratio": round(ratio, 4) if ratio is not None else None,
            "regime": regime,
            "metadata": {"recent": meta(recent, VOL_RECENT_DAYS), "baseline": meta(baseline, VOL_BASELINE_DAYS)},
        })
    rows.sort(key=lambda r: -r["realized_vol"])
    return rows


def compute(bars: dict[str, list[dict]] | None = None, as_of: date | None = None) -> dict:
    """The full (Pro) payload; app.py caches it and applies the teaser."""
    bars = load_daily_bars() if bars is None else bars
    volume = {t: sum(b["volume_elix"] for b in bs) for t, bs in bars.items()}
    by_volume = sorted(bars, key=lambda t: (-volume[t], t))
    eligible = [t for t in by_volume if sum(b["trades"] for b in bars[t]) >= MIN_TRADES]
    matrix_eligible = [t for t in eligible if len(bars[t]) >= MIN_TRADED_DAYS]
    all_days = sorted({b["day"] for bs in bars.values() for b in bs})
    as_of = as_of or (date.fromisoformat(all_days[-1]) if all_days else date.today())
    return {
        "correlation": correlation(bars, matrix_eligible[:MAX_MATRIX_TICKERS]),
        "correlation_teaser": correlation(bars, matrix_eligible[:TEASER_MATRIX_TICKERS]),
        "correlation_total": min(len(matrix_eligible), MAX_MATRIX_TICKERS),
        "anomalies": anomalies(bars, eligible),
        "volatility": volatility(bars, eligible, as_of),
        "metadata": {
            "tickers_total": len(bars),
            "tickers_eligible": len(eligible),
            "tickers_matrix_eligible": len(matrix_eligible),
            "min_trades": MIN_TRADES,
            "min_traded_days": MIN_TRADED_DAYS,
            "max_matrix_tickers": MAX_MATRIX_TICKERS,
            "min_vol_returns": MIN_VOL_RETURNS,
            "vol_recent_days": VOL_RECENT_DAYS,
            "vol_baseline_days": VOL_BASELINE_DAYS,
            "days": len(all_days),
            "window_start": all_days[0] if all_days else None,
            "window_end": all_days[-1] if all_days else None,
        },
    }
