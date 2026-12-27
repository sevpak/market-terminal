# Analysis ideas backlog

Derived-stat ideas surfaced 2026-08-05 that aren't implemented yet. Not
specs — just enough context to pick one back up later. Check here before
brainstorming a new analysis feature so this doesn't get re-derived from
scratch.

## 1. Per-token holder concentration (Gini / top10%)

`elix_gini`/`elix_top10_pct` already exist for ELIX as a whole
(`snapshots` table, computed in `analysis_starter.py` section 1.2), but
the identical math has never been applied per-ticker even though the data
already supports it: `player_holdings` (full-universe sweep, has
`ticker`+`balance`+`value_elix` every `PLAYER_SWEEP_SECONDS` cycle) covers
every known token, not just ELIX. Group by `ticker`, reuse the existing
Gini/top10% code. Flags tokens where one wallet holds a dangerous share
before a rug. Scoping question (offline script vs. live API/frontend
feature vs. both) was raised but not resolved — pick that up when this is
next in scope.

## 2. Token survival / mortality curve

`token_creation_events.created_at` + `token_detail.status`/`pool_elix`
sweeps over time → Kaplan-Meier-style survival curve (right-censor tokens
still alive). Output: % of tokens still alive at day N, median lifespan.
Contextualizes "how risky is a new launch, base rate."

## 3. Rug detection + quantified damage

Detect sudden `token_detail.pool_elix` drops (e.g. >90% between
consecutive sweeps) as rug events, then cross-reference `player_holdings
.value_elix` for that ticker at the same timestamp to quantify exactly
how much holder value was wiped, not just that a drain happened. Sweep
granularity (`TOKEN_SWEEP_SECONDS`) limits exact-timing precision but
still catches the event.

## 4. Net ELIX on/off-ramp flow

`elix_feed` (`side`, `cash`) is real-money-to-ELIX and back, basically
unused outside trade-size stats. Net cash-in vs. cash-out over time
(hourly/daily bucket) is a macro health signal independent of any single
token's price — persistent net outflow means players are cashing out
faster than new money enters.

## 5. Per-trader profiles at full-universe scale

`dex_feed.trader` exists for every non-anonymous trade, not just watched
players. Group by trader: buy/sell volume, round-trip win rate, rough
FIFO realized P&L, avg hold time, trader "age" cohort. Existing
whale/wash-trade diagnostics are aggregate-only; nothing profiles
individuals. Same renamed-player caveat as the rest of the schema
(no stable player ID upstream).

## 6. Token beta vs. ELIX

Regress each token's `token_detail.price` return series against
`snapshots.elix_price` returns → beta per token. Cheap: the existing
min-variance allocator (section 4.2) already needs covariance, so this is
close to a byproduct. Risk categorization: beta > 1 amplifies ELIX-wide
moves, beta < 0 would be a genuine hedge.

## 7. Lock-expiry rug pattern (testable hypothesis)

`token_detail.locked_until`/`secured_elix`/`withdrawable_elix` let you
check whether `pool_elix`/`price` systematically drops right after
`locked_until` passes, across many tokens. If confirmed: a concrete,
game-mechanic-specific heuristic ("liquidity often pulled right at
unlock"), not a generic risk flag.

## 8. Buyback / anonymous volume share

`dex_feed.buyback` and `.anonymous` flags are stored but never
aggregated. % of a token's volume flagged buyback = artificial price
support from the team's own treasury; % anonymous = share of volume with
no attributable trader at all. Could feed into #3 as a leading indicator.

## CLOAK deanonymization (in progress — see conversation, not written up
here yet)

Inferring anonymous CLOAK trader identity from `player_snapshots
.elix_balance` deltas. Confirmed: `trader` is genuinely `NULL` upstream
for anonymous trades (not just hidden by this app), and `player_snapshots`
already dedups to real balance-change events at `PLAYER_SWEEP_SECONDS`
granularity — the right primitive. Real risks: confounding balance
changes from the same player's other trades/ELIX swaps, unknown
non-trade balance movers (rewards/staking — unconfirmed), the
`known_players()` blind spot for CLOAK-only traders, and match ambiguity
under concurrent trading volume. Being actively worked — see current
session/spec once one exists.
