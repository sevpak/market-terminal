"""upstream_budget: background pacing on the game's shared public budget."""

import pytest
import requests
from requests.adapters import HTTPAdapter

import config
import upstream_budget

PUB = f"{config.UPSTREAM_BASE_URL}/explorer/api/overview"
NAMES = f"{config.NETWORK_API_BASE}/names/api/name/zz"


class Clock:
    def __init__(self):
        self.t = 1000.0
        self.sleeps = []

    def monotonic(self):
        return self.t

    def sleep(self, s):
        self.sleeps.append(s)
        self.t += s


def resp(status=200, **headers):
    r = requests.Response()
    r.status_code = status
    r.headers.update({k.replace("_", "-"): str(v) for k, v in headers.items()})
    r._content = b"{}"
    r._content_consumed = True
    return r


@pytest.fixture
def env(monkeypatch):
    clock = Clock()
    monkeypatch.setattr(upstream_budget.time, "monotonic", clock.monotonic)
    monkeypatch.setattr(upstream_budget.time, "sleep", clock.sleep)
    monkeypatch.setattr(config, "UPSTREAM_BUDGET_RPS", 8.0)
    monkeypatch.setattr(config, "UPSTREAM_BUDGET_RESERVE", 300)
    monkeypatch.setattr(upstream_budget, "_next_slot", 0.0)
    monkeypatch.setattr(upstream_budget, "_paused_until", 0.0)
    monkeypatch.setattr(upstream_budget, "_low_remaining", None)
    queue, sent = [], []

    def fake_send(self, request, **kw):
        sent.append((clock.t, request.method, request.url))
        return queue.pop(0) if queue else resp(ratelimit_remaining=900, ratelimit_reset=30)

    monkeypatch.setattr(HTTPAdapter, "send", fake_send)
    s = requests.Session()
    upstream_budget.mount(s)
    return s, clock, queue, sent


def test_background_gets_are_spaced_by_rps(env):
    s, clock, _, sent = env
    for _ in range(4):
        s.get(PUB)
    times = [t for t, *_ in sent]
    assert all(b - a >= 1 / 8 - 1e-9 for a, b in zip(times, times[1:]))


def test_low_remaining_pauses_next_background_call_until_reset(env):
    s, clock, queue, sent = env
    queue.append(resp(ratelimit_remaining=250, ratelimit_reset=20))
    s.get(PUB)
    s.get(NAMES)  # names API shares the budget
    assert sent[1][0] - sent[0][0] >= 20


def test_429_pauses_and_retries_once(env):
    s, clock, queue, sent = env
    queue += [resp(429, retry_after=15), resp(200, ratelimit_remaining=990, ratelimit_reset=50)]
    r = s.get(PUB)
    assert r.status_code == 200
    assert len(sent) == 2 and sent[1][0] - sent[0][0] >= 15


def test_second_429_is_returned_not_looped(env):
    s, clock, queue, sent = env
    queue += [resp(429, retry_after=5), resp(429, retry_after=5)]
    assert s.get(PUB).status_code == 429
    assert len(sent) == 2


def test_429_without_headers_pauses_a_full_window(env):
    s, clock, queue, sent = env
    queue += [resp(429), resp(200)]
    s.get(PUB)
    assert sent[1][0] - sent[0][0] >= 60


def test_page_lookups_never_wait(env):
    from flask import Flask
    s, clock, queue, sent = env
    upstream_budget._pause(60, "test")
    with Flask(__name__).test_request_context("/api/player/x"):
        s.get(PUB)
    assert sent[0][0] == 1000.0 and clock.sleeps == []


def test_page_lookup_429_is_not_retried_but_still_pauses_background(env):
    from flask import Flask
    s, clock, queue, sent = env
    queue.append(resp(429, retry_after=30))
    with Flask(__name__).test_request_context("/api/player/x"):
        assert s.get(PUB).status_code == 429
    assert len(sent) == 1
    s.get(PUB)
    assert sent[1][0] - sent[0][0] >= 30


def test_post_is_never_gated(env):
    s, clock, queue, sent = env
    upstream_budget._pause(60, "test")
    s.post(PUB, json={})
    assert sent[0][0] == 1000.0


def test_authed_calls_neither_wait_nor_set_a_pause(env):
    s, clock, queue, sent = env
    upstream_budget._pause(60, "test")
    queue.append(resp(ratelimit_remaining=5, ratelimit_reset=50))  # account budget, not ours
    s.get(PUB, headers={"x-playfab-session": "t", "x-playfab-id": "p"})
    assert sent[0][0] == 1000.0
    assert upstream_budget.low_remaining_and_reset() is None


def test_other_hosts_untouched(env):
    s, clock, queue, sent = env
    upstream_budget._pause(60, "test")
    s.get("https://example-title.playfabapi.com/x")
    assert sent[0][0] == 1000.0


def test_off_switch_disables_everything(env, monkeypatch):
    s, clock, queue, sent = env
    monkeypatch.setattr(config, "UPSTREAM_BUDGET_RPS", 0)
    queue += [resp(429, retry_after=30)]
    assert s.get(PUB).status_code == 429
    s.get(PUB)
    assert len(sent) == 2 and clock.sleeps == []


def test_lowest_remaining_tracked_and_reset(env):
    s, clock, queue, sent = env
    queue += [resp(ratelimit_remaining=700), resp(ratelimit_remaining=650), resp(ratelimit_remaining=800)]
    for _ in range(3):
        s.get(PUB)
    assert upstream_budget.low_remaining_and_reset() == 650
    assert upstream_budget.low_remaining_and_reset() is None


def test_bad_headers_do_not_break(env):
    s, clock, queue, sent = env
    queue += [resp(ratelimit_remaining="x", ratelimit_reset="inf"), resp(429, retry_after="soon"), resp()]
    s.get(PUB)
    assert s.get(PUB).status_code == 200


def test_wiring():
    import gem_poller, network_client, partner_api, poller, stock_poller, terminal_poller, token_owner
    for mod in (poller, stock_poller, gem_poller, terminal_poller, token_owner, network_client):
        assert isinstance(mod._session.get_adapter(PUB), upstream_budget.BudgetAdapter), mod.__name__
    assert not isinstance(partner_api._session.get_adapter(PUB), upstream_budget.BudgetAdapter)
    for mod in (poller, token_owner):
        assert mod._session.get_adapter(PUB)._pool_maxsize >= config.SWEEP_FETCH_WORKERS * 2


def test_token_sweep_starts_after_player_sweep():
    import app
    jobs = {a[0].__name__: k for a, k in app.scheduler.jobs if a and callable(a[0])}
    gap = jobs["sweep_token_details"]["next_run_time"] - jobs["sweep_player_details"]["next_run_time"]
    assert gap.total_seconds() >= app.SWEEP_STAGGER_SECONDS - 5


def test_priority_header_skips_gate_is_stripped_and_still_observed(env):
    s, clock, queue, sent = env
    upstream_budget._pause(60, "test")
    seen = []
    orig = HTTPAdapter.send

    def spy(self, request, **kw):
        seen.append(dict(request.headers))
        return orig(self, request, **kw)

    import unittest.mock as m
    with m.patch.object(HTTPAdapter, "send", spy):
        queue.append(resp(ratelimit_remaining=120, ratelimit_reset=10))
        s.get(PUB, headers={upstream_budget.PRIORITY_HEADER: "1"})
    assert sent[0][0] == 1000.0
    assert upstream_budget.PRIORITY_HEADER not in seen[0]
    assert upstream_budget.low_remaining_and_reset() == 120


def test_one_log_line_per_pause(env, caplog):
    import logging
    with caplog.at_level(logging.INFO, logger="upstream_budget"):
        upstream_budget._pause(20, "a")
        upstream_budget._pause(21, "b")  # extends the same pause: no new line
    assert sum("pausing" in r.message for r in caplog.records) == 1


def test_stock_trade_poll_uses_priority_header(monkeypatch):
    import stock_poller
    got = {}

    def fake_get(url, **kw):
        got.update(kw.get("headers") or {})
        raise RuntimeError("stop")

    monkeypatch.setattr(stock_poller._session, "get", fake_get)
    stock_poller.sweep_stock_trades()
    assert got.get(upstream_budget.PRIORITY_HEADER) == "1"


def test_boot_polls_are_background_and_payments_have_own_pool():
    import app
    jobs = {a[0].__name__: k for a, k in app.scheduler.jobs if a and callable(a[0])}
    boot = [k for a, k in app.scheduler.jobs if a and a[0] is app.fetch_and_store]  # conftest swaps in a lambda
    assert boot and all("next_run_time" in k for k in boot)
    for name in ("retry_pending_refunds", "reconcile_stale_pending_logins", "reconcile_pending_pro_purchases"):
        assert jobs[name].get("executor") == "payments", name
