"""Network boards: names tables and writes (events, registry, market, listings)."""

import json
from pathlib import Path

import pytest

import db

FIX = Path(__file__).parent / "fixtures" / "network"


def _load(name):
    return json.loads((FIX / name).read_text())


@pytest.fixture(autouse=True)
def _fresh_db(tmp_path, monkeypatch):
    monkeypatch.setattr(db, "DB_PATH", str(tmp_path / "test.db"))
    db.init_db()


def _ev(**over):
    e = {"name": "fish", "kind": "sold", "at": "2026-12-17T02:35:40.753Z",
         "priceElix": 5000000, "actor": "a.elix", "counterparty": "b.elix"}
    e.update(over)
    return e


def _rows(sql, *p):
    with db.get_conn() as c:
        return [dict(r) for r in c.execute(sql, p).fetchall()]


def test_norm_at_one_form():
    assert db.norm_at("2026-12-17T02:35:40.753+00:00") == "2026-12-17T02:35:40.753Z"
    assert db.norm_at("2026-12-17T02:35:40Z") == "2026-12-17T02:35:40.000Z"
    assert db.norm_at("2026-12-17T04:35:40.753+02:00") == "2026-12-17T02:35:40.753Z"


def test_events_dedupe_across_spellings():
    assert db.store_names_events([_ev()], "t1") == 1
    assert db.store_names_events([_ev(at="2026-12-17T02:35:40.753+00:00")], "t2") == 0
    assert len(_rows("SELECT * FROM names_events")) == 1


def test_actor_not_overwritten():
    db.store_names_events([_ev()], "t1")
    db.store_names_events([_ev(actor="new.elix", counterparty="x.elix")], "t2")
    r = _rows("SELECT * FROM names_events")[0]
    assert (r["actor"], r["counterparty"], r["first_seen_at"]) == ("a.elix", "b.elix", "t1")


def test_registry_from_each_status():
    for n in ("fish", "k", "gem", "owner"):
        db.upsert_names_registry(_load(f"names_name_{n}.json"), "c1")
    reg = {r["name"]: r for r in _rows("SELECT * FROM names_registry")}
    assert {n: r["status"] for n, r in reg.items()} == {
        "fish": "active", "k": "held", "gem": "protected", "owner": "active"}
    assert reg["k"]["held_until"] == "2026-12-30T10:23:04.674Z"
    assert reg["gem"]["protected_label"] == "$GEM"
    assert reg["fish"]["owner"] == "unsealed.elix" and reg["fish"]["last_sale_elix"] == 5000000
    assert reg["fish"]["length"] == 4 and reg["k"]["length"] == 1
    assert reg["fish"]["checked_at"] == "c1"
    # fish 3 + owner 1 history events
    assert len(_rows("SELECT * FROM names_events WHERE name='fish'")) == 3
    assert len(_rows("SELECT * FROM names_events")) == 4
    assert {r["name"] for r in _rows("SELECT name FROM names_events")} == {"fish", "owner"}


def test_registry_upsert_updates():
    db.upsert_names_registry(_load("names_name_k.json"), "c1")
    p = _load("names_name_k.json")
    p.update(status="active", owner="k.elix")
    p.pop("heldUntil")
    db.upsert_names_registry(p, "c2")
    r = _rows("SELECT * FROM names_registry")
    assert len(r) == 1 and r[0]["status"] == "active" and r[0]["held_until"] is None
    assert r[0]["checked_at"] == "c2"


def test_invalid_name_ignored():
    db.upsert_names_registry({"name": "café", "valid": False}, "c1")
    assert _rows("SELECT * FROM names_registry") == []


def test_names_to_recheck_skips_available():
    db.upsert_names_registry(_load("names_name_k.json"), "c1")
    db.upsert_names_registry({"name": "free", "valid": True, "status": "available", "priceElix": 2500}, "c1")
    assert db.names_to_recheck() == ["k"]


def test_names_to_recheck_includes_null_status():
    db.upsert_names_registry(_load("names_name_k.json"), "c1")
    with db.get_conn() as c:
        c.execute("UPDATE names_registry SET status = NULL")
    assert db.names_to_recheck() == ["k"]


def test_newest_names_event_at():
    assert db.newest_names_event_at() is None
    db.store_names_events([_ev(at="2026-12-17T02:35:40+00:00"), _ev(kind="listed", at="2026-12-18T00:00:00Z")], "t")
    assert db.newest_names_event_at() == "2026-12-18T00:00:00.000Z"


def test_store_names_market_and_listings():
    db.store_names_market("f1", _load("names_stats.json"), _load("names_market_stats.json"), _load("names_state.json"))
    db.store_names_market("f1", _load("names_stats.json"), _load("names_market_stats.json"), _load("names_state.json"))
    m = _rows("SELECT * FROM names_market_snapshots")
    assert len(m) == 1
    assert (m[0]["held"], m[0]["owners"], m[0]["listed"], m[0]["floor_elix"]) == (1429, 42, 70, 500000)
    assert (m[0]["volume_24h_elix"], m[0]["sales_7d"], m[0]["to_treasury_elix"]) == (5000000, 1, 104543500)
    assert m[0]["elix_price_cash"] == pytest.approx(29.20867558)
    assert json.loads(m[0]["prices_json"])["1"] == 2000000 and m[0]["head_start_ends_at"] == "2026-12-30T10:23:04.674Z"
    ls = _load("names_market_p1.json")["listings"]
    db.store_names_listings("f1", ls)
    db.store_names_listings("f1", ls)
    rows = _rows("SELECT * FROM names_listings WHERE name='war'")
    assert len(rows) == 1 and rows[0]["price_elix"] == 10000000 and rows[0]["seller"] == "secretservice.elix"
    assert len(_rows("SELECT * FROM names_listings")) == len(ls)


# ---- relay ----

def _map():
    return _load("relay_map.json")


def test_map_full_then_change_only():
    m = _map()
    assert len(m["relays"]) == 256
    assert db.store_relay_map("t1", m, True) == 256
    assert db.store_relay_map("t2", m, False) == 0
    m2 = _map()
    p = next(r for r in m2["relays"] if r["id"] == 31)
    p["price"] = (p["price"] or 0) + 1
    assert db.store_relay_map("t3", m2, False) == 1
    assert _rows("SELECT price FROM relay_map_snapshots WHERE relay_id=31 AND fetched_at='t3'")[0]["price"] == p["price"]
    assert len(_rows("SELECT * FROM relay_hub_snapshots WHERE fetched_at='t2'")) == len(m["hubs"])


def test_hub_snapshot_stores_basis():
    m = _map()
    db.store_relay_map("t1", m, True)
    assert {r["estimate_basis"] for r in _rows("SELECT * FROM relay_hub_snapshots")} == {m["estimateBasis"]}
    m["estimateBasis"] = "payouts"
    db.store_relay_map("t2", m, False)
    assert {r["estimate_basis"] for r in _rows("SELECT * FROM relay_hub_snapshots WHERE fetched_at='t2'")} == {"payouts"}


def test_map_shape_drift_stores_nothing():
    m = _map()
    assert db.store_relay_map("t1", {"hubs": m["hubs"]}, True) == 0
    assert db.store_relay_map("t1", {"relays": m["relays"]}, True) == 0
    assert _rows("SELECT * FROM relay_map_snapshots") == [] and _rows("SELECT * FROM relay_hub_snapshots") == []


def test_relay_days_upsert():
    d = _load("relay_221.json")
    db.store_relay_detail(d)
    d["days"][0]["alloc"] = 1.5
    db.store_relay_detail(d)
    rows = _rows("SELECT * FROM relay_days WHERE relay_id=221 AND day=?", d["days"][0]["day"])
    assert len(rows) == 1 and rows[0]["alloc_elix"] == 1.5


def test_relay_days_null_alloc_keeps_good_value():
    d = _load("relay_221.json")
    db.store_relay_detail(d)
    day = d["days"][0]["day"]
    good = _rows("SELECT alloc_elix FROM relay_days WHERE relay_id=221 AND day=?", day)[0]["alloc_elix"]
    d["days"][0]["alloc"] = None
    db.store_relay_detail(d)
    assert _rows("SELECT alloc_elix FROM relay_days WHERE relay_id=221 AND day=?", day)[0]["alloc_elix"] == good


def test_relay_detail_non_list_days_sales_ignored():
    db.store_relay_detail({"id": 221, "days": 5, "sales": "x"})
    assert _rows("SELECT * FROM relay_days") == [] and _rows("SELECT * FROM relay_sales") == []


def test_relay_sales_dedupe():
    d = _load("relay_221.json")
    db.store_relay_detail(d)
    d["sales"][0]["at"] = d["sales"][0]["at"].replace("Z", "+00:00")
    db.store_relay_detail(d)
    assert len(_rows("SELECT * FROM relay_sales")) == len(d["sales"])
    assert db.store_relay_detail({"sales": d["sales"]}) is None  # no id: ignored
    assert len(_rows("SELECT * FROM relay_sales")) == len(d["sales"])


def test_relay_sweep_state():
    assert db.last_relay_sweep_at() is None
    db.record_relay_sweep("t1")
    db.record_relay_sweep("t2")
    assert db.last_relay_sweep_at() == "t2"


# ---- overview sections, vitrine columns, primary names ----

def test_overview_network_change_only():
    ov = _load("overview_with_network.json")
    db.store_overview(ov)
    db.store_overview({**ov, "at": "2026-12-18T00:50:24.000Z"})
    assert len(_rows("SELECT * FROM network_overview_snapshots")) == 1
    r = _rows("SELECT * FROM network_overview_snapshots")[0]
    assert (r["names_held"], r["names_owners"], r["names_listed"], r["names_sales_elix_24h"]) == (1429, 42, 70, 5000000)
    assert (r["relay_owned"], r["relay_unowned"], r["relay_total"]) == (147, 109, 256)
    ov2 = {**ov, "at": "2026-12-18T00:51:00.000Z", "relay": {**ov["relay"], "poolElix": 1.0}}
    db.store_overview(ov2)
    assert len(_rows("SELECT * FROM network_overview_snapshots")) == 2


def test_overview_without_network_blocks_writes_nothing():
    ov = _load("overview_with_network.json")
    ov.pop("names"), ov.pop("relay")
    db.store_overview(ov)
    assert _rows("SELECT * FROM network_overview_snapshots") == []


def test_vitrine_new_columns_compared():
    ov = _load("overview_with_network.json")
    db.store_overview(ov)
    r = _rows("SELECT * FROM vitrine_treasury_snapshots")[0]
    assert (r["from_names_elix"], r["from_relay_elix"]) == (104543500, 19445198)
    db.store_overview({**ov, "at": "2026-12-18T00:50:24.000Z"})
    assert len(_rows("SELECT * FROM vitrine_treasury_snapshots")) == 1
    v = {**ov["vitrineTreasury"], "fromRelayElix": 1}
    db.store_overview({**ov, "at": "2026-12-18T00:51:00.000Z", "vitrineTreasury": v})
    assert len(_rows("SELECT * FROM vitrine_treasury_snapshots")) == 2


def test_primary_name_saved_when_snapshot_deduped():
    p = _load("player_owner_primary.json")
    q = {k: v for k, v in p.items()}
    q["player"] = {k: v for k, v in p["player"].items() if k != "primaryName"}
    db.store_player("owner", "2026-12-18T00:00:00.000Z", q, dedup_snapshot=True)
    assert _rows("SELECT * FROM player_primary_names") == []
    db.store_player("owner", "2026-12-18T00:01:00.000Z", p, dedup_snapshot=True)
    assert len(_rows("SELECT * FROM player_snapshots")) == 1
    assert _rows("SELECT username, primary_name FROM player_primary_names") == [
        {"username": "owner", "primary_name": "owner.elix"}]


def test_primary_name_none_ends_link():
    p = _load("player_owner_primary.json")
    db.store_player("owner", "2026-12-18T00:00:00.000Z", p)
    q = {**p, "player": {k: v for k, v in p["player"].items() if k != "primaryName"}}
    db.store_player("owner", "2026-12-18T00:05:00.000Z", q)
    rows = _rows("SELECT * FROM player_primary_names")
    assert len(rows) == 1 and rows[0]["last_seen_at"] == "2026-12-18T00:00:00.000Z"
    db.store_player("owner", "2026-12-18T00:10:00.000Z", {**p, "player": {**p["player"], "primaryName": "x.elix"}})
    db.store_player("owner", "2026-12-18T00:20:00.000Z", p)
    rows = {r["primary_name"]: r for r in _rows("SELECT * FROM player_primary_names")}
    assert set(rows) == {"owner.elix", "x.elix"}
    assert rows["x.elix"]["last_seen_at"] == "2026-12-18T00:10:00.000Z"
    assert rows["owner.elix"]["last_seen_at"] == "2026-12-18T00:20:00.000Z"
    assert rows["owner.elix"]["first_seen_at"] == "2026-12-18T00:00:00.000Z"
