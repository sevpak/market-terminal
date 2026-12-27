"""Obsidian token health board (#472): a transparent rug/abandonment RULES
ENGINE, not a fitted model. Every point of a token's risk score comes from a
named rule below, and the API returns exactly which rules fired so the page
can show its work. These are heuristic risk flags, not predictions.

Inputs (all already collected, read-only):
- token_detail            pool_elix drain over 1h/6h/24h/7d, latest status/lock
- dex_feed                days since last trade, trades last 7d vs prior 7d
- token_universe          latest upstream health_score/flags/holders
- token_owner_snapshot    latest creator_pct, vesting, swap tax, burns
- token_creation_events   token age

A rule whose inputs are missing simply doesn't fire; the token lists which
input groups were missing so a low score isn't mistaken for a clean bill.
"""

import json
from datetime import datetime, timedelta, timezone

import db

# --- Rules --------------------------------------------------------------
# (id, weight, label, predicate(metrics) -> bool). Score = sum of fired
# weights, clamped to 0..100. Tiered rules (drain 7d, stale) use disjoint
# ranges so at most one step of each fires. Negative weight = mitigating.
# Thresholds are a blunt first cut, deliberately easy to retune here.
RULES = [
    # Liquidity: pool_elix is the best early rug signal we have.
    ("drain_7d_severe", 30, "Pool ELIX down ≥80% over 7d",
     lambda m: _le(m["pool_change_7d"], -80)),
    ("drain_7d", 15, "Pool ELIX down 40–80% over 7d",
     lambda m: _between(m["pool_change_7d"], -80, -40)),
    ("drain_24h", 20, "Pool ELIX down ≥25% over 24h",
     lambda m: _le(m["pool_change_24h"], -25)),
    ("drain_now", 15, "Pool ELIX down ≥25% within the last 6h",
     lambda m: _le(m["pool_change_1h"], -25) or _le(m["pool_change_6h"], -25)),
    ("unlocked", 15, "Liquidity is unlocked (withdrawable by the creator)",
     lambda m: m["lock"] == "unlocked"),
    ("not_live", 20, "Upstream status is not 'live'",
     lambda m: m["status"] is not None and m["status"] != "live"),
    # Activity decay from the trade tape.
    ("stale_14d", 20, "No trades in ≥14 days",
     lambda m: _ge(m["days_since_trade"], 14)),
    ("stale_3d", 10, "No trades in 3–14 days",
     lambda m: m["days_since_trade"] is not None and 3 <= m["days_since_trade"] < 14),
    ("never_traded", 15, "Never traded, ≥3 days old",
     lambda m: m["last_trade_at"] is None and _ge(m["age_days"], 3)),
    ("activity_decay", 10, "Trades last 7d < half of prior 7d (prior ≥4)",
     lambda m: (m["trades_prior_7d"] or 0) >= 4 and m["trades_7d"] < m["trades_prior_7d"] / 2),
    # Upstream directory's own health read.
    ("upstream_health_low", 15, "Upstream health score < 40",
     lambda m: _lt(m["health_score"], 40)),
    ("upstream_flags", 8, "Upstream raised risk flags",
     lambda m: bool(m["flags"])),  # the flags themselves ride along in metrics
    ("few_holders", 10, "≤3 effective holders",
     lambda m: m["effective_holders"] is not None and m["effective_holders"] <= 3),
    # Creator/tokenomics (owner snapshot). creator_pct is a 0..1 fraction.
    ("creator_majority", 15, "Creator holds ≥50% of supply",
     lambda m: _ge(m["creator_pct"], 0.5)),
    ("creator_large", 8, "Creator holds 20–50% of supply",
     lambda m: m["creator_pct"] is not None and 0.2 <= m["creator_pct"] < 0.5),
    ("vest_overhang", 8, "≥50% of creator vest still unclaimed",
     lambda m: _ge(m["vest_unclaimed_frac"], 0.5)),
    ("high_tax", 5, "Swap tax ≥5%",
     lambda m: _ge(m["swap_tax_bps"], 500)),
    ("creator_burned", -5, "Creator has burned tokens (mitigating)",
     lambda m: (m["creator_burned"] or 0) > 0),
]

TIERS = [(50, "high"), (25, "elevated"), (0, "low")]  # score >= threshold

# Lifecycle stage, first match wins:
#   rugged    pool ELIX down ≥80% over 24h or 7d
#   launching created < 3 days ago
#   dead      no trade in ≥14 days, or never traded (and not launching)
#   fading    no trade in ≥3 days, OR activity_decay fires, OR pool down ≥40% over 7d
#   active    otherwise
STAGES = ["launching", "active", "fading", "dead", "rugged"]
RUG_DRAIN_PCT = -80
LAUNCH_DAYS = 3
DEAD_DAYS = 14
FADING_DAYS = 3
FADING_DRAIN_PCT = -40

DRAIN_WINDOWS = (("1h", timedelta(hours=1)), ("6h", timedelta(hours=6)),
                 ("24h", timedelta(hours=24)), ("7d", timedelta(days=7)))


def _le(v, t):
    return v is not None and v <= t


def _lt(v, t):
    return v is not None and v < t


def _ge(v, t):
    return v is not None and v >= t


def _between(v, lo, hi):
    return v is not None and lo < v <= hi


def _iso(dt: datetime) -> str:
    return dt.isoformat(timespec="milliseconds").replace("+00:00", "Z")


def _parse(ts):
    try:
        dt = datetime.fromisoformat(ts)
    except (TypeError, ValueError):
        return None
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


def _pool_at_or_before(conn, ticker, cutoff_iso):
    # From the removed token_liquidity_drain (d2cd223): an index seek on
    # idx_token_detail_ticker(ticker, fetched_at).
    row = conn.execute(
        "SELECT pool_elix FROM token_detail WHERE ticker = ? AND fetched_at <= ? "
        "AND pool_elix IS NOT NULL ORDER BY fetched_at DESC LIMIT 1",
        (ticker, cutoff_iso),
    ).fetchone()
    return row["pool_elix"] if row and row["pool_elix"] else None


def _tickers(conn):
    # Skip-scan the (ticker, fetched_at) index instead of DISTINCT over every
    # token_detail row -- one seek per ticker, independent of history length.
    rows = conn.execute(
        """
        WITH RECURSIVE t(x) AS (
            SELECT MIN(ticker) FROM token_detail
            UNION ALL
            SELECT (SELECT MIN(ticker) FROM token_detail WHERE ticker > t.x) FROM t WHERE t.x IS NOT NULL
        )
        SELECT x AS ticker FROM t WHERE x IS NOT NULL
        UNION SELECT ticker FROM token_creation_events WHERE ticker IS NOT NULL
        """
    ).fetchall()
    return [r["ticker"] for r in rows]


def _latest(conn, table, ticker):
    return conn.execute(
        f"SELECT * FROM {table} WHERE ticker = ? ORDER BY fetched_at DESC LIMIT 1",  # noqa: S608 -- literal table names only
        (ticker,),
    ).fetchone()


def _gather(conn, ticker, now, trade_counts, last_trades):
    m = {"ticker": ticker}
    missing = []

    detail = _latest(conn, "token_detail", ticker)
    m["status"] = detail["status"] if detail else None
    m["lock"] = detail["lock"] if detail else None
    m["pool_elix"] = detail["pool_elix"] if detail else None
    latest_pool = _pool_at_or_before(conn, ticker, _iso(now))
    for label, delta in DRAIN_WINDOWS:
        base = _pool_at_or_before(conn, ticker, _iso(now - delta))
        m[f"pool_change_{label}"] = (
            (latest_pool - base) / base * 100.0 if latest_pool is not None and base else None
        )
    if latest_pool is None:
        missing.append("liquidity history")

    created = conn.execute(
        "SELECT created_at FROM token_creation_events WHERE ticker = ?", (ticker,)
    ).fetchone()
    created_at = _parse(created["created_at"]) if created else None
    if created_at is None and detail and detail["created_at"]:
        created_at = _parse(detail["created_at"])
    m["created_at"] = _iso(created_at) if created_at else None
    m["age_days"] = (now - created_at).total_seconds() / 86400 if created_at else None
    if created_at is None:
        missing.append("creation date")

    last = last_trades.get(ticker)
    m["last_trade_at"] = last
    m["days_since_trade"] = (now - _parse(last)).total_seconds() / 86400 if last else None
    t7, prior = trade_counts.get(ticker, (0, 0))
    m["trades_7d"], m["trades_prior_7d"] = t7, prior

    uni = _latest(conn, "token_universe", ticker)
    m["health_score"] = uni["health_score"] if uni else None
    m["health_tier"] = uni["health_tier"] if uni else None
    m["flags"] = (json.loads(uni["flags_json"]) if uni and uni["flags_json"] else []) or []
    m["holder_count"] = uni["holder_count"] if uni else None
    m["effective_holders"] = uni["effective_holders"] if uni else None
    m["active_traders_24h"] = uni["active_traders_24h"] if uni else None
    if uni is None:
        missing.append("upstream health")

    owner = _latest(conn, "token_owner_snapshot", ticker)
    m["creator_pct"] = owner["creator_pct"] if owner else None
    m["swap_tax_bps"] = owner["swap_tax_bps"] if owner else None
    m["creator_burned"] = owner["creator_burned"] if owner else None
    m["claimable"] = owner["claimable"] if owner else None
    vest_total = owner["vest_total"] if owner else None
    m["vest_unclaimed_frac"] = (
        (vest_total - (owner["vest_claimed"] or 0)) / vest_total if vest_total else None
    )
    if owner is None:
        missing.append("owner snapshot")

    m["missing_inputs"] = missing
    return m


def stage_for(m) -> str:
    changes = (m["pool_change_24h"], m["pool_change_7d"])
    if any(_le(c, RUG_DRAIN_PCT) for c in changes):
        return "rugged"
    if _lt(m["age_days"], LAUNCH_DAYS):
        return "launching"
    if _ge(m["days_since_trade"], DEAD_DAYS) or m["last_trade_at"] is None:
        return "dead"
    decay = (m["trades_prior_7d"] or 0) >= 4 and m["trades_7d"] < m["trades_prior_7d"] / 2
    if _ge(m["days_since_trade"], FADING_DAYS) or decay or _le(m["pool_change_7d"], FADING_DRAIN_PCT):
        return "fading"
    return "active"


def score(m) -> dict:
    factors = [
        {"id": rid, "label": label, "weight": weight}
        for rid, weight, label, pred in RULES
        if pred(m)
    ]
    total = max(0, min(100, sum(f["weight"] for f in factors)))
    tier = next(name for threshold, name in TIERS if total >= threshold)
    return {"risk_score": total, "tier": tier, "stage": stage_for(m), "factors": factors}


def score_tokens(conn, now: datetime, tickers) -> list[dict]:
    """Metrics + score for each ticker, in the given order (also used by
    obsidian_reports.launches)."""
    c7, c14 = _iso(now - timedelta(days=7)), _iso(now - timedelta(days=14))
    trade_counts = {
        r["ticker"]: (r["t7"], r["prior"])
        for r in conn.execute(
            "SELECT ticker, SUM(at >= ?) AS t7, SUM(at < ?) AS prior FROM dex_feed "
            "WHERE at >= ? GROUP BY ticker",
            (c7, c7, c14),
        )
    }
    last_trades = {
        r["ticker"]: r["last_at"]
        for r in conn.execute("SELECT ticker, MAX(at) AS last_at FROM dex_feed GROUP BY ticker")
    }
    rows = []
    for ticker in tickers:
        m = _gather(conn, ticker, now, trade_counts, last_trades)
        rows.append({**m, **score(m)})
    return rows


def compute_board(now: datetime | None = None) -> dict:
    """Every known token scored, riskiest first, plus free summary counts."""
    now = now or datetime.now(timezone.utc)
    with db.get_conn() as conn:
        rows = score_tokens(conn, now, _tickers(conn))

    rows.sort(key=lambda r: (-r["risk_score"], r["ticker"]))
    by_stage = {s: 0 for s in STAGES}
    by_tier = {name: 0 for _, name in TIERS}
    for r in rows:
        by_stage[r["stage"]] += 1
        by_tier[r["tier"]] += 1
    return {
        "generated_at": _iso(now),
        "summary": {"total": len(rows), "by_stage": by_stage, "by_tier": by_tier},
        "rules": [{"id": rid, "label": label, "weight": w} for rid, w, label, _ in RULES],
        "tokens": rows,
    }
