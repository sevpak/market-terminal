import threading

import config
import network_client as nc


class Resp:
    def __init__(self, status=200, payload=None, headers=None):
        self.status_code = status
        self._payload = payload if payload is not None else {"ok": True}
        self.headers = headers or {}

    def json(self):
        return self._payload


class FakeSession:
    def __init__(self, *resps):
        self.resps = list(resps)
        self.calls = []

    def get(self, url, **kw):
        self.calls.append((url, kw))
        return self.resps.pop(0)


def setup(monkeypatch, *resps):
    sess = FakeSession(*resps)
    monkeypatch.setattr(nc, "_session", sess)
    nc.reset_cycle()
    nc._last = 0.0
    nc._blocked_until = 0.0
    sleeps = []
    monkeypatch.setattr(nc.time, "sleep", sleeps.append)
    return sess, sleeps


def test_get_json_returns_payload(monkeypatch):
    sess, _ = setup(monkeypatch, Resp(payload={"a": 1}))
    assert nc.get_json("/names/api/recent") == {"a": 1}
    url, kw = sess.calls[0]
    assert url == f"{config.NETWORK_API_BASE}/names/api/recent"
    assert "User-Agent" in kw["headers"]


def test_pauses_when_remaining_low(monkeypatch):
    _, sleeps = setup(monkeypatch,
                      Resp(headers={"ratelimit-remaining": "50", "ratelimit-reset": "3"}), Resp())
    nc.get_json("/names/api/a")
    nc.get_json("/names/api/b")
    assert 3 in sleeps


def test_429_stops_cycle_and_blocks_after_reset(monkeypatch):
    now = [1000.0]
    sess, _ = setup(monkeypatch, Resp(status=429, headers={"ratelimit-reset": "30"}), Resp())
    monkeypatch.setattr(nc.time, "monotonic", lambda: now[0])
    assert nc.get_json("/names/api/a") is None
    assert nc.get_json("/names/api/b") is None
    assert len(sess.calls) == 1
    nc.reset_cycle()
    assert nc.get_json("/names/api/b") is None  # still blocked
    assert len(sess.calls) == 1
    now[0] += 31
    assert nc.get_json("/names/api/b") == {"ok": True}
    assert len(sess.calls) == 2


def test_429_wait_capped_at_60(monkeypatch):
    now = [1000.0]
    setup(monkeypatch, Resp(status=429, headers={"retry-after": "9999"}))
    monkeypatch.setattr(nc.time, "monotonic", lambda: now[0])
    nc.get_json("/names/api/a")
    assert nc._blocked_until == 1060.0


def test_5xx_streak_stops_cycle(monkeypatch):
    sess, _ = setup(monkeypatch, Resp(status=503), Resp(status=503), Resp(status=503), Resp())
    for _ in range(4):
        assert nc.get_json("/names/api/a") is None
    assert len(sess.calls) == 3
    nc.reset_cycle()
    assert nc.get_json("/names/api/a") == {"ok": True}


def test_success_resets_failure_streak(monkeypatch):
    sess, _ = setup(monkeypatch, Resp(status=503), Resp(status=503), Resp(), Resp(status=503), Resp())
    for _ in range(5):
        nc.get_json("/names/api/a")
    assert len(sess.calls) == 5


def test_stop_is_per_thread(monkeypatch):
    sess, _ = setup(monkeypatch, Resp(status=500), Resp(status=500), Resp(status=500), Resp())
    for _ in range(3):
        nc.get_json("/names/api/a")
    assert nc.get_json("/names/api/a") is None  # stopped on this thread
    t = threading.Thread(target=nc.reset_cycle)
    t.start()
    t.join()
    assert nc.get_json("/names/api/a") is None  # other thread's reset didn't clear it
    assert len(sess.calls) == 3


def test_low_remaining_sleep_capped(monkeypatch):
    _, sleeps = setup(monkeypatch, Resp(headers={"ratelimit-remaining": "1", "ratelimit-reset": "500"}))
    nc.get_json("/names/api/a")
    assert 60.0 in sleeps


def test_5xx_returns_none(monkeypatch):
    setup(monkeypatch, Resp(status=503))
    assert nc.get_json("/names/api/a") is None


def test_min_interval_between_requests(monkeypatch):
    _, sleeps = setup(monkeypatch, Resp(), Resp())
    nc.get_json("/names/api/a")
    nc.get_json("/names/api/b")
    assert sleeps and 0 < sleeps[-1] <= nc.MIN_INTERVAL
