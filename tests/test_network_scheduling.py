"""Network boards: job registration (conftest's _FakeScheduler records add_job calls)."""

import json
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

import app
import config
import db
import network_client
import network_poller as np_

FIX = Path(__file__).parent / "fixtures" / "network"
IDS = {
    "network_names_feed", "network_names_queue", "network_names_new_players", "network_names_market",
    "network_relay_map", "network_relay_sweep_0030", "network_relay_sweep_0600", "network_names_daily",
    "network_names_head_start", "network_names_seed", "network_relay_sweep_overdue",
}


@pytest.fixture
def sched():
    return type(app.scheduler)()


def _jobs(s):
    return {k["id"]: (a, k) for a, k in s.jobs}


def test_jobs_registered_when_enabled(sched, monkeypatch):
    monkeypatch.setattr(config, "NETWORK_POLLING_ENABLED", True)
    app._register_network_jobs(sched)
    jobs = _jobs(sched)
    assert set(jobs) == IDS
    for a, k in jobs.values():
        assert k["max_instances"] == 1 and k["coalesce"] is True
    for i in ("network_relay_sweep_0030", "network_relay_sweep_0600", "network_names_daily"):
        k = jobs[i][1]
        assert jobs[i][0][1] == "cron" and k["timezone"] == "UTC" and k["misfire_grace_time"] == 3600
    assert jobs["network_names_feed"][0] == (np_.run_names_feed, "interval") and jobs["network_names_feed"][1]["seconds"] == 60
    assert jobs["network_names_head_start"][0][0] is np_.run_names_head_start
    assert jobs["network_names_seed"][0][1] == "date"


def test_hourly_jobs_have_staggered_first_run(sched, monkeypatch):
    monkeypatch.setattr(config, "NETWORK_POLLING_ENABLED", True)
    app._register_network_jobs(sched)
    jobs = _jobs(sched)
    now = datetime.now()
    firsts = []
    for i in ("network_names_market", "network_relay_map", "network_names_new_players", "network_names_head_start"):
        delta = (jobs[i][1]["next_run_time"] - now).total_seconds()
        assert 140 <= delta <= 250, i
        firsts.append(round(delta / 10))
    assert len(set(firsts)) == 4


def test_no_jobs_when_disabled(sched, monkeypatch):
    monkeypatch.setattr(config, "NETWORK_POLLING_ENABLED", False)
    app._register_network_jobs(sched)
    assert sched.jobs == []


def test_run_names_feed_only_when_due(monkeypatch):
    calls = []
    monkeypatch.setattr(np_, "poll_names_feed", lambda: calls.append(1) or 300.0)
    monkeypatch.setattr(np_, "_feed_due", 0.0)
    monkeypatch.setattr(np_.time, "monotonic", lambda: 1000.0)
    np_.run_names_feed()
    assert np_._feed_due == 1300.0
    np_.run_names_feed()  # not due yet
    assert calls == [1]
    monkeypatch.setattr(np_.time, "monotonic", lambda: 1300.0)
    np_.run_names_feed()
    assert calls == [1, 1]


def test_run_names_feed_tolerates_tick_jitter(monkeypatch):
    calls = []
    monkeypatch.setattr(np_, "poll_names_feed", lambda: calls.append(1) or 60.0)
    monkeypatch.setattr(np_, "_feed_due", 1060.0)
    monkeypatch.setattr(np_.time, "monotonic", lambda: 1058.5)  # tick 1.5 s early: still runs
    np_.run_names_feed()
    assert calls == [1]
    monkeypatch.setattr(np_, "_feed_due", 1060.0)
    monkeypatch.setattr(np_.time, "monotonic", lambda: 1050.0)  # genuinely early: skipped
    np_.run_names_feed()
    assert calls == [1]


def test_run_names_feed_failure_does_not_wedge(monkeypatch):
    def boom():
        raise RuntimeError("x")
    monkeypatch.setattr(np_, "poll_names_feed", boom)
    monkeypatch.setattr(np_, "_feed_due", 0.0)
    monkeypatch.setattr(np_.time, "monotonic", lambda: 1000.0)
    with pytest.raises(RuntimeError):
        np_.run_names_feed()
    assert np_._feed_due == 1000.0 + config.NAMES_POLL_SECONDS


@pytest.fixture
def head(tmp_path, monkeypatch):
    monkeypatch.setattr(db, "DB_PATH", str(tmp_path / "t.db"))
    db.init_db()
    np_._queue.clear()
    monkeypatch.setattr(network_client, "_tls", type("T", (), {})())
    db.upsert_names_registry(json.loads((FIX / "names_name_k.json").read_text()), "t")  # held
    state = json.loads((FIX / "names_state.json").read_text())

    def set_end(delta):
        state["headStartEndsAt"] = (datetime.now(timezone.utc) + delta).isoformat().replace("+00:00", "Z")
    monkeypatch.setattr(network_client, "get_json", lambda p: state if p == "/names/api/state" else None)
    return set_end


def test_head_start_guard(head):
    head(timedelta(seconds=30))  # ends in 30s: +60s not reached
    np_.run_names_head_start()
    assert not np_._queue and not db.network_job_at("names_head_start")
    head(timedelta(seconds=-120))
    np_.run_names_head_start()
    assert list(np_._queue) == ["k"] and db.network_job_at("names_head_start")
    np_._queue.clear()
    np_.run_names_head_start()  # already ran
    assert not np_._queue
