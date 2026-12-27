import pytest
import requests

import db
import market_poller


@pytest.fixture
def fresh_db(tmp_path, monkeypatch):
    monkeypatch.setattr(db, "DB_PATH", str(tmp_path / "test.db"))
    db.init_db()
    market_poller._backoff.clear()
    market_poller._lookup_400s = 0


class _Resp:
    def __init__(self, status_code, headers=None):
        self.status_code = status_code
        self.headers = headers or {}


def _resp(status, headers=None):
    return _Resp(status, headers)


def _all(sql_tail):
    with db.get_conn() as conn:
        return conn.execute(f"SELECT * FROM {sql_tail}").fetchall()


def _one(table):
    rows = _all(table)
    assert len(rows) == 1
    return rows[0]


POOL = {"poolBalance": 10021388.65, "commissionRate": 0.6877, "commissionRatePercent": 69, "maxRate": 0.7,
        "totalDeposited": 21289683173.31, "totalWithdrawn": 21279661813.73, "active_count": "66",
        "fulfilled_count": "427863", "total_paid_out": "4631887933.71", "total_broker_fees": "3191949316.59"}
PAWN = {"pawnRate": 0.28, "pawnRatePercent": 28, "maxRate": 0.28, "marketCondition": "SOFT",
        "poolBalance": 957970771.81, "targetBalance": 1000000000, "poolHealth": 1, "maxWithdrawRatio": 1,
        "totalDeposited": 713516591347.20, "totalWithdrawn": 712558620575.43}


def test_sweep_pawn_rate_stores_a_row(fresh_db, monkeypatch):
    monkeypatch.setattr(market_poller, "_get", lambda path, **p: PAWN if path == "/gems/pawn-rate" else 1 / 0)
    market_poller.sweep_pawn_rate()
    row = _one("pawn_rate_snapshots")
    assert row["pawn_rate"] == 0.28 and row["market_condition"] == "SOFT" and row["pool_health"] == 1


def test_store_commission_pool_coerces_string_counts(fresh_db, monkeypatch):
    monkeypatch.setattr(market_poller, "_get", lambda path, **p: POOL)
    market_poller.sweep_commission_pool()
    row = _one("commission_pool_snapshots")
    assert row["active_count"] == 66 and row["fulfilled_count"] == 427863
    assert row["total_paid_out"] == 4631887933.71 and row["commission_rate"] == 0.6877


def test_store_commission_pool_junk_values_store_null(fresh_db):
    db.store_commission_pool_snapshot("t", {"active_count": "n/a", "poolBalance": None})
    row = _one("commission_pool_snapshots")
    assert row["active_count"] is None and row["pool_balance"] is None


def test_guarded_backs_off_and_recovers(monkeypatch):
    market_poller._backoff.clear()
    clock = [1000.0]
    monkeypatch.setattr(market_poller.time, "monotonic", lambda: clock[0])
    calls = []

    def boom():
        calls.append(1)
        raise requests.HTTPError(response=_resp(503))

    market_poller._guarded("x", 300, boom)
    market_poller._guarded("x", 300, boom)        # inside the 300 s window: skipped
    assert len(calls) == 1
    clock[0] += 301
    market_poller._guarded("x", 300, boom)        # second failure: 600 s window
    clock[0] += 400
    market_poller._guarded("x", 300, boom)
    assert len(calls) == 2
    clock[0] += 201
    market_poller._guarded("x", 300, lambda: calls.append("ok"))
    assert calls[-1] == "ok" and "x" not in market_poller._backoff


def test_guarded_honours_retry_after(monkeypatch):
    market_poller._backoff.clear()
    monkeypatch.setattr(market_poller.time, "monotonic", lambda: 0.0)

    def limited():
        raise requests.HTTPError(response=_resp(429, headers={"Retry-After": "900"}))

    market_poller._guarded("y", 300, limited)
    assert market_poller._backoff["y"][1] == 900.0


def test_guarded_caps_retry_after(monkeypatch):
    # a huge or infinite Retry-After must not silence the job for a day or for good
    monkeypatch.setattr(market_poller.time, "monotonic", lambda: 0.0)
    for name, value, until in (("big", "86400", 3600.0), ("inf", "inf", 300.0)):
        market_poller._backoff.clear()
        market_poller._guarded(name, 300, lambda: (_ for _ in ()).throw(
            requests.HTTPError(response=_resp(429, headers={"Retry-After": value}))))
        assert market_poller._backoff[name][1] == until


def test_guarded_caps_at_an_hour_and_never_raises(monkeypatch):
    monkeypatch.setattr(market_poller.time, "monotonic", lambda: 0.0)
    market_poller._backoff["z"] = (10, -1.0)
    market_poller._guarded("z", 300, lambda: (_ for _ in ()).throw(RuntimeError("PLAYFAB_CUSTOM_ID is not set")))
    assert market_poller._backoff["z"] == (11, 3600.0)


def test_guarded_does_not_log_exception_text(monkeypatch, caplog):
    market_poller._backoff.clear()
    monkeypatch.setattr(market_poller.time, "monotonic", lambda: 0.0)
    market_poller._guarded("s", 300, lambda: (_ for _ in ()).throw(RuntimeError("ticket-SECRET-123")))
    assert "SECRET" not in caplog.text and "RuntimeError" in caplog.text


def test_new_market_tables_are_gem_scoped_not_public():
    import app as flaskapp
    for t in ("pawn_rate_snapshots", "commission_pool_snapshots"):
        assert t in flaskapp.GEM_EXPORT_TABLES and t not in flaskapp.EXPORTABLE_TABLES


# ---- T7: ledger pawn sales ----

W1 = {"id": "ce800f9c-b92d-456f-a014-980000de6e2c", "category": "gems", "subcategory": "realized_gain",
      "amount": 949558.08, "description": "Wholesale BATCH (973 gems) for $4,161,709 (cost: $3,212,151) → +$949,558",
      "referenceType": "wholesale_sale",
      "metadata": {"grade": "Mixed", "gemType": "BATCH (973 gems)", "pawnRate": None, "costBasis": 3212151.28,
                   "fullValue": 9248243.03, "pawnValue": 4161709.36, "realizedPnL": 949558.08},
      "createdAt": "2026-08-21T04:43:50.520Z"}
W2 = {"id": "w2", "category": "gems", "subcategory": "realized_loss", "amount": -3534941,
      "description": "Wholesale", "referenceType": "wholesale_sale",
      "metadata": {"gemType": "BATCH (832 gems)", "costBasis": 8455391, "fullValue": 12301127.18,
                   "pawnValue": 4920450.87, "realizedPnL": -3534941},
      "createdAt": "2026-08-10T00:30:00.000Z"}
F1 = {"id": "f1", "category": "gems", "subcategory": "processing_fee", "referenceType": "processing_fee",
      "amount": -106768.31, "metadata": {"feeRate": 0.03}, "createdAt": "2026-08-21T04:44:02.677Z"}


class _FakeLedger:
    def __init__(self):
        self.calls = []
        self.fail_on = set()
        self.pages = {None: {"transactions": [W1, F1], "hasMore": True, "cursor": "c1"},
                      "c1": {"transactions": [W2], "hasMore": False, "cursor": "c2"}}

    def __call__(self, before):
        self.calls.append(before)
        if before in self.fail_on:
            raise RuntimeError("boom")
        return self.pages[before]


@pytest.fixture
def fake_ledger(monkeypatch):
    fake = _FakeLedger()
    monkeypatch.setattr(market_poller, "_ledger_page", fake)
    monkeypatch.setattr(market_poller, "LEDGER_PAGE_SLEEP_SECONDS", 0)
    monkeypatch.setattr(market_poller, "_poll_head", None, raising=False)
    market_poller._backoff.clear()
    return fake


def test_store_pawn_sales_keeps_only_wholesale_and_derives_rate(fresh_db):
    assert db.store_pawn_sales([W1, F1]) == 1
    row = _one("pawn_sales")
    assert row["gem_count"] == 973
    assert row["implied_rate"] == pytest.approx(0.45, abs=1e-4)
    assert row["subcategory"] == "realized_gain"
    assert db.store_pawn_sales([W1]) == 0      # natural key: re-store is a no-op


def test_backfill_is_idempotent_and_stops_when_done(fresh_db, monkeypatch, fake_ledger):
    monkeypatch.setattr(market_poller, "LEDGER_BACKFILL_PAGES_PER_RUN", 1)
    market_poller.backfill_pawn_sales_chunk()
    assert db.ledger_backfill_state()["cursor"] == "c1" and not db.ledger_backfill_state()["done"]
    market_poller.backfill_pawn_sales_chunk()
    assert db.ledger_backfill_state()["done"] == 1
    calls = len(fake_ledger.calls)
    market_poller.backfill_pawn_sales_chunk()
    assert len(fake_ledger.calls) == calls                    # finished: no more calls
    rates = [r["implied_rate"] for r in _all("pawn_sales ORDER BY created_at")]
    assert rates == [pytest.approx(0.40, abs=1e-4), pytest.approx(0.45, abs=1e-4)]


def test_backfill_resumes_from_stored_cursor_after_a_failure(fresh_db, monkeypatch, fake_ledger):
    fake_ledger.fail_on = {"c1"}
    market_poller.backfill_pawn_sales_chunk()                 # page 1 ok, page 2 raises
    assert db.ledger_backfill_state()["cursor"] == "c1"
    fake_ledger.fail_on = set()
    market_poller._backoff.clear()
    market_poller.backfill_pawn_sales_chunk()
    assert fake_ledger.calls[-1] == "c1" and db.ledger_backfill_state()["done"] == 1


def test_backfill_empty_page_with_has_more_counts_as_done(fresh_db, fake_ledger):
    fake_ledger.pages = {None: {"transactions": [], "hasMore": True, "cursor": "c1"}}
    market_poller.backfill_pawn_sales_chunk()
    assert db.ledger_backfill_state()["done"] == 1


def test_backfill_stops_when_the_cursor_does_not_move(fresh_db, fake_ledger):
    # >50 rows sharing one createdAt: upstream hands back the same cursor -> must not refetch forever
    fake_ledger.pages = {None: {"transactions": [W1], "hasMore": True, "cursor": "c1"},
                         "c1": {"transactions": [W2], "hasMore": True, "cursor": "c1"}}
    market_poller.backfill_pawn_sales_chunk()
    assert db.ledger_backfill_state()["done"] == 1 and fake_ledger.calls == [None, "c1"]


def test_poll_remembers_the_ledger_head_when_no_sale_is_newer(fresh_db, monkeypatch, fake_ledger):
    # only listings/fees since the last wholesale sale: the second poll stops after one page
    db.store_pawn_sales([W2])
    fake_ledger.pages = {None: {"transactions": [F1], "hasMore": True, "cursor": "c1"},
                         "c1": {"transactions": [F1], "hasMore": True, "cursor": "c1"}}
    monkeypatch.setattr(market_poller, "PAWN_SALES_POLL_MAX_PAGES", 2)
    market_poller.poll_pawn_sales()
    first = len(fake_ledger.calls)
    market_poller.poll_pawn_sales()
    assert len(fake_ledger.calls) - first == 1


def test_poll_pawn_sales_stops_at_known_rows(fresh_db, fake_ledger):
    db.store_pawn_sales([W1])
    market_poller.poll_pawn_sales()
    assert fake_ledger.calls == [None]          # head page's oldest row isn't newer than latest -> stop


def test_poll_pawn_sales_pages_while_newer(fresh_db, fake_ledger):
    db.store_pawn_sales([W2])
    market_poller.poll_pawn_sales()             # head page's oldest (W1) is newer than W2 -> page on
    assert fake_ledger.calls == [None, "c1"] and db.latest_pawn_sale_at() == W1["createdAt"]


def test_poll_pawn_sales_warns_at_page_cap_and_leaves_backfill_state(fresh_db, monkeypatch, fake_ledger, caplog):
    db.store_pawn_sales([W2])
    db.save_ledger_backfill_state("keep", False, 0)
    fake_ledger.pages = {None: {"transactions": [F1], "hasMore": True, "cursor": "c1"},
                         "c1": {"transactions": [F1], "hasMore": True, "cursor": "c1"}}
    monkeypatch.setattr(market_poller, "PAWN_SALES_POLL_MAX_PAGES", 2)
    with caplog.at_level("WARNING", logger="market_poller"):
        market_poller.poll_pawn_sales()
    assert len(fake_ledger.calls) == 2 and "page cap" in caplog.text
    assert db.ledger_backfill_state()["cursor"] == "keep"


def test_pawn_sales_is_owner_only_export():
    import app as flaskapp
    assert "pawn_sales" in flaskapp.OWNER_ONLY_EXPORT_TABLES
    for bucket in (flaskapp.EXPORTABLE_TABLES, flaskapp.GEM_EXPORT_TABLES, flaskapp.CRYPTO_EXPORT_TABLES,
                   flaskapp.STOCK_EXPORT_TABLES):
        assert "pawn_sales" not in bucket and "ledger_backfill_state" not in bucket
    assert "ledger_backfill_state" not in flaskapp.OWNER_ONLY_EXPORT_TABLES


# ---- T9: player ids (owner-only; ids never leave the DB) ----

PID = "0123456789ABCDEF"
PID2 = "FEDCBA9876543210"


def test_record_player_ids_upserts_seen_window(fresh_db):
    db.record_player_ids("hall_of_tape", [(PID, "SoloK")], "2026-11-27T10:00:00+00:00")
    db.record_player_ids("gems_listings", [(PID, "SoloK")], "2026-11-27T08:00:00+00:00")
    row = _one("player_ids")
    assert row["first_seen"] == "2026-11-27T08:00:00+00:00" and row["last_seen"] == "2026-11-27T10:00:00+00:00"
    assert row["source"] == "hall_of_tape"          # first source that saw the pair


def test_record_player_ids_skips_placeholders_and_bad_ids(fresh_db):
    n = db.record_player_ids("hall_of_tape", [(PID, ""), (PID, "  "), (PID, "Unknown"), (PID, "uNKNOWN"),
                                              ("pf-1", "x"), (None, "x"), (PID, None), (123, "x"),
                                              (PID.lower(), "x")], "t")
    assert n == 0 and _all("player_ids") == []


def test_record_player_ids_strips_names_and_dedups_input(fresh_db):
    n = db.record_player_ids("hall_of_tape", [(PID, " Bob "), (PID, "Bob"), (PID2, "Al")], "t")
    assert n == 2 and sorted(r["name"] for r in _all("player_ids")) == ["Al", "Bob"]


def test_player_id_renames_ignores_case_only_changes(fresh_db):
    db.record_player_ids("hall_of_tape", [(PID, "SoloK")], "2026-11-01T00:00:00+00:00")
    db.record_player_ids("hall_of_tape", [(PID, "solok")], "2026-11-02T00:00:00+00:00")
    assert db.player_id_renames() == []


def test_player_id_renames_points_old_names_at_latest(fresh_db):
    db.record_player_ids("hall_of_tape", [(PID, "KSolo")], "2026-11-01T00:00:00+00:00")
    db.record_player_ids("hall_of_tape", [(PID, "SoloK")], "2026-11-02T00:00:00+00:00")
    db.record_player_ids("hall_of_tape", [(PID2, "Lonely")], "2026-11-02T00:00:00+00:00")
    out = db.player_id_renames()
    assert len(out) == 1 and out[0]["old_name"] == "KSolo" and out[0]["canonical_name"] == "SoloK"
    assert not any("playfab" in k for k in out[0])


def test_player_id_renames_stale_listing_name_does_not_reverse_the_rename(fresh_db):
    # an old dBay listing keeps re-stamping the old name: the newer name (first seen later) still wins
    db.record_player_ids("hall_of_tape", [(PID, "KSolo")], "2026-11-01T00:00:00+00:00")
    db.record_player_ids("hall_of_tape", [(PID, "SoloK")], "2026-11-02T00:00:00+00:00")
    db.record_player_ids("gems_listings", [(PID, "KSolo")], "2026-11-03T00:00:00+00:00")
    out = db.player_id_renames()
    assert [(r["old_name"], r["canonical_name"]) for r in out] == [("KSolo", "SoloK")]


def test_record_player_ids_rejects_an_id_with_a_trailing_newline(fresh_db):
    assert db.record_player_ids("hall_of_tape", [(PID + "\n", "Bob")], "t") == 0


def _snap(*names):
    with db.get_conn() as conn:
        for n in names:
            conn.execute("INSERT INTO player_snapshots (username, fetched_at, elix_balance, portfolio_elix) "
                         "VALUES (?, 't', 1, 1)", (n,))


def test_link_renames_only_when_both_names_are_explorer_players(fresh_db):
    db.record_player_ids("hall_of_tape", [(PID, "KSolo")], "2026-11-01T00:00:00+00:00")
    db.record_player_ids("hall_of_tape", [(PID, "SoloK")], "2026-11-02T00:00:00+00:00")
    db.record_player_ids("hall_of_tape", [(PID2, "Old2")], "2026-11-02T00:00:00+00:00")
    db.record_player_ids("hall_of_tape", [(PID2, "New2")], "2026-11-03T00:00:00+00:00")
    _snap("ksolo", "SOLOK", "Old2")                  # New2 is not an explorer player; spellings differ in case
    assert db.link_renames_from_player_ids("2026-11-27T00:00:00+00:00") == 1
    (link,) = db.list_rename_candidates("pending")
    assert (link["old_username"], link["canonical_username"]) == ("ksolo", "SOLOK")   # explorer spelling
    assert link["status"] == "pending"


def test_link_renames_never_overwrites_an_existing_link(fresh_db):
    db.record_player_ids("hall_of_tape", [(PID, "KSolo")], "2026-11-01T00:00:00+00:00")
    db.record_player_ids("hall_of_tape", [(PID, "SoloK")], "2026-11-02T00:00:00+00:00")
    _snap("KSolo", "SoloK")
    db.record_rename_candidate("KSolo", "Other", 90.0, 90.0, 90.0)
    assert db.link_renames_from_player_ids() == 0
    assert db.list_rename_candidates("pending")[0]["canonical_username"] == "Other"


def test_link_renames_skips_placeholder_names(fresh_db):
    db.record_player_ids("media_feed", [(PID, "Player")], "2026-03-01T00:00:00+00:00")
    db.record_player_ids("hall_of_tape", [(PID, "Cliff")], "2026-11-02T00:00:00+00:00")
    db.record_player_ids("lounge_search", [(PID2, "Redaris")], "2026-04-01T00:00:00+00:00")
    db.record_player_ids("lounge_search", [(PID2, "player")], "2026-12-02T00:00:00+00:00")
    _snap("Player", "Cliff", "Redaris")
    assert db.player_id_renames() == []
    assert db.link_renames_from_player_ids() == 0
    assert db.record_rename_candidate("Player", "Cliff", 100.0, None, None) is False
    assert db.list_rename_candidates("pending") == []


def test_link_renames_requeues_a_rejected_guess_to_another_name(fresh_db):
    db.record_player_ids("media_feed", [(PID, "Elon")], "2026-10-25T00:00:00+00:00")
    db.record_player_ids("lounge_search", [(PID, "squenchy")], "2026-12-01T00:00:00+00:00")
    _snap("Elon", "squenchy")
    db.record_rename_candidate("Elon", "Yewz", 73.0, 70.0, 10.0)
    db.reject_rename("Elon", "owner", "2026-11-27T00:00:00Z")
    assert db.link_renames_from_player_ids("2026-12-17T00:00:00+00:00") == 1
    (link,) = db.list_rename_candidates("pending")
    assert (link["canonical_username"], link["confidence_pct"], link["reviewed_by"]) == ("squenchy", 100.0, None)
    assert link["id_verdict"] == "same_account"


def test_link_renames_keeps_a_rejected_id_link_to_the_same_name(fresh_db):
    db.record_player_ids("hall_of_tape", [(PID, "KSolo")], "2026-11-01T00:00:00+00:00")
    db.record_player_ids("hall_of_tape", [(PID, "SoloK")], "2026-11-02T00:00:00+00:00")
    _snap("KSolo", "SoloK")
    db.record_rename_candidate("KSolo", "solok", 100.0, None, None)
    db.reject_rename("KSolo", "owner")
    assert db.link_renames_from_player_ids() == 0
    assert db.list_rename_candidates("rejected")[0]["canonical_username"] == "solok"


HOT = {"recentGains": [{"playFabId": PID, "displayName": "Ann"}, {"playFabId": PID2, "displayName": "Bo"}],
       "recentLosses": [{"playFabId": "1111111111111111", "displayName": "Cy"}],
       "bestTrade24h": {"playFabId": "2222222222222222", "displayName": "Di"}, "myRank": None}


def test_sweep_hall_of_tape_ids_collects_all_three_sections(fresh_db, monkeypatch):
    calls = []
    monkeypatch.setattr(market_poller, "_get", lambda path, **p: calls.append((path, p)) or HOT)
    market_poller.sweep_hall_of_tape_ids()
    assert calls == [("/hall-of-tape/feed", {"limit": 30})]
    assert sorted(r["name"] for r in _all("player_ids")) == ["Ann", "Bo", "Cy", "Di"]
    assert {r["source"] for r in _all("player_ids")} == {"hall_of_tape"}
    monkeypatch.setattr(market_poller, "_get", lambda path, **p: {**HOT, "bestTrade24h": None})
    market_poller.sweep_hall_of_tape_ids()
    assert len(_all("player_ids")) == 4


def test_sweep_hall_of_tape_ids_logs_no_id(fresh_db, monkeypatch, caplog):
    def boom(path, **p):
        raise RuntimeError(PID)
    monkeypatch.setattr(market_poller, "_get", boom)
    market_poller.sweep_hall_of_tape_ids()
    assert PID not in caplog.text


def test_player_ids_is_owner_only_export():
    import app as flaskapp
    assert "player_ids" in flaskapp.OWNER_ONLY_EXPORT_TABLES
    for bucket in (flaskapp.EXPORTABLE_TABLES, flaskapp.GEM_EXPORT_TABLES, flaskapp.CRYPTO_EXPORT_TABLES,
                   flaskapp.STOCK_EXPORT_TABLES):
        assert "player_ids" not in bucket


# ---- T10: token directory extra sorts ----

def test_extra_sorts_union_dedups_on_shared_fetched_at(fresh_db, monkeypatch):
    import token_owner
    pages = {"new": ["A", "B"], "vetted": ["B", "C"]}
    calls, naps = [], []
    monkeypatch.setattr(token_owner, "DIRECTORY_EXTRA_SORTS", ("new", "vetted"))
    monkeypatch.setattr(market_poller, "_get",
                        lambda path, **p: calls.append((path, p)) or {"tokens": [{"ticker": t} for t in pages[p["sort"]]]})
    monkeypatch.setattr(market_poller.time, "sleep", naps.append)
    market_poller.sweep_token_directory_extra()
    rows = _all("token_universe")
    assert sorted(r["ticker"] for r in rows) == ["A", "B", "C"]        # B once: same fetched_at
    assert len({r["fetched_at"] for r in rows}) == 1
    assert calls == [("/obsidian/tokens/tokens", {"sort": "new", "limit": 100}),
                     ("/obsidian/tokens/tokens", {"sort": "vetted", "limit": 100})]
    assert naps == [market_poller.LEDGER_PAGE_SLEEP_SECONDS]            # between sorts only


# ---- T4: reputation, source allowlist ----

def test_record_player_ids_stores_reputation_latest_and_daily(fresh_db):
    db.record_player_ids("hall_of_tape", [(PID, "Bob", 100)], "2026-11-01T10:00:00+00:00")
    db.record_player_ids("hall_of_tape", [(PID, "Bob", 120)], "2026-11-02T10:00:00+00:00")
    db.record_player_ids("hall_of_tape", [(PID, "Bob", 130)], "2026-11-02T11:00:00+00:00")
    assert _one("player_ids")["reputation"] == 130
    assert [(r["playfab_id"], r["date"], r["reputation"]) for r in _all("player_reputation ORDER BY date")] == [
        (PID, "2026-11-01", 100), (PID, "2026-11-02", 130)]


def test_record_player_ids_keeps_reputation_when_absent(fresh_db):
    db.record_player_ids("hall_of_tape", [(PID, "Bob", 100)], "2026-11-01T10:00:00+00:00")
    db.record_player_ids("hall_of_tape", [(PID, "Bob")], "2026-11-02T10:00:00+00:00")
    assert _one("player_ids")["reputation"] == 100 and len(_all("player_reputation")) == 1


def test_record_player_ids_rejects_unknown_source(fresh_db):
    with pytest.raises(ValueError):
        db.record_player_ids("jewelry_designer", [(PID, "Bob")], "t")
    for source in ("gems_listings", "hall_of_tape", "lounge_search", "media_feed"):
        assert db.record_player_ids(source, [(PID, "Bob")], "t") == 1


def test_hall_of_tape_records_reputation(fresh_db, monkeypatch):
    feed = {"recentGains": [{"playFabId": PID, "displayName": "Ann", "reputation": 42.5}]}
    monkeypatch.setattr(market_poller, "_get", lambda path, **p: feed)
    market_poller.sweep_hall_of_tape_ids()
    assert _one("player_ids")["reputation"] == 42.5 and _one("player_reputation")["reputation"] == 42.5


def test_lookup_tables_are_owner_only_exports():
    import app as flaskapp
    for table in ("player_lookup_state", "player_reputation"):
        assert table in flaskapp.OWNER_ONLY_EXPORT_TABLES
        for bucket in (flaskapp.EXPORTABLE_TABLES, flaskapp.GEM_EXPORT_TABLES, flaskapp.CRYPTO_EXPORT_TABLES,
                       flaskapp.STOCK_EXPORT_TABLES):
            assert table not in bucket


def test_reputation_migration_on_old_player_ids(tmp_path, monkeypatch):
    import sqlite3
    path = str(tmp_path / "old.db")
    c = sqlite3.connect(path)
    c.execute("CREATE TABLE player_ids (playfab_id TEXT NOT NULL, name TEXT NOT NULL, first_seen TEXT NOT NULL, "
              "last_seen TEXT NOT NULL, source TEXT NOT NULL, PRIMARY KEY (playfab_id, name))")
    c.commit()
    c.close()
    monkeypatch.setattr(db, "DB_PATH", path)
    db.init_db()
    db.init_db()
    with db.get_conn() as conn:
        assert "reputation" in {r["name"] for r in conn.execute("PRAGMA table_info(player_ids)")}


# ---- T5: lounge player lookup job ----

NOW = "2026-11-27T12:00:00+00:00"
P3 = "3333333333333333"


def _backfill_done(done=True):
    db.save_ledger_backfill_state(None, done, 0)


def _pl(pid, name, rep=None):
    return {"id": pid, "name": name, "reputation": rep}


def _lookup_state(name):
    with db.get_conn() as conn:
        return conn.execute("SELECT * FROM player_lookup_state WHERE name = ?", (name,)).fetchone()


def _search(monkeypatch, fn):
    calls = []

    def fake(path, **p):
        calls.append((path, p))
        return fn(p["q"])

    monkeypatch.setattr(market_poller, "_get", fake)
    return calls


def test_lookup_exact_match_is_case_insensitive_and_found(fresh_db):
    status = db.store_player_lookup("solok", [_pl(PID, "SoloK", 5), _pl(PID2, "SoloKing")], NOW)
    assert status == "found"
    row = _lookup_state("solok")
    assert row["playfab_id"] == PID and row["result_count"] == 2
    assert {(r["name"], r["source"]) for r in _all("player_ids")} == {("SoloK", "lounge_search"),
                                                                       ("SoloKing", "lounge_search")}


def test_lookup_twenty_without_exact_is_crowded(fresh_db):
    players = [_pl(f"{i:016X}", f"abx{i}") for i in range(20)]
    assert db.store_player_lookup("ab", players, NOW) == "crowded"
    assert _lookup_state("ab")["playfab_id"] is None


def test_lookup_twenty_with_exact_is_found(fresh_db):
    players = [_pl(f"{i:016X}", f"abx{i}") for i in range(19)] + [_pl(PID, "AB")]
    assert db.store_player_lookup("ab", players, NOW) == "found"
    assert _lookup_state("ab")["playfab_id"] == PID


def test_lookup_two_exact_ids_is_ambiguous(fresh_db):
    assert db.store_player_lookup("bob", [_pl(PID, "Bob"), _pl(PID2, "BOB")], NOW) == "ambiguous"
    assert _lookup_state("bob")["playfab_id"] is None


def test_lookup_no_match_under_twenty_is_not_found(fresh_db):
    assert db.store_player_lookup("bob", [_pl(PID, "Bobby")], NOW) == "not_found"
    assert _lookup_state("bob")["next_check"] == "2026-12-04T12:00:00+00:00"


def test_lookup_ignores_invalid_ids_for_exact_match(fresh_db):
    assert db.store_player_lookup("bob", [_pl("not-hex", "Bob")], NOW) == "not_found"
    assert _all("player_ids") == []


def test_lookup_400_marks_unsearchable_and_moves_on(fresh_db, monkeypatch):
    _backfill_done()
    _snap("ab", "zzz")
    names = []

    def fn(q):
        names.append(q)
        if q == "ab":
            raise requests.HTTPError(response=_resp(400))
        return {"players": []}

    _search(monkeypatch, fn)
    market_poller.sweep_player_lookups()
    assert _lookup_state("ab")["status"] == "unsearchable"
    assert "player_lookups" not in market_poller._backoff
    market_poller.sweep_player_lookups()
    assert names == ["ab", "zzz"]


def test_lookup_bad_payload_records_nothing_and_backs_off(fresh_db, monkeypatch):
    _backfill_done()
    _snap("solok")
    _search(monkeypatch, lambda q: {"error": "x"})
    market_poller.sweep_player_lookups()
    assert _all("player_lookup_state") == []
    assert "player_lookups" in market_poller._backoff


def test_lookup_paused_until_ledger_backfill_done(fresh_db, monkeypatch):
    _snap("solok")
    calls = _search(monkeypatch, lambda q: {"players": []})
    market_poller.sweep_player_lookups()                  # no state row at all
    _backfill_done(False)
    market_poller.sweep_player_lookups()
    assert calls == []
    _backfill_done()
    market_poller.sweep_player_lookups()
    assert calls == [("/messages/search", {"q": "solok"})]


def test_next_lookup_names_priority(fresh_db):
    now = "2026-11-27T12:00:00+00:00"
    _snap("PendA", "PendB", "Active", "Inactive", "Due", "x", "owner", "Owner", "Done")
    with db.get_conn() as conn:
        conn.execute("UPDATE player_snapshots SET fetched_at = '2026-11-01T00:00:00Z' WHERE username = 'Inactive'")
        conn.execute("INSERT INTO player_identity_links (old_username, canonical_username, status, confidence_pct, "
                     "detected_at) VALUES ('PendA', 'PendB', 'pending', 90, 't')")
        conn.execute("INSERT INTO dex_feed (at, trader, anonymous, buyback, side, ticker, token_amount, elix_amount, "
                     "price) VALUES ('2026-11-26T00:00:00Z', 'Active', 0, 0, 'buy', 'T', 1, 1, 1)")
        conn.execute("INSERT INTO dex_feed (at, trader, anonymous, buyback, side, ticker, token_amount, elix_amount, "
                     "price) VALUES ('2026-11-26T00:00:00Z', 'Done', 0, 0, 'buy', 'T', 2, 2, 1)")
        for n, nxt in (("Due", "2026-11-20T00:00:00+00:00"), ("Done", "2026-12-20T00:00:00+00:00")):
            conn.execute("INSERT INTO player_lookup_state (name, status, checked_at, next_check, result_count) "
                         "VALUES (?, 'not_found', 't', ?, 0)", (n, nxt))
    assert db.next_lookup_names(10, now) == ["PendA", "PendB", "Active", "Inactive", "Due"]
    assert db.next_lookup_names(1, now) == ["PendA"]


def test_next_lookup_names_skips_anonymous_active(fresh_db):
    _snap("Ghost")
    with db.get_conn() as conn:
        conn.execute("INSERT INTO dex_feed (at, trader, anonymous, buyback, side, ticker, token_amount, elix_amount, "
                     "price) VALUES ('2026-11-26T00:00:00Z', 'Ghost', 1, 0, 'buy', 'T', 1, 1, 1)")
    # not active-tier, but still reachable through the rest-of-universe tier
    assert db.next_lookup_names(5, NOW) == ["Ghost"]


def test_lookup_never_searches_the_owner_name(fresh_db, monkeypatch):
    _backfill_done()
    _snap("owner", "Owner")
    calls = _search(monkeypatch, lambda q: {"players": []})
    market_poller.sweep_player_lookups()
    assert calls == []


def test_lookup_refreshes_link_evidence(fresh_db):
    _snap("A", "B")
    db.record_player_ids("hall_of_tape", [(PID, "B")], "2026-11-20T00:00:00+00:00")
    with db.get_conn() as conn:
        conn.execute("INSERT INTO player_identity_links (old_username, canonical_username, status, confidence_pct, "
                     "detected_at) VALUES ('A', 'B', 'pending', 90, 't')")
    db.store_player_lookup("A", [_pl(PID, "A")], NOW)
    assert _one("player_identity_links")["id_verdict"] == "same_account"


def test_lookup_never_logs_name_or_id(fresh_db, monkeypatch, caplog):
    _backfill_done()
    _snap("SecretName")

    def boom(path, **p):
        raise RuntimeError(f"{PID} {p['q']}")

    monkeypatch.setattr(market_poller, "_get", boom)
    market_poller.sweep_player_lookups()
    assert PID not in caplog.text and "SecretName" not in caplog.text


# ---- T6: /media/feed authors ----

def _article(pid, name, published="2026-08-08T23:27:08.209Z"):
    return {"authorId": pid, "authorName": name, "publishedAt": published, "title": "t"}


def _media_pages(pages):
    """pages: {n: (articles, hasMore)}; returns the list of page numbers requested."""
    calls = []

    def fake(path, **p):
        assert path == "/media/feed" and p["limit"] == market_poller.MEDIA_FEED_LIMIT and "page" not in p
        n = p["offset"] // market_poller.MEDIA_FEED_LIMIT + 1
        calls.append(n)
        arts, more = pages.get(n, ([], False))
        return {"articles": arts, "pagination": {"hasMore": more}}

    return calls, fake


def test_media_feed_records_author_at_post_time(fresh_db, monkeypatch):
    monkeypatch.setattr(market_poller, "_media_backfill_page", None)
    calls, fake = _media_pages({1: ([_article(PID, "Ann")], False)})
    monkeypatch.setattr(market_poller, "_get", fake)
    market_poller.sweep_media_feed_ids()
    row = _one("player_ids")
    assert row["first_seen"] == "2026-08-08T23:27:08.209000+00:00" and row["source"] == "media_feed"
    assert row["name"] == "Ann"


def test_media_feed_backfill_walks_then_stops(fresh_db, monkeypatch):
    monkeypatch.setattr(market_poller, "_media_backfill_page", 2)
    monkeypatch.setattr(market_poller.time, "sleep", lambda s: None)
    calls, fake = _media_pages({1: ([], True), 2: ([_article(PID, "Ann")], True), 3: ([_article(PID2, "Bo")], False)})
    monkeypatch.setattr(market_poller, "_get", fake)
    market_poller.sweep_media_feed_ids()
    assert calls == [1, 2, 3] and market_poller._media_backfill_page is None
    market_poller.sweep_media_feed_ids()
    assert calls == [1, 2, 3, 1]


def test_media_feed_backfill_failure_keeps_its_place(fresh_db, monkeypatch):
    monkeypatch.setattr(market_poller, "_media_backfill_page", 2)
    monkeypatch.setattr(market_poller.time, "sleep", lambda s: None)
    calls, fake = _media_pages({1: ([], True), 2: ([_article(PID, "Ann")], True)})

    def flaky(path, **p):
        if p["offset"] == 2 * market_poller.MEDIA_FEED_LIMIT:      # page 3
            raise requests.HTTPError(response=_resp(503))
        return fake(path, **p)

    monkeypatch.setattr(market_poller, "_get", flaky)
    market_poller.sweep_media_feed_ids()
    assert market_poller._media_backfill_page == 3 and "media_feed_ids" in market_poller._backoff


def test_media_feed_skips_unparseable_dates_and_takes_naive_as_utc(fresh_db, monkeypatch):
    monkeypatch.setattr(market_poller, "_media_backfill_page", None)
    arts = [_article(PID, "Ann", "garbage"), _article(PID2, "Bo", None), _article(P3, "Cy", "2026-08-09T01:02:03")]
    calls, fake = _media_pages({1: (arts, False)})
    monkeypatch.setattr(market_poller, "_get", fake)
    market_poller.sweep_media_feed_ids()
    row = _one("player_ids")
    assert row["name"] == "Cy" and row["first_seen"] == "2026-08-09T01:02:03+00:00"


# ---- B2 review fixes ----

def test_next_lookup_names_never_repeats_an_untrimmed_name(fresh_db):
    _snap("foo ", "\tbar")
    with db.get_conn() as conn:
        conn.execute("INSERT INTO player_identity_links (old_username, canonical_username, status, confidence_pct, "
                     "detected_at) VALUES ('pend ', 'pend2 ', 'pending', 90, 't')")
        conn.execute("INSERT INTO player_identity_links (old_username, canonical_username, status, confidence_pct, "
                     "detected_at) VALUES ('appr ', 'appr2', 'approved', 90, 't')")
    picked = []
    for _ in range(8):
        got = db.next_lookup_names(1, NOW)
        if not got:
            break
        picked.append(got[0])
        db.store_player_lookup(got[0], [], NOW)
    assert len(picked) == len({n.casefold() for n in picked})
    assert {"foo", "bar", "pend", "pend2", "appr", "appr2"} <= set(picked)
    assert db.next_lookup_names(1, NOW) == []


def test_lookup_candidate_scan_is_cached_for_a_day(fresh_db, monkeypatch):
    _snap("aa", "bb")
    scans = []
    real = db._lookup_candidates
    monkeypatch.setattr(db, "_lookup_candidates", lambda *a: scans.append(1) or real(*a))
    for _ in range(2):
        pick = db.next_lookup_names(1, NOW)[0]
        db.store_player_lookup(pick, [], NOW)
    assert len(scans) == 1
    _snap("cc")
    assert db.next_lookup_names(5, NOW) == []          # cc is not in today's cached list
    assert db.next_lookup_names(5, "2026-11-28T12:00:00+00:00") == ["cc"]
    assert len(scans) == 2


def _always_400(monkeypatch):
    def fn(q):
        raise requests.HTTPError(response=_resp(400))
    return _search(monkeypatch, fn)


def test_repeated_400s_back_off_instead_of_poisoning_names(fresh_db, monkeypatch, caplog):
    _backfill_done()
    _snap("n1", "n2", "n3", "n4")
    calls = _always_400(monkeypatch)
    caplog.set_level("WARNING", logger="market_poller")
    for _ in range(3):
        market_poller.sweep_player_lookups()
    assert len(calls) == 3
    states = [_lookup_state(n) for n in ("n1", "n2", "n3", "n4")]
    assert sum(s is not None for s in states) == 3                    # 2 unsearchable + the 3rd deferred
    assert sum(1 for s in states if s is not None and s["status"] == "deferred") == 1
    assert "player_lookups" in market_poller._backoff
    text = " ".join(r.getMessage() for r in caplog.records)
    assert "n1" not in text and "n2" not in text and "n3" not in text and "n4" not in text
    assert "3" in text


def test_a_bad_name_hitting_the_400_limit_does_not_pin_the_job(fresh_db, monkeypatch):
    # the 3rd refusal is deferred a day, so after the backoff the next run asks a different name
    _backfill_done()
    _snap("n1", "n2", "n3", "n4")
    calls = _always_400(monkeypatch)
    for _ in range(3):
        market_poller.sweep_player_lookups()
    market_poller._backoff.clear()                  # backoff elapsed
    market_poller.sweep_player_lookups()
    asked = [p["q"] for _, p in calls]
    assert len(asked) == 4 and len(set(asked)) == 4             # four different names asked, no repeat


def test_successful_lookup_resets_the_400_count(fresh_db, monkeypatch):
    _backfill_done()
    _snap("n1", "n2", "n3", "n4", "n5")
    seq = iter([400, 400, 200, 400, 400])

    def fn(q):
        if next(seq) == 400:
            raise requests.HTTPError(response=_resp(400))
        return {"players": []}

    _search(monkeypatch, fn)
    for _ in range(5):
        market_poller.sweep_player_lookups()
    assert "player_lookups" not in market_poller._backoff
    assert len(_all("player_lookup_state")) == 5


def test_record_articles_is_one_transaction_per_page(fresh_db, monkeypatch):
    opened = []
    real = db.get_conn
    monkeypatch.setattr(db, "get_conn", lambda: opened.append(1) or real())
    market_poller._record_articles([_article(PID, "Ann"), _article(PID2, "Bo", "2026-08-09T01:02:03Z"),
                                    _article(P3, "Cy", "garbage")])
    assert len(opened) == 1
    assert {r["name"] for r in _all("player_ids")} == {"Ann", "Bo"}


# ---- full-universe token search ----

def test_token_search_refines_only_capped_queries_and_stores_union(fresh_db, monkeypatch):
    import token_owner
    monkeypatch.setattr(market_poller, "TOKEN_SEARCH_ALPHABET", "AB")
    monkeypatch.setattr(market_poller, "TOKEN_SEARCH_CAP", 3)
    results = {"A": ["A1", "A2", "A3"], "B": ["B1"], "AA": ["A1"], "AB": ["A2", "NEW"]}
    calls, naps = [], []

    def fake(path, **p):
        calls.append((path, p))
        return {"tokens": [{"ticker": t} for t in results.get(p["q"], [])]}

    monkeypatch.setattr(token_owner, "_get_public", fake)
    monkeypatch.setattr(market_poller.time, "sleep", naps.append)
    market_poller.sweep_token_search_universe()
    assert [p["q"] for _, p in calls] == ["A", "B", "AA", "AB"]       # capped "A" refined, "B" not
    assert calls[0] == ("/obsidian/tokens/tokens", {"sort": "marketCap", "limit": 3, "q": "A"})
    assert naps == [market_poller.TOKEN_SEARCH_SLEEP_SECONDS] * 3
    rows = _all("token_universe")
    assert sorted(r["ticker"] for r in rows) == ["A1", "A2", "A3", "B1", "NEW"]
    assert len({r["fetched_at"] for r in rows}) == 1


def test_token_search_request_cap_stops_a_runaway(fresh_db, monkeypatch):
    import token_owner
    monkeypatch.setattr(market_poller, "TOKEN_SEARCH_MAX_REQUESTS", 5)
    calls = []
    monkeypatch.setattr(token_owner, "_get_public",       # upstream ignoring q: always capped
                        lambda path, **p: calls.append(p) or {"tokens": [{"ticker": f"T{i}"} for i in range(100)]})
    monkeypatch.setattr(market_poller.time, "sleep", lambda s: None)
    market_poller.sweep_token_search_universe()
    assert len(calls) == 5


def test_token_search_failure_keeps_what_was_stored(fresh_db, monkeypatch):
    import token_owner

    def fake(path, **p):
        if p["q"] == "B":
            raise requests.ConnectionError()
        return {"tokens": [{"ticker": "A1"}]}

    monkeypatch.setattr(market_poller, "TOKEN_SEARCH_ALPHABET", "ABC")
    monkeypatch.setattr(token_owner, "_get_public", fake)
    monkeypatch.setattr(market_poller.time, "sleep", lambda s: None)
    market_poller.sweep_token_search_universe()                         # never raises
    assert [r["ticker"] for r in _all("token_universe")] == ["A1"]
    assert "token_search_universe" in market_poller._backoff


def test_known_tickers_includes_search_only_ticker(fresh_db):
    db.store_token_universe_snapshot("QUIET", {"ticker": "QUIET"}, "2026-12-09T00:00:00+00:00")
    assert db.known_tickers() == ["QUIET"]


# ---- public data-only collectors ----

def _public(monkeypatch, routes, calls=None):
    """Patch token_owner._get_public: routes maps path -> payload, exception, or callable(params)."""
    import token_owner

    def fake(path, **p):
        if calls is not None:
            calls.append((path, p))
        out = routes[path]
        if isinstance(out, Exception):
            raise out
        return out(p) if callable(out) else out

    monkeypatch.setattr(token_owner, "_get_public", fake)
    monkeypatch.setattr(market_poller.time, "sleep", lambda s: None)


def _assert_admin_bucket_only(tables, bucket_name):
    import app as flaskapp
    buckets = {"STOCK_EXPORT_TABLES": flaskapp.STOCK_EXPORT_TABLES, "CRYPTO_EXPORT_TABLES": flaskapp.CRYPTO_EXPORT_TABLES,
               "GEM_EXPORT_TABLES": flaskapp.GEM_EXPORT_TABLES, "OWNER_ONLY_EXPORT_TABLES": flaskapp.OWNER_ONLY_EXPORT_TABLES,
               "EXPORTABLE_TABLES": flaskapp.EXPORTABLE_TABLES}
    for t in tables:
        assert [name for name, b in buckets.items() if t in b] == [bucket_name], t


def _company(i, **kw):
    return {"id": f"c{i}", "name": f"Co {i}", "slug": f"co-{i}", "color": "#867900",
            "seal": {"mark": "emblem", "letters": "T"}, "foundedAt": "2026-12-09T14:53:57.510Z", "members": 10,
            "value": 3002624759.32, "pricePerShare": 732.2394, "joinPrice": 750.6564, "totalShares": 3999999,
            "sharesAuthorized": 4000000, "unsoldShares": 1, "return30d": None, "returnAll": 0, "paid30d": 0,
            "ticker": None, "makerPct": 50, "deskPct": 10, "marketPrice": None, **kw}


def test_companies_pages_until_total_and_stores_ipos(fresh_db, monkeypatch):
    monkeypatch.setattr(market_poller, "COMPANIES_PAGE_LIMIT", 2)
    every = [_company(0), _company(1), _company(2, ticker="TMM", marketPrice=12.5)]
    calls = []
    _public(monkeypatch, {
        "/companies/list": lambda p: {"companies": every[p["offset"]:p["offset"] + p["limit"]], "total": 3,
                                      "sort": "value"},
        "/companies/ipos": {"ipos": [{"id": "ipo-9", "status": "open"}, {"status": "closed"}]},
    }, calls)
    market_poller.sweep_companies()
    assert [p.get("offset") for _, p in calls] == [0, 2, None]          # stops once total is covered
    assert calls[0][1] == {"sort": "value", "limit": 2, "offset": 0}
    rows = _all("company_snapshots ORDER BY company_id")
    assert [r["company_id"] for r in rows] == ["c0", "c1", "c2"]
    r0, r2 = rows[0], rows[2]
    assert (r0["ticker"], r0["market_price"], r0["return_30d"], r0["total_shares"]) == (None, None, None, 3999999)
    assert (r2["ticker"], r2["market_price"], r2["members"]) == ("TMM", 12.5, 10)
    assert r0["seal_json"] == '{"letters":"T","mark":"emblem"}'
    ipos = _all("company_ipo_snapshots ORDER BY ipo_key")
    assert [(r["ipo_key"], r["ipo_json"]) for r in ipos] == [("1", '{"status":"closed"}'),
                                                            ("ipo-9", '{"id":"ipo-9","status":"open"}')]
    assert len({r["fetched_at"] for r in [*rows, *ipos]}) == 1


def test_companies_failure_stores_nothing_and_backs_off(fresh_db, monkeypatch):
    _public(monkeypatch, {"/companies/list": {"companies": [_company(0)], "total": 1},
                          "/companies/ipos": requests.ConnectionError()})
    market_poller.sweep_companies()                                     # never raises
    assert _all("company_snapshots") == []
    assert "companies" in market_poller._backoff


def test_company_tables_are_stock_admin_export_only():
    _assert_admin_bucket_only(["company_snapshots", "company_ipo_snapshots"], "STOCK_EXPORT_TABLES")


FLOW = {"symbol": "GOLD", "period": "24h",
        "byCategory": {"Titans": {"buy": 9.5, "sell": 1.5, "net": 8.0},
                       "Smart Money": {"buy": 10.0, "sell": 4.0, "net": 6.0},
                       "Players": {"buy": 1.0, "sell": 2.0, "net": -1.0}},
        "totalBuy": 20.5, "totalSell": 7.5, "netFlow": 13.0, "sentiment": "ACCUMULATION"}


ECHO = {"1h": "1h", "1d": "24h", "4h": "4h", "7d": "168h"}


def _flow_by_period(p):
    return {**FLOW, "period": ECHO[p["period"]]}


def test_stock_flow_stores_categories_and_totals_per_symbol(fresh_db, monkeypatch):
    db.store_stock_flow("X", "168h", "2026-12-01T00:00:00+00:00", FLOW)  # seed already taken
    calls = []
    _public(monkeypatch, {"/prices": {"stocks": {"a": {"symbol": "GOLD"}, "b": {"symbol": "BAD"}, "c": {}}},
                          "/terminal/flow/GOLD": _flow_by_period,
                          "/terminal/flow/BAD": requests.HTTPError()}, calls)
    market_poller.sweep_stock_flow()                                    # BAD is logged and skipped
    assert calls[1:] == [("/terminal/flow/GOLD", {"period": "1h"}), ("/terminal/flow/GOLD", {"period": "1d"}),
                         ("/terminal/flow/BAD", {"period": "1h"}), ("/terminal/flow/BAD", {"period": "1d"})]
    assert {r["period"] for r in _all("stock_flow_totals WHERE symbol = 'GOLD'")} == {"1h", "24h"}
    rows = _all("stock_flow_snapshots WHERE symbol = 'GOLD' AND period = '24h' ORDER BY category")
    assert [(r["symbol"], r["period"], r["category"], r["buy"], r["sell"], r["net"]) for r in rows] == [
        ("GOLD", "24h", "Players", 1.0, 2.0, -1.0), ("GOLD", "24h", "Smart Money", 10.0, 4.0, 6.0),
        ("GOLD", "24h", "Titans", 9.5, 1.5, 8.0)]
    t = _one("stock_flow_totals WHERE symbol = 'GOLD' AND period = '24h'")
    assert (t["symbol"], t["period"], t["total_buy"], t["total_sell"], t["net_flow"], t["sentiment"]) == (
        "GOLD", "24h", 20.5, 7.5, 13.0, "ACCUMULATION")
    assert {r["fetched_at"] for r in rows} == {t["fetched_at"]}
    assert "stock_flow" not in market_poller._backoff


def test_stock_flow_takes_the_4h_and_7d_seed_once(fresh_db, monkeypatch):
    calls = []
    _public(monkeypatch, {"/prices": {"stocks": {"a": {"symbol": "GOLD"}}},
                          "/terminal/flow/GOLD": _flow_by_period}, calls)
    market_poller.sweep_stock_flow()
    assert [p["period"] for _, p in calls[1:]] == ["1h", "1d", "4h", "7d"]
    rows = _all("stock_flow_totals")
    assert {r["period"] for r in rows} == {"1h", "24h", "4h", "168h"}
    assert len({r["fetched_at"] for r in rows}) == 1                  # one moment, so the windows can be differenced
    calls.clear()
    market_poller.sweep_stock_flow()
    assert [p["period"] for _, p in calls[1:]] == ["1h", "1d"]        # seeded: never again


def test_stock_flow_discovery_failure_backs_off(fresh_db, monkeypatch):
    _public(monkeypatch, {"/prices": requests.ConnectionError()})
    market_poller.sweep_stock_flow()
    assert "stock_flow" in market_poller._backoff


def test_stock_flow_tables_are_stock_admin_export_only():
    _assert_admin_bucket_only(["stock_flow_snapshots", "stock_flow_totals"], "STOCK_EXPORT_TABLES")


def _dividends(dist_total_paid):
    return {
        "pools": {"DBAY": {"balance": 4305.5, "totalDeposited": 6144.8, "totalDistributed": 1839.2,
                           "lastDepositAt": "2026-12-10T02:51:47.671Z", "lastDistributionAt": "2026-12-10T00:01:02.064Z",
                           "totalShares": 10545909, "holderCount": 230, "currentDPS": 40.8,
                           "projectedAnnualYield": 10.79, "trailingYield": 0.18}},
        "recentDistributions": [{"date": "2026-12-10T00:00:00.000Z", "symbol": "DBAY", "dps": 0.715,
                                 "totalPaid": dist_total_paid, "holdersPaid": 233, "yieldRate": 0.000493,
                                 "priceAtDistribution": 1450.2}],
        "depositsBySource": {"GLSS": [{"source": "gloss_submission_fee", "depositCount": 12, "totalAmount": 28352.4}]},
        "totals": {"totalBalance": 14.5, "totalDeposited": 20.0, "totalDistributed": 5.5},
        "timestamp": "2026-12-10T02:55:35.554Z",
    }


CARDS = {"totalActiveListings": 167, "recentSales": {"count": 5, "volume": 5030000}, "byRarity": {},
         "utilityFloors": {"press_pass": {"floorPrice": 250000, "available": 6}},
         "cardFloors": [{"definitionId": "d-1", "name": "Master Key", "rarity": "epic", "utilityKey": None,
                         "floorPrice": 200000, "available": 7}]}


def _front(name, series):
    return {"at": "x", "players": 3348, "fortune": {"name": name, "value": 1, "start": 50000, "asOf": "x",
                                                    "series": [{"t": t, "v": v} for t, v in series]}}


def test_daily_public_stores_dividends_cards_and_fortune(fresh_db, monkeypatch):
    _public(monkeypatch, {"/terminal/dividends": _dividends(8011199.44), "/cards/market-stats": CARDS,
                          "/front/snapshot": _front("Mike", [("2026-12-09", 47.0), ("2026-12-10", 32.0)])})
    market_poller.sweep_dividends_cards_fortune()
    _public(monkeypatch, {"/terminal/dividends": _dividends(1.0), "/cards/market-stats": CARDS,
                          "/front/snapshot": _front("Ann", [("2026-12-10", 50.0), ("2026-12-11", 51.0)])})
    market_poller.sweep_dividends_cards_fortune()                       # a new richest player adds their series

    d = _one("dividend_distributions")
    assert (d["date"], d["symbol"], d["total_paid"], d["holders_paid"], d["price_at_distribution"]) == (
        "2026-12-10T00:00:00.000Z", "DBAY", 8011199.44, 233, 1450.2)  # first observation kept
    pools = _all("dividend_pool_snapshots")
    assert len(pools) == 2 and (pools[0]["symbol"], pools[0]["holder_count"], pools[0]["current_dps"],
                                pools[0]["last_deposit_at"]) == ("DBAY", 230, 40.8, "2026-12-10T02:51:47.671Z")
    t = _all("dividend_totals_snapshots")[0]
    assert (t["upstream_timestamp"], t["total_balance"], t["total_distributed"]) == ("2026-12-10T02:55:35.554Z", 14.5, 5.5)
    assert '"gloss_submission_fee"' in t["deposits_by_source_json"]

    u = _all("card_utility_floors")[0]
    assert (u["utility_key"], u["floor_price"], u["available"]) == ("press_pass", 250000, 6)
    c = _all("card_floors")[0]
    assert (c["definition_id"], c["name"], c["rarity"], c["utility_key"], c["floor_price"], c["available"]) == (
        "d-1", "Master Key", "epic", None, 200000, 7)

    assert [(r["name"], r["date"], r["value"]) for r in _all("richest_fortune ORDER BY name, date")] == [
        ("Ann", "2026-12-10", 50.0), ("Ann", "2026-12-11", 51.0),
        ("Mike", "2026-12-09", 47.0), ("Mike", "2026-12-10", 32.0)]


def test_daily_public_one_failure_does_not_skip_the_others(fresh_db, monkeypatch):
    _public(monkeypatch, {"/terminal/dividends": requests.ConnectionError(), "/cards/market-stats": CARDS,
                          "/front/snapshot": _front("Mike", [("2026-12-09", 47.0)])})
    market_poller.sweep_dividends_cards_fortune()
    assert "dividends" in market_poller._backoff
    assert len(_all("card_floors")) == 1 and len(_all("richest_fortune")) == 1


def test_daily_public_tables_export_buckets():
    _assert_admin_bucket_only(["dividend_distributions", "dividend_pool_snapshots", "dividend_totals_snapshots"],
                              "STOCK_EXPORT_TABLES")
    _assert_admin_bucket_only(["card_utility_floors", "card_floors", "richest_fortune"], "GEM_EXPORT_TABLES")
