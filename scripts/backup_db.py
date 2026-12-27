#!/usr/bin/env python3
"""Scheduled data.db snapshot, gzipped, with old backups pruned. Uses
VACUUM INTO rather than sqlite3's .backup API -- .backup gets stuck in an
infinite busy-retry loop against this app's continuously-polling scheduler
(confirmed live, never completed after 10+ minutes), while VACUUM INTO
finishes reliably (~11 minutes on the production VM's modest CPU).

Exists because of docs/incident-report-2026-08-16-db-corruption.md: the
2026-08-16 corruption was only recoverable by luck (the corrupt file
happened to still be forensically reconstructable). This is the difference
between "restore from last night" and a repeat of that multi-hour recovery.

VACUUM INTO writes a full uncompressed copy before gzip runs, so a backup
briefly needs ~db size + gz size free. The 2026-10-31 run filled the disk
mid-gzip, left the raw snapshot behind, and every app write failed for ~6
days (docs/incident-report-2026-11-06-disk-full.md). Hence: prune first,
refuse to start without room, and always remove partial files.

Usage: python scripts/backup_db.py
Intended to run via the systemd timer in setup_vm.sh.
"""

import gzip
import shutil
import sqlite3
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import config

# Free space left for the live app's own writes at the backup's peak.
RESERVE_BYTES = 2 * 1024**3


def _backups(backup_dir: Path) -> list[Path]:
    return sorted(backup_dir.glob("data-*.db.gz"), key=lambda p: p.stat().st_mtime)


def make_room(backup_dir: Path, need: int) -> bool:
    """Delete expired backups, then oldest-first until `need` bytes are free.
    Never deletes the newest backup, since its replacement doesn't exist yet,
    and deletes nothing if pruning couldn't make room anyway: while backups
    are blocked on disk, an expired backup still beats no backup."""
    olds = _backups(backup_dir)[:-1]
    if shutil.disk_usage(backup_dir).free + sum(p.stat().st_size for p in olds) < need:
        return False
    cutoff = time.time() - config.BACKUP_RETENTION_DAYS * 86400
    for old in olds:
        if old.stat().st_mtime >= cutoff and shutil.disk_usage(backup_dir).free >= need:
            break
        print(f"Pruning {old.name}")
        old.unlink()
    return shutil.disk_usage(backup_dir).free >= need


def main() -> None:
    backup_dir = Path(config.BACKUP_DIR)
    backup_dir.mkdir(parents=True, exist_ok=True)

    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%MZ")
    snapshot_path = backup_dir / f"data-{stamp}.db"
    gz_path = backup_dir / f"data-{stamp}.db.gz"

    db = Path(config.DB_PATH)
    wal = Path(f"{db}-wal")
    db_size = db.stat().st_size + (wal.stat().st_size if wal.exists() else 0)
    existing = _backups(backup_dir)
    gz_estimate = existing[-1].stat().st_size * 11 // 10 if existing else db_size // 4
    need = db_size + gz_estimate + RESERVE_BYTES
    if not make_room(backup_dir, need):
        free = shutil.disk_usage(backup_dir).free
        sys.exit(f"Not enough disk for a backup: need {need:,} bytes free, have {free:,}. "
                 "Nothing written. Grow the disk or move BACKUP_DIR to another volume.")

    t0 = time.monotonic()
    try:
        conn = sqlite3.connect(config.DB_PATH)
        try:
            conn.execute("VACUUM INTO ?", (str(snapshot_path),))
        finally:
            conn.close()
        with open(snapshot_path, "rb") as src, gzip.open(gz_path, "wb") as dst:
            shutil.copyfileobj(src, dst)
    except BaseException:
        gz_path.unlink(missing_ok=True)
        raise
    finally:
        snapshot_path.unlink(missing_ok=True)
        Path(f"{snapshot_path}-journal").unlink(missing_ok=True)

    elapsed = time.monotonic() - t0
    size = gz_path.stat().st_size
    print(f"Backed up {config.DB_PATH} -> {gz_path} ({size:,} bytes, {elapsed:.0f}s)")

    cutoff = time.time() - config.BACKUP_RETENTION_DAYS * 86400
    for old in _backups(backup_dir):
        if old != gz_path and old.stat().st_mtime < cutoff:
            print(f"Pruned {old.name} (older than {config.BACKUP_RETENTION_DAYS} days)")
            old.unlink()


if __name__ == "__main__":
    main()
