"""apscheduler isn't installed in every dev environment, and importing app.py
starts a real background scheduler + fires an immediate live HTTP poll. Stub
both out before anything imports app/poller/db, so the test suite runs
offline and without a real scheduler thread."""

import os
import sys
import types
from pathlib import Path

os.environ.setdefault("DB_PATH", "/tmp/market_terminal_test.db")
# Background upstream pacing off by default in tests (a fake 429 would pause 60 s);
# tests/test_upstream_budget.py turns it on explicitly.
os.environ.setdefault("UPSTREAM_BUDGET_RPS", "0")

# Add parent directory to sys.path so we can import poller, db, app, config
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

fake_bg = types.ModuleType("apscheduler.schedulers.background")
fake_pool = types.ModuleType("apscheduler.executors.pool")


class _FakeScheduler:
    def __init__(self, *a, **k):
        self.jobs = []

    def add_job(self, *a, **k):
        self.jobs.append((a, k))
        pass

    def start(self):
        pass


class _FakeThreadPoolExecutor:
    def __init__(self, *a, **k):
        pass


fake_bg.BackgroundScheduler = _FakeScheduler
fake_pool.ThreadPoolExecutor = _FakeThreadPoolExecutor
sys.modules.setdefault("apscheduler", types.ModuleType("apscheduler"))
sys.modules.setdefault("apscheduler.schedulers", types.ModuleType("apscheduler.schedulers"))
sys.modules.setdefault("apscheduler.executors", types.ModuleType("apscheduler.executors"))
sys.modules["apscheduler.schedulers.background"] = fake_bg
sys.modules["apscheduler.executors.pool"] = fake_pool

import pytest

import poller

poller.fetch_and_store = lambda: None
poller.poll_watchlist = lambda: None






@pytest.fixture
def client(tmp_path, monkeypatch):
    """A Flask test client backed by a fresh, empty SQLite file per test."""
    import db

    monkeypatch.setattr(db, "DB_PATH", str(tmp_path / "test.db"))
    db.init_db()

    import app as flaskapp

    flaskapp._heatmap_cache.reset()
    flaskapp._stock_heatmap_cache.reset()
    flaskapp._tokens_all_cache.reset()
    flaskapp._token_full_cache.reset()
    flaskapp._player_full_cache.reset()
    flaskapp._starred_dashboard_cache.reset()
    flaskapp._elix_holders_cache.reset()
    flaskapp._elix_candles_cache.reset()
    flaskapp._obsidian_traders_cache.reset()
    flaskapp._obsidian_health_cache.reset()
    flaskapp._obsidian_structure_cache.reset()
    token_owner_cache = getattr(flaskapp, "_token_owner_cache", None)
    if token_owner_cache is not None:
        token_owner_cache.reset()
    # RateLimiter instances live at module scope and persist across tests
    # (the `app` module is only imported once) -- clear their in-memory logs
    # per test so one test's requests don't count against another's rate
    # limit budget just because both used the same test-client remote_addr.
    flaskapp._export_limiter._log.clear()
    flaskapp._db_export_limiter._log.clear()

    return flaskapp.app.test_client()
