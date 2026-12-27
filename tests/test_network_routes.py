import pytest

from test_routes import _login_as_plain, _login_as_plain_pro

PRIV = ("player", "player_as_of", "owner_paid_elix", "earned_since_elix")


def _earner(i):
    return {"plot": i, "paid_elix": 10 - i, "player": f"p{i}", "owner_paid_elix": 5, "earned_since_elix": 7}


def _holder(i):
    return {"owner": f"n{i}.elix", "player": f"p{i}", "player_as_of": "2026-01-01", "names": 1, "spent_elix": i}


def _fake_relays(conn, now_iso):
    return {"generated_at": now_iso, "headline": {}, "by_hub": [], "estimate_week_elix": None, "days": [],
            "closed": False, "collecting_since": None,
            "top_earners": [_earner(i) for i in range(8)], "best_buys": [{"plot": 1}, {"plot": 2}]}


def _fake_names(conn, now_iso):
    return {"generated_at": now_iso, "headline": {}, "prices": None, "head_start_ends_at": None, "closed": False,
            "coming_free": [{"name": "a", "held_until": None, "price_elix": 1}] * 7,
            "holders": [_holder(i) for i in range(8)], "sales": [{"name": "a"}] * 7,
            "asks": [{"name": "a"}, {"name": "b"}]}


@pytest.fixture
def app_module(monkeypatch):
    import app as m

    monkeypatch.setitem(m._NETWORK_BOARDS, "relays", (_fake_relays, *m._NETWORK_BOARDS["relays"][1:]))
    monkeypatch.setitem(m._NETWORK_BOARDS, "names", (_fake_names, *m._NETWORK_BOARDS["names"][1:]))
    for c in m._network_caches.values():
        c.reset()
    return m


def test_requires_login(client, app_module):
    assert client.get("/api/obsidian/network/relays").status_code == 401
    assert client.get("/api/obsidian/network/names").status_code == 401


def test_unknown_board_404(client, app_module):
    _login_as_plain(client)
    assert client.get("/api/obsidian/network/nope").status_code == 404


def test_free_relays_withholds(client, app_module):
    _login_as_plain(client)
    body = client.get("/api/obsidian/network/relays").get_json()
    assert len(body["top_earners"]["rows"]) == 5 and body["top_earners"]["total"] == 8
    assert body["top_earners"]["locked"] is True
    assert all(k not in r for r in body["top_earners"]["rows"] for k in PRIV)
    assert body["best_buys"] == {"rows": [], "total": 2, "locked": True}


def test_pro_relays_full(client, app_module):
    _login_as_plain_pro(client)
    body = client.get("/api/obsidian/network/relays").get_json()
    assert len(body["top_earners"]["rows"]) == 8 and body["top_earners"]["rows"][0]["player"] == "p0"
    assert body["best_buys"] == {"rows": [{"plot": 1}, {"plot": 2}], "total": 2, "locked": False}


def test_free_view_does_not_mutate_cache(client, app_module):
    _login_as_plain_pro(client)
    assert client.get("/api/obsidian/network/relays").get_json()["top_earners"]["rows"][0]["player"] == "p0"
    import auth, db

    db.create_session("free-s", "free-player", False, auth._now_iso(), "2099-01-01T00:00:00.000Z")
    client.set_cookie(auth.SESSION_COOKIE, "free-s")
    free = client.get("/api/obsidian/network/relays").get_json()
    assert "player" not in free["top_earners"]["rows"][0]
    client.set_cookie(auth.SESSION_COOKIE, "test-plain-session")
    assert client.get("/api/obsidian/network/relays").get_json()["top_earners"]["rows"][0]["player"] == "p0"


def test_free_names_withholds_player_and_asks(client, app_module):
    _login_as_plain(client)
    body = client.get("/api/obsidian/network/names").get_json()
    assert len(body["holders"]["rows"]) == 5 and body["holders"]["total"] == 8
    assert all(k not in r for r in body["holders"]["rows"] for k in PRIV)
    assert len(body["coming_free"]["rows"]) == 5 and len(body["sales"]["rows"]) == 5
    assert body["asks"] == {"rows": [], "total": 2, "locked": True}


def _real_db_setup():
    import json
    from pathlib import Path

    import db

    fix = Path(__file__).parent / "fixtures" / "network"
    load = lambda n: json.loads((fix / n).read_text())  # noqa: E731
    db.record_relay_sweep("2026-12-18T00:30:00.000Z")
    db.store_relay_map("2026-12-18T00:49:00.000Z", load("relay_map.json"), True)
    db.store_relay_detail(load("relay_221.json"))  # plot 221: owner owner.elix, a day's allocation
    db.upsert_names_registry(load("names_name_owner.json"), "2026-12-18T00:00:00.000Z")
    db.store_names_market("2026-12-18T00:30:00.000Z", load("names_stats.json"), load("names_market_stats.json"),
                          load("names_state.json"))
    with db.get_conn() as c:
        db.record_primary_name(c, "owneruser", "owner.elix", "2026-12-18T00:00:00.000Z")
    import app

    for cache in app._network_caches.values():
        cache.reset()


def _walk_keys(o):
    if isinstance(o, dict):
        for k, v in o.items():
            yield k
            yield from _walk_keys(v)
    elif isinstance(o, list):
        for v in o:
            yield from _walk_keys(v)


def _boards(client):
    return (client.get("/api/obsidian/network/relays").get_json(), client.get("/api/obsidian/network/names").get_json())


def test_real_compute_free_has_no_player_keys(client):
    _real_db_setup()
    _login_as_plain(client)
    relays, names = _boards(client)
    assert relays["top_earners"]["rows"] and names["holders"]["rows"]  # the real boards carry data
    for body in (relays, names):
        assert not set(PRIV) & set(_walk_keys(body))
    assert names["asks"]["locked"] is True


def test_real_compute_pro_has_player(client):
    _real_db_setup()
    _login_as_plain_pro(client)
    relays, names = _boards(client)
    assert relays["top_earners"]["rows"][0]["player"] == "owneruser"
    assert [h["player"] for h in names["holders"]["rows"]] == ["owneruser"]
    assert names["asks"]["locked"] is False and isinstance(names["asks"]["rows"], list)


def test_player_names_route_is_pro_only(client):
    import auth, db

    assert client.get("/api/player/p/names").status_code == 401
    db.create_session("free-s", "free-player", False, auth._now_iso(), "2099-01-01T00:00:00.000Z")
    client.set_cookie(auth.SESSION_COOKIE, "free-s")
    assert client.get("/api/player/p/names").get_json() == {"locked": True, "primary_name": None, "as_of": None, "names": []}
    _login_as_plain_pro(client)
    body = client.get("/api/player/p/names").get_json()
    assert body["locked"] is False and body["names"] == []
