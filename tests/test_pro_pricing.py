import pytest

P = 20.89219353
NOW = "2026-12-10T12:00:00.000Z"


def _seed_snapshot(at, price):
    import db
    with db.get_conn() as conn:
        conn.execute("INSERT INTO snapshots (at, elix_price) VALUES (?, ?)", (at, price))


def _login(client, playfab_id="plain-player"):
    import auth, db
    db.create_session("plain-s", playfab_id, False, auth._now_iso(), "2099-01-01T00:00:00.000Z")
    client.set_cookie(auth.SESSION_COOKIE, "plain-s")


def test_round_up_sig():
    from pro_pricing import round_up_sig
    assert round_up_sig(95_731.2) == 95_800
    assert round_up_sig(574_385.0) == 575_000
    assert round_up_sig(1_914_592.0) == 1_920_000
    assert round_up_sig(95_800) == 95_800


def test_elix_for_cash_today():
    from pro_pricing import elix_for_cash
    assert elix_for_cash(2_000_000, P) == 95_800
    assert elix_for_cash(12_000_000, P) == 575_000
    assert elix_for_cash(40_000_000, P) == 1_920_000


def test_site_never_cheaper_than_app():
    import config
    from pro_pricing import elix_for_cash
    for p in [0.5, 7.3, P, 133.7]:
        for cash, _days in config.PRO_PLANS.values():
            assert elix_for_cash(cash, p) * p >= cash


def test_price_freshness_is_ten_minutes(client):
    import pro_pricing
    _seed_snapshot("2026-12-10T11:49:00.000Z", P)  # 11 min old
    assert pro_pricing.current_elix_price(NOW) is None
    _seed_snapshot("2026-12-10T11:51:00.000Z", P)
    assert pro_pricing.current_elix_price(NOW) == P


def test_price_far_from_24h_median_is_refused(client):
    import pro_pricing
    for h in range(1, 13):
        _seed_snapshot(f"2026-12-10T{h - 1:02d}:30:00.000Z", P)
    _seed_snapshot("2026-12-10T11:58:00.000Z", P * 1.6)
    assert pro_pricing.current_elix_price(NOW) is None
    with pytest.raises(pro_pricing.PriceUnavailable):
        pro_pricing.quote("week", NOW)
    _seed_snapshot("2026-12-10T11:59:00.000Z", P * 1.4)  # within 50%
    assert pro_pricing.current_elix_price(NOW) == P * 1.4


def test_price_sanity_needs_ten_samples(client):
    import pro_pricing
    for h in range(8):
        _seed_snapshot(f"2026-12-10T{h:02d}:30:00.000Z", P)
    _seed_snapshot("2026-12-10T11:58:00.000Z", P * 3)
    assert pro_pricing.current_elix_price(NOW) == P * 3  # 9 samples: no median check


def test_checkout_records_quote(client, monkeypatch):
    import auth, db, payments
    monkeypatch.setattr(auth, "_now_iso", lambda: NOW)
    _seed_snapshot("2026-12-10T11:55:00.000Z", P)
    calls = []

    def fake_start(purpose, amount, **kw):
        calls.append(amount)
        return {"id": "req-q", "deepLink": "game://pay/req-q", "expiresAt": "2026-12-10T13:00:00.000Z"}

    monkeypatch.setattr(payments, "start_transfer_request", fake_start)
    out = auth.start_pro_checkout("pid-1", "1.2.3.4", "week")
    assert calls == [575_000]
    assert out["amount_elix"] == 575_000
    row = db.get_pro_purchase("req-q")
    assert row["amount_elix"] == 575000
    assert row["cash_anchor"] == 12000000
    assert row["elix_price_used"] == P


def test_checkout_refuses_stale_elix_price(client, monkeypatch):
    import auth, payments
    monkeypatch.setattr(auth, "_now_iso", lambda: NOW)
    _login(client)
    _seed_snapshot("2026-12-10T11:29:00.000Z", P)  # 31 min old
    called = []
    monkeypatch.setattr(payments, "start_transfer_request", lambda *a, **k: called.append(1))
    r = client.post("/api/pro/checkout", json={"plan": "week"})
    assert r.status_code == 503
    assert r.get_json() == {"error": "price_unavailable"}
    assert called == []


def test_plans_route(client, monkeypatch):
    import auth
    monkeypatch.setattr(auth, "_now_iso", lambda: NOW)
    _login(client)
    _seed_snapshot("2026-12-10T11:55:00.000Z", P)
    r = client.get("/api/pro/plans")
    assert r.status_code == 200
    body = r.get_json()
    assert [(p["plan"], p["cash"], p["days"], p["elix"]) for p in body["plans"]] == [
        ("day", 2_000_000, 1, 95_800),
        ("week", 12_000_000, 7, 575_000),
        ("month", 40_000_000, 30, 1_920_000),
    ]
    assert body["elix_price"] == P


def test_plans_route_price_unavailable(client, monkeypatch):
    _login(client)
    r = client.get("/api/pro/plans")
    assert r.status_code == 503
    assert r.get_json() == {"error": "price_unavailable"}


def test_quote_unknown_plan(client):
    import pro_pricing
    with pytest.raises(ValueError):
        pro_pricing.quote("decade", NOW)
