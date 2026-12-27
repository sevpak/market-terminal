"""Realized-P&L leaderboard for Obsidian players (#472, spec §1f): an
average-cost replay (stats.avg_cost_apply) per (trader, ticker) over
dex_feed in time order.

- Anonymous trades are excluded entirely (`anonymous = 1` and the
  'anonymous' trader sentinel): the app deliberately hides those
  identities (see db.known_players), so P&L must never leak them.
- Renamed players are merged through approved player_identity_links, and
  case-only variants of a name count as one account (see
  db.resolve_alias_set).
- Collection started mid-history, so a sell can exceed the tracked
  position. Only the basis-covered part realizes P&L; the rest is reported
  as unmatched_sell_elix / basis_coverage_pct so the UI can be honest."""

import db
import stats


def load_trades(conn=None) -> tuple[list[dict], dict[str, str], dict[str, str]]:
    """(non-anonymous dex_feed rows oldest-first, {lower(old): canonical} for every
    approved link, {lower(old): valid_until} for cut-over links only).
    Opens its own connection unless `conn` is given."""
    if conn is None:
        with db.get_conn() as own:
            return load_trades(own)
    rows = conn.execute(
        "SELECT at, trader, side, ticker, token_amount, elix_amount FROM dex_feed "
        "WHERE anonymous = 0 AND trader IS NOT NULL AND LOWER(trader) != 'anonymous' "
        "ORDER BY at, rowid"
    ).fetchall()
    links, cutoffs = {}, {}
    for r in conn.execute(
        "SELECT old_username, canonical_username, valid_until FROM player_identity_links "
        "WHERE status = 'approved'"
    ).fetchall():
        links[r["old_username"].lower()] = r["canonical_username"]
        if r["valid_until"]:
            cutoffs[r["old_username"].lower()] = r["valid_until"]
    return [dict(r) for r in rows], links, cutoffs


def replay(trades: list[dict], links: dict[str, str], cutoffs: dict[str, str] | None = None) -> dict[str, dict]:
    """Per-trader realized-P&L summaries keyed by lower(canonical name).
    `trades` must be oldest-first; `links` maps lower(old name) -> canonical.
    `cutoffs` maps lower(old name) -> valid_until for a name later reused by a
    different player: only its rows BEFORE that time map to the canonical name
    (a 19-char UTC string compare, same as db.alias_where).
    Rows with a non buy/sell side or a missing/non-positive amount are skipped."""
    cutoffs = cutoffs or {}
    acc: dict[str, dict] = {}
    for t in trades:
        side, ticker = t.get("side"), t.get("ticker")
        qty, elix = t.get("token_amount"), t.get("elix_amount")
        if side not in ("buy", "sell") or not ticker or not qty or qty <= 0 or elix is None:
            continue
        key = t["trader"].lower()
        cutoff = cutoffs.get(key)
        name = t["trader"] if cutoff is not None and (t.get("at") or "") >= cutoff else links.get(key, t["trader"])
        a = acc.setdefault(name.lower(), {
            "trader": name, "positions": {}, "token_pnl": {}, "trades": 0,
            "buy_volume_elix": 0.0, "sell_volume_elix": 0.0, "matched_sell_elix": 0.0,
            "closing_sells": 0, "winning_sells": 0,
        })
        a["trader"] = name  # latest observed spelling wins
        a["trades"] += 1
        pos = a["positions"].setdefault(ticker, {"quantity": 0.0, "avg_cost": 0.0})
        matched, pnl = stats.avg_cost_apply(pos, side, qty, elix / qty)
        if side == "buy":
            a["buy_volume_elix"] += elix
            continue
        a["sell_volume_elix"] += elix
        if matched > 0:
            a["matched_sell_elix"] += elix * matched / qty
            a["closing_sells"] += 1
            a["winning_sells"] += pnl > 0
            a["token_pnl"][ticker] = a["token_pnl"].get(ticker, 0.0) + pnl

    out = {}
    for key, a in acc.items():
        token_pnl = a["token_pnl"]
        best = max(token_pnl, key=token_pnl.get) if token_pnl else None
        worst = min(token_pnl, key=token_pnl.get) if token_pnl else None
        sells = a["sell_volume_elix"]
        out[key] = {
            "trader": a["trader"],
            "realized_pnl_elix": sum(token_pnl.values()),
            "buy_volume_elix": a["buy_volume_elix"],
            "sell_volume_elix": sells,
            "trades": a["trades"],
            "tokens_traded": len(a["positions"]),
            "closing_sells": a["closing_sells"],
            "win_rate_pct": 100 * a["winning_sells"] / a["closing_sells"] if a["closing_sells"] else None,
            "best_token": {"ticker": best, "realized_pnl_elix": token_pnl[best]} if best else None,
            "worst_token": {"ticker": worst, "realized_pnl_elix": token_pnl[worst]} if worst else None,
            "unmatched_sell_elix": sells - a["matched_sell_elix"],
            "basis_coverage_pct": 100 * a["matched_sell_elix"] / sells if sells else None,
        }
    return out


def compute() -> dict:
    """{"by_trader": replay(...), "ranked": traders with at least one
    basis-covered closing sell, realized P&L descending, "since": first
    dex_feed timestamp}. Traders who never closed a covered position have
    no realized P&L to rank; they stay in by_trader for player detail."""
    by_trader = replay(*load_trades())
    return {"by_trader": by_trader, "ranked": rank(by_trader), "since": db.dex_feed_collection_start()}


def rank(by_trader: dict[str, dict]) -> list[dict]:
    """Traders with at least one basis-covered closing sell, realized P&L descending."""
    return sorted(
        (t for t in by_trader.values() if t["closing_sells"]),
        key=lambda t: t["realized_pnl_elix"], reverse=True,
    )
