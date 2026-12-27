"""Network boards: names collection jobs (network_client.get_json monkeypatched)."""

import json
from pathlib import Path

import pytest

import config
import db
import network_client
import network_poller as np_

FIX = Path(__file__).parent / "fixtures" / "network"


def _load(name):
    return json.loads((FIX / name).read_text())


@pytest.fixture(autouse=True)
def _fresh(tmp_path, monkeypatch):
    monkeypatch.setattr(db, "DB_PATH", str(tmp_path / "test.db"))
    db.init_db()
    np_._queue.clear()
    np_._fails.clear()
    np_._invalid.clear()
    monkeypatch.setattr(network_client, "_tls", type("T", (), {})())


def _fake(monkeypatch, routes):
    calls = []

    def get_json(path):
        calls.append(path)
        r = routes.get(path)
        return r() if callable(r) else r

    monkeypatch.setattr(network_client, "get_json", get_json)
    return calls


def _count(sql):
    with db.get_conn() as c:
        return c.execute(sql).fetchone()[0]


def test_valid_name_rules():
    for bad in ("a--b", "-ab", "ab-", "café", "x" * 33, "", "A"):
        assert not np_.valid_name(bad), bad
    assert np_.valid_name("owner47") and np_.valid_name("a-b") and np_.valid_name("x" * 32)


def test_feed_inserts_and_queues(monkeypatch):
    rec = _load("names_recent.json")
    _fake(monkeypatch, {"/names/api/recent": rec})
    assert np_.poll_names_feed() == config.NAMES_POLL_SECONDS
    assert _count("SELECT COUNT(*) FROM names_events") > 0
    assert "report" in np_._queue


def test_feed_gap_triggers_fast_repoll(monkeypatch):
    rec = _load("names_recent.json")
    db.store_names_events([{"name": "old", "kind": "sold", "at": "2020-01-01T00:00:00Z"}], "x")
    _fake(monkeypatch, {"/names/api/recent": rec})
    assert np_.poll_names_feed() == 60


def test_feed_overlap_returns_300(monkeypatch):
    rec = _load("names_recent.json")
    oldest = min(rec["events"], key=lambda e: db.norm_at(e["at"]))
    db.store_names_events([oldest], "x")
    _fake(monkeypatch, {"/names/api/recent": rec})
    assert np_.poll_names_feed() == config.NAMES_POLL_SECONDS


def test_seed_runs_once(monkeypatch, tmp_path):
    seed = tmp_path / "seed.txt"
    seed.write_text("owner\nfish\n")
    monkeypatch.setattr(np_, "SEED_FILE", seed)
    calls = _fake(monkeypatch, {"/names/api/name/owner": _load("names_name_owner.json"),
                                "/names/api/name/fish": _load("names_name_fish.json")})
    np_.seed_names_registry()
    assert sorted(calls) == ["/names/api/name/fish", "/names/api/name/owner"]
    assert db.network_job_at("names_seed")
    np_.seed_names_registry()
    assert len(calls) == 2


def test_names_paused_writes_nothing(monkeypatch):
    state = {**_load("names_state.json"), "paused": True}
    calls = _fake(monkeypatch, {"/names/api/state": state})
    np_.poll_names_market()
    assert calls == ["/names/api/state"]
    assert _count("SELECT COUNT(*) FROM names_market_snapshots") == 0


def test_market_stores_all_pages(monkeypatch):
    p1 = _load("names_market_p1.json")
    p1["total"], p1["perPage"] = 2 * len(p1["listings"]), len(p1["listings"])
    p2 = {**p1, "page": 2, "listings": [{"id": "z", "name": "zzz", "priceElix": 1, "seller": "s"}]}
    p2["total"] = p1["total"]
    calls = _fake(monkeypatch, {
        "/names/api/state": _load("names_state.json"), "/names/api/stats": _load("names_stats.json"),
        "/names/api/market/stats": _load("names_market_stats.json"),
        "/names/api/market?sort=new&page=1": p1, "/names/api/market?sort=new&page=2": p2})
    np_.poll_names_market()
    assert _count("SELECT COUNT(*) FROM names_market_snapshots") == 1
    assert _count("SELECT COUNT(*) FROM names_listings WHERE name = 'zzz'") == 1
    assert calls[-1].endswith("page=2")


def test_429_mid_queue_keeps_rest_queued(monkeypatch):
    np_._enqueue(["owner", "fish", "gem"])
    _fake(monkeypatch, {"/names/api/name/owner": _load("names_name_owner.json"), "/names/api/name/fish": None})
    monkeypatch.setattr(network_client, "is_stopped", lambda: True)
    assert np_.refresh_names_queue() == 1
    assert list(np_._queue) == ["gem", "fish"]
    assert _count("SELECT COUNT(*) FROM names_registry") == 1


def test_head_start_and_daily_queue(monkeypatch):
    db.upsert_names_registry(_load("names_name_k.json"), "t")
    db.upsert_names_registry(_load("names_name_owner.json"), "t")
    np_.names_head_start_pass()
    assert list(np_._queue) == ["k"]
    np_.daily_names_pass()
    assert set(np_._queue) == {"k", "owner"}


def test_seed_drops_persistently_failing_name_and_records(monkeypatch, tmp_path):
    seed = tmp_path / "seed.txt"
    seed.write_text("owner\nbad\n")
    monkeypatch.setattr(np_, "SEED_FILE", seed)
    calls = _fake(monkeypatch, {"/names/api/name/owner": _load("names_name_owner.json"), "/names/api/name/bad": None})
    monkeypatch.setattr(network_client, "is_stopped", lambda: False)
    np_.seed_names_registry()
    assert calls.count("/names/api/name/bad") == np_.MAX_TRIES
    assert "bad" not in np_._queue
    assert db.network_job_at("names_seed")


def test_seed_stopped_client_leaves_flag_unset(monkeypatch, tmp_path):
    seed = tmp_path / "seed.txt"
    seed.write_text("owner\nbad\n")
    monkeypatch.setattr(np_, "SEED_FILE", seed)
    _fake(monkeypatch, {"/names/api/name/owner": _load("names_name_owner.json"), "/names/api/name/bad": None})
    monkeypatch.setattr(network_client, "is_stopped", lambda: True)
    np_.seed_names_registry()
    assert db.network_job_at("names_seed") is None
    assert "bad" in np_._queue


def test_feed_null_at_event_does_not_break(monkeypatch):
    good = _load("names_recent.json")["events"][0]
    _fake(monkeypatch, {"/names/api/recent": {"events": [{"name": "x", "kind": "sold", "at": None}, "junk", good]}})
    assert np_.poll_names_feed() == config.NAMES_POLL_SECONDS
    assert _count("SELECT COUNT(*) FROM names_events") == 1


def test_malformed_payloads_return_default(monkeypatch):
    _fake(monkeypatch, {"/names/api/recent": ["x"]})
    assert np_.poll_names_feed() == config.NAMES_POLL_SECONDS
    _fake(monkeypatch, {"/names/api/recent": {"events": "x"}})
    assert np_.poll_names_feed() == config.NAMES_POLL_SECONDS
    _fake(monkeypatch, {"/names/api/state": [1]})
    np_.poll_names_market()
    _fake(monkeypatch, {"/names/api/state": {}, "/names/api/stats": {}, "/names/api/market/stats": {},
                        "/names/api/market?sort=new&page=1": {"listings": "x", "perPage": "a", "total": "b"}})
    np_.poll_names_market()
    np_._enqueue([None, 5, "owner"])
    _fake(monkeypatch, {"/names/api/name/owner": {"name": "owner", "history": "x"}})
    monkeypatch.setattr(network_client, "is_stopped", lambda: False)
    assert np_.refresh_names_queue() == 1


def test_invalid_name_not_requeued_from_players(monkeypatch):
    np_._enqueue(["zzz"])
    _fake(monkeypatch, {"/names/api/name/zzz": {"name": "zzz", "valid": False}})
    np_.refresh_names_queue()
    monkeypatch.setattr(db, "known_players", lambda: ["zzz"])
    assert np_.queue_new_player_names() == 0


def _relay_routes(**over):
    routes = {"/relay/api/state": _load("relay_state.json"), "/relay/api/map": _load("relay_map.json")}
    routes.update(over)
    return routes


def test_relay_closed_writes_nothing(monkeypatch):
    for bad in ({"flag": "off"}, {"open": False}, {"paused": True}):
        calls = _fake(monkeypatch, _relay_routes(**{"/relay/api/state": {**_load("relay_state.json"), **bad}}))
        np_.poll_relay_map()
        np_.sweep_relays()
        assert set(calls) == {"/relay/api/state"}
        assert _count("SELECT COUNT(*) FROM relay_map_snapshots") == 0
        assert db.network_closed_since("relay")
    _fake(monkeypatch, _relay_routes())
    np_.poll_relay_map()
    assert db.network_closed_since("relay") is None
    assert _count("SELECT COUNT(*) FROM relay_map_snapshots") > 0


def test_names_closed_since_tracks_pause(monkeypatch):
    _fake(monkeypatch, {"/names/api/state": {**_load("names_state.json"), "paused": True}})
    np_.poll_names_market()
    assert db.network_closed_since("names")
    _fake(monkeypatch, {"/names/api/state": _load("names_state.json")})
    np_.poll_names_market()
    assert db.network_closed_since("names") is None


def test_sweep_fetches_every_plot_in_map(monkeypatch):
    detail = _load("relay_221.json")
    ids = [p["id"] for p in _load("relay_map.json")["relays"]]
    routes = _relay_routes(**{f"/relay/api/relay/{i}": {**detail, "id": i} for i in ids})
    calls = _fake(monkeypatch, routes)
    np_.sweep_relays()
    assert len([c for c in calls if c.startswith("/relay/api/relay/")]) == len(ids) == 256
    assert db.last_relay_sweep_at()


def test_sweep_stopped_midway_not_recorded(monkeypatch):
    _fake(monkeypatch, _relay_routes())  # every detail -> None
    monkeypatch.setattr(network_client, "is_stopped", lambda: True)
    np_.sweep_relays()
    assert db.last_relay_sweep_at() is None


def test_sweep_skips_single_failed_plot(monkeypatch):
    calls = _fake(monkeypatch, _relay_routes())  # details None, client not stopped
    np_.sweep_relays()
    assert len(calls) == 258 and db.last_relay_sweep_at()


def test_missing_keys_skipped(monkeypatch, caplog):
    m = _load("relay_map.json")
    for bad in ({k: v for k, v in m.items() if k != "relays"}, {k: v for k, v in m.items() if k != "hubs"}, [],
                {**m, "relays": "x"}, {**m, "relays": []}):
        caplog.clear()
        calls = _fake(monkeypatch, _relay_routes(**{"/relay/api/map": bad}))
        np_.poll_relay_map()
        assert "skipped" in caplog.text
        np_.sweep_relays()
        assert _count("SELECT COUNT(*) FROM relay_hub_snapshots") == 0
        assert _count("SELECT COUNT(*) FROM relay_map_snapshots") == 0
        assert db.last_relay_sweep_at() is None


def test_overdue_sweep_runs_on_boot(monkeypatch):
    calls = _fake(monkeypatch, _relay_routes())
    np_.sweep_relays_if_overdue()
    assert db.last_relay_sweep_at()
    n = len(calls)
    np_.sweep_relays_if_overdue()  # fresh -> no-op
    assert len(calls) == n
    db.record_relay_sweep("2020-01-01T00:00:00.000Z")
    np_.sweep_relays_if_overdue()
    assert len(calls) > n


def test_overview_names_recent_queued_not_stored(monkeypatch):
    import importlib.util
    import poller  # conftest stubs poller.fetch_and_store; load a private copy of the real one
    spec = importlib.util.spec_from_file_location("poller_real", poller.__file__)
    poller = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(poller)
    ov = _load("overview_with_network.json")
    monkeypatch.setattr(config, "NETWORK_POLLING_ENABLED", True)

    class R:
        def raise_for_status(self): pass
        def json(self): return ov
    monkeypatch.setattr(poller._session, "get", lambda *a, **k: R())
    poller.fetch_and_store()
    assert "report" in np_._queue and "olympusreserve" in np_._queue
    assert _count("SELECT COUNT(*) FROM names_events") == 0


def test_overview_names_not_queued_when_kill_switch_off(monkeypatch):
    import poller
    monkeypatch.setattr(config, "NETWORK_POLLING_ENABLED", False)
    poller._queue_overview_names(_load("overview_with_network.json"))
    assert not np_._queue


def test_overview_names_queue_never_raises(monkeypatch):
    import poller
    monkeypatch.setattr(config, "NETWORK_POLLING_ENABLED", True)
    poller._queue_overview_names({"names": {"recent": "junk"}})
    poller._queue_overview_names({"names": {"recent": [None, 5, {"name": 7}]}})
    poller._queue_overview_names(None)
    monkeypatch.setattr(np_, "queue_names", lambda n: 1 / 0)
    poller._queue_overview_names(_load("overview_with_network.json"))


def test_queue_names_strips_suffix_and_validates():
    assert np_.queue_names(["Fish.elix", "a--b", "x.ELIX", None]) == 2
    assert list(np_._queue) == ["fish", "x"]


def test_market_listing_names_queued(monkeypatch):
    p1 = _load("names_market_p1.json")
    p1["total"], p1["perPage"] = len(p1["listings"]), len(p1["listings"])
    _fake(monkeypatch, {
        "/names/api/state": _load("names_state.json"), "/names/api/stats": _load("names_stats.json"),
        "/names/api/market/stats": _load("names_market_stats.json"),
        "/names/api/market?sort=new&page=1": p1})
    np_.poll_names_market()
    assert p1["listings"][0]["name"] in np_._queue


def test_sweep_survives_malformed_plot_detail(monkeypatch):
    m = _load("relay_map.json")
    ids = [p["id"] for p in m["relays"]]
    good = _load("relay_221.json")
    routes = _relay_routes(**{f"/relay/api/relay/{i}": {**good, "id": i} for i in ids})
    routes[f"/relay/api/relay/{ids[0]}"] = {"id": ids[0], "days": 5, "sales": {"a": 1}}
    monkeypatch.setattr(db, "store_relay_detail", lambda d: 1 / 0 if d["id"] == ids[1] else None)
    _fake(monkeypatch, routes)
    np_.sweep_relays()
    assert db.last_relay_sweep_at()
