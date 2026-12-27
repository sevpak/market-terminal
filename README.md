# Terminal

[![CI](https://github.com/sevpak/market-terminal/actions/workflows/ci.yml/badge.svg)](https://github.com/sevpak/market-terminal/actions/workflows/ci.yml)
![Python](https://img.shields.io/badge/Python-3.11-3776AB?logo=python&logoColor=white)
![Flask](https://img.shields.io/badge/Flask-000000?logo=flask&logoColor=white)
![SQLite](https://img.shields.io/badge/SQLite-WAL-003B57?logo=sqlite&logoColor=white)
![TypeScript](https://img.shields.io/badge/TypeScript-3178C6?logo=typescript&logoColor=white)
![React](https://img.shields.io/badge/React-20232A?logo=react&logoColor=61DAFB)

An analytics terminal built for a player-driven in-game economy: a
long-running data collector, an analytics layer that goes from descriptive
statistics to prescriptive rules, and a dark, instrument-like web interface
on top. It runs in production as a single Flask process on a small VM, with
real users, real authentication and a real payments ledger.

The data source is an online game with several parallel economies (a token
exchange, a stock market and a gem market) that exposes only rolling,
point-in-time public endpoints. There's no history API and no directory of
what exists. Anything you want to know about the past, you have to have been
there to record. That constraint drives most of the design below.

**Scale:** ~18k lines of Python, ~41k lines of TypeScript, 80 SQLite tables,
~120 API routes, ~40 scheduled jobs, ~1,180 backend tests and ~160 frontend
tests.

![Market dashboard: hero price with 30-day window, breadth stats and price history](docs/screenshots/dashboard.png)

<table>
  <tr>
    <td width="50%"><img src="docs/screenshots/stocks.png" alt="Stock market dashboard with total market cap and 30-day history"></td>
    <td width="50%"><img src="docs/screenshots/token-detail.png" alt="Token detail page with daily candlesticks"></td>
  </tr>
  <tr>
    <td align="center"><sub>Each market gets its own accent color; the layout and components stay the same.</sub></td>
    <td align="center"><sub>Detail pages: a z-score badge against the token's own history, and a line or candlestick view.</sub></td>
  </tr>
</table>

**Contents:** [The game in two minutes](#the-game-in-two-minutes) ·
[Architecture](#architecture) · [Engineering](#engineering) ·
[Analysis](#analysis) · [Design](#design) · [Stack and layout](#stack-and-layout) ·
[About this repository](#about-this-repository)

---

## The game in two minutes

You don't need to know the game to read this repo, but the code uses its
vocabulary. Everything here is in-game: no real money or real securities.

| Term | What it means |
|---|---|
| **Obsidian** | The game's crypto-style economy. Players create their own **tokens** and trade them on a decentralized exchange (DEX) built on liquidity pools. |
| **ELIX** | Obsidian's base currency. Tokens are priced in ELIX, and ELIX has its own dollar price, which is the headline number on the main dashboard. |
| **Creator, liquidity lock, vesting** | Whoever launches a token can lock its pool's liquidity (or leave it withdrawable) and vests part of the supply to themselves over time. The risk rules below look at exactly these levers. |
| **Stocks** | A separate, simulated stock market: 21 tickers in sectors, traded continuously by automated trader personas (a mean-reversion desk, a day trader, a value investor and others) plus real players. "AI" traders in the code means these personas. |
| **Gems** | A commodities market for Diamond, Emerald and Sapphire, with per-grade prices. |
| **Relays and .elix names** | Obsidian's network layer. Relays are owned assets, split into plots, that earn a daily payout. `.elix` names are player names that can be bought and sold. |
| **PlayFab** | Microsoft's game-backend service. The game uses it for player accounts, so authenticated collectors sign in through it. |
| **Partner API** | A credentialed API the game offers to third-party apps. This project uses it for price lookups and fixed-amount ELIX transfers (sign-in proof and paid upgrades). |
| **Pro** | This project's own paid tier, bought in ELIX. |

---

## Architecture

```mermaid
flowchart LR
  subgraph Upstream["Upstream game economy (rolling, point-in-time endpoints)"]
    PUB["Public API<br/>overview · tokens · players<br/>stocks · gems · names · relays"]
    PART["Partner API<br/>prices · fixed transfers"]
  end

  subgraph Proc["One Flask process (gunicorn, 1 worker)"]
    SCHED["APScheduler<br/>~40 jobs: fast polls,<br/>watchlist, full sweeps"]
    BUDGET["Shared request budget<br/>one pacer for every<br/>background call"]
    ANALYTICS["Analytics<br/>structure · rules engine<br/>SPC baselines · drift"]
    API["REST API<br/>~120 routes"]
    AUTH["auth.py<br/>sessions · TOTP · grants"]
    PAY["payments.py<br/>the only seam to money"]
    SPA["Static React SPA"]
  end

  DB[("SQLite (WAL)<br/>80 tables<br/>natural keys,<br/>INSERT OR IGNORE")]
  LEDGER[("append-only<br/>transaction ledger")]
  BROWSER["Browser"]

  PUB --> BUDGET --> SCHED --> DB
  DB --> ANALYTICS --> API
  DB --> API
  API --- AUTH
  AUTH --> PAY --> PART
  PAY --> LEDGER
  BROWSER -- "HTTPS (Caddy)" --> API
  BROWSER --> SPA
```

---

## Engineering

### Collection pipeline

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
- **Polite by construction.** Authenticated collectors run on a written
  per-day call budget, with staggered first runs, jitter, and exponential
  backoff that honours `Retry-After`. A failing job logs its error class
  only (never a session token) and can never raise into the scheduler
  (`market_poller.py`).
- **Lossless deduplication of rolling windows.** Every feed is a sliding
  window that re-serves recent rows. Tables use natural primary keys with
  `INSERT OR IGNORE`, so overlapping polls are idempotent. Trade feeds detect
  gaps by id and record truncation alongside the data.
- **Identity that survives renames.** Upstream rewrites historical trader
  names after a rename, and there's no stable public player ID. Feed keys
  therefore exclude the trader name. Display names go through one entry
  point, and a rename-integrity pass links old and new names from evidence
  (`docs/engineering-notes.md`).
- **Chart history at sane sizes.** Server-side downsampling, gap smoothing
  and hourly candle tables keep multi-month charts fast without losing the
  shape of the series.

### Storage and operations

- **SQLite on purpose.** Single VM, single writer, WAL mode. Gunicorn runs
  `--workers 1 --threads 4`: the scheduler and the in-memory rate limiters
  both assume one process. Postgres would add a service without solving a
  problem this system has.
- **Deploys that can't touch data.** The production deploy builds the SPA
  in CI, syncs code while excluding the live database and `.env`, restarts
  the service and health-checks it. The VM never needs Node.
  [`setup_vm.sh`](setup_vm.sh) provisions the box: service unit, loopback
  binding behind Caddy TLS, journald and swap tuning, and nightly backups.
- **Written incident reports.** Two real outages, each with a timeline,
  root cause and the fixes that followed:
  [database corruption and recovery](docs/incident-report-2026-08-16-db-corruption.md)
  (recovered with `sqlite3 .recover`, merged back into live data, and five
  downstream bugs found and fixed the same day) and
  [a disk filled by the backup job](docs/incident-report-2026-11-06-disk-full.md).

### Health checks and data quality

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

![Data-health page: collection coverage per day, quote health, and SPC baselines with breach markers](docs/screenshots/data-health.png)

- **Integrity tooling.** `scripts/check_data_integrity.py`, backups taken
  with `VACUUM INTO`, and a CSV export that streams rows out one at a time
  rather than holding whole tables in the single worker's memory.

### Scoring

- **Token risk as a transparent rules engine** (`obsidian_health.py`). It is
  not a fitted model: every point of a risk score comes from a named,
  weighted rule (liquidity drain over 1h, 6h, 24h and 7d; unlocked
  liquidity; stale trading; creator concentration…). The API returns which
  rules fired and which input groups were missing, so a low score is never
  mistaken for a clean bill of health.

  ![Risk board: each token's score broken down into the named rules that fired](docs/screenshots/risk-rules.png)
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

### Auth, payments and access control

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

---

## Analysis

The analysis work is laid out on the classic ladder: **descriptive →
diagnostic → predictive → prescriptive**.

**In the product.** These are live and recomputed from collected data:
market structure and cross-sectional correlation; volatility regimes (each
symbol's last 24h against its 30-day baseline); trend classification
(mean-reversion vs. momentum, using a least-squares slope and R² on log
price); an earnings event study; short interest; player-vs-automated order
flow; anomaly detection; and the SPC baselines and drift bands described
above.

<p align="center">
  <img src="docs/screenshots/correlation-matrix.png" width="560" alt="21×21 correlation matrix of hourly returns, grouped by sector">
  <br>
  <sub>Pairwise correlation of hourly returns, grouped by sector (with an optional data-driven cluster order). Its near-zero values are themselves a finding; see "No factor structure" below.</sub>
</p>

**Offline.** [`analysis/analysis_starter.py`](analysis/analysis_starter.py)
works through all four rungs: summary statistics and distributions;
correlation and whale/wash-trade flagging; naive baselines followed by a
random-forest return forecast that has to beat them; then rule-based risk
flags and a minimum-variance portfolio allocation.
[`analysis/gem_analysis.py`](analysis/gem_analysis.py) covers the gem
market: fair-value drift and reversion, premium volatility, condition
transitions, weekday seasonality, and cross-asset correlation.

**Featured study:**
[Stock economy pattern analysis](docs/analysis/stock-economy-pattern-analysis.md).
It ran on about 7.4M trades and about 1M price observations, using read-only
queries against production. Highlights:

- **It challenged its own premise first.** The assumed rule for trade
  direction (`sign(price_after − price)`) turned out to be *inverted* for
  every automated trader. The near-constant ±0.27% gap is execution
  slippage, not impact. This was proven with economically unambiguous tests
  (a short-open must push the mid down) before any other number was
  computed.
- **A price-impact law.** Mid-price move ≈ 1.0 × (quantity / shares
  outstanding). It is roughly linear, holds across 10 symbols, 3 orders of
  magnitude in price and 10 trader types, and shows no size premium.
- **Where the volatility comes from.** Two near-coin-flip noise traders
  produce 88.8% of gross price impact. That gives random-walk texture with
  little drift, pulled toward a level the game maintains independently of
  the order book.
- **No factor structure.** The average pairwise hourly correlation is
  +0.009, so diversification across names does almost nothing for you.
- **Earnings reactions fade.** Reactions are sharp but mostly gone, or
  partly reversed, within 24h. The report states its sample sizes (n ≈ 20)
  and data caveats up front rather than overselling them.

Open questions and next studies are tracked in
[`docs/analysis/ideas-backlog.md`](docs/analysis/ideas-backlog.md).

---

## Design

The interface is one design system, meant to feel like a precision
instrument, not a dashboard template.
[`docs/frontend-design-notes.md`](docs/frontend-design-notes.md) records
every decision and the incident behind each rule.

- **Three self-hosted typefaces, each with one job:** Archivo for headings,
  IBM Plex Mono for every figure, Manrope for body and navigation.
- **Color that carries information.** A dark base palette, with momentum in
  classic red and green that's derived in one place (`lib/theme.ts`). Each
  market gets its own accent token, and adding a market means adding one
  token and one mode definition.
- **Restraint as a rule.** Glass surfaces are scarce (only a page's focal
  chart gets one). Selection is a quiet wash, never a solid fill. Corners
  follow one squared scale (5, 7, 10, 14, 20px), and hover only ever lifts,
  never scales or rotates.
- **A navigation "vessel".** The market switcher and the active market's
  sub-tab shelf render as one continuous piece of glass. Its `clip-path` is
  built from live measurements of both rows.
- **Charts held to the same rules.** Line and area charts are vendored
  Bklit components on `@visx` and `motion`, with memoization rules written
  down after a render-loop freeze. Candlesticks use `lightweight-charts`,
  themed from the same tokens; stock candles add a "daily box" overlay
  (each day's midnight open with lines 5% either side, where most stocks
  stall).
- **Accessibility as part of the work:** a live region for the hero price, a
  skip link, focus returned after menus close, contrast-checked heatmap
  labels, and 16px mobile inputs so iOS doesn't zoom.

---

## Stack and layout

**Backend:** Python, Flask, APScheduler, SQLite, gunicorn, Caddy (TLS).
**Frontend:** React, TypeScript, Vite, Tailwind, TanStack Query, visx,
lightweight-charts.
**Analysis:** pandas, NumPy, scikit-learn, matplotlib.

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

---

## About this repository

This is a showcase copy of a private, actively deployed codebase, published
to show the engineering, analysis and design work. It isn't packaged for
anyone else to run: upstream hosts and credentials are placeholders, and
the history starts fresh. The test suites do run here, in CI.

A set of private, account-specific automation features has been removed.
The "secret access" tier still exists as an access-control mechanism, but
its pages aren't included.
