# Incident report — root disk filled by the backup job (2026-10-31 → 2026-11-06)

**Severity:** high — app unusable (API 500s) and ~5¾ days of collection lost.
**Status:** service restored 2026-11-06 18:17 UTC; recurrence fix deployed
(#578, follow-up in this PR). **Open:** backups are blocked on disk capacity
until more disk is attached (see Follow-ups #1).

## Summary

The every-third-day backup (`scripts/backup_db.py`) takes a `VACUUM INTO`
snapshot — a full uncompressed copy of `data.db` — and then gzips it. By
Oct 31 the DB was ~13 GB on the 38 GB root disk alongside three ~2.3 GB
backups, so the run needed ~16 GB of temporary space it didn't have. The
snapshot (12.8 GB) fit; the gzip ran out of space partway. The exception
skipped the `unlink()` of the raw snapshot, so the disk stayed at 100%, and
from then on every SQLite write — and many reads, as `disk I/O error` on the
WAL/shm — failed. Nothing alerted. The owner noticed days later.

## Timeline (UTC)

| Time | Event |
|---|---|
| Oct 31 11:00 | Backup run starts; `VACUUM INTO` writes the 12.8 GB raw snapshot (done 11:07) |
| Oct 31 ~11:28 | gzip hits ENOSPC at 1.69 GB (truncated `.gz`); raw snapshot left behind. Disk 100%. Writes stop. journald can't write either, so this run's own log is lost |
| Nov 1 00:11 | Writes resume for ~12h — most likely the midnight log rotation freed a little space |
| Nov 1 12:00 | Next backup run: `VACUUM INTO` eats the freed space (99 MB partial + journal left behind), fails `database or disk is full`. Disk 100% again |
| Nov 1 12:00 → Nov 6 18:17 | Down. Brief trickles of writes (Nov 2 15–16h, Nov 4 13–14h) whenever a few MB freed up. `/api/*` returns 500 |
| Nov 4 12:00 | Backup run (no output; nothing to write into) |
| Nov 6 ~18:00 | Owner reports the site has been down "a couple days" |
| Nov 6 18:17 | Freed 4 GB (see Resolution), restarted `market-terminal`. API 200 |
| Nov 6 18:19–18:32 | Raw Oct 31 snapshot gzipped under a low-disk watchdog, `gzip -t` OK, raw deleted. Disk 68% |
| Nov 6 18:20 | #578 merged; CI deploy restarted the service at 18:24 with the fixed backup script |

## Impact

- **Users:** every logged-in page and `/api/public/landing-stats` returned
  500 for ~5¾ days (two windows: 12h43m, then 5d6h). The SPA shell still
  loaded, which made the outage look smaller than it was.
- **Data:** collection is lost for both windows. Normal rates vs observed:
  `snapshots`/`elix_tiers`/`liquidity_security` ~2,880/day → 1–25/day;
  `top_tokens` ~14.4k/day; `player_snapshots` ~6k/day; `economy_snapshots`
  288/day; `stock_trade_feed` ~270k/day → ~1.5M rows lost (upstream feed is
  rolling; the restart logged an id gap). `dex_feed`/`elix_feed` show
  plausible counts for Nov 2–5 — apparently refilled from upstream's rolling
  window on restart, but completeness can't be verified.
- **Money:** none. No `payment_transactions` rows with `status='error'`; every
  `login_requests` row is `confirmed/done`. The only money moves in the
  window (one login buy-in + refund, Nov 1 01:38) happened during the 12h the
  disk had room and both legs are recorded. `retry_pending_refunds` failed on
  reads during the outage, but nothing was pending.
- **Backups:** the Oct 31 `.gz` was truncated (unusable). The raw Oct 31
  snapshot survived and is now `data-20261031T1100Z.db.gz` (verified) — the
  last backup taken before the disk filled.
- **Integrity:** `PRAGMA quick_check` on live `data.db` after recovery:
  `ok` (read-only, 664 s). No corruption from the failed writes.

## Root cause

1. **Backup temp footprint outgrew the disk.** `VACUUM INTO` needs
   ~DB size + gz size free. DB ≈ 13.7 GB, growing ~0.16 GB/day; with
   3 × 2.3 GB backups retained there was ~15 GB free for a ~16 GB need.
2. **Failure path didn't clean up.** `snapshot_path.unlink()` ran only on
   success, so a failed run left a 12.8 GB file on a full disk — turning a
   failed backup into an outage.
3. **No pre-flight check / prune order.** Retention pruning ran only after a
   successful backup, so a run that couldn't fit never freed anything.

Contributing: no external uptime or disk alerting (5 days undetected); the
service and its backups share one root volume; journald starved on the same
disk, losing the logs of the failing run. The disk also hit 100% during the
2026-08-16 recovery — headroom on this VM is a recurring problem.

## Resolution

On the VM (with owner approval):
- Deleted: truncated `data-20261031T1100Z.db.gz` (failed `gzip -t`), the
  aborted Nov 1 partial snapshot + its `-journal`, and the Oct 22 backup
  (already past the 7-day retention). Freed ~4 GB. Restarted `market-terminal`.
- Gzipped the intact Oct 31 raw snapshot (niced, with a watchdog that would
  kill it below 1 GB root-usable free), verified, kept its original mtime so
  retention ages it correctly, then deleted the raw file → ~12.5 GB free.

In code (`scripts/backup_db.py`, tests in `tests/test_backup_db.py`):
- #578: prune before snapshotting (expired first, then oldest-first if
  short, never the newest); refuse to start — exit 1, nothing written —
  unless `db + wal + 1.1 × newest gz + 2 GiB` is free; always remove the raw
  snapshot, its journal and any partial `.gz` on failure.
- Follow-up: when pruning couldn't make room anyway, delete nothing (an
  expired backup beats none while backups are blocked).

## Follow-ups

> **Update:** no paid Volume (owner decision). Backups are pulled to the
> owner's Mac and removed from the VM once verified (`scripts/pull_backups.sh`),
> and the unused/duplicate indexes (~2.75 GB) are being dropped, so backups
> fit again. See `docs/engineering-notes.md` ("Backups and disk
> headroom").

1. **More disk — needed now.** With the fix, a run needs ~19 GB free but at
   most ~17 GB can be freed, so the 2026-11-07 12:00 UTC run (and every one
   after) will refuse cleanly: no outage, but **no new backups** until there
   is room. Newest backup: 2026-10-31 11:07. Recommended: attach a Hetzner
   Volume, mount it, and set `BACKUP_DIR` in the VM's `.env` to it — the
   temp snapshot and the gz files then never touch the root disk. Separately,
   at ~0.16 GB/day the DB itself fills the root disk around late Jan 2027
   (see `docs/reports/service-health-20261106.md`).
2. **Alerting.** An external uptime check on `/api/public/landing-stats`
   (and ideally a disk-usage alert) would have caught this in minutes.
3. A failing `market-terminal-backup.service` is only visible in
   `systemctl --failed`; an alert on unit failure would surface blocked
   backups.
