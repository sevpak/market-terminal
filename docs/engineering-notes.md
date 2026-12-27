# Operations and data-model notes — full history and rationale

This is the detailed "why" behind how the app is deployed and run. Read this when a task actually
touches deployment, auth, or the data model.

## Backups and disk headroom (2026-11-06)

`VACUUM INTO` (the only snapshot method that completes against the live
scheduler — see `scripts/backup_db.py`) writes an uncompressed copy, so a
backup's peak footprint is ~DB size + gz size. On 2026-10-31 that exceeded
free space on the shared 38 GB root disk, the failed run left its 12.8 GB raw
snapshot behind, and the app was down until 2026-11-06. The script now
prunes first, refuses without `db + gz + 2 GiB` free, and always removes
partials. Full write-up: `docs/incident-report-2026-11-06-disk-full.md`.

Backups don't stay on the VM: the owner pulls them to their Mac on demand
by double-clicking `~/market-terminal-backups/Sync Backups.command` (set up once by
`scripts/install_backup_sync.sh`; deliberately not a scheduled job). It runs
`scripts/pull_backups.sh`, which verifies each copy (`gzip -t` + byte count)
and only then deletes it on the VM. So the VM needs only the transient
`db + gz` headroom while a backup is being made, and the copies live off
the VM. The owner chose this over a paid Hetzner Volume (2026-11-06).
Unpulled backups wait on the VM under the usual 7-day retention and disk
guard (the newest is never pruned), so syncing at least weekly keeps every
backup; syncing less often still always gets the latest.

## Single gunicorn worker

`gunicorn --workers 1 --threads 4`, not multiple workers. The APScheduler
poller lives in-process; multiple worker processes would each run their
own scheduler and double/triple-poll. Threads are fine for serving
concurrent dashboard requests; workers are not. This now has a second,
independent reason beyond the poller: `auth.py`'s in-memory rate limiter
(`_rate_limit_log`) is only safe because there's a single process —
multiple workers would each keep their own copy of that dict, silently
multiplying the effective per-IP login-attempt cap. A third dependent as
of the admin TOTP bypass: `_admin_rate_limit_log` is the same
in-memory-dict pattern, same constraint.

## Two owner-session paths

There are two, independent ways to reach an owner-flagged session — the
game's buy-in login, and a TOTP admin bypass — and the first one can never
work for the owner's own account. The dev app ("Data Analysis") registered
on the game's developer portal is under `owner`'s own game account, and the game's approval UI
explicitly refuses to let a player approve a transfer request that pays
into an account they already control (confirmed via a real screenshot of
that exact block). Registering the dev app under a separate account — the
obvious fix — isn't available: operating two accounts in this game is
against its ToS, and new dev-app key registration is currently suspended
upstream (existing keys still work). So `OWNER_PLAYFAB_ID`-based
recognition via the game's flow is a *permanent* dead end for `owner`
specifically, not a bug to chase — it still works fine for any other
player who isn't the dev-app owner.
the internal design notes documents
the fix: `auth.admin_login()` validates a TOTP code (RFC 6238 — the same
primitive as any authenticator-app 2FA code; the owner uses Apple
Passwords) against a single shared secret (`config.ADMIN_TOTP_SECRET`, set
once via `scripts/generate_admin_totp_secret.py`, a local-only script
never imported by the deployed app) and creates a session directly,
skipping `partner_api` entirely. Sessions created this way store the
sentinel `"__admin__"` in `auth_sessions.playfab_id` (the column is `NOT
NULL` and there's no real game identity for this path) —
`account-menu.tsx` renders that sentinel as "Admin session" rather than a
real player ID. Don't suggest "log in through the game and copy the
playFabId" as the owner's path to signing in — the "Admin sign-in" toggle
in the login modal is the real one. This is a UI convenience gate, same as
the transfer-based login: see the watchlist confidentiality note below on why
neither path is a confidentiality boundary.

## Watchlist owner-gating is not a confidentiality boundary

`/api/watchlist/*`'s owner-gating (`auth.require_owner`) is a UI-scoping
choice, not a confidentiality boundary. Equivalent data remains fully
public via `/api/player/<username>/full`, `/api/token/<ticker>/full`, and
`/api/market/heatmap` — only "which usernames are on the watchlist" is
actually hidden behind the login. A future session reusing
`@auth.require_owner` elsewhere shouldn't assume it protects genuinely
sensitive data unless that's a fresh, explicit decision.

## Table conventions and known exceptions

Every table uses `INSERT OR IGNORE` on a natural key, not auto-increment
IDs. The upstream feeds are rolling windows (~50 items) that overlap
between polls — dedup on `(at, trader, ticker, ...)` is what makes
repeated polling safe rather than accumulating duplicates.

`login_events` and `player_display_names` (added for the owner-only login
log + self-service display-name feature) deliberately break two of this
convention's own stated rules, on purpose. `login_events` uses a plain
`INTEGER PRIMARY KEY AUTOINCREMENT` surrogate key, not a natural-key
`PRIMARY KEY` — two logins by the same player in the same millisecond are
still two distinct events, and a natural key on `(playfab_id,
created_at)` would silently dedupe them. Neither table is in
`EXPORTABLE_TABLES` — that CSV route (`/api/export/<table>.csv`) is open to
any Pro account (it was fully unauthenticated when this was written), and
dumping every logged-in `playfab_id` and self-reported display name to them
would defeat the point of making the login log
owner-only. See
the internal design notes.
for the full design.

## Overview payload gotcha

The overview payload has sections that are easy to silently drop —
`elixTiers` and `liquiditySecurity` were missing from storage for a while
before being caught. If the upstream payload shape changes, check the full
JSON against `db.py`'s `store_overview`, don't assume the original field
list was exhaustive.

## Watchlist API layer

Watchlist (`WATCHED_PLAYERS`/`WATCHED_TOKENS`) uses the free public
per-entity endpoints, not the partner API — no dev keys needed for this
part. The partner-API price sweep is a separate, optional layer on top
(`PARTNER_APP_KEY`/`PARTNER_APP_SECRET`), for tickers beyond what's watched.

## CSV exports

CSV export endpoints (`/api/export/<table>.csv`) exist because the
live-feed endpoints cap at 200 rows — fine for the dashboard, useless for
real analysis over weeks. Any new table added to `db.py` should probably
get added to `EXPORTABLE_TABLES` in `app.py` too.

## player_holdings / player_snapshots dedup

`store_player()` skips re-inserting `player_holdings` rows that are
identical to that player's last stored holdings. A watched player's
portfolio is unchanged on most 30s polls, and `player_holdings` grows by
`(poll count × ticker count)` unlike every other table — this dedup is
keyed on value equality (ticker/balance/price/value), not natural-key
`INSERT OR IGNORE`, since the row set as a whole is what's compared.
`player_snapshots` (balance/portfolio, one row per poll) is deliberately
*not* deduped this way by default — it's cheap regardless of ticker count,
and losing a poll's timestamp there would make gaps in the price history
harder to reason about. `latest_player_holdings()` still returns correct
current state either way (it queries by `MAX(fetched_at)`).

This is still true for the `WATCHED_PLAYERS`-driven `poll_watchlist()` path
(`store_player`'s `dedup_snapshot` parameter defaults to `False` there) but
not unconditionally — `sweep_player_details()` opts into value-equality
dedup of `player_snapshots` too, by calling `store_player(...,
dedup_snapshot=True)`, for the same reason `player_holdings` is already
deduped: most of the full known-player population isn't individually
watched, and storing an identical snapshot every sweep cycle forever would
be wasteful.

## Storage cost vs. poll-cycle time

Watchlist storage cost is small; the real ceiling is poll-cycle time, not
disk. Measured empirically (synthetic rows against the real schema, not
estimated): `player_snapshots` ~142 bytes/row, `token_detail` ~177
bytes/row — both grow unconditionally every poll regardless of whether
anything changed. At the default `POLL_SECONDS=30` that's roughly
150-180MB/year *per watched entity*, so even 100 watched players+tokens for
a year is only ~30GB — well inside a typical Oracle/GCP free-tier disk.
What actually limits watchlist size: `poll_watchlist()` in `poller.py`
fetches every watched player/token *serially*, one HTTP request each,
inside the same `POLL_SECONDS` window. Push watchlist size high enough
(rough rule of thumb: dozens to ~50-100 combined) and the cycle can start
taking longer than the interval itself — APScheduler's default
`max_instances=1` means it just skips/delays the next tick rather than
overlapping or corrupting anything, but the *effective* poll cadence
quietly degrades below what `POLL_SECONDS` claims. If someone's planning
to watch many entities, raising `POLL_SECONDS` is the right lever, not
worrying about storage.

## Two-cadence sweep growth (token_detail and player_snapshots)

`token_detail` growth is no longer purely "per watched entity" — the
market-heatmap branch added `poller.sweep_token_details()`, which writes a
`token_detail` row for *every* known ticker (`db.known_tickers()`,
currently 45+ and growing) on its own `TOKEN_SWEEP_SECONDS` cadence
(default 60s as of 2026-08-02, previously 300s — measured live at 96
known tickers: ~10.8s/cycle, ~18% of the 60s budget, plenty of headroom),
independent of `WATCHED_TOKENS`. So `token_detail` now has two growth
sources at two different cadences: watchlist-scoped rows every
`POLL_SECONDS` (30s) for just `WATCHED_TOKENS`, and full-universe rows
every `TOKEN_SWEEP_SECONDS` (60s) for every known ticker.
`db.market_heatmap()` and `/api/market/heatmap` deliberately read the
full-universe rows; `/api/watchlist/tokens` deliberately scopes back down
to `WATCHED_TOKENS` only (via `db.latest_token_detail(tickers=...)`) so the
dashboard's Watchlist panel doesn't silently start showing every swept
ticker.

`player_snapshots` now has an analogous, but not identical, two-cadence
story: watchlist-scoped rows every `POLL_SECONDS` (30s, via
`poll_watchlist()`, undeduped) for just `WATCHED_PLAYERS`, and
full-universe rows every `PLAYER_SWEEP_SECONDS` (default 300s, via
`sweep_player_details()`) for every known player (`db.known_players()`).
The difference from `token_detail`: the sweep path stores with
`dedup_snapshot=True`, so `player_snapshots` rows from
`sweep_player_details()` are NOT one-per-cycle the way `token_detail` rows
are — a gap in a swept player's timeline means "nothing changed," not "the
sweep missed a cycle."

## Chart-history downsampling and gap smoothing (2026-08-04)

Two related, confirmed-live issues on Token/Player Detail's price/portfolio
charts, both traced by investigating production data directly (SSH into
the VM, querying `data.db` for the specific player reported):

**Downsampling aliased against a filtered entity's rows** — `db.py`'s
`_downsampled()` (used by `_history_with_downsampled_tail()`, which backs
`player_history()`/`token_price_history()`/`top_tokens_history()`) used to
stride by the shared table's raw `rowid` for *every* caller, filtered or
not. That's correct for the unfiltered whole-table callers
(`elix_tiers_history()`/`liquidity_security_history()`/
`chart_points_history()`, still unchanged) but wrong for a filtered
per-entity caller: a watched player's rows land at a near-constant offset
in the *global* rowid stream (`poll_watchlist()` writes one row per
watched player, same order every cycle), so a stride that aliases against
that fixed offset can miss ALL of that player's real rows for an extended
stretch — not sample them unevenly, drop them entirely. Confirmed against
production data for `owner`: 7,636 real rows existed in the exact window
the chart showed as a smooth multi-day climb; the query fix (row-number
the *filtered* subset itself via `ROW_NUMBER() OVER (ORDER BY time_col)`
scoped inside the `WHERE`, instead of striding the shared table's rowid)
dropped the largest gap in the downsampled result from 2.65 days to ~5.5
minutes. Scoped to the filtered subset's own (indexed, comparatively
small) row count, so this doesn't reintroduce the whole-table
window-function slowdown issue #172 originally fixed by switching to
rowid-striding in the first place.

**Real inactivity still reads as a fabricated curve/choppy hover** — even
with the aliasing fix above, a *genuine* gap between two real points (most
commonly: `sweep_player_details()`'s `dedup_snapshot=True` skipping every
poll where the value hasn't changed — see the dedup section above) still
leaves only two data points spanning that whole stretch. `curveMonotoneX`
(the default on every `Area`, see `frontend/src/charts/area.tsx`) then
draws a smooth interpolated curve between them regardless of how far apart
in time they are, which reads as a fabricated trend, and hovering across
that stretch has nothing to snap to in between. Fixed on the frontend,
not by changing the curve: `frontend/src/lib/timeframe.ts`'s
`densifyFlatGaps()` inserts synthetic points holding the earlier point's
exact value at regular intervals across any real gap over 15 minutes —
not a guess, since the dedup semantics above mean a surviving gap
*is* the value being genuinely constant that whole time. Applied inside
`PriceGlowChart` right after `filterByTimeframe`, so it only touches the
already-small visible-window slice, and caps synthetic points per gap so
a pathological (weeks-long) gap can't blow up point count. Same-value
points also incidentally keep `curveMonotoneX` rendering flat there
instead of curving, without needing a separate curve-type change.

## gem_price_history is not backfill-only, unlike stock_price_history (2026-08-13)

PR #322 (`gem_index_history()`, mirroring `stock_index_history()`'s
backfill-bucket + ongoing-rows pattern) initially double-counted recent
data: it scanned all of `gem_price_history` with no time bound and summed
those buckets alongside `gem_prices`-derived ongoing rows. The stock
precedent is safe to copy verbatim only because `stock_price_history` is
written exclusively by the one-time backfill script — `sweep_stock_prices()`
never touches it. `gem_price_history` is different: `sweep_gem_prices()`
(`gem_poller.py`) writes every live sweep into *both* `gem_prices` and
`gem_price_history`, so any bucket-scan reconstruction over the full table
also picks up rows already covered by the `gem_prices`-sourced ongoing
series. Fixed by cutting the backfill scan off at the earliest `gem_prices`
timestamp. **When copying a backfill/reconstruction pattern from one table
to a same-shaped table, check whether the target table is written by more
than one code path before assuming the source table's invariants
(backfill-only, single-writer, etc.) still hold.**

## token_creation_events

New-coin creation events (`token_creation_events`) piggyback on the same
sweep loop, on purpose — no separate migration or job.
`poller.sweep_token_details()` already fetches every known ticker's detail
payload (including upstream's own `createdAt` timestamp) every
`TOKEN_SWEEP_SECONDS`. Right after storing `token_detail`, it also calls
`db.record_token_creation_if_new(ticker, created_at, fetched_at)`, an
`INSERT OR IGNORE` keyed on `ticker` alone. This single mechanism both
backfills every already-known ticker the first time it runs post-deploy
and keeps catching genuinely new tickers going forward, since a ticker only
starts getting swept once it's already in `known_tickers()`. The call is
skipped entirely when upstream's payload has no `createdAt` for that
ticker, rather than recording a `NULL` — `INSERT OR IGNORE` can never
overwrite a bad value later, so a skipped call is what lets a *later* sweep
still succeed once upstream reports a real timestamp. Surfaced via
`/api/feed/creations` and folded into `/api/feed`'s existing dex/elix UNION
(as a `kind: 'creation'` row with no `trader`/`side` — a `trader=` filter
on that endpoint always excludes these rows, by design, not as an
oversight).

## Display name single entry point

`auth.set_display_name()` is the single entry point for claiming or
changing a display name — there is no second, bypassing code path. It owns
validation, the 7-day cooldown cutoff computation, and translating
`db.claim_display_name()`'s four outcomes into the right exception for
`app.py` to map to an HTTP status. If a future feature needs to set a
display name (e.g. an admin tool), route it through this function rather
than calling `db.claim_display_name()` directly.

## Stock trade feed: players vs. AI is an exact signal, not a heuristic

Issue #227 asked for a players-vs-AI filter on the stock trade feed, on the
assumption it might need a trade-frequency heuristic to tell them apart.
Checked directly against live data instead: `stock_trade_feed.trader_type`
already distinguishes them exactly. Every AI trading persona's
`trader_type` (`noise`, `dayTrader`, `meanReversion`, `fundamentalist`,
`market_maker`, `apexCapital`, etc.) maps to exactly one fixed
`trader_name` — confirmed via `SELECT trader_type, COUNT(DISTINCT
trader_name) ...` — while `trader_type IN ('player', 'short_open',
'short_close')` each map to many distinct real usernames (a player's own
buys/sells, and their short opens/closes specifically). `db.py`'s
`PLAYER_TRADER_TYPES` constant is that exact set; `stock_trade_feed_page()`
takes an optional `trader_class` ("player"/"ai") that filters on it, and
`GET /api/admin/stocks/trades` exposes it as `traderClass`. Don't add a
frequency-based classifier here — this signal already exists and is exact.

## Pro tier

Pro is the first paid split. A free logged-in account keeps all of
Obsidian with full history; Pro adds the Stocks mode, the Gems mode, and the
`/api/export/*.csv` routes. Owner and admins (including delegated admins) are
always treated as Pro.

**Why ELIX, not Stripe.** This is a single-VM, single-writer, SQLite app with
no external-facing async infrastructure. Real-money billing would mean a
Stripe account, a webhook receiver, signature verification, retry/replay
handling, and reconciliation state — a whole subsystem for a personal tool.
The in-game partner API already does exactly one thing we need: request a
fixed transfer and poll it to settlement. The login buy-in already uses that
mechanism, so Pro checkout is a second instance of a proven, sanctioned flow
(`partner_api.create_transfer_request`), not new surface area. The only
difference from the login buy-in is that Pro payment is **kept** — there is no
refund path.

**Why an expiry timestamp, not recurring billing.** Recurring charge implies
dunning, retry schedules, card-on-file, and a cron that can fail silently and
lock people out. An `expires_at` on a `pro_subscriptions` row needs none of
that: access is `now < expires_at`, and the user buys more time whenever they
want it. `config.PRO_PLANS` maps `day`/`week`/`month` to `(amount_elix,
days)`; it is a plain constant (editing it needs a redeploy), not an env var.

**Stacking.** Buying while already subscribed extends rather than replaces:

```
new_expires_at = max(now, current_expires_at or now) + timedelta(days=plan_days)
```

So a purchase from an expired or missing row starts from `now`; a purchase
from a still-active row adds onto the existing future date. Owner
add/remove-time adjustments (`/api/admin/users/<id>/pro/adjust`) use the same
`extend`/`reduce` functions; reducing past `now` deletes the row (revoke).
Owner-granted time produces a `pro_subscriptions` row with no matching
`pro_purchases` row, which is fine — a subscription is just an expiry
regardless of origin.

**Rollout impact.** The moment this ships, every logged-in account that is
**not paying, not an admin, and holds no legacy `stock_access_grants` /
`gem_access_grants` row** loses Stocks, Gems, and CSV export. That is the
intent, not a regression. Existing stock/gem grant holders keep access to
that mode as comps (`has_stock_access` / `has_gem_access` are
`has_pro OR the legacy per-mode grant`). Owner and admins are unaffected.
There is no data migration; the three new tables start empty.

## Auth session TTL (issue #229) — confirmed 30 days, not permanent

Investigated whether logins effectively never expire (a security question,
not a reported bug). They don't: `auth.SESSION_TTL_SECONDS` is a fixed 30
days, used identically for both the game's buy-in login and the admin TOTP
bypass. The session cookie's `max_age` matches it, but expiry isn't just
client-side — `auth.current_session()` checks the DB row's `expires_at` on
every authenticated request and rejects it if past. Expired rows are
actively deleted hourly by `auth.prune_old_records` (scheduled in
`app.py`), which calls `db.prune_expired_sessions()`. There's no sliding-
window renewal anywhere — a session's `expires_at` is fixed at creation and
never extended by later activity, so it can't silently live forever through
continued use either. If this ever needs to change, adjust
`SESSION_TTL_SECONDS` directly; there's no separate bug to chase.

## Payment ledger (2026-09-09)

`payment_transactions` is a permanent, append-only audit log of every real-value
transfer the app moves through the game's partner API: the login buy-in/refund
and Pro purchases today, and any future partner-API money flow
automatically, since everything routes through one seam.

**Why a `payments.py` seam instead of instrumenting `partner_api.py`
directly.** `partner_api.py` is a thin, stateless HTTP client, and the partner-API rules already say not to expand the partner API into a general-purpose payment
integration. Writing to the ledger from inside it would couple that pure
transport to `db.py`'s schema. `payments.py` is the same one-file-one-concern
shape the codebase already uses (`playfab_auth.py`, `token_owner.py`,
`stats.py`): it owns "move money + record it," and keeps `partner_api.py`
untouched. The risk this doesn't fully close on its own — a future call site
bypassing `payments.py` and hitting `partner_api` directly, silently skipping
the ledger — is contained by making `payments.py` the sole importer of
`partner_api` (`app.py` calls `payments.configured()`, not
`partner_api.configured()`); this is a one-line `grep` to verify by hand, and
`tests/test_payments.py` encodes it as an assertion so a regression fails CI
rather than going unnoticed.

**One row per attempt, not net-zero by row sum.** A successful login writes
one `in` row (`login_buyin`) plus one `out` row per refund attempt
(`login_refund` — `pay_out` is called once inline and again on each retry, so
a retried refund is two or more rows sharing one `external_ref`). Summing all
rows' `amount` therefore does not net to zero even when a login fully
succeeds and refunds. The correct net position, if ever surfaced, is:

```sql
SUM(amount) WHERE direction = 'in'  AND status = 'confirmed'
  minus
SUM(amount) WHERE direction = 'out' AND status = 'paid'
```

**Why a `None` payout is recorded `error`, not `failed`.**
`partner_api.create_payout` returns `None` on *any* exception, including a
read timeout that fires after the game already processed the payout on its side.
The app cannot truthfully claim the money didn't move in that case, so
`payments.pay_out` records `status='error'` — "no success response, outcome
indeterminate" — never `'failed'`. The `out` status domain is therefore only
`paid | error`. `retry_pending_refunds` will produce a later `'paid'` row if
the retried transfer succeeds; a stray `'error'` row does not imply the
original transfer is recoverable or lost, just unconfirmed.

**The settle-time `purpose='unknown'` recovery row.**
`db.settle_payment_transaction` normally does a guarded
`UPDATE ... WHERE transfer_request_id = ? AND status = 'created'`. If that update
matches zero rows — the create-time insert was itself lost to a swallowed
ledger-write failure, or the row never existed for some other reason — a
poll reporting a terminal status would otherwise vanish with nothing to show
for it. Instead, `settle_payment_transaction` falls back to inserting a
`purpose='unknown'` row carrying whatever the poll reported (amount `0`,
since the original amount is unknown), so a confirmed payment is never
invisible in the ledger even when the create-time write failed. The owner
reconciles a `purpose='unknown'` row against `login_requests` /
`pro_purchases` by `transfer_request_id`.

**The login backfill is deliberately partial, and safely re-run.**
`_backfill_payment_transactions` seeds the ledger from `login_requests` and
`pro_purchases` so it isn't blank on first deploy. `pro_purchases` is never
pruned, so that side is complete. `login_requests` is pruned at 30 days, so
the backfilled login-buy-in/refund history only ever covers whatever
`login_requests` still holds at the moment `init_db()` runs — this is
expected, not a bug to chase. Every `INSERT ... SELECT` in the backfill
carries its own `WHERE NOT EXISTS` against `payment_transactions`, so re-running
it on every boot is a no-op once a row exists, and a process killed
mid-backfill self-heals on the next boot (the remaining `WHERE NOT EXISTS`
rows just get inserted next time) — no emptiness flag or transaction
atomicity is relied on for correctness.

**Live-DB safety.** The schema change is additive only (`CREATE TABLE IF NOT
EXISTS` / `CREATE INDEX IF NOT EXISTS`, including the partial unique index on
`in` rows) — no `ALTER`, no existing table touched. The backfill is read-only
against `login_requests`/`pro_purchases` and only ever inserts into the new
table. It runs inside `init_db()`, before the scheduler and pollers start,
under `--workers 1` — so there is no concurrent writer while it runs. The
VM's `data.db` is excluded from deploy sync, same as every other table, so
shipping this feature cannot overwrite live data; it just adds the table on
the next service restart.

## Rename integrity (2026-11-27)

Plan: the internal design notes. Builds on the
player-id work above ("Market tracking"). Goals: every rename suggestion says
in plain words how we know, the owner can repair alias groups, and a reused old
name stops leaking a stranger's rows into the original player's history.

**Evidence rules (owner's rulings).**

- Evidence is player IDs only. A sighting counts only when the id and the name
  come from the same record: `sellerId`/`sellerName`, `authorId`/`authorName`,
  `playFabId`/`displayName`, and `id`/`name` on a lounge-search result
  (`db.PLAYER_ID_SOURCES`: `gems_listings`, `hall_of_tape`, `lounge_search`,
  `media_feed`). Pairing an id with another field's name is excluded: a jewelry
  seller's id with the piece's `designedByName` produced a false conclusion.
- Overlapping activity under two names is never evidence of two accounts:
  sophie traded under three names, interleaved, with one id.
- Renames are always owner-approved; jobs only write `id_verdict`,
  `id_evidence`, `id_checked_at` and `proposed_valid_until`. Cut-overs are only
  proposed (the time is the canonical name's first snapshot, else its first id
  sighting, and only for `different_accounts`), never auto-applied or cleared.
- Upstream rewrites past trades to the newest name, and a player can switch
  back (sophie -> another name -> sophie -> another, one id). After A -> B at
  time T, rows still stored under A after T belong to whoever holds A then.
  Hence a flat group (see Set current name) and the cut-over.
- `owner` (`db.OWNER_GAME_NAME`, casefold) is the owner's own account. Search
  excludes it, so it is never searched (it would always read `not_found`), and
  an `unknown` verdict on a link involving it says so; passive ids still win.

**Verdicts** (`db.link_id_evidence`, first rule wins; sentences never contain
an id; `refresh_link_evidence` recomputes them, on record, after every lookup,
and daily at boot+6 min). `canon_id` = the canonical name's `found` lookup id,
else its sole sighted id.

| Condition | Verdict |
|---|---|
| no usable `canon_id` (none, or several ids with no lookup) | unknown |
| `canon_id` also seen as the old name, old name now `found` with another id | different_accounts ("Name reused", proposes a cut-over) |
| `canon_id` also seen as the old name otherwise | same_account |
| old name has ids, none shared (both `found` today, or not) | different_accounts |
| old name `crowded` / `not_found` / never seen, no old ids | unknown |

`ambiguous`/`unsearchable`/`deferred` lookups behave like no lookup.

**Cut-over semantics** (`player_identity_links.valid_until`, owner-set via
`POST /api/admin/player-renames/cutover`, only on an approved, non-`same_account`
link; `null` clears it).

- Rows under the old name before `valid_until` merge into the canonical player.
  The old name's new holder sees only rows from `valid_until` on (decision: the
  stranger never gets the original's past).
- An inbound link into a cut-over name (X -> cut-over name) gets only the rows
  after the cut-over, not the old holder's earlier rows.
- Stars on the old name move to the canonical name on the **first**
  application only (a re-set keeps the new holder's stars); a user who already
  starred the canonical name just loses the duplicate.
- Clearing re-points inbound links that hopped over the cut-over name back at
  the canonical, as approval does.
- `valid_until` is `YYYY-MM-DDTHH:MM:SS` UTC (19 chars). Every stored row time
  starts with that same prefix, so string `<` / `>=` is correct across the
  `Z`, `+00:00` and fractional forms; a row stamped in the cut-over second
  counts as after it.
- `canonical_username()` and `known_players()` ignore cut-over links (the old
  name is its own player). Rejected links can be re-approved.

**Alias callers.** Every query that merges an alias set builds its WHERE from
`db.alias_set()` + `db.alias_where(a, col, time_col)` (one connection; each term
is a NOCASE equality, so the trader indexes still serve it). `resolve_alias_set`
is display only (`past_usernames` in `app.py`). A tripwire test
(`test_alias_callers_tripwire`, `tests/test_alias_query_merge.py`) fails if a caller reintroduces
`trader IN (resolve_alias_set(...))`; `test_cutover_splits_every_caller` checks
the split on every caller.

**Group actions** (owner-only, `POST /api/admin/player-renames/group/{current,add}`,
body `{group, name}`, errors 409 `RenameGroupError` codes).

- **Set current name:** makes a member, or a new name that shares a player id
  with the group, the canonical; the old canonical becomes an approved old name
  and all members re-point, so the group stays flat (switch-back chains too).
  Cut-over members keep their `valid_until` and cannot be made current.
- **Add a name:** adds an old name to the group. Both require a **shared id**
  (some PlayFab id seen under both names, `_shares_id`; not the link verdict,
  which reads `different_accounts` for a reused name even with a shared id) and
  refuse a name already in another group, and Add refuses a group whose name is
  a cut-over old name (`in_another_group`; its ids predate the cut-over).
  Re-approving a link whose hop would loop back to its own old name is refused
  (409 `would_link_to_itself`). Pending/rejected links on the name
  are dropped in the same transaction.

**Lounge lookup job** (`market_poller.sweep_player_lookups`, owner's account).

- `GET /messages/search?q=` returns <=20 players (`id`, `name`, `reputation`),
  case-insensitive substring, unordered, min 2 chars (1 char is a 400), never
  the owner. A name is `found` only on exactly one id whose returned name
  equals the searched name (casefold); two ids is `ambiguous`; 20 results with
  no exact match is `crowded` (never evidence); otherwise `not_found`. Every
  returned pair is kept as a `lounge_search` sighting.
- One name per run, every 450 s (8/h, 192/day), paused until
  `ledger_backfill_state.done`. Names are stripped, so `player_lookup_state` is
  keyed on the same string the lookup checks. 674 explorer names (198 active)
  clear in about 3.5 days; afterwards re-checks and new names are far below 192/day.
- Order: names on a pending link with no lookup; never-looked-up and active in
  the last 14 days; the rest, newest snapshot first (both from a once-a-day
  cached scan of the large tables); due re-checks; both names of every approved
  link unchecked for 7 days (the **weekly re-check**, which only refreshes
  evidence, so an approved link whose old name was since reused gets flagged
  `different_accounts`; it never changes a link).
- Statuses and re-check delay: `found` 30 d, `not_found` 7 d, `crowded` 30 d,
  `ambiguous` 7 d, `unsearchable` 90 d (a 400), `deferred` 1 d.
- A bad payload (not `{"players": [...]}`) or 5xx stores nothing (never
  `not_found`) and the job backs off. A 400 marks that name `unsearchable` and
  the next run moves on; after 3 consecutive 400s that name is `deferred` a day
  (so one bad name cannot pin the job) and the job backs off, because a run of
  refusals across names means upstream changed. The counter is in memory. No
  searched name or id is logged.

**Other sources.** `sweep_media_feed_ids` reads `/media/feed` hourly (page 1) for
`authorId`/`authorName`, stamped at `publishedAt`, plus a one-off in-memory walk
back (<=2 pages per run, about 11 pages, capped at page 50); a restart re-walks it.

**Reputation.** `player_ids.reputation` holds the latest value seen with a
pair (lounge search and hall of tape carry one); `player_reputation`
`(playfab_id, date)` keeps one reading per UTC day, last write wins.

**Call budget** (authed gross/day; adds to the Market tracking table):

| Job | Cadence | Calls/day |
|---|---|---|
| existing #620 jobs (pawn rate, commission pool, pawn sales head, hall of tape, token directory) | as above | 648-744 |
| ledger backfill (one-off, about a day) | 600 s x 2 | <=288 |
| `sweep_player_lookups` | 450 s x 1 name, after the backfill | 192 (0 during it) |
| `sweep_media_feed_ids` | 3600 s x 1 page | 24 (+ about 11 one-off) |
| **Total** | | steady 864-960; during the backfill 960-1,056 |

**Tables and export.** `player_lookup_state` (`name` NOCASE PK, index on
`next_check`; about 700 rows, one row per name) and `player_reputation`
(`(playfab_id, date)`; about one row per seen id per day, well under 1 MB/day)
keep forever (revisit at one year). Both are in `OWNER_ONLY_EXPORT_TABLES` and
in neither `EXPORTABLE_TABLES` nor any other bucket. `player_identity_links`
gained `id_verdict`, `id_evidence`, `id_checked_at`, `valid_until`,
`proposed_valid_until` (PRAGMA-guarded migration before the payment-ledger backfill).

**Known limits.**

- `player_identity_links.old_username` is the primary key, so a reused name that
  already has a cut-over link cannot get a second link: its new holder's own
  later rename can't be recorded, and `detect_rename_candidates` skips linked names.
- Stars moved by a cut-over are not moved back when it is cleared.
- `owner` can't be searched; links involving it show `unknown` with that reason
  unless a passive source shows the id.
- NOCASE is ASCII-only, so `player_lookup_state` keys non-ASCII case variants
  separately. The 2-character minimum is counted in code points here but maybe
  UTF-16 units upstream (a 400 just marks the name `unsearchable`).
- Tier 1/2 candidates come from a once-a-day cache: a name first seen today
  waits for the next rebuild.
