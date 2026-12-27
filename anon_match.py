"""Infers likely trader identity for anonymous dex trades (currently just
CLOAK, but the schema doesn't restrict this to one ticker -- see
dex_feed.anonymous) by matching each trade's elix_amount against
elix_balance changes in player_snapshots. Heuristic, not a model: every
threshold below is a plain constant to retune once real data shows what's
too loose/strict -- same posture as the rule-based token risk flags in
analysis/analysis_starter.py. See
the internal design notes.
for the full design rationale, including why this deliberately isn't a
background job/stored table, and
the internal design notes.
for the current bracket-resolution (subset-sum) and confidence-scoring
(independent, non-renormalized) algorithm this file actually implements --
that addendum supersedes the original doc's steps 5-6."""

import itertools
from datetime import datetime, timedelta

from db import get_conn

# A candidate's residual elix delta must land within this fraction of the
# trade's own elix_amount to count as a match at all.
MATCH_TOLERANCE_PCT = 0.02

# Top-N candidates kept per trade, ranked by independent confidence_pct
# (no renormalization).
MAX_CANDIDATES = 5

# Bracket-sharing safety cap: above this many trades sharing one player's
# bracket, skip full subset-sum enumeration (2**n combinations) -- but
# still test each occupant individually (only size-1 subsets are tried;
# no 2+-trade combination is ever attempted above the cap). A lone trade
# whose own amount matches the residual still resolves cleanly even in an
# over-cap bracket -- this is singleton-only, NOT zero candidates, and is
# deliberately more permissive than a literal hard-elimination fallback.
# Avoids a combinatorial blowup on a pathological cluster; real occupancy
# should rarely approach this: anonymous trades are sparse and the
# clustering buffer is 10 minutes. Tunable like every other constant here.
MAX_BRACKET_OCCUPANTS = 8

# Padding added to a CLUSTER's [min(at), max(at)] window before querying
# player_snapshots/dex_feed/elix_feed, so a trade near the edge of a
# cluster still gets its full before/after bracket. Doubles as the
# clustering gap threshold (see cluster_trades). Generous relative to the
# default PLAYER_SWEEP_SECONDS=60; widen if real sweep-cycle time (which
# grows with the known-player population, see docs/engineering-notes.md) ever exceeds it.
ANON_MATCH_BUFFER_SECONDS = 600

# How far before a cluster's window a player's "anchor" snapshot (their
# last known balance at or before the window start) may sit and still be
# usable as a bracket's `before` point. player_snapshots only stores real
# change-events, so a quiet player's previous balance change can be much
# older than ANON_MATCH_BUFFER_SECONDS -- without an anchor they'd be
# silently unbracketable (and so never a candidate) purely because of
# where the query window happened to fall.
#
# Bounded rather than unlimited on purpose: the confound-subtraction and
# ambiguity-guard queries below have to cover the whole span a bracket
# can reach back to, so an unbounded anchor would drag an unbounded slice
# of dex_feed/elix_feed into every request -- exactly the unbounded-window
# problem clustering exists to fix. Tradeoff: a player whose elix_balance
# hasn't changed in more than this long gets no anchor, and so can only be
# bracketed off an in-window snapshot. Tunable like every other constant
# here.
ANCHOR_LOOKBACK_SECONDS = 6 * 3600

# Each player's most recent balance-change row strictly before a window's
# lower bound, restricted to players who actually have a snapshot inside
# the window (a player with none has no `after` point either, so they
# could never be bracketed). Written as a correlated MAX rather than a
# ROW_NUMBER() window function so it's an index seek per player on
# idx_player_snapshots_user (username, fetched_at) instead of a scan of
# every row older than the window.
_ANCHOR_SQL = """
SELECT w.username AS username, p.fetched_at AS fetched_at, p.elix_balance AS elix_balance
FROM (
    SELECT DISTINCT username FROM player_snapshots
    WHERE fetched_at >= ? AND fetched_at <= ?
) w
JOIN player_snapshots p
  ON p.username = w.username
 AND p.fetched_at = (
        SELECT MAX(x.fetched_at) FROM player_snapshots x
        WHERE x.username = w.username AND x.fetched_at >= ? AND x.fetched_at < ?
    )
"""


def trade_key(trade: dict) -> tuple:
    """Same identity dex_feed's own PRIMARY KEY uses (see db.py's schema
    comment on why `trader` is excluded from it) -- lets callers look up
    a trade's match info without a synthetic ID."""
    return (trade["at"], trade["ticker"], trade["side"], trade["token_amount"], trade["elix_amount"])


def _parse(at: str) -> datetime:
    return datetime.fromisoformat(at.replace("Z", "+00:00"))


def _feed_ts(dt: datetime) -> str:
    """dex_feed.at/elix_feed.at's upstream string format. player_snapshots
    .fetched_at uses a DIFFERENT (both internally consistent) format --
    see the design doc's Global Constraints. Each query needs its own
    bound string in the matching format, or the WHERE-clause range
    silently corrupts. Truncating sub-second precision is safe for the
    bounds we build from it (a lower bound only widens)."""
    return dt.strftime("%Y-%m-%dT%H:%M:%S.000Z")


def cluster_trades(trades: list[dict]) -> list[list[tuple[datetime, dict]]]:
    """Groups a page's trades into runs of temporally-adjacent trades:
    consecutive trades whose gap to the previous one is
    <= ANON_MATCH_BUFFER_SECONDS land in the same cluster.

    Anonymous trades are sparse, so one page (limit=50) can easily span
    days. Querying player_snapshots/dex_feed/elix_feed over the whole
    page's span would load every row across that span into memory on
    every request -- and this deployment runs a single gunicorn worker
    with the poller in-process, so a slow, GIL-holding request stalls
    everything else (see docs/engineering-notes.md). Clustering bounds each query window
    to a cluster's own span + buffer instead.

    Returns clusters of (parsed_at, trade) pairs, each cluster sorted
    ascending by time."""
    clusters: list[list[tuple[datetime, dict]]] = []
    for ts, trade in sorted(((_parse(t["at"]), t) for t in trades), key=lambda pair: pair[0]):
        if clusters and ts - clusters[-1][-1][0] <= timedelta(seconds=ANON_MATCH_BUFFER_SECONDS):
            clusters[-1].append((ts, trade))
        else:
            clusters.append([(ts, trade)])
    return clusters


def candidates_for_page(trades: list[dict]) -> dict[tuple, dict]:
    """Returns one entry per trade in `trades`, keyed by trade_key(trade):
    {"status": "matched" | "ambiguous" | "no_match", "candidates": [...]}.
    `candidates` is a confidence_pct-descending list of {"username",
    "confidence_pct"} dicts, always empty except when status == "matched"."""
    if not trades:
        return {}

    result: dict[tuple, dict] = {}
    with get_conn() as conn:
        for cluster in cluster_trades(trades):
            result.update(_candidates_for_cluster(conn, cluster))
    return result


def _candidates_for_cluster(conn, cluster: list[tuple[datetime, dict]]) -> dict[tuple, dict]:
    """The batched query + bracket + score pass for a single time-local
    cluster of trades (see cluster_trades). Every query below is bounded
    by this cluster's own span, not the caller's whole page."""
    times = [ts for ts, _ in cluster]
    lo_dt = min(times) - timedelta(seconds=ANON_MATCH_BUFFER_SECONDS)
    hi_dt = max(times) + timedelta(seconds=ANON_MATCH_BUFFER_SECONDS)
    snap_lo, snap_hi = lo_dt.isoformat(), hi_dt.isoformat()
    anchor_floor = (lo_dt - timedelta(seconds=ANCHOR_LOOKBACK_SECONDS)).isoformat()

    snapshot_rows = conn.execute(
        "SELECT username, fetched_at, elix_balance FROM player_snapshots "
        "WHERE fetched_at >= ? AND fetched_at <= ? ORDER BY username, fetched_at",
        (snap_lo, snap_hi),
    ).fetchall()
    anchor_rows = conn.execute(_ANCHOR_SQL, (snap_lo, snap_hi, anchor_floor, snap_lo)).fetchall()

    # Parse every timestamp to a real datetime up front -- all in-Python
    # comparisons below happen on datetime objects, never on raw strings
    # from two different tables, to sidestep the format mismatch above.
    # Anchors go in first: each is strictly older than every in-window row
    # for that player, so per-player lists stay time-ordered.
    snapshots_by_player: dict[str, list[tuple[datetime, float]]] = {}
    for r in anchor_rows:
        snapshots_by_player.setdefault(r["username"], []).append((_parse(r["fetched_at"]), r["elix_balance"]))
    for r in snapshot_rows:
        snapshots_by_player.setdefault(r["username"], []).append((_parse(r["fetched_at"]), r["elix_balance"]))

    # A bracket anchored on an out-of-window `before` point reaches further
    # back than the window does, so the confound and ambiguity queries have
    # to reach back with it -- otherwise activity inside that bracket goes
    # unseen and inflates the residual (or hides a second anonymous trade
    # sharing it). ANCHOR_LOOKBACK_SECONDS caps how far that can go.
    earliest = lo_dt
    for points in snapshots_by_player.values():
        if points[0][0] < earliest:
            earliest = points[0][0]
    feed_lo, feed_hi = _feed_ts(earliest), _feed_ts(hi_dt)

    dex_rows = conn.execute(
        "SELECT trader, at, side, elix_amount FROM dex_feed "
        "WHERE at >= ? AND at <= ? AND anonymous = 0 AND trader IS NOT NULL",
        (feed_lo, feed_hi),
    ).fetchall()
    elix_rows = conn.execute(
        "SELECT trader, at, side, elix FROM elix_feed "
        "WHERE at >= ? AND at <= ? AND trader IS NOT NULL",
        (feed_lo, feed_hi),
    ).fetchall()
    # The ambiguity guard has to see EVERY anonymous trade that could share
    # a bracket, not just the ones the caller happened to put on this page
    # -- ORDER BY at DESC pagination routinely splits temporally-adjacent
    # trades across a page boundary, and a guard populated only from the
    # page's own trades would emit a false 100% confidence for both halves.
    anon_rows = conn.execute(
        "SELECT at, ticker, side, token_amount, elix_amount FROM dex_feed "
        "WHERE anonymous = 1 AND at >= ? AND at <= ?",
        (feed_lo, feed_hi),
    ).fetchall()

    # Signed elix impact of a player's OWN other activity, used to net out
    # confounds below. dex_feed's buy/sell means "buy/sell the TOKEN"
    # (buying spends elix -> negative); elix_feed's buy/sell means
    # "buy/sell ELIX itself" (buying elix adds to the balance -> positive)
    # -- opposite sign conventions for the same side value, confirmed
    # against frontend/src/components/panels/trade-feed.tsx's rendering
    # of each.
    other_deltas_by_player: dict[str, list[tuple[datetime, float]]] = {}
    for r in dex_rows:
        signed = -(r["elix_amount"] or 0.0) if r["side"] == "buy" else (r["elix_amount"] or 0.0)
        other_deltas_by_player.setdefault(r["trader"], []).append((_parse(r["at"]), signed))
    for r in elix_rows:
        signed = (r["elix"] or 0.0) if r["side"] == "buy" else -(r["elix"] or 0.0)
        other_deltas_by_player.setdefault(r["trader"], []).append((_parse(r["at"]), signed))

    # Bracket-occupancy is computed over the union of the caller's trades
    # and every anonymous trade found in the window. The caller's own
    # trades stay in even if they aren't (yet) in dex_feed, so callers can
    # score a trade they hold in hand.
    scored: dict[tuple, tuple[datetime, dict]] = {}
    for ts, trade in cluster:
        scored.setdefault(trade_key(trade), (ts, trade))
    for r in anon_rows:
        neighbor = {
            "at": r["at"], "ticker": r["ticker"], "side": r["side"],
            "token_amount": r["token_amount"], "elix_amount": r["elix_amount"],
        }
        scored.setdefault(trade_key(neighbor), (_parse(r["at"]), neighbor))

    # bracket_key = (username, before_dt, after_dt) -> set of trade_keys
    # whose `at` falls inside that bracket; -> each trade's target elix
    # delta; -> that bracket's one shared residual (computed once, since
    # it depends only on the before/after window, not on which trade
    # triggered the lookup).
    bracket_occupants: dict[tuple, set] = {}
    bracket_targets: dict[tuple, dict] = {}
    bracket_residual: dict[tuple, float] = {}

    for key, (at, trade) in scored.items():
        x = trade["elix_amount"] or 0.0
        if x == 0:
            continue
        target = -x if trade["side"] == "buy" else x

        for username, points in snapshots_by_player.items():
            before = None
            after = None
            for ts, bal in points:
                if ts <= at:
                    before = (ts, bal)
                elif after is None:
                    after = (ts, bal)
                    break
            if before is None or after is None:
                continue

            bracket_key = (username, before[0], after[0])
            bracket_occupants.setdefault(bracket_key, set()).add(key)
            bracket_targets.setdefault(bracket_key, {})[key] = target

            if bracket_key not in bracket_residual:
                delta = after[1] - before[1]
                explained = sum(
                    d for (ts, d) in other_deltas_by_player.get(username, [])
                    if before[0] <= ts <= after[0]
                )
                bracket_residual[bracket_key] = delta - explained

    # Resolve each bracket via subset-sum: does the player's residual
    # equal the sum of some subset of the trades sharing their bracket?
    # A unique fitting subset resolves cleanly (every trade in it becomes
    # a candidate, scored on that subset's own closeness); zero or
    # multiple fitting subsets leave the bracket's trades unresolved via
    # this player, but flagged ambiguous rather than silently dropped.
    candidates_by_trade: dict[tuple, list[tuple[str, float]]] = {}
    ambiguous_trades: set = set()

    for bracket_key, occupants in bracket_occupants.items():
        username = bracket_key[0]
        residual = bracket_residual[bracket_key]
        targets = bracket_targets[bracket_key]
        # list(), not sorted(): trade_key tuples can contain None (nullable
        # token_amount/elix_amount columns), which isn't orderable against
        # a float -- and combo order doesn't affect which subsets get
        # tried, only the order they're tried in.
        occ = list(occupants)

        if len(occ) > MAX_BRACKET_OCCUPANTS:
            combos = [(t,) for t in occ]
        else:
            combos = [
                combo
                for size in range(1, len(occ) + 1)
                for combo in itertools.combinations(occ, size)
            ]

        passing = []
        for combo in combos:
            subset_target = sum(targets[t] for t in combo)
            # A mixed buy/sell subset can sum to exactly zero, which would
            # divide by zero in the relative-tolerance check below. Skip it
            # rather than crash -- this doesn't paper over a real edge case:
            # a subset that nearly (but not exactly) cancels still correctly
            # fails the tolerance check on its own terms.
            if subset_target == 0:
                continue
            if abs(residual - subset_target) <= abs(subset_target) * MATCH_TOLERANCE_PCT:
                passing.append((combo, subset_target))

        if len(passing) == 1:
            combo, subset_target = passing[0]
            err = abs(residual - subset_target) / abs(subset_target)
            # Clamp at zero: the eligibility check above and this division
            # can disagree by a floating-point ulp right at the tolerance
            # boundary, which could otherwise yield -0.0.
            confidence_pct = round(max(0.0, 100 * (1 - err / MATCH_TOLERANCE_PCT)), 1)
            for t in combo:
                candidates_by_trade.setdefault(t, []).append((username, confidence_pct))
        else:
            # Bracket didn't resolve to a unique subset (zero or multiple
            # passed) -- these trades are genuinely ambiguous via this
            # player, not matched.
            for combo, _ in passing:
                ambiguous_trades.update(combo)

    result: dict[tuple, dict] = {}
    for _, trade in cluster:
        key = trade_key(trade)
        cands = candidates_by_trade.get(key, [])
        if cands:
            ranked = sorted(cands, key=lambda c: -c[1])[:MAX_CANDIDATES]
            result[key] = {
                "status": "matched",
                "candidates": [{"username": u, "confidence_pct": c} for u, c in ranked],
            }
        elif key in ambiguous_trades:
            result[key] = {"status": "ambiguous", "candidates": []}
        else:
            result[key] = {"status": "no_match", "candidates": []}
    return result
