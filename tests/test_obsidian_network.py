"""Network boards: Relays board logic over a fixture-built DB."""

import json
from pathlib import Path

import pytest

import db
import obsidian_network as on

FIX = Path(__file__).parent / "fixtures" / "network"
NOW = "2026-12-18T01:00:00.000Z"


def _load(name):
    return json.loads((FIX / name).read_text())


@pytest.fixture(autouse=True)
def _fresh_db(tmp_path, monkeypatch):
    monkeypatch.setattr(db, "DB_PATH", str(tmp_path / "test.db"))
    db.init_db()
    db.record_relay_sweep("2026-12-18T00:30:00.000Z")  # the 12-17 payout (12-18 00:00Z) is complete


def _detail(rid, alloc, day="2026-12-17", sales=()):
    db.store_relay_detail({"id": rid, "days": [{"day": day, "alloc": alloc}], "sales": list(sales)})


@pytest.fixture
def board_db():
    m = _load("relay_map.json")
    db.store_relay_map("2026-12-18T00:49:00.000Z", m, True)
    owned = {r["id"]: r["owner"] for r in m["relays"] if r["owner"]}
    for rid in (221, 4, 1):  # 221 is owner's; 4 and 1 are held
        _detail(rid, {221: 1000.0, 4: 300.0, 1: 200.0}[rid])
    _detail(245, 5000.0)  # unsold: share goes to the treasury
    _detail(2, 100.0)     # unsold
    return m, owned


def _run():
    with db.get_conn() as c:
        return on.compute_relays(c, NOW)


def test_headline_owned_only(board_db):
    h = _run()["headline"]
    # plots 221, 4, 1 are owned (1000+300+200); unsold 245 and 2 go to the treasury (5000+100)
    assert h["paid_last_payout_elix"] == 1500.0
    assert h["to_treasury_elix"] == 5100.0
    assert (h["owned"], h["total"], h["listed"]) == (147, 256, 4)
    assert h["payout_day"] == "2026-12-17"
    assert h["cheapest_unsold"] == {"plot": 37, "price": 11800, "hub": "vitrine", "ring": 3}


def test_by_hub_sums(board_db):
    b = _run()
    assert b["by_hub"] == [
        {"hub": "names", "paid_elix": 6000.0, "owners_elix": 1000.0, "treasury_elix": 5000.0},
        {"hub": "exchange", "paid_elix": 400.0, "owners_elix": 300.0, "treasury_elix": 100.0},
        {"hub": "vitrine", "paid_elix": 200.0, "owners_elix": 200.0, "treasury_elix": 0},
    ]
    h = b["headline"]
    assert sum(x["paid_elix"] for x in b["by_hub"]) == h["paid_last_payout_elix"] + h["to_treasury_elix"]
    assert b["days"] == [{"day": "2026-12-17", "paid_elix": 6600.0}]
    assert b["estimate_week_elix"] == pytest.approx(283551.2393511)


def test_partial_sweep_is_not_last_payout(board_db):
    _detail(4, 999.0, day="2026-12-18")  # new day on one plot, sweep record still older than 12-19 00:00Z
    b = _run()
    assert b["headline"]["payout_day"] == "2026-12-17"
    assert b["headline"]["paid_last_payout_elix"] == 1500.0
    assert [d["day"] for d in b["days"]] == ["2026-12-17"]
    db.record_relay_sweep("2026-12-19T00:30:00.000Z")
    assert _run()["headline"]["payout_day"] == "2026-12-18"


def test_no_sweep_record_is_collecting(board_db):
    with db.get_conn() as c:
        c.execute("DELETE FROM network_job_state WHERE job = 'relay_sweep'")
    b = _run()
    assert b["headline"]["payout_day"] is None and b["top_earners"] == [] and b["days"] == []


def test_payout_attributed_to_owner_at_payout_time():
    db.store_relay_map("2026-12-18T00:49:00.000Z", _load("relay_map.json"), True)
    _detail(4, 300.0, sales=[
        {"at": "2026-12-10T00:00:00Z", "kind": "claimed", "price": 20000, "by": "old.elix"},
        {"at": "2026-12-18T00:05:00Z", "kind": "sold", "price": 40000, "by": "new.elix"}])
    row = next(r for r in _run()["top_earners"] if r["plot"] == 4)
    assert row["owner"] == "old.elix"
    assert row["owner_paid_elix"] == 20000  # the claim that made old.elix owner, not the later resale
    assert row["earned_since_elix"] == 300.0  # 12-10 .. 12-17


def test_best_buys_sorted_by_pay_over_price(board_db):
    buys = _run()["best_buys"]
    assert buys[0]["plot"] == 245 and buys[0]["seller"] == "game"
    assert buys[0]["days_to_repay"] == pytest.approx(15200 / 5000.0)
    ratios = [(b["paid_elix"] or 0) / b["price_elix"] for b in buys]
    assert ratios == sorted(ratios, reverse=True)
    assert any(b["seller"] != "game" for b in buys)  # listed plots carry their owner


def test_zero_denominators_are_none():
    db.store_relay_map("2026-12-18T00:49:00.000Z", _load("relay_map.json"), True)
    _detail(4, 0.0)
    _detail(245, 0.0)
    b = _run()
    assert next(x for x in b["best_buys"] if x["plot"] == 245)["days_to_repay"] is None
    assert all(r["vs_est"] is None for r in b["top_earners"] if r["est_week_elix"] in (None, 0))
    with db.get_conn() as c:  # a plot with estimate 0
        c.execute("UPDATE relay_map_snapshots SET earn7d = 0 WHERE relay_id = 4")
    assert next(r for r in _run()["top_earners"] if r["plot"] == 4)["vs_est"] is None


def test_vs_est_hidden_without_estimate_basis():
    db.store_relay_map("2026-12-18T00:49:00.000Z", {**_load("relay_map.json"), "estimateBasis": "payouts"}, True)
    _detail(4, 300.0)
    b = _run()
    assert b["estimate_week_elix"] is None
    assert b["top_earners"][0]["vs_est"] is None


def test_empty_db_collecting():
    b = _run()
    assert b["top_earners"] == [] and b["best_buys"] == [] and b["by_hub"] == []
    assert b["collecting_since"] is None and b["closed"] is False
    assert b["headline"]["paid_last_payout_elix"] is None and b["headline"]["cheapest_unsold"] is None


def test_board_marks_closed():
    db.store_relay_map("2026-12-18T00:49:00.000Z", _load("relay_map.json"), True)
    db.set_network_closed("relay", True, "2026-12-18T00:50:00.000Z")
    assert _run()["closed"] is True
    db.set_network_closed("relay", False, "2026-12-18T01:00:00.000Z")
    assert _run()["closed"] is False


def test_elix_price_cash_latest():
    with db.get_conn() as c:
        c.execute("INSERT INTO snapshots (at, elix_price) VALUES ('2026-12-17T00:00:00Z', 0.5)")
        c.execute("INSERT INTO snapshots (at, elix_price) VALUES ('2026-12-18T00:00:00Z', 0.75)")
    assert _run()["headline"]["elix_price_cash"] == 0.75


# ---- Names board ----

def _link(user, name, at):
    with db.get_conn() as c:
        db.record_primary_name(c, user, name, at)


def _names():
    with db.get_conn() as c:
        return on.compute_names(c, NOW)


def _resolve(owner):
    with db.get_conn() as c:
        return on.resolve_player(c, owner)


def test_resolve_player_newest_wins():
    _link("old", "x.elix", "2026-12-01T00:00:00.000Z")
    _link("new", "x.elix", "2026-12-10T00:00:00.000Z")
    assert _resolve("x.elix") == "new"


def test_resolve_player_ends_on_change():
    _link("a", "x.elix", "2026-12-01T00:00:00.000Z")
    _link("a", "y.elix", "2026-12-05T00:00:00.000Z")
    assert _resolve("x.elix") is None and _resolve("y.elix") == "a"


def test_resolve_player_skips_confirmed_gone(monkeypatch):
    import poller
    _link("a", "x.elix", "2026-12-01T00:00:00.000Z")
    monkeypatch.setattr(poller, "_player_confirmed_gone", {"a"})
    assert _resolve("x.elix") is None


def test_n_code_unlinked():
    _link("a", "n_ab12.elix", "2026-12-01T00:00:00.000Z")
    assert _resolve("n_ab12") is None and _resolve(None) is None and _resolve("nobody.elix") is None


def _names_db():
    for f in ("names_name_fish.json", "names_name_k.json", "names_name_owner.json"):
        db.upsert_names_registry(_load(f), "2026-12-18T00:00:00.000Z")


def test_markup_uses_own_claim_price():
    _names_db()
    s = _names()["sales"]
    assert [(x["name"], x["seller"], x["buyer"], x["price_elix"], x["markup"]) for x in s] == [
        ("fish", "randomnumber.elix", "unsealed.elix", 5000000, 250)]


def test_spent_excludes_gifts():
    _names_db()
    db.store_names_events([
        {"name": "bcsportsbook", "kind": "registered", "at": "2026-12-02T00:00:00Z", "priceElix": 2500, "actor": "a.elix"},
        {"name": "bcsportsbook", "kind": "transferred", "at": "2026-12-03T00:00:00Z", "priceElix": None,
         "actor": "a.elix", "counterparty": "b.elix"}], "x")
    db.upsert_names_registry({"name": "bcsportsbook", "status": "active", "owner": "b.elix"}, "x")
    h = {x["owner"]: x for x in _names()["holders"]}
    assert h["b.elix"]["names"] == 1 and h["b.elix"]["spent_elix"] == 0
    assert h["unsealed.elix"]["spent_elix"] == 5000000  # bought fish
    assert [x["owner"] for x in _names()["holders"]][0] == "unsealed.elix"  # sorted by spend


def _market():
    db.store_names_market("2026-12-18T00:30:00.000Z", _load("names_stats.json"), _load("names_market_stats.json"),
                          _load("names_state.json"))


def test_prices_and_head_start_from_stored_state():
    assert _names()["prices"] is None and _names()["head_start_ends_at"] is None
    _market()
    n = _names()
    assert n["prices"]["5+"] == 2500 and n["head_start_ends_at"] == "2026-12-30T10:23:04.674Z"


def test_coming_free_lists_held_sorted():
    _names_db()
    _market()
    db.upsert_names_registry({"name": "ab", "status": "held", "heldUntil": "2026-12-20T00:00:00Z"}, "x")
    cf = _names()["coming_free"]
    assert [(c["name"], c["held_until"], c["price_elix"]) for c in cf] == [
        ("ab", "2026-12-20T00:00:00Z", 500000), ("k", "2026-12-30T10:23:04.674Z", 2000000)]


def test_names_headline_and_closed():
    _names_db()
    db.store_names_market("2026-12-18T00:30:00.000Z", _load("names_stats.json"), _load("names_market_stats.json"),
                          _load("names_state.json"))
    db.store_names_listings("2026-12-18T00:30:00.000Z", _load("names_market_p1.json")["listings"])
    _link("p", "unsealed.elix", "2026-12-01T00:00:00.000Z")
    h = _names()["headline"]
    assert (h["held_upstream"], h["owners"], h["listed"], h["to_treasury_elix"]) == (1429, 42, 70, 104543500)
    assert (h["seen"], h["resales"], h["resale_volume_elix"], h["linked_owners"]) == (3, 1, 5000000, 1)
    holders = _names()["holders"]
    assert (h["known_held"], h["known_owners"]) == (sum(x["names"] for x in holders), len(holders))
    assert 0 < h["known_held"] < h["held_upstream"]  # the board is a partial view; the page says so
    assert h["cheapest_ask_elix"] == min(l["priceElix"] for l in _load("names_market_p1.json")["listings"]) and _names()["closed"] is False
    db.set_network_closed("names", True, "2026-12-18T00:50:00.000Z")
    assert _names()["closed"] is True


def _payload(name="x.elix", **extra):
    return {"player": {"elixBalance": 1, **({"primaryName": name} if name != "<absent>" else {}), **extra}}


def test_null_primary_name_ends_link_absent_key_keeps_it():
    db.store_player("a", "2026-12-01T00:00:00.000Z", _payload("x.elix"))
    db.store_player("a", "2026-12-02T00:00:00.000Z", _payload("<absent>"))
    assert _resolve("x.elix") == "a"          # old-shape payload: link kept
    db.store_player("a", "2026-12-03T00:00:00.000Z", _payload(None))
    assert _resolve("x.elix") is None          # newer sweep says no primary name
    assert _resolve("") is None


def test_holders_player_as_of():
    _names_db()
    _link("p", "unsealed.elix", "2026-12-01T00:00:00.000Z")
    h = {x["owner"]: x for x in _names()["holders"]}
    assert h["unsealed.elix"]["player_as_of"] == "2026-12-01T00:00:00.000Z"
    assert h["owner.elix"]["player"] is None and h["owner.elix"]["player_as_of"] is None


def test_asks_follow_latest_market_snapshot():
    _market()
    db.store_names_listings("2026-12-18T00:30:00.000Z", _load("names_market_p1.json")["listings"])
    assert _names()["asks"]
    db.store_names_market("2026-12-18T01:30:00.000Z", _load("names_stats.json"), _load("names_market_stats.json"),
                          _load("names_state.json"))  # newer snapshot, no listings stored
    n = _names()
    assert n["asks"] == [] and n["headline"]["cheapest_ask_elix"] is None


def test_coming_free_null_held_until_last():
    db.upsert_names_registry({"name": "zz", "status": "held"}, "x")
    db.upsert_names_registry({"name": "aa", "status": "held", "heldUntil": "2026-12-20T00:00:00Z"}, "x")
    assert [c["name"] for c in _names()["coming_free"]] == ["aa", "zz"]


def test_player_names_lists_names_under_current_primary():
    _names_db()
    for n, owner in [("ab", "p.elix"), ("zz", "p.elix"), ("q", "other.elix")]:
        db.upsert_names_registry({"name": n, "status": "registered", "owner": owner}, "2026-12-18T00:00:00Z")
    _link("p", "p.elix", "2026-12-17T00:00:00.000Z")
    with db.get_conn() as c:
        out = on.player_names(c, "p")
        assert out["primary_name"] == "p.elix" and [x["name"] for x in out["names"]] == ["ab", "zz"]
        assert on.player_names(c, "nobody")["names"] == []


def test_primary_name_change_marks_old_owners_names_for_recheck():
    _names_db()
    db.upsert_names_registry({"name": "ab", "status": "registered", "owner": "old.elix"}, "2026-12-18T00:00:00Z")
    db.upsert_names_registry({"name": "cd", "status": "registered", "owner": "else.elix"}, "2026-12-18T00:00:00Z")
    with db.get_conn() as c:
        db.record_primary_name(c, "p", "old.elix", "2026-12-18T01:00:00Z")
        db.record_primary_name(c, "p", "old.elix", "2026-12-18T02:00:00Z")  # same name: nothing stale
    assert db.names_stale() == []
    with db.get_conn() as c:
        db.record_primary_name(c, "p", "new.elix", "2026-12-18T03:00:00Z")
    assert db.names_stale() == ["ab"]
