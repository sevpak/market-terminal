# How it works, in detail

The longer version of the README. Reasons and history for each choice are in
[engineering-notes.md](engineering-notes.md).

## Collection pipeline

- **One process, many cadences.** APScheduler runs about 40 jobs inside the
  web process: a fast poll of market-wide state, watchlist polls of
  hand-picked entities, and slower *full-universe sweeps* of every token and
  player ever observed. The watchlist-vs-universe split is kept deliberately
  so that heatmaps get full coverage while the watchlist stays cheap.
- **Discovery by observation.** No endpoint lists what exists, so new
  entities are learned from the trade feeds and added to the sweep. Token
  creation is detected inside the sweep itself.
- **One budget for every caller.** The game allows a fixed number of
  requests per minute per server IP, shared across all of its public
  endpoints. Unpaced sweeps once spent the whole minute in about three
  seconds and got every other caller refused, a sign-up payment included.
  Now every background request goes through one process-wide pacer
  (`upstream_budget.py`): a minimum gap between calls, a pause while the game
  reports little headroom or after a 429, and user-facing requests left
  unpaced.
- **Per-day call budgets.** Authenticated collectors run on a written
  per-day call budget, with staggered first runs, jitter, and exponential
  backoff that honours `Retry-After`. A failing job logs its error class
  only (never a session token) and can never raise into the scheduler
  (`market_poller.py`).
- **Deduplication.** Every feed is a sliding
  window that re-serves recent rows. Tables use natural primary keys with
  `INSERT OR IGNORE`, so overlapping polls are idempotent. Trade feeds detect
  gaps by id and record truncation alongside the data.
- **Identity that survives renames.** Upstream rewrites historical trader
  names after a rename, and there's no stable public player ID. Feed keys
  therefore exclude the trader name. Display names go through one entry
  point, and a rename-integrity pass links old and new names from evidence
  ([engineering-notes.md](engineering-notes.md)).
- **Chart history at sane sizes.** Server-side downsampling, gap smoothing
  and hourly candle tables keep multi-month charts fast without losing the
  shape of the series.

## Storage and operations

- **SQLite.** Single VM, single writer, WAL mode. Gunicorn runs
  `--workers 1 --threads 4`: the scheduler and the in-memory rate limiters
  both assume one process. Postgres would add a service without solving a
  problem this system has.
- **Deploys that can't touch data.** The production deploy builds the SPA
  in CI, syncs code while excluding the live database and `.env`, restarts
  the service and health-checks it. The VM never needs Node.
  [`setup_vm.sh`](../setup_vm.sh) provisions the box: service unit, loopback
  binding behind Caddy TLS, journald and swap tuning, and nightly backups.
- **Written incident reports.** Two real outages, each with a timeline,
  root cause and the fixes that followed:
  [database corruption and recovery](incident-report-2026-08-16-db-corruption.md)
  (recovered with `sqlite3 .recover`, merged back into live data, and five
  downstream bugs found and fixed the same day) and
  [a disk filled by the backup job](incident-report-2026-11-06-disk-full.md).

## Health checks and data quality

- **Statistical process control over the economy** (`stock_baseline_check`
  / `stock_baseline_recompute`). Each tracked metric has a baseline band.
  Game constants are frozen; everything else is re-estimated weekly from the
  metric's own history. Two guards stop a baseline from "learning" an
  anomaly: rows already flagged as breaches are left out of the sample, and
  no single re-estimate may move the baseline more than 1σ.
- **Behavioural drift detection.** Each automated trader persona's latest
  day is compared against its trailing mean ± 2σ for each metric and
  flagged `ok` / `watch` / `drift`, with an explicit `insufficient` state
  instead of a false all-clear.

- **Integrity tooling.** `scripts/check_data_integrity.py`, backups taken
  with `VACUUM INTO`, and a CSV export that streams rows out one at a time
  rather than holding whole tables in the single worker's memory.

## Scoring

- **Token risk as a transparent rules engine** (`obsidian_health.py`). It is
  not a fitted model: every point of a risk score comes from a named,
  weighted rule (liquidity drain over 1h, 6h, 24h and 7d; unlocked
  liquidity; stale trading; creator concentration…). The API returns which
  rules fired and which input groups were missing, so a low score is never
  mistaken for a clean bill of health.
- **Probabilistic identity inference for anonymous trades**
  (`anon_match.py`). Each anonymous trade's amount is matched against
  balance changes in player snapshots. Trades that share a time bracket are
  resolved with bounded subset-sum, and each candidate gets an independent
  (not renormalized) confidence. Every threshold is a named constant to
  retune.
- **Market structure and trader analytics** (`obsidian_structure.py`,
  `obsidian_traders.py`, `obsidian_reports.py`): concentration, flow, smart
  money, launches and whales. Realized P&L leaves out anonymous trades and
  reports how much of the cost basis it could actually cover.
- **Network boards** (`obsidian_network.py`, `network_poller.py`). Relay
  ownership and what each relay really earns per day, reconstructed from
  snapshots taken before and after every payout, plus a names board of
  `.elix` names worth buying. Pure functions over a database connection, so
  every board is tested against recorded fixtures.

## Auth, payments and access control

- **Two independent login paths.** Users prove they own a game account with
  a fixed-amount micro-transfer that is later refunded. The owner, who can't
  pay themself, signs in with password plus TOTP. Sessions last 30 days and
  do not slide. Login is rate-limited per IP, behind a `ProxyFix` that
  trusts only the proxy's own hop.
- **A single seam for money.** `payments.py` is the only module allowed to
  import the transfer API client. Every money movement attempt is written to
  an append-only ledger. An `error` status means "no success response,
  outcome unknown", not "money didn't move". Background jobs retry refunds
  and reconcile stale pending purchases, and a ledger write failure is
  logged but never changes a payment's outcome.
- **Server-side paywall.** The Pro tier is enforced in the API, not by
  blurring the UI: free sessions get the first N rows of a ranked list plus
  `locked: true`, and the rest never leaves the server.
- **Independent access grants.** Admin, market access and a private tier
  are separate grants managed from an owner-only console. An owner-only
  "demo view" masks the owner's identity at the session layer, so the owner
  can experience the app exactly as a free user without a second account.
- **Narrow public surface.** Only `/api/auth/*` and one curated
  `/api/public/*` teaser are reachable without a session, and that teaser is
  audited field by field. Access-control tables are never exportable.

## Code layout

```
app.py              routes, scheduler wiring, SPA fallback
config.py           every environment read, and only here
db.py               schema, migrations, storage and analytics queries
poller.py           public economy polling and full-universe sweeps
upstream_budget.py  one shared pacer for every background request
stock_poller.py     stock prices, trade feed, earnings
gem_poller.py       gem prices and history
market_poller.py    budgeted, backoff-guarded market collectors
network_*.py        relay and .elix name collection
terminal_poller.py  economy-wide snapshots
token_owner.py      per-token tokenomics snapshots and history backfill
obsidian_*.py       structure, health (rules engine), traders, reports, network
anon_match.py       anonymous-trade identity inference
auth.py             login paths, sessions, access checks
payments.py         ledger-aware seam over partner_api.py
stats.py            stdlib-only per-entity statistics
analysis/           offline analysis
frontend/           React SPA (routes, charts, design tokens)
tests/              pytest suite
docs/               design notes, engineering notes, incidents, analysis
```
