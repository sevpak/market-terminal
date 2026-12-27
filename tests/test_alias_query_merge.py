import db


def _isolate(tmp_path, monkeypatch):
    monkeypatch.setattr(db, "DB_PATH", str(tmp_path / "test.db"))
    db.init_db()


def _snap(u, ts, elix, pf):
    with db.get_conn() as conn:
        conn.execute(
            "INSERT OR IGNORE INTO player_snapshots (username, fetched_at, elix_balance, portfolio_elix) "
            "VALUES (?, ?, ?, ?)",
            (u, ts, elix, pf),
        )


def _hold(u, ts, ticker, bal):
    with db.get_conn() as conn:
        conn.execute(
            "INSERT OR IGNORE INTO player_holdings (username, fetched_at, ticker, name, balance, price, value_elix) "
            "VALUES (?, ?, ?, ?, ?, ?, ?)",
            (u, ts, ticker, ticker, bal, 1.0, bal),
        )


def _dex(u, ts, ticker):
    with db.get_conn() as conn:
        conn.execute(
            "INSERT OR IGNORE INTO dex_feed (at, trader, anonymous, buyback, side, ticker, token_amount, elix_amount, price) "
            "VALUES (?, ?, 0, 0, 'buy', ?, 1.0, 1.0, 1.0)",
            (ts, u, ticker),
        )


def _elix(u, ts, elix_amt):
    with db.get_conn() as conn:
        conn.execute(
            "INSERT OR IGNORE INTO elix_feed (at, trader, side, elix, cash) VALUES (?, ?, 'buy', ?, ?)",
            (ts, u, elix_amt, elix_amt),
        )


def _approve(old, new):
    db.record_rename_candidate(old, new, 90.0, 90.0, 90.0)
    db.approve_rename(old, "owner", "2026-09-10T00:00:00Z")


def test_player_history_merges_both_names(tmp_path, monkeypatch):
    _isolate(tmp_path, monkeypatch)
    _snap("oldn", "2026-09-01T00:00:00Z", 100.0, 100.0)
    _snap("newn", "2026-09-08T00:00:00Z", 200.0, 200.0)
    _approve("oldn", "newn")
    hist = db.player_history("newn")
    assert len(hist) == 2
    # queried by the OLD name too -> same merged history
    assert len(db.player_history("oldn")) == 2


def test_latest_player_holdings_uses_newest_across_alias_set(tmp_path, monkeypatch):
    _isolate(tmp_path, monkeypatch)
    _hold("oldn", "2026-09-01T00:00:00Z", "AAA", 10.0)
    _hold("newn", "2026-09-08T00:00:00Z", "BBB", 5.0)
    _approve("oldn", "newn")
    latest = db.latest_player_holdings("newn")
    assert {h["ticker"] for h in latest} == {"BBB"}


def test_known_players_dedupes_to_canonical(tmp_path, monkeypatch):
    _isolate(tmp_path, monkeypatch)
    _snap("oldn", "2026-09-01T00:00:00Z", 100.0, 100.0)
    _snap("newn", "2026-09-08T00:00:00Z", 200.0, 200.0)
    _snap("unrelated", "2026-09-08T00:00:00Z", 1.0, 1.0)
    _approve("oldn", "newn")
    players = db.known_players()
    assert "oldn" not in players
    assert "newn" in players
    assert "unrelated" in players


def test_dex_and_elix_trades_for_trader_span_alias_set(tmp_path, monkeypatch):
    _isolate(tmp_path, monkeypatch)
    _dex("oldn", "2026-09-01T00:00:00Z", "AAA")
    _dex("newn", "2026-09-08T00:00:00Z", "BBB")
    _elix("oldn", "2026-09-01T01:00:00Z", 11.0)
    _elix("newn", "2026-09-08T01:00:00Z", 22.0)
    _approve("oldn", "newn")
    assert {t["ticker"] for t in db.dex_trades_for_trader("newn")} == {"AAA", "BBB"}
    assert {t["elix"] for t in db.elix_trades_for_trader("newn")} == {11.0, 22.0}


def test_feed_page_trader_filter_spans_alias_set(tmp_path, monkeypatch):
    _isolate(tmp_path, monkeypatch)
    _dex("oldn", "2026-09-01T00:00:00Z", "AAA")
    _dex("newn", "2026-09-08T00:00:00Z", "BBB")
    _approve("oldn", "newn")
    rows, total = db.feed_page(None, "newn", 1, 50)
    assert {r["ticker"] for r in rows} == {"AAA", "BBB"}
    assert total == 2


def test_no_link_behaviour_unchanged(tmp_path, monkeypatch):
    _isolate(tmp_path, monkeypatch)
    _snap("solo", "2026-09-01T00:00:00Z", 100.0, 100.0)
    assert len(db.player_history("solo")) == 1
    assert db.known_players() == ["solo"]


def test_case_only_variant_resolves_to_same_data_without_a_link(tmp_path, monkeypatch):
    # A case-only rename (e.g. "vitzy" -> "Vitzy") never produces the upstream
    # 404 detect_rename_candidates() relies on, so it's never linked -- these
    # queries must still treat it as the same account on their own.
    _isolate(tmp_path, monkeypatch)
    _snap("vitzy", "2026-09-01T00:00:00Z", 100.0, 100.0)
    _hold("vitzy", "2026-09-01T00:00:00Z", "AAA", 10.0)
    _dex("vitzy", "2026-09-01T00:00:00Z", "AAA")
    _elix("vitzy", "2026-09-01T01:00:00Z", 11.0)

    assert len(db.player_history("Vitzy")) == 1
    assert {h["ticker"] for h in db.latest_player_holdings("Vitzy")} == {"AAA"}
    assert {t["ticker"] for t in db.dex_trades_for_trader("Vitzy")} == {"AAA"}
    assert {t["elix"] for t in db.elix_trades_for_trader("Vitzy")} == {11.0}


# --- Regression pin: with NO cut-over link, every alias caller returns exactly what it
# returned before cut-overs existed (b59bf25). Written and run against the old code first.

_GROUP = ["old1", "mid", "new", "NEW"]   # old1 -> mid -> new (flattened), NEW = case-only variant of new


def _golden_seed(tmp_path, monkeypatch):
    _isolate(tmp_path, monkeypatch)
    rows = [("old1", "2026-08-01", "AAA"), ("mid", "2026-08-15", "BBB"), ("new", "2026-09-01", "CCC"),
            ("NEW", "2026-09-20", "DDD"), ("other", "2026-09-02", "EEE")]
    for i, (u, day, tk) in enumerate(rows, start=1):
        _snap(u, f"{day}T00:00:00Z", 100.0 * i, 110.0 * i)
        _hold(u, f"{day}T00:00:00Z", tk, float(i))
        _dex(u, f"{day}T01:00:00Z", tk)
        _elix(u, f"{day}T02:00:00Z", 10.0 * i)
    with db.get_conn() as conn:   # a closing sell so the P&L replay has something to merge
        conn.execute(
            "INSERT INTO dex_feed (at, trader, anonymous, buyback, side, ticker, token_amount, elix_amount, price) "
            "VALUES ('2026-09-25T01:00:00Z', 'old1', 0, 0, 'sell', 'AAA', 1.0, 3.0, 3.0)"
        )
    _approve("old1", "mid")
    _approve("mid", "new")
    db.record_rename_candidate("pend", "new", 90.0, 90.0, 90.0)   # pending and rejected links: no effect
    db.record_rename_candidate("rej", "new", 90.0, 90.0, 90.0)
    db.reject_rename("rej", "owner", "2026-09-11T00:00:00Z")
    for u, ref in (("U", "old1"), ("U", "mid"), ("U", "other"), ("U", "pend")):
        db.add_starred(u, "player", ref, "2026-09-12T00:00:00Z")


def _golden_view(x):
    rows, total = db.feed_page(None, x, 1, 50)
    return {
        "history": [(h["fetched_at"], h["elix_balance"], h["portfolio_elix"]) for h in db.player_history(x)],
        "holdings": [(h["username"], h["ticker"], h["balance"]) for h in db.latest_player_holdings(x)],
        "dex": [(t["at"], t["trader"], t["ticker"]) for t in db.dex_trades_for_trader(x)],
        "elix": [(t["at"], t["trader"], t["elix"]) for t in db.elix_trades_for_trader(x)],
        "feed": [(r["at"], r["trader"], r["kind"]) for r in rows],
        "feed_total": total,
        "canonical": db.canonical_username(x),
        "alias_set": sorted(db.resolve_alias_set(x)),
    }


_GOLDEN_GROUP = {
    "alias_set": ["mid", "new", "old1"],
    "dex": [("2026-09-25T01:00:00Z", "old1", "AAA"), ("2026-09-20T01:00:00Z", "NEW", "DDD"),
            ("2026-09-01T01:00:00Z", "new", "CCC"), ("2026-08-15T01:00:00Z", "mid", "BBB"),
            ("2026-08-01T01:00:00Z", "old1", "AAA")],
    "elix": [("2026-09-20T02:00:00Z", "NEW", 40.0), ("2026-09-01T02:00:00Z", "new", 30.0),
             ("2026-08-15T02:00:00Z", "mid", 20.0), ("2026-08-01T02:00:00Z", "old1", 10.0)],
    "feed": [("2026-09-25T01:00:00Z", "old1", "dex"), ("2026-09-20T02:00:00Z", "NEW", "elix"),
             ("2026-09-20T01:00:00Z", "NEW", "dex"), ("2026-09-01T02:00:00Z", "new", "elix"),
             ("2026-09-01T01:00:00Z", "new", "dex"), ("2026-08-15T02:00:00Z", "mid", "elix"),
             ("2026-08-15T01:00:00Z", "mid", "dex"), ("2026-08-01T02:00:00Z", "old1", "elix"),
             ("2026-08-01T01:00:00Z", "old1", "dex")],
    "feed_total": 9,
    "history": [("2026-08-01T00:00:00Z", 100.0, 110.0), ("2026-08-15T00:00:00Z", 200.0, 220.0),
                ("2026-09-01T00:00:00Z", 300.0, 330.0), ("2026-09-20T00:00:00Z", 400.0, 440.0)],
    "holdings": [("NEW", "DDD", 4.0)],
}
_GOLDEN_CANONICAL = {"old1": "new", "mid": "new", "new": "new", "NEW": "NEW"}
_GOLDEN_TOP_ROWS = [
    {"username": "other", "elix_balance": 500.0, "portfolio_elix": 550.0, "fetched_at": "2026-09-02T00:00:00Z"},
    {"username": "NEW", "elix_balance": 400.0, "portfolio_elix": 440.0, "fetched_at": "2026-09-20T00:00:00Z"},
    {"username": "new", "elix_balance": 300.0, "portfolio_elix": 330.0, "fetched_at": "2026-09-01T00:00:00Z"},
]
_GOLDEN_REPLAY = {
    "new": {"trader": "new", "realized_pnl_elix": 2.0, "buy_volume_elix": 4.0, "sell_volume_elix": 3.0,
            "trades": 5, "tokens_traded": 4, "closing_sells": 1, "win_rate_pct": 100.0,
            "best_token": {"ticker": "AAA", "realized_pnl_elix": 2.0},
            "worst_token": {"ticker": "AAA", "realized_pnl_elix": 2.0},
            "unmatched_sell_elix": 0.0, "basis_coverage_pct": 100.0},
    "other": {"trader": "other", "realized_pnl_elix": 0, "buy_volume_elix": 1.0, "sell_volume_elix": 0.0,
              "trades": 1, "tokens_traded": 1, "closing_sells": 0, "win_rate_pct": None,
              "best_token": None, "worst_token": None, "unmatched_sell_elix": 0.0, "basis_coverage_pct": None},
}


def test_no_cutover_results_are_unchanged(tmp_path, monkeypatch):
    import obsidian_traders
    _golden_seed(tmp_path, monkeypatch)
    for x in _GROUP:
        want = dict(_GOLDEN_GROUP, canonical=_GOLDEN_CANONICAL[x])
        if x == "NEW":   # a case-only variant is its own spelling in the alias set
            want["alias_set"] = ["NEW", "mid", "old1"]
        assert _golden_view(x) == want, x
    other = _golden_view("other")
    assert other["alias_set"] == ["other"] and other["canonical"] == "other"
    assert other["history"] == [("2026-09-02T00:00:00Z", 500.0, 550.0)]
    assert other["holdings"] == [("other", "EEE", 5.0)]
    assert other["dex"] == [("2026-09-02T01:00:00Z", "other", "EEE")]
    assert other["elix"] == [("2026-09-02T02:00:00Z", "other", 50.0)]
    assert other["feed_total"] == 2
    assert db.known_players() == ["NEW", "new", "other"]
    assert db.top_elix_holders() == {"elix": _GOLDEN_TOP_ROWS, "portfolio": _GOLDEN_TOP_ROWS}
    assert obsidian_traders.replay(*obsidian_traders.load_trades()) == _GOLDEN_REPLAY
    for x in ("pend", "rej"):   # a pending/rejected link merges nothing
        assert db.resolve_alias_set(x) == [x] and db.canonical_username(x) == x
    assert [s["ref"] for s in db.list_starred("U")] == ["new", "other", "pend"]
    db.remove_starred("U", "player", "new")   # unstars every name in the group
    assert [s["ref"] for s in db.list_starred("U")] == ["other", "pend"]
    # app.py's past_usernames expression
    assert sorted(n for n in db.resolve_alias_set("new") if n not in ("new", "NEW")) == ["mid", "old1"]


# --- cut-over (valid_until): alias_set / alias_where / set_link_cutover -------------------

CUT = "2026-11-01T00:00:00"


def _cut(old="A", canon="C", at=CUT):
    _approve(old, canon)
    assert db.set_link_cutover(old, at, "owner") == "ok"


def test_alias_set_without_cutover_matches_old_behaviour(tmp_path, monkeypatch):
    _isolate(tmp_path, monkeypatch)
    _approve("oldn", "newn")
    a = db.alias_set("oldn")
    assert a.canonical == "newn" and set(a.names) == {"oldn", "newn"} and a.before == [] and a.after == []
    assert "<" not in db.alias_where(a, "trader", "at")[0]
    assert db.alias_set("solo").names == ["solo"]


def test_cutover_old_name_is_its_own_player(tmp_path, monkeypatch):
    _isolate(tmp_path, monkeypatch)
    _snap("A", "2026-10-01T00:00:00Z", 1.0, 1.0)
    _snap("C", "2026-10-01T00:00:00Z", 1.0, 1.0)
    _cut()
    assert db.canonical_username("A") == "A"
    a = db.alias_set("A")
    assert a.canonical == "A" and a.names == [] and a.after == [("A", CUT)] and a.before == []
    c = db.alias_set("C")
    assert c.before == [("A", CUT)] and c.names == ["C"]
    players = db.known_players()
    assert "A" in players and "C" in players
    assert set(db.resolve_alias_set("C")) == {"A", "C"}   # display only: past names still list


def test_cutover_boundary_across_time_formats(tmp_path, monkeypatch):
    _isolate(tmp_path, monkeypatch)
    times = ["2026-10-31T23:59:59.999Z", "2026-11-01T00:00:00Z",
             "2026-11-01T00:00:00.000+00:00", "2026-11-01T00:00:01+00:00"]
    for i, t in enumerate(times):
        _dex("A", t, f"T{i}")
    _cut()
    assert [r["at"] for r in db.dex_trades_for_trader("C")] == [times[0]]
    assert sorted(r["at"] for r in db.dex_trades_for_trader("A")) == sorted(times[1:])


def test_approve_does_not_hop_through_a_cutover_link(tmp_path, monkeypatch):
    _isolate(tmp_path, monkeypatch)
    _cut()
    db.record_rename_candidate("Z", "A", 90.0, 90.0, 90.0)
    assert db.approve_rename("Z", "owner", "2026-11-02T00:00:00Z") == "A"


def test_cutover_refused_for_same_account(tmp_path, monkeypatch):
    _isolate(tmp_path, monkeypatch)
    pid = "0123456789ABCDEF"
    db.record_player_ids("hall_of_tape", [(pid, "A"), (pid, "C")], "2026-10-01T00:00:00Z")
    _approve("A", "C")
    db.refresh_link_evidence()
    assert db.set_link_cutover("A", CUT, "owner") == "same_account"
    assert db.set_link_cutover("A", None, "owner") == "ok"


def test_cutover_requires_an_approved_link(tmp_path, monkeypatch):
    _isolate(tmp_path, monkeypatch)
    db.record_rename_candidate("A", "C", 90.0, 90.0, 90.0)
    assert db.set_link_cutover("A", CUT, "owner") == "not_approved"
    assert db.set_link_cutover("nobody", CUT, "owner") == "not_found"


def test_cutover_moves_existing_stars_to_the_canonical_name(tmp_path, monkeypatch):
    _isolate(tmp_path, monkeypatch)
    for uid, ref in (("U", "A"), ("V", "A"), ("V", "C")):
        db.add_starred(uid, "player", ref, "2026-10-01T00:00:00Z")
    db.add_starred("U", "token", "A", "2026-10-01T00:00:00Z")   # a token named like the player stays put
    db.record_rename_candidate("A", "C", 90.0, 90.0, 90.0)
    assert db.set_link_cutover("A", CUT, "owner") == "not_approved"   # pending: moves nothing
    with db.get_conn() as conn:
        assert conn.execute("SELECT COUNT(*) FROM starred WHERE kind = 'player' AND ref = 'A'").fetchone()[0] == 2
    db.approve_rename("A", "owner", "2026-09-10T00:00:00Z")
    assert db.set_link_cutover("A", CUT, "owner") == "ok"
    assert [s["ref"] for s in db.list_starred("U") if s["kind"] == "player"] == ["C"]
    with db.get_conn() as conn:
        assert [r["ref"] for r in conn.execute("SELECT ref FROM starred WHERE playfab_id = 'V'")] == ["C"]
        assert conn.execute("SELECT COUNT(*) FROM starred WHERE kind = 'player' AND ref = 'A'").fetchone()[0] == 0
        assert conn.execute("SELECT COUNT(*) FROM starred WHERE kind = 'token' AND ref = 'A'").fetchone()[0] == 1
    db.add_starred("V", "player", "A", "2026-11-05T00:00:00Z")   # the new holder's star stays on A
    assert "A" in [s["ref"] for s in db.list_starred("V")]
    assert db.set_link_cutover("A", None, "owner") == "ok"       # clearing moves nothing
    with db.get_conn() as conn:
        assert conn.execute("SELECT COUNT(*) FROM starred WHERE kind = 'player' AND ref = 'A'").fetchone()[0] == 1


def test_cutover_rejects_bad_time(tmp_path, monkeypatch):
    _isolate(tmp_path, monkeypatch)
    _approve("A", "C")
    for bad in ("2026-11-01", "2026-11-01T00:00:00Z", "2026-13-01T00:00:00", "2026-11-01 00:00:00"):
        assert db.set_link_cutover("A", bad, "owner") == "bad_time", bad


# --- every alias caller honours a cut-over (T3) -------------------------------------------


def _split_seed():
    """A: original player's rows in Oct, the name's new holder's rows in Nov.
    C: the original player's current name. Cut-over at 2026-11-01."""
    for u, ts, elix in (("A", "2026-10-15T00:00:00Z", 100.0), ("A", "2026-11-15T00:00:00Z", 900.0),
                        ("C", "2026-10-20T00:00:00Z", 300.0), ("C", "2026-11-10T00:00:00Z", 400.0)):
        _snap(u, ts, elix, elix)
    _hold("A", "2026-10-15T00:00:00Z", "OCT", 1.0)
    _hold("A", "2026-11-15T00:00:00Z", "NOV", 9.0)
    _hold("C", "2026-11-10T00:00:00Z", "CCC", 4.0)
    for u, ts, tk in (("A", "2026-10-15T01:00:00Z", "T1"), ("A", "2026-11-15T01:00:00Z", "T2"),
                      ("C", "2026-10-20T01:00:00Z", "T3")):
        _dex(u, ts, tk)
    for u, ts, amt in (("A", "2026-10-15T02:00:00Z", 11.0), ("A", "2026-11-15T02:00:00Z", 22.0),
                       ("C", "2026-10-20T02:00:00Z", 33.0)):
        _elix(u, ts, amt)
    _cut()


def test_cutover_splits_every_caller(tmp_path, monkeypatch):
    _isolate(tmp_path, monkeypatch)
    _split_seed()
    assert [h["elix_balance"] for h in db.player_history("C")] == [100.0, 300.0, 400.0]
    assert [h["elix_balance"] for h in db.player_history("A")] == [900.0]
    assert {h["ticker"] for h in db.latest_player_holdings("C")} == {"CCC"}   # never the Nov A row
    assert {h["ticker"] for h in db.latest_player_holdings("A")} == {"NOV"}
    assert {t["ticker"] for t in db.dex_trades_for_trader("C")} == {"T1", "T3"}
    assert {t["ticker"] for t in db.dex_trades_for_trader("A")} == {"T2"}
    assert {t["elix"] for t in db.elix_trades_for_trader("C")} == {11.0, 33.0}
    assert {t["elix"] for t in db.elix_trades_for_trader("A")} == {22.0}
    rows_c, total_c = db.feed_page(None, "C", 1, 50)
    rows_a, total_a = db.feed_page(None, "A", 1, 50)
    assert (total_c, total_a) == (4, 2)
    assert {(r["kind"], r["at"][:10]) for r in rows_a} == {("dex", "2026-11-15"), ("elix", "2026-11-15")}
    holders = {r["username"]: r["elix_balance"] for r in db.top_elix_holders()["elix"]}
    assert holders == {"A": 900.0, "C": 400.0}


def test_inbound_link_to_a_cutover_name_does_not_leak_the_original_players_rows(tmp_path, monkeypatch):
    _isolate(tmp_path, monkeypatch)
    _split_seed()   # A -> C cut over at CUT
    _dex("Z", "2026-10-25T01:00:00Z", "TZ")
    _elix("Z", "2026-10-25T02:00:00Z", 77.0)
    db.record_rename_candidate("Z", "A", 90.0, 90.0, 90.0)
    assert db.approve_rename("Z", "owner", "2026-11-02T00:00:00Z") == "A"
    a = db.alias_set("Z")
    assert a.canonical == "A" and a.names == ["Z"] and a.after == [("A", CUT)]
    assert {t["ticker"] for t in db.dex_trades_for_trader("Z")} == {"T2", "TZ"}   # never A's Oct row (T1)
    assert {t["elix"] for t in db.elix_trades_for_trader("Z")} == {22.0, 77.0}
    rows, total = db.feed_page(None, "Z", 1, 50)
    assert total == 4 and all(r["at"] >= CUT or r["trader"] == "Z" for r in rows)
    assert {t["ticker"] for t in db.dex_trades_for_trader("C")} == {"T1", "T3"}   # C unchanged
    assert [h["elix_balance"] for h in db.player_history("C")] == [100.0, 300.0, 400.0]


def test_clearing_a_cutover_repoints_inbound_links(tmp_path, monkeypatch):
    _isolate(tmp_path, monkeypatch)
    _cut()
    db.record_rename_candidate("Z", "A", 90.0, 90.0, 90.0)
    db.approve_rename("Z", "owner", "2026-11-02T00:00:00Z")
    assert db.canonical_username("Z") == "A"
    assert db.set_link_cutover("A", None, "owner") == "ok"
    assert db.canonical_username("Z") == "C" and db.canonical_username("A") == "C"
    assert set(db.alias_set("Z").names) == {"A", "C", "Z"}
    assert set(db.alias_set("C").names) == {"A", "C", "Z"}


def test_resetting_a_cutover_moves_stars_only_the_first_time(tmp_path, monkeypatch):
    _isolate(tmp_path, monkeypatch)
    _approve("A", "C")
    db.add_starred("U", "player", "A", "2026-10-01T00:00:00Z")   # the original player's star
    assert db.set_link_cutover("A", CUT, "owner") == "ok"        # first application: moves it
    db.add_starred("V", "player", "A", "2026-11-05T00:00:00Z")   # the new holder's star
    assert db.set_link_cutover("A", "2026-11-03T00:00:00", "owner") == "ok"   # re-set: moves nothing
    with db.get_conn() as conn:
        assert [r["playfab_id"] for r in conn.execute("SELECT playfab_id FROM starred WHERE ref = 'A'")] == ["V"]
        assert [r["playfab_id"] for r in conn.execute("SELECT playfab_id FROM starred WHERE ref = 'C'")] == ["U"]


def test_cutover_refused_when_the_stored_verdict_is_missing_but_ids_show_same_account(tmp_path, monkeypatch):
    _isolate(tmp_path, monkeypatch)
    _approve("A", "C")
    pid = "0123456789ABCDEF"
    db.record_player_ids("hall_of_tape", [(pid, "A"), (pid, "C")], "2026-10-01T00:00:00Z")
    with db.get_conn() as conn:   # a link approved before evidence existed
        conn.execute("UPDATE player_identity_links SET id_verdict = NULL")
    assert db.set_link_cutover("A", CUT, "owner") == "same_account"


def test_top_elix_holders_drops_a_cutover_name_whose_latest_row_predates_the_cutover(tmp_path, monkeypatch):
    _isolate(tmp_path, monkeypatch)
    _snap("A", "2026-10-15T00:00:00Z", 100.0, 100.0)   # the original player's last row under the old name
    _snap("C", "2026-11-10T00:00:00Z", 400.0, 400.0)
    _cut()
    assert [r["username"] for r in db.top_elix_holders()["elix"]] == ["C"]


def test_alias_where_uses_the_trader_index(tmp_path, monkeypatch):
    _isolate(tmp_path, monkeypatch)
    _approve("A", "C")
    _approve("Z", "C")
    assert db.set_link_cutover("A", CUT, "owner") == "ok"
    where, params = db.alias_where(db.alias_set("C"), "trader", "at")
    with db.get_conn() as conn:
        for table, index in (("dex_feed", "idx_dex_feed_trader"), ("elix_feed", "idx_elix_feed_trader")):
            plan = " ".join(r["detail"] for r in conn.execute(
                f"EXPLAIN QUERY PLAN SELECT * FROM {table} WHERE {where}", params))
            assert index in plan, plan
            assert f"SCAN {table}" not in plan, plan


def test_remove_starred_keeps_the_new_holders_star(tmp_path, monkeypatch):
    _isolate(tmp_path, monkeypatch)
    _cut()
    db.add_starred("U", "player", "A", "2026-11-05T00:00:00Z")   # the new holder of A
    db.add_starred("U", "player", "C", "2026-11-05T00:00:00Z")
    db.remove_starred("U", "player", "C")
    assert [s["ref"] for s in db.list_starred("U")] == ["A"]


def test_alias_callers_tripwire():
    """A new merge reader must use alias_where/alias_set and update this pin; see the
    plan's Alias callers table (the internal design notes).
    Counts real call sites (AST), not mentions in comments or docstrings."""
    import ast
    import pathlib
    root = pathlib.Path(db.__file__).parent
    watched = {"resolve_alias_set", "alias_set", "alias_where"}
    counts = {}
    for name in ("db.py", "app.py", "obsidian_traders.py"):
        found = {w: 0 for w in sorted(watched)}
        for node in ast.walk(ast.parse((root / name).read_text())):
            if isinstance(node, ast.Call):
                f = node.func
                called = f.id if isinstance(f, ast.Name) else f.attr if isinstance(f, ast.Attribute) else None
                if called in watched:
                    found[called] += 1
        counts[name] = found
    assert counts == PINNED_CALLER_COUNTS
    assert "valid_until" in (root / "obsidian_traders.py").read_text()   # its own SQL is the one non-db reader


PINNED_CALLER_COUNTS = {
    "db.py": {"alias_set": 7, "alias_where": 5, "resolve_alias_set": 0},
    "app.py": {"alias_set": 0, "alias_where": 0, "resolve_alias_set": 1},
    "obsidian_traders.py": {"alias_set": 0, "alias_where": 0, "resolve_alias_set": 0},
}
