"""Four Obsidian Pro reports shared by the site (/api/obsidian/{smart-money,
flow,launches,whales}).

Each is a pure read over a DB connection returning a ranked list of dicts.
Obsidian only. Anonymous dex trades never appear where a trader is named;
buybacks are a token mechanic, not market demand, so flow leaves them out."""

from datetime import timedelta

import db
import obsidian_health
import obsidian_traders

# A named trade: never the upstream `anonymous` flag or the 'anonymous' sentinel.
_NAMED = "anonymous = 0 AND trader IS NOT NULL AND LOWER(trader) != 'anonymous'"


def _since(now_iso: str, delta: timedelta) -> str:
    return obsidian_health._iso(obsidian_health._parse(now_iso) - delta)


def smart_money(conn, now_iso, hours=24, top_n=10, active_days=30, *, ranked=None) -> list[dict]:
    """The window's dex trades by the top_n realized-P&L traders among those
    with a named trade in the last `active_days`, newest first. `ranked`
    (obsidian_traders' ranking) can be passed in to skip the replay."""
    if ranked is None:
        ranked = obsidian_traders.rank(obsidian_traders.replay(*obsidian_traders.load_trades(conn)))
    since = _since(now_iso, timedelta(hours=hours))
    active_since = _since(now_iso, timedelta(days=active_days))
    top = []
    for lb_rank, t in enumerate(ranked, start=1):
        if len(top) == top_n or t["realized_pnl_elix"] <= 0:
            break
        where, params = db.alias_where(db.alias_set(t["trader"]), "trader", "at")
        if conn.execute(f"SELECT 1 FROM dex_feed WHERE {where} AND {_NAMED} AND at >= ? LIMIT 1",  # noqa: S608
                        (*params, active_since)).fetchone():
            top.append((lb_rank, t, where, params))
    rows = []
    for i, t, where, params in top:  # i: the Traders leaderboard rank
        for r in conn.execute(
            f"SELECT at, ticker, side, elix_amount FROM dex_feed WHERE {where} AND {_NAMED} AND at >= ?",  # noqa: S608 -- alias_where is code-built
            (*params, since),
        ):
            rows.append({"trader": t["trader"], "rank": i, "realized_pnl_elix": t["realized_pnl_elix"], **dict(r)})
    rows.sort(key=lambda r: r["at"], reverse=True)
    return rows


def flow(conn, now_iso, hours=24) -> list[dict]:
    """Per-ticker buy/sell ELIX in the window, biggest net pressure first."""
    rows = conn.execute(
        "SELECT ticker, "
        "SUM(CASE WHEN side = 'buy' THEN elix_amount ELSE 0 END) AS buys_elix, "
        "SUM(CASE WHEN side = 'sell' THEN elix_amount ELSE 0 END) AS sells_elix, "
        "COUNT(*) AS trades FROM dex_feed "
        "WHERE at >= ? AND COALESCE(buyback, 0) = 0 AND side IN ('buy', 'sell') AND ticker IS NOT NULL "
        "GROUP BY ticker",
        (_since(now_iso, timedelta(hours=hours)),),
    ).fetchall()
    out = [{**dict(r), "net_elix": r["buys_elix"] - r["sells_elix"]} for r in rows]
    out.sort(key=lambda r: (-abs(r["net_elix"]), r["ticker"]))
    return [{k: r[k] for k in ("ticker", "buys_elix", "sells_elix", "net_elix", "trades")} for r in out]


def launches(conn, now_iso, days=1) -> list[dict]:
    """Tokens created in the window with obsidian_health's metrics, newest first."""
    created = conn.execute(
        "SELECT ticker, created_at FROM token_creation_events WHERE created_at >= ? "
        "ORDER BY created_at DESC, ticker",
        (_since(now_iso, timedelta(days=days)),),
    ).fetchall()
    metrics = obsidian_health.score_tokens(conn, obsidian_health._parse(now_iso), [r["ticker"] for r in created])
    return [
        {
            "ticker": r["ticker"],
            "created_at": r["created_at"],
            "holders": m["holder_count"],
            "pool_elix": m["pool_elix"],
            "locked": None if m["lock"] is None else m["lock"] != "unlocked",
            "creator_pct": m["creator_pct"],
            "swap_tax_bps": m["swap_tax_bps"],
            "risk_score": m["risk_score"],
            "tier": m["tier"],
        }
        for r, m in zip(created, metrics)
    ]


def whales(conn, now_iso, min_elix=1_000_000, hours=24) -> list[dict]:
    """Named dex trades of at least min_elix ELIX in the window, largest first."""
    rows = conn.execute(
        f"SELECT at, trader, ticker, side, elix_amount FROM dex_feed "  # noqa: S608 -- _NAMED is a constant
        f"WHERE {_NAMED} AND at >= ? AND elix_amount >= ? ORDER BY elix_amount DESC, at DESC",
        (_since(now_iso, timedelta(hours=hours)), min_elix),
    ).fetchall()
    return [dict(r) for r in rows]
