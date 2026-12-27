"""scripts/backup_db.py must never leave the disk full (2026-11-06 outage)."""

import gzip
import importlib.util
import os
import sqlite3
import time
from collections import namedtuple
from pathlib import Path

import pytest

import config

_spec = importlib.util.spec_from_file_location(
    "backup_db", Path(__file__).resolve().parent.parent / "scripts" / "backup_db.py")
backup_db = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(backup_db)

Usage = namedtuple("Usage", "total used free")


@pytest.fixture
def env(tmp_path, monkeypatch):
    db = tmp_path / "data.db"
    with sqlite3.connect(db) as c:
        c.execute("CREATE TABLE t (x)")
        c.executemany("INSERT INTO t VALUES (?)", [(i,) for i in range(1000)])
    bdir = tmp_path / "backups"
    bdir.mkdir()
    monkeypatch.setattr(config, "DB_PATH", str(db))
    monkeypatch.setattr(config, "BACKUP_DIR", str(bdir))
    monkeypatch.setattr(config, "BACKUP_RETENTION_DAYS", 7)
    monkeypatch.setattr(backup_db, "RESERVE_BYTES", 0)
    return bdir


def _fake_backup(bdir, name, days_old, size=1000):
    p = bdir / name
    p.write_bytes(b"x" * size)
    t = time.time() - days_old * 86400
    os.utime(p, (t, t))
    return p


def _free_space(monkeypatch, bdir, base):
    """Free space = base + bytes held by backups, so pruning frees room."""
    def usage(_):
        held = sum(p.stat().st_size for p in bdir.iterdir())
        return Usage(0, 0, base - held + 10_000)
    monkeypatch.setattr(backup_db.shutil, "disk_usage", usage)


def test_normal_run_writes_valid_gz_and_prunes_expired(env, monkeypatch):
    old = _fake_backup(env, "data-old.db.gz", days_old=10)
    backup_db.main()
    files = list(env.iterdir())
    assert old not in files
    assert len(files) == 1 and files[0].suffix == ".gz"
    with gzip.open(files[0]) as f:
        assert f.read(16) == b"SQLite format 3\x00"


def test_refuses_without_room_deletes_and_writes_nothing(env, monkeypatch):
    expired = _fake_backup(env, "data-a.db.gz", days_old=10)
    newest = _fake_backup(env, "data-b.db.gz", days_old=1)
    _free_space(monkeypatch, env, base=0)  # never enough, even after pruning
    with pytest.raises(SystemExit):
        backup_db.main()
    assert sorted(env.iterdir()) == [expired, newest]  # untouched, no partials


def test_prunes_in_retention_backups_oldest_first_to_fit(env, monkeypatch):
    a = _fake_backup(env, "data-a.db.gz", days_old=5, size=50_000)
    b = _fake_backup(env, "data-b.db.gz", days_old=3, size=50_000)
    c = _fake_backup(env, "data-c.db.gz", days_old=1, size=50_000)
    db_size = Path(config.DB_PATH).stat().st_size
    # need = db + 1.1*newest gz; free starts 30k short, so deleting `a` alone fits.
    _free_space(monkeypatch, env, base=db_size + 55_000 + 110_000)
    backup_db.main()
    assert not a.exists() and b.exists() and c.exists()


def test_failed_gzip_removes_snapshot_and_partial(env, monkeypatch):
    def boom(*a, **k):
        raise OSError(28, "No space left on device")
    monkeypatch.setattr(backup_db.shutil, "copyfileobj", boom)
    with pytest.raises(OSError):
        backup_db.main()
    assert list(env.iterdir()) == []
