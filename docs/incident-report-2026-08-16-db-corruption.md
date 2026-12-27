# Incident report — data.db corruption, recovery, and downstream bugs

**Date:** 2026-08-15 23:53 UTC (corruption) through 2026-08-16 23:55 UTC (audit
closed). **Severity:** high — full loss of live `data.db`, multi-hour recovery,
five distinct downstream bugs surfaced by the recovered data. **Status:**
resolved. All fixes deployed and verified live.

This is the retrospective synthesis. The blow-by-blow operational trail
(exact commands, intermediate file states, row-count tables) lived in a
runbook written *during* the incident; this one is the finished narrative
written *after*.

## Summary

Something (root cause never conclusively identified — see below) deleted or
truncated files on the VM while `data.db` was open in WAL mode, corrupting it
at the SQLite b-tree level. The service ran on a brand-new empty database for
~23 hours while the corrupt file was recovered via `sqlite3-recover`, merged
back into live data, and reconciled against a `lost_and_found` table for rows
`.recover` couldn't confidently reassign. The recovery itself surfaced five
unrelated bugs — one pre-existing (a frozen response cache), and four new
ones seeded by imperfections in `.recover`'s reconstruction or by data
patterns the recovered history exposed for the first time. All were found,
fixed, tested, and deployed same-day. A follow-up high-effort audit found and
cleaned one more dormant corruption batch and preventively hardened five more
call sites against the same bug class. No data-integrity issues remain open.

## Timeline (UTC, 2026-08-15/16)

| Time | Event |
|---|---|
| 23:53 (Aug 15) | `data.db` corrupted while live (WAL mode) — cause unconfirmed |
| 00:16–00:38 (Aug 16) | Service restarted on a fresh empty-schema `data.db`; corrupt file preserved |
| 00:16–03:45 | First `sqlite3-recover` run against a checksummed snapshot of the corrupt file |
| ~04:00 (approx) | `recovery-sol-20260816/` (the recovery output directory) deleted by a routine deploy's `rsync --delete` — not excluded from the deploy sync list |
| 04:25–06:56 | Recovery re-run from scratch after the deletion was discovered |
| 18:51–19:52 | `PRAGMA integrity_check` on the reconstructed file (~1 hour) — passed clean |
| 19:36–21:04 | Main merge: 19 tables, `INSERT OR IGNORE`, ~5.2M rows restored into live `data.db`; VM disk hit 100% mid-verification, recovered by freeing a verified duplicate file and checkpointing the WAL |
| 21:04 | Service restarted on merged data; **41 corrupted `token_detail` rows** found and deleted (Bug 1a) |
| 21:36 | Deploy-exclude fix shipped so the recovery directory can never be deleted by a deploy again |
| 21:58–22:12 | `lost_and_found` reconciliation for `top_tokens`, `stock_poll_runs`, `stock_prices` (~647K more rows); service restarted again |
| ~22:00–23:00 | User reports Market Heatmap Liquidity tab broken, Movers tab "a little broken" — investigation begins |
| 22:36–23:07 | Three bugs found and fixed: frozen `_TTLCache` (Bug 2), `stats.pct_change` dust-baseline bug (Bug 3), stock correlation listwise-vs-pairwise-complete bug (Bug 4) |
| 23:22–23:55 | High-effort data-integrity audit: second `token_detail` corruption batch found (**162 rows**, Bug 1b) and cleaned up; five more division sites preventively hardened; full sweep of all 18 other tables, auth tables, referential integrity, and time-continuity confirmed clean |

## Root cause: the corruption itself

**Not conclusively determined.** The original runbook attributes it to "files were deleted/truncated on the VM in a
way that corrupted the live `data.db` while it was open (WAL-mode)," but the
VM's `~/.bash_history` didn't show the actual destructive commands — they
were likely run through a path that doesn't log to bash history (a script, for example). This remains the single biggest unresolved question from the
incident (see Prevention, below).

What forensics **did** establish about the corruption's shape:
- The corrupt file's header declared `page_count = 517506`, but the file was
  physically `517648` pages long — 142 extra pages the header didn't know
  about. All of `quick_check`'s "invalid page number" errors fell in that
  boundary zone. This is the signature of a torn/interrupted write: pages got
  physically written, but the page-count field never got updated to match.
- Sampling those boundary pages directly showed most still held intact
  row/index data; a few were fully zeroed (genuinely lost).
- `quick_check` also reported "2nd reference to page N" collisions,
  concentrated in `idx_stock_trade_feed_trader_name` — pointer corruption
  within one index tree, not cross-table overwrites.
- Worst-hit tables by page-reference count: `token_detail` (table + 2
  indexes), `stock_trade_feed` (table + 3 of 4 indexes), `player_holdings`,
  `token_prices`.

## Recovery

Full procedural detail is in the incident runbook. Summary of what
happened and what it cost:

- `sqlite3-recover` (SQLite's built-in `.recover` reconstruction tool) ran
  twice against a checksum-verified snapshot of the corrupt file — the first
  run's output was accidentally destroyed (see Bug 0, below) and had to be
  redone. Both runs independently produced near-identical row counts, which
  is strong evidence the recovery itself was deterministic and complete, not
  a source of data loss on its own.
- 19 tables were merged into live `data.db` via `INSERT OR IGNORE` on natural
  keys — safe against double-counting the ~23 hours of fresh data the empty
  post-incident database had already collected. ~5.2M rows restored.
- Three more tables (`top_tokens`, `stock_poll_runs`, `stock_prices`) had
  almost nothing land in their *named* tables — `.recover` couldn't
  confidently reassign those rows, so they went into a generic
  `lost_and_found` table instead (keyed by the b-tree root page they were
  recovered from). Reconstructing and merging those added another ~647K rows,
  closing what looked at first like a real Aug 6–15 stock-data gap.
- Every merge step ran with the service stopped, a fresh backup taken first,
  and a `PRAGMA integrity_check`/`quick_check` pass after.

### Bug 0 — recovery output deleted by a routine deploy

**What happened:** `recovery-sol-20260816/` (2.49GB of recovery output,
including the 10.6M-row `lost_and_found` table) was silently deleted partway
through the recovery, forcing a full 3+ hour re-run.

**Why:** `.github/workflows/deploy.yml` runs `rsync -avz --delete` on every
push to `main`, with an exclude list that covered `data.*` but not the
recovery working directory. A routine push (unrelated to the incident)
triggered a deploy mid-recovery, and `--delete` removed anything not present
in the source repo and not on the exclude list — including the recovery
output, which obviously isn't checked into git.

**Fix:** added `--exclude 'recovery-sol-*'` to the deploy rsync
(`da543f6`). Verified live: a deploy that ran immediately after the fix left
the (by-then-recreated) recovery directory untouched.

## Downstream bugs found during recovery and the follow-up audit

Five distinct bugs surfaced once the recovered data was live. Four were
*caused or exposed* by imperfections in the recovery; one (Bug 2) was
pre-existing and unrelated, just uncovered by the same investigation.

### Bug 1 — corrupted `token_detail` rows from `.recover` misassignment (two batches)

**What happened:** `.recover`'s best-effort reconstruction occasionally
assigned rows to the *wrong* named table, or reconstructed a row only
partially. Two distinct patterns were found:

- **Batch 1 (41 rows, found first):** rows shaped like `player_holdings`
  (username, ticker, token name, balance) landed directly in `token_detail`'s
  columns — e.g. a row with `ticker='kingofclions'` (a player name),
  `price='PUMP'` (a ticker string), `pool_elix='Pump Fun'` (a token name).
  Five of these were the *latest* snapshot for their (bogus) fake ticker.
- **Batch 2 (162 rows, found during the follow-up audit):** partially
  reconstructed rows where a status string ("live") landed in the numeric
  `burned` column and every column after it was `NULL`. All 162 were confined
  to one boundary-era timestamp (`2026-08-16T00:04:47`) and had already
  self-healed via continuous repolling by the time they were found — dormant,
  not live-impacting, but still corrupted debris.

**Impact:** the frontend Market Heatmap sizes tiles by `liquidity_elix` via
`Math.sqrt()`. A non-numeric value there is `NaN` in JavaScript, and one
`NaN` poisons the entire treemap's area calculation — the Liquidity tab
rendered as a single blown-out, tile-less glow.

**Fix:** both batches deleted via a `typeof()`-based `DELETE`, checking every
numeric column in the table (the first fix only checked the two columns the
frontend bug needed — `price`/`pool_elix` — which is why the second batch,
corrupted in *other* columns, wasn't caught until the full audit).

**Why the two-batch miss matters for prevention:** the first fix was scoped
to "the columns causing the symptom," not "every numeric column in the
table." That's the natural instinct when chasing a specific bug report, but
it left a blind spot. The full audit's schema-driven sweep (introspect every
table's declared REAL/INTEGER columns, check all of them) is the version of
this check that should be trusted going forward.

### Bug 2 — `_TTLCache.get()` never recomputed past its first call

**What happened:** unrelated to the corruption. A commit the day before
(`c6c14adf`/`bebe71c`, "Stop eager market heatmap refreshes") intended a
stale-while-revalidate cache: serve the last value while a background
refresh is in progress. The implementation checked "do we have any data at
all," not "is a refresh actually in progress" — so once the cache computed
once at boot, it never recomputed again, for any reason, ever. The market
heatmap froze at whatever `market_heatmap()` returned at the first request
after each restart.

**Why it went unnoticed for a day:** nothing else exercises `_heatmap_cache`
frequently enough to fail loudly — a frozen-but-plausible-looking heatmap
doesn't look broken at a glance. It became visible today only because the
frozen snapshot happened to be the one containing Bug 1's corrupted rows,
and deleting those rows from the database had no visible effect until the
cache bug was also fixed.

**Fix:** the stale-serve check now gates on whether the cache's lock is
*actually held* by a concurrent refresh, not merely on "any data exists."
Added a regression test using a real thread holding the lock, since a
single-threaded test can't distinguish "correctly serving stale data during
a real refresh" from "never refreshing at all" — which is exactly how the
original bug shipped with a passing test suite.

### Bug 3 — `stats.pct_change` dust-close-to-zero baseline

**What happened:** `stats.pct_change` already guarded against an *exact*
zero baseline (`not values[0]`), reasoning that division by zero has no sane
percentage. A baseline that's merely dust-close to zero — `2.4e-14`, not
`0` — is nonzero and passes that guard, producing a technically finite but
astronomically large percentage. The token `SLIME` briefly traded at
`2.4e-14` ELIX around Aug 4–8; comparing that to its current price of ~37
produced `+153199559874462784.0%`. In Movers mode, tile size is
`abs(pct_change)`, so that one value swallowed the entire heatmap's area —
same failure shape as Bug 1, different mechanism (real degenerate price
data, not corruption).

**Fix:** added `DUST_PRICE_FLOOR = 1e-9` (three orders of magnitude below
the smallest real economic unit in this game, the `0.0001` ELIX partner-API
buy-in) and treat any baseline under that floor the same as an exact zero.
**Extended preventively** to five more hand-rolled price-ratio calculations
in `db.py` that had the same exact-zero-only guard (gem returns, gem
correlation, stock volatility regime, stock trend classification) — none
currently triggered by live data (gem and stock prices checked, nothing near
dust level), but the same failure mode was structurally present.

### Bug 4 — stock correlation used listwise- instead of pairwise-complete alignment

**What happened:** `stock_returns_correlation()` required *all 21* tracked
stock symbols to have a price in the same hour before counting that hour for
*any* pairwise correlation — even though a `GEMX`/`SAFR` correlation has no
logical dependency on whether some unrelated symbol has data that hour. This
is the standard "listwise-complete vs. pairwise-complete" distinction in
statistics; the code did the wrong one. It went unnoticed while tracked
history was short and dense (continuous sweep polling kept every symbol in
sync, so the two approaches rarely differed). The recovery restored ~5.5
months of `stock_price_history` backfill that isn't time-synced across
symbols, which collapsed the shared (listwise) bucket set to ~10% of hours —
even for symbol pairs that were, on their own, 100% aligned with each other.

**Fix:** rewrote to compute each pair's own bucket intersection
independently, gate readiness per-pair rather than for the whole matrix, and
mirror each unordered pair into both symmetric matrix cells instead of
computing (a,b) and (b,a) separately (which had also been silently
double-counting the gap-tracking metadata).

**Verification note:** after the fix, the specific pair the user flagged
(`GEMX`/`SAFR`) barely changed in value (0.12 → 0.11) — the fix is correct,
but empirically that pair's alignment gaps happened to coincide with the
dataset-wide pattern rather than being symbol-specific. Two independent
cross-checks (the full 180-day window and a recent-10-day dense-data-only
window) landed in the same weak-correlation range, which is evidence the
current numbers are trustworthy, not an artifact.

## Data-integrity audit (2026-08-16, ~23:20–23:55)

A full high-effort pass was run after the four bugs above were fixed, to
check for anything the incident-driven investigation might have missed. It
found Bug 1's second batch (above) and confirmed everything else clean:

- **Type-confusion sweep** (schema-driven: every declared REAL/INTEGER
  column, all 19 merged tables): only `token_detail` affected, both batches
  now cleaned, verified `0` remaining.
- **Auth/access tables**: untouched by any merge (as intended — Step 4 of
  the recovery runbook deliberately excluded them), internally consistent,
  no stale sessions or duplicate grants.
- **Referential integrity**: no orphaned `player_holdings` (every username
  has a `player_snapshots` row); every `top_tokens` ticker resolves in
  `token_detail` (the reverse asymmetry — many `token_detail` tickers with
  no `top_tokens` entry — is expected, since the two tables are populated by
  different, non-overlapping sweep scopes).
- **Time continuity**: every table's date range checked sane; `snapshots`
  shows a gap-free ~2,880/day distribution matching the 30-second poll
  interval exactly, with only the incident day and today's maintenance
  windows dipping as expected — no hidden data loss anywhere.
- **Live endpoints**: all public API routes and both heatmap functions
  confirmed healthy post-cleanup, zero bad tiles.

One operational lesson from the audit itself: several of its own queries
(full scans over the now much-larger `token_detail`/`stock_trade_feed`
tables) were heavy enough to visibly slow the live app, and the VM's limited
RAM (955Mi total) meant a stuck query could contend with the service for
several minutes. Mid-audit, work was deliberately paused to let the live
service recover responsiveness before continuing — worth remembering next
time a similar audit is run against this VM's resource ceiling.

## Prevention and follow-ups

**Done:**
- Deploy rsync now excludes `recovery-sol-*`, so any future incident's
  recovery working directory can't be deleted by a routine deploy again.
- `_TTLCache`'s stale-while-revalidate logic now has a regression test that
  actually exercises concurrent refresh via a real thread, not just a
  same-thread staleness check that can't distinguish "correctly stale" from
  "never refreshes."
- `stats.pct_change` and six other price-ratio call sites now guard against
  dust-close-to-zero baselines, not just exact zero.
- Stock correlation uses statistically correct pairwise-complete alignment.
- A schema-driven type-confusion sweep script (ad hoc today, not yet
  productized) proved effective at finding corruption that symptom-driven
  fixes missed — worth keeping as a reusable health-check pattern.

**Still open / recommended, not yet done:**
- **Root cause of the original corruption is still unknown.** The VM's
  `~/.bash_history` didn't capture whatever deleted/truncated files under a
  live WAL-mode SQLite handle. Without knowing the mechanism, there's no
  guarantee this doesn't recur. Worth a dedicated investigation into what
  ran on the VM around 2026-08-15 23:53 UTC outside of bash history (a
  script, a different tool's execution path).
- **No automated backups exist.** The only reason this incident was
  recoverable at all was that the corrupt file happened to still be
  physically intact enough for `.recover` to reconstruct. A periodic
  (daily?) `data.db` snapshot to somewhere off the single VM would make the
  next incident, whatever its cause, a restore instead of a multi-hour
  forensic recovery.
- **Disk headroom is still tight** (~1.3GB free as of this report). The
  incident itself caused two separate disk-full scares (once during the
  original `integrity_check`, once during the reconciliation merge). The VM
  is small (19GB total, 955Mi RAM); either grow it or set up proactive
  monitoring/alerting on disk usage so a slow leak doesn't become another
  mid-operation emergency.
- **~50 ambiguous `lost_and_found` buckets remain unreconciled** — rows
  `.recover` extracted but couldn't confidently assign to a single table
  (root-page collisions from the b-tree corruption). Low priority; would
  need manual per-bucket forensic review if that historical data is ever
  wanted back.
- **Stock Structure page's load time is unstable** (6–51 seconds for the
  identical query, minutes apart) — likely write contention between the
  single-worker live service and this heavy analysis query on the now much
  larger dataset. Not addressed; worth its own investigation (candidates:
  caching the result like the heatmap does, or moving the computation off
  the live request path).
- Consider turning today's ad hoc audit script into a real, periodic
  (or at least easily re-runnable) health-check script/test, given it found
  real corruption that targeted symptom-fixes missed.

## Addendum (2026-08-18) — `token_prices` graph-history gap found unreconciled

A user report that ORBIT's price graph looked truncated led to discovering
this is not ticker-specific: **every** token's price-history graph
(`/api/tokens/<ticker>/price-history`, backed by `token_prices`) currently
starts at `2026-08-16T00:03:47Z` — the moment the service came back up on the
merged database — regardless of how much older the token is. Confirmed live
on the VM: `token_prices` has 422,978 rows, all dated Aug 16 or later.

**Cause:** `token_prices` was one of the worst-hit tables in the original
corruption (see above), and `.recover` only reconstructed 800 rows directly
into the named table. Unlike `top_tokens`, `stock_poll_runs`, and
`stock_prices` — which the recovery explicitly reconciled from the 10.6M-row
`lost_and_found` bucket (root page 12, per the table map in
the incident runbook) — `token_prices` was never included in that
reconciliation pass. This got missed by both the original recovery and the
follow-up audit; the "~50 ambiguous buckets" note above understates it, since
this table lost essentially all of its pre-incident rows, not a handful.

**Recoverability from the corrupted/recovered `data.db` itself:** none. The
`lost_and_found` table and every recovery working file (`recovery-sol-*`,
corrupt/surgical `.db` snapshots) were cleaned up from the VM after the
incident closed. Pre-2026-08-16 `token_prices` history is gone from any local
copy unless an untouched copy of the original corrupt `data.db` or the
recovery output survives somewhere off-VM. It was, however, independently
recoverable from the live upstream game server itself -- see below.

**Follow-up (done, 2026-08-18):** an upstream endpoint,
`GET /obsidian/tokens/token/{ticker}/chart?range=all|1w`
-- PlayFab-authed, same mechanism as `token_owner.py`'s existing owner-
snapshot fetch. `range=all` returns full lifetime history from creation
(confirmed for ORBIT: 778 points back to its actual 2026-06-18 launch,
fully covering the gap); `range=1w` gives denser last-week resolution.
Added `token_owner.backfill_token_price_history()` /
`run_token_price_history_backfill()` and
`scripts/backfill_token_price_history.py`, storing into `token_prices` via
`db.store_token_price_history_point()` (same `(ticker, fetched_at)` INSERT
OR IGNORE key as the regular sweep). Backfilled rows only carry `price` --
`liquidity_elix`/`circulating` stay NULL, since the chart endpoint doesn't
expose them. Tickers are discovered via the union of `db.known_tickers()`
and the `/obsidian/tokens/tokens?sort=trending&limit=100` directory
endpoint, so tokens that haven't traded recently enough to show up in
`dex_feed`/`top_tokens` still get backfilled.

**Run 2026-08-18, ~08:20–08:35 UTC:** `PRAGMA integrity_check` on live
`data.db` confirmed `ok` immediately before running the backfill (no fresh
manual backup taken this time -- the existing 2026-08-17T03:00 UTC automated
snapshot, from the `market-terminal-backup.timer`/`scripts/backup_db.py` set up
after this incident, was judged sufficient given the backfill is
additive-only `INSERT OR IGNORE`). Backfilled 166 tickers, 18,715 points
total (ORBIT: 878 points, back to its actual `2026-06-18T09:56:35Z`
creation). Live-verified via the public API: `/api/tokens/ORBIT/price-history`
now returns 4,018 points spanning June 18 through today. A second `PRAGMA
quick_check` after the backfill came back `ok`; `token_prices` now holds
450,777 rows total spanning `2026-06-18` through today (4,037 of them for
ORBIT alone, since backfill points can overlap with rows the regular sweep
already wrote post-incident). No data-integrity issues found.
