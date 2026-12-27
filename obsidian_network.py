"""Obsidian Network boards: pure computations over a sqlite3 connection (no network, no Flask, no cache)."""

import json
from datetime import date, timedelta

_LATEST_PLOTS = ("SELECT * FROM relay_map_snapshots m WHERE fetched_at = "
                 "(SELECT MAX(fetched_at) FROM relay_map_snapshots WHERE relay_id = m.relay_id)")
_OWNER_CHANGES = "kind NOT IN ('listed','delisted') AND by_name IS NOT NULL"


def resolve_player(conn, owner):
    """Owner `x.elix` -> username whose newest primary-name row is that name (FM15); confirmed-gone players don't link (FM16)."""
    if not owner or not owner.endswith(".elix"):
        return None
    import poller  # lazy: poller pulls in the whole collection stack
    gone = getattr(poller, "_player_confirmed_gone", set())
    rows = conn.execute(
        "SELECT username FROM player_primary_names p WHERE primary_name = ? AND last_seen_at = "
        "(SELECT MAX(last_seen_at) FROM player_primary_names WHERE username = p.username) "
        "ORDER BY last_seen_at DESC, username", (owner,)).fetchall()
    return next((r[0] for r in rows if r[0] not in gone), None)


def _ratio(num, den):
    return num / den if num is not None and den else None  # FM20: 0/missing denominator -> None


def _payout_owner(sales, day, current):
    """FM7: owner when `day` was paid = latest owner-changing sale before day+1 00:00Z.
    No sale before it but some after -> unsold then; no sales at all -> current owner."""
    cutoff = (date.fromisoformat(day) + timedelta(days=1)).isoformat() + "T00:00"
    before = [s for s in sales if s[0] < cutoff]
    if before:
        return before[-1][2]
    return None if sales else current


def compute_relays(conn, now_iso: str) -> dict:
    q = lambda sql, *a: conn.execute(sql, a).fetchall()
    plots = {r["relay_id"]: r for r in q(_LATEST_PLOTS)}
    # A day counts only once a sweep finished after its payout (day+1 00:00Z), so a partial sweep never becomes "last".
    sweep = q("SELECT at FROM network_job_state WHERE job = 'relay_sweep'")
    day = next((d for (d,) in q("SELECT DISTINCT day FROM relay_days ORDER BY day DESC")
                if sweep and sweep[0][0] >= (date.fromisoformat(d) + timedelta(days=1)).isoformat() + "T00:00:00.000Z"), None)
    allocs = {r[0]: r[1] for r in q("SELECT relay_id, alloc_elix FROM relay_days WHERE day = ?", day)} if day else {}
    sales = {}
    for r in q(f"SELECT relay_id, at, price_elix, by_name FROM relay_sales WHERE {_OWNER_CHANGES} ORDER BY at"):
        sales.setdefault(r[0], []).append((r[1], r[2], r[3]))

    # FM10: per-plot estimate and hub estimate come from the last snapshot taken under basis 'estimate'.
    est_at = q("SELECT MAX(fetched_at) FROM relay_hub_snapshots WHERE estimate_basis = 'estimate'")[0][0]
    est_hubs = [r[0] for r in q("SELECT earn7d FROM relay_hub_snapshots WHERE fetched_at = ? AND estimate_basis = 'estimate'"
                                " AND earn7d IS NOT NULL", est_at)] if est_at else []
    est_plot = {r[0]: r[1] for r in q(
        "SELECT relay_id, earn7d FROM relay_map_snapshots m WHERE fetched_at = (SELECT MAX(fetched_at) "
        "FROM relay_map_snapshots WHERE relay_id = m.relay_id AND fetched_at <= ?)", est_at)} if est_at else {}

    paid_to, rows, by_hub = {}, [], {}  # owner at payout per plot (owned only), top earners, hub split
    for rid, alloc in allocs.items():
        p = plots.get(rid)
        owner = _payout_owner(sales.get(rid, []), day, p["owner"] if p else None)
        h = by_hub.setdefault(p["near"] if p else None, {"owners": 0, "treasury": 0})
        h["owners" if owner is not None else "treasury"] += alloc or 0
        if owner is None or p is None:
            continue
        paid_to[rid] = alloc or 0
        cutoff = (date.fromisoformat(day) + timedelta(days=1)).isoformat() + "T00:00"
        s = [x for x in sales.get(rid, []) if x[0] < cutoff][-1:]  # the sale that made `owner` the owner
        est = est_plot.get(rid)
        rows.append({
            "plot": rid, "hub": p["near"], "ring": p["ring"], "owner": owner,
            "player": resolve_player(conn, owner), "paid_elix": alloc, "est_week_elix": est,
            "vs_est": _ratio(None if alloc is None else alloc * 7, est),
            "owner_paid_elix": s[-1][1] if s else None,
            "earned_since_elix": sum(a for d, a in q("SELECT day, alloc_elix FROM relay_days WHERE relay_id = ?", rid)
                                     if a is not None and s[0][0][:10] <= d <= day) if s else None,
        })
    rows.sort(key=lambda r: -(r["paid_elix"] or 0))

    total_alloc = sum(a or 0 for a in allocs.values())

    unsold = [p for p in plots.values() if p["owner"] is None and p["price"] is not None]
    cheap = min(unsold, key=lambda p: p["price"], default=None)
    buys = []
    if day:  # "best buys" needs at least one payout
        for p in plots.values():
            if p["state"] in ("release", "listed") and p["price"] is not None:
                pay = allocs.get(p["relay_id"])
                buys.append({"plot": p["relay_id"], "hub": p["near"], "ring": p["ring"], "price_elix": p["price"],
                             "paid_elix": pay, "days_to_repay": _ratio(p["price"], pay),
                             "seller": p["owner"] or "game"})
        buys.sort(key=lambda b: -(_ratio(b["paid_elix"], b["price_elix"]) or 0))

    pool = q("SELECT relay_pool_elix FROM network_overview_snapshots WHERE relay_pool_elix IS NOT NULL ORDER BY at DESC LIMIT 1")
    price = q("SELECT elix_price FROM snapshots WHERE elix_price IS NOT NULL ORDER BY at DESC LIMIT 1")
    return {
        "generated_at": now_iso,
        "collecting_since": q("SELECT MIN(fetched_at) FROM relay_map_snapshots")[0][0],
        "closed": bool(q("SELECT 1 FROM network_job_state WHERE job = 'closed:relay'")),
        "headline": {
            "paid_last_payout_elix": sum(paid_to.values()) if day else None,
            "to_treasury_elix": total_alloc - sum(paid_to.values()) if day else None,
            "payout_day": day,
            "pool_elix": pool[0][0] if pool else None,
            "owned": sum(p["owner"] is not None for p in plots.values()),
            "total": len(plots),
            "listed": sum(p["state"] == "listed" for p in plots.values()),
            "cheapest_unsold": {"plot": cheap["relay_id"], "price": cheap["price"], "hub": cheap["near"],
                                "ring": cheap["ring"]} if cheap else None,
            "elix_price_cash": price[0][0] if price else None,
        },
        "by_hub": [{"hub": h, "paid_elix": v["owners"] + v["treasury"], "owners_elix": v["owners"],
                    "treasury_elix": v["treasury"]}
                   for h, v in sorted(by_hub.items(), key=lambda kv: -(kv[1]["owners"] + kv[1]["treasury"]))],
        "estimate_week_elix": sum(est_hubs) if est_hubs else None,
        "days": [{"day": r[0], "paid_elix": r[1]} for r in q(
            "SELECT day, SUM(alloc_elix) FROM relay_days WHERE day <= ? GROUP BY day ORDER BY day", day)] if day else [],
        "top_earners": rows,
        "best_buys": buys,
    }


def compute_names(conn, now_iso: str) -> dict:
    q = lambda sql, *a: conn.execute(sql, a).fetchall()
    stored = q("SELECT prices_json FROM names_market_snapshots WHERE prices_json IS NOT NULL ORDER BY fetched_at DESC LIMIT 1")
    prices = json.loads(stored[0][0]) if stored else None  # FM21: staff can reprice, so read what upstream last said
    table = lambda n: prices.get("5+" if len(n) >= 5 else str(len(n))) if prices else None
    claims = {}  # name -> [(at, price)] own `registered` prices, oldest first (FM21)
    for n, at, pr in q("SELECT name, at, price_elix FROM names_events WHERE kind = 'registered' "
                       "AND price_elix IS NOT NULL ORDER BY at"):
        claims.setdefault(n, []).append((at, pr))

    def markup(name, price, at=None):
        c = claims.get(name, [])
        prior = [p for a, p in c if at is None or a <= at]
        return _ratio(price, (prior[-1] if prior else c[0][1] if c else None) or table(name))

    # ponytail: spend keys on the event's actor/counterparty strings, which drift if a holder changes
    # their primary name; fix would need a stable upstream id, which names.elix doesn't expose.
    spent = {}  # FM22: own claims/renewals plus purchases; gifts carry no price
    for o, pr in q("SELECT actor, price_elix FROM names_events WHERE kind IN ('registered','renewed') "
                   "AND price_elix IS NOT NULL AND actor IS NOT NULL"):
        spent[o] = spent.get(o, 0) + pr
    sold = q("SELECT name, at, price_elix, actor, counterparty FROM names_events WHERE kind = 'sold' "
             "AND price_elix IS NOT NULL ORDER BY at DESC")
    for _, _, pr, _, buyer in sold:
        if buyer:
            spent[buyer] = spent.get(buyer, 0) + pr

    held = {o: n for o, n in q("SELECT owner, COUNT(*) FROM names_registry WHERE owner IS NOT NULL GROUP BY owner")}
    holders = []
    for o, n in held.items():
        pl = resolve_player(conn, o)
        as_of = q("SELECT last_seen_at FROM player_primary_names WHERE username = ? AND primary_name = ?", pl, o) if pl else None
        holders.append({"owner": o, "player": pl, "player_as_of": as_of[0][0] if as_of else None,
                        "names": n, "spent_elix": spent.get(o, 0)})
    holders.sort(key=lambda h: (-h["names"], -h["spent_elix"], h["owner"]))  # most names found first

    last = next(iter(q("SELECT MAX(fetched_at) FROM names_market_snapshots")))[0]  # an emptied market shows no stale asks
    asks = [{"name": n, "seller": s, "price_elix": pr, "markup": markup(n, pr)}
            for n, s, pr in q("SELECT name, seller, price_elix FROM names_listings WHERE fetched_at = ? "
                              "AND price_elix IS NOT NULL ORDER BY price_elix, name", last)] if last else []

    snap = next(iter(q("SELECT * FROM names_market_snapshots ORDER BY fetched_at DESC LIMIT 1")), None)
    price = q("SELECT elix_price FROM snapshots WHERE elix_price IS NOT NULL ORDER BY at DESC LIMIT 1")
    return {
        "generated_at": now_iso,
        "closed": bool(q("SELECT 1 FROM network_job_state WHERE job = 'closed:names'")),
        "headline": {
            "held_upstream": snap["held"] if snap else None,
            "seen": q("SELECT COUNT(*) FROM names_registry WHERE status IS NOT 'available'")[0][0],
            "owners": snap["owners"] if snap else None,
            "listed": snap["listed"] if snap else None,
            "cheapest_ask_elix": asks[0]["price_elix"] if asks else None,
            "resales": len(sold),
            "resale_volume_elix": sum(s[2] for s in sold),
            "to_treasury_elix": snap["to_treasury_elix"] if snap else None,
            "elix_price_cash": price[0][0] if price else None,
            "linked_owners": sum(h["player"] is not None for h in holders),
            # names.elix lists no names publicly: these are only the held names we've found
            "known_held": sum(held.values()),
            "known_owners": len(held),
        },
        "prices": prices,
        "head_start_ends_at": next(iter(q("SELECT head_start_ends_at FROM names_market_snapshots WHERE "
                                          "head_start_ends_at IS NOT NULL ORDER BY fetched_at DESC LIMIT 1")), [None])[0],
        "coming_free": [{"name": n, "held_until": h, "price_elix": table(n)} for n, h in q(
            "SELECT name, held_until FROM names_registry WHERE status = 'held' ORDER BY held_until IS NULL, held_until, name")],
        "holders": holders,
        "sales": [{"name": n, "seller": a, "buyer": b, "price_elix": pr, "at": at, "markup": markup(n, pr, at)}
                  for n, at, pr, a, b in sold],
        "asks": asks,
    }


def player_names(conn, username: str) -> dict:
    """Known .elix names of one player: names whose upstream owner is the player's current
    primary name (the same link the holders board uses). Only names we've found -- see known_held."""
    row = conn.execute(
        "SELECT primary_name, last_seen_at FROM player_primary_names WHERE username = ? "
        "ORDER BY last_seen_at DESC LIMIT 1", (username,)).fetchone()
    owner = row[0] if row and row[0] else None
    if owner is None or resolve_player(conn, owner) != username:
        return {"primary_name": None, "as_of": row[1] if row else None, "names": []}
    names = [{"name": n, "registered_at": r, "expires_at": e, "listing_price_elix": lp, "checked_at": ck}
             for n, r, e, lp, ck in conn.execute(
                 "SELECT name, registered_at, expires_at, listing_price_elix, checked_at FROM names_registry "
                 "WHERE owner = ? ORDER BY length(name), name", (owner,))]
    return {"primary_name": owner, "as_of": row[1], "names": names}
