import re

import db

P1 = "0123456789ABCDEF"
P2 = "FEDCBA9876543210"
TS = "2026-11-20T00:00:00Z"


def _isolate(tmp_path, monkeypatch):
    monkeypatch.setattr(db, "DB_PATH", str(tmp_path / "test.db"))
    db.init_db()


def _ids(source, pairs, ts=TS):
    db.record_player_ids(source, pairs, ts)


def _lookup(name, status, pid, ts):
    with db.get_conn() as conn:
        conn.execute(
            "INSERT OR REPLACE INTO player_lookup_state "
            "(name, status, playfab_id, result_count, checked_at, next_check) VALUES (?, ?, ?, 1, ?, ?)",
            (name, status, pid, ts, ts),
        )


def _snap(u, ts):
    with db.get_conn() as conn:
        conn.execute(
            "INSERT OR IGNORE INTO player_snapshots (username, fetched_at, elix_balance, portfolio_elix) "
            "VALUES (?, ?, 0, 0)",
            (u, ts),
        )


def _evidence(old, canon):
    with db.get_conn() as conn:
        return db.link_id_evidence(conn, old, canon)


def test_shared_id_is_same_account(tmp_path, monkeypatch):
    _isolate(tmp_path, monkeypatch)
    _ids("hall_of_tape", [(P1, "KSolo"), (P1, "SoloK")])
    assert _evidence("KSolo", "SoloK") == (
        "same_account", "Same account: the same player ID appears under both names (hall of tape).", None,
    )


def test_shared_id_and_old_name_gone_says_no_longer_resolves(tmp_path, monkeypatch):
    _isolate(tmp_path, monkeypatch)
    _ids("hall_of_tape", [(P1, "KSolo"), (P1, "SoloK")])
    _lookup("KSolo", "not_found", None, "2026-11-27T10:00:00Z")
    verdict, sentence, _ = _evidence("KSolo", "SoloK")
    assert verdict == "same_account"
    assert sentence.endswith("The old name KSolo no longer resolves to any player (lounge search, 2026-11-27).")


def test_name_reused_proposes_cutover_at_canon_first_appearance(tmp_path, monkeypatch):
    _isolate(tmp_path, monkeypatch)
    _ids("hall_of_tape", [(P1, "A"), (P1, "B")])
    _lookup("A", "found", P2, "2026-11-27T10:00:00Z")
    _snap("B", "2026-11-02T03:04:05.678Z")
    verdict, sentence, proposed = _evidence("A", "B")
    assert verdict == "different_accounts"
    assert proposed == "2026-11-02T03:04:05"
    assert sentence.startswith("Name reused:")
    assert "Keep the link with a cut-over at 2026-11-02T03:04:05." in sentence


def test_both_exist_today_with_different_ids(tmp_path, monkeypatch):
    _isolate(tmp_path, monkeypatch)
    _ids("hall_of_tape", [(P1, "A"), (P2, "B")])
    _lookup("A", "found", P1, "2026-11-27T10:00:00Z")
    _lookup("B", "found", P2, "2026-11-27T10:00:00Z")
    verdict, sentence, _ = _evidence("A", "B")
    assert verdict == "different_accounts"
    assert sentence.startswith("Different accounts today: both names exist with different player IDs")


def test_different_ids_without_lookups(tmp_path, monkeypatch):
    _isolate(tmp_path, monkeypatch)
    _ids("hall_of_tape", [(P1, "A"), (P2, "B")])
    verdict, sentence, _ = _evidence("A", "B")
    assert verdict == "different_accounts"
    assert sentence.startswith("Different player IDs: every ID seen as A (hall of tape) differs from B's.")


def test_overlapping_activity_alone_is_unknown(tmp_path, monkeypatch):
    _isolate(tmp_path, monkeypatch)
    with db.get_conn() as conn:
        for i, who in enumerate(["A", "B", "A", "B"]):
            conn.execute(
                "INSERT INTO dex_feed (at, trader, anonymous, buyback, side, ticker, token_amount, elix_amount, price) "
                "VALUES (?, ?, 0, 0, 'buy', 'AAA', 1, 1, 1)",
                (f"2026-11-0{i + 1}T00:00:00Z", who),
            )
    assert _evidence("A", "B") == (
        "unknown", "Unknown: no player ID has been seen for B yet.", None,
    )


def test_two_ids_for_canon_waits_for_lookup(tmp_path, monkeypatch):
    _isolate(tmp_path, monkeypatch)
    _ids("hall_of_tape", [(P1, "B"), (P2, "B")])
    verdict, sentence, _ = _evidence("A", "B")
    assert verdict == "unknown"
    assert sentence == (
        "Unknown: B has been seen with 2 different player IDs; "
        "waiting for a lounge search to show which one holds it now."
    )


def test_crowded_lookup_is_never_evidence(tmp_path, monkeypatch):
    _isolate(tmp_path, monkeypatch)
    _ids("hall_of_tape", [(P1, "B")])
    _lookup("A", "crowded", None, "2026-11-27T10:00:00Z")
    verdict, sentence, _ = _evidence("A", "B")
    assert verdict == "unknown"
    assert sentence == "Unknown: a lounge search for A is crowded (20 matches, none exact), so it can't be checked by name."


def test_old_not_found_with_canon_id_known_is_unknown(tmp_path, monkeypatch):
    _isolate(tmp_path, monkeypatch)
    _ids("hall_of_tape", [(P1, "B")])
    _lookup("A", "not_found", None, "2026-11-27T10:00:00Z")
    verdict, sentence, _ = _evidence("A", "B")
    assert verdict == "unknown"
    assert sentence == (
        "Unknown: B's player ID is known, but A was never seen with an ID and no longer resolves "
        "(lounge search, 2026-11-27)."
    )


def test_shared_id_old_name_current_again(tmp_path, monkeypatch):
    _isolate(tmp_path, monkeypatch)
    _ids("hall_of_tape", [(P1, "A"), (P1, "B")])
    _lookup("A", "found", P1, "2026-11-27T10:00:00Z")
    verdict, sentence, _ = _evidence("A", "B")
    assert verdict == "same_account"
    assert "It is named A again today (lounge search, 2026-11-27); use Make A current to switch back." in sentence


def test_old_name_lookup_from_before_the_rename_is_not_again(tmp_path, monkeypatch):
    _isolate(tmp_path, monkeypatch)      # unanimous -> uunanimous: the lookup predates the new name
    _lookup("A", "found", P1, "2026-11-10T10:00:00Z")
    _ids("hall_of_tape", [(P1, "A"), (P1, "B")])
    verdict, sentence, _ = _evidence("A", "B")
    assert verdict == "same_account"
    assert "again" not in sentence
    assert sentence.endswith("The last lounge search for A (2026-11-10) is from before B first appeared.")


def test_owner_name_unknown_says_why(tmp_path, monkeypatch):
    _isolate(tmp_path, monkeypatch)
    for old, canon, owner_side in (("owner", "Owner2", "owner"), ("Old1", "OWNER", "OWNER")):
        verdict, sentence, _ = _evidence(old, canon)
        assert verdict == "unknown"
        assert sentence.startswith(f"Unknown: {owner_side} is the owner's own game account")
    # a lookup row for the owner's name is ignored
    _lookup("owner", "not_found", None, "2026-11-27T10:00:00Z")
    assert _evidence("owner", "Owner2")[1].startswith("Unknown: owner is the owner's own game account")
    # passive ids still win
    _ids("hall_of_tape", [(P1, "owner"), (P1, "Owner2")])
    assert _evidence("owner", "Owner2")[0] == "same_account"


def test_evidence_never_contains_an_id(tmp_path, monkeypatch):
    _isolate(tmp_path, monkeypatch)
    _ids("hall_of_tape", [(P1, "KSolo"), (P1, "SoloK"), (P1, "A"), (P1, "B"), (P2, "C"), (P2, "D"), (P1, "E")])
    _lookup("A", "found", P2, "2026-11-27T10:00:00Z")
    _lookup("KSolo", "not_found", None, "2026-11-27T10:00:00Z")
    _lookup("Z", "crowded", None, "2026-11-27T10:00:00Z")
    pairs = [("KSolo", "SoloK"), ("A", "B"), ("C", "D"), ("C", "B"), ("Z", "B"), ("Q", "B"), ("Q", "Nobody"),
             ("owner", "B"), ("Z", "E")]
    for old, canon in pairs:
        sentence = _evidence(old, canon)[1]
        assert not re.search(r"[0-9A-F]{14,16}", sentence), sentence


def test_candidate_creation_fills_evidence(tmp_path, monkeypatch):
    _isolate(tmp_path, monkeypatch)
    _ids("hall_of_tape", [(P1, "KSolo"), (P1, "SoloK")])
    assert db.record_rename_candidate("KSolo", "SoloK", 90.0, 90.0, 90.0) is True
    row = db.list_rename_candidates("pending")[0]
    assert row["id_verdict"] == "same_account"
    assert row["id_checked_at"]
    assert row["status"] == "pending"
    assert row["valid_until"] is None


def test_refresh_never_changes_status_or_valid_until(tmp_path, monkeypatch):
    _isolate(tmp_path, monkeypatch)
    db.record_rename_candidate("A", "B", 90.0, 90.0, 90.0)
    with db.get_conn() as conn:
        conn.execute(
            "UPDATE player_identity_links SET status = 'approved', valid_until = '2026-11-01T00:00:00'"
        )
    _ids("hall_of_tape", [(P1, "A"), (P1, "B")])
    assert db.refresh_link_evidence() == 1
    with db.get_conn() as conn:
        row = dict(conn.execute("SELECT * FROM player_identity_links").fetchone())
    assert (row["status"], row["valid_until"], row["canonical_username"]) == ("approved", "2026-11-01T00:00:00", "B")
    assert row["id_verdict"] == "same_account"


def test_refresh_only_touches_named_links(tmp_path, monkeypatch):
    _isolate(tmp_path, monkeypatch)
    db.record_rename_candidate("A", "B", 90.0, 90.0, 90.0)
    db.record_rename_candidate("C", "D", 90.0, 90.0, 90.0)
    _ids("hall_of_tape", [(P1, "A"), (P1, "B"), (P2, "C"), (P2, "D")])
    assert db.refresh_link_evidence(["b"], now="2026-11-27T00:00:00Z") == 1
    with db.get_conn() as conn:
        rows = {r["old_username"]: r["id_verdict"] for r in conn.execute("SELECT * FROM player_identity_links")}
    assert rows["A"] == "same_account"
    assert rows["C"] == "unknown"   # computed at creation, before the ids existed; not refreshed here


def test_migration_adds_columns_to_an_old_table(tmp_path, monkeypatch):
    import sqlite3

    path = str(tmp_path / "old.db")
    monkeypatch.setattr(db, "DB_PATH", path)
    conn = sqlite3.connect(path)
    conn.execute(
        "CREATE TABLE player_identity_links (old_username TEXT PRIMARY KEY, canonical_username TEXT NOT NULL, "
        "status TEXT NOT NULL DEFAULT 'pending', confidence_pct REAL NOT NULL, balance_match_pct REAL, "
        "name_similarity_pct REAL, detected_at TEXT NOT NULL, reviewed_at TEXT, reviewed_by TEXT)"
    )
    conn.execute(
        "INSERT INTO player_identity_links (old_username, canonical_username, confidence_pct, detected_at) "
        "VALUES ('a', 'b', 90, 't')"
    )
    conn.commit()
    conn.close()
    db.init_db()
    db.init_db()
    with db.get_conn() as c:
        cols = {r["name"] for r in c.execute("PRAGMA table_info(player_identity_links)")}
        assert {"id_verdict", "id_evidence", "id_checked_at", "valid_until", "proposed_valid_until"} <= cols
        assert c.execute("SELECT COUNT(*) FROM player_identity_links").fetchone()[0] == 1


# --- T7: set current name / add a name ----------------------------------------

import pytest

SOPHIE_OLD = "𐔣 𐔖 𐔂 𐔒 𐔎 𐔌"
SOPHIE_NEW = "ᎴᏫᏈᏲᎥᎧ"


def _approved(old, canon, valid_until=None):
    db.record_rename_candidate(old, canon, 80.0, 80.0, 80.0)
    db.approve_rename(old, "owner")
    if valid_until:
        with db.get_conn() as conn:
            conn.execute("UPDATE player_identity_links SET valid_until = ? WHERE old_username = ?", (valid_until, old))


def _flat():
    with db.get_conn() as conn:
        rows = conn.execute(
            "SELECT old_username, canonical_username FROM player_identity_links WHERE status = 'approved'"
        ).fetchall()
    olds = {r["old_username"].casefold() for r in rows}
    for r in rows:
        assert r["old_username"].casefold() != r["canonical_username"].casefold()
        assert r["canonical_username"].casefold() not in olds


def _links():
    with db.get_conn() as conn:
        return {r["old_username"]: (r["canonical_username"], r["status"], r["valid_until"])
                for r in conn.execute("SELECT * FROM player_identity_links")}


def test_set_current_name_to_existing_member(tmp_path, monkeypatch):
    _isolate(tmp_path, monkeypatch)
    _approved("X", "S")
    assert db.set_group_current_name("S", "X", "owner") == "X"
    assert db.canonical_username("S") == "X"
    _flat()


def test_set_current_name_handles_switch_back_chain(tmp_path, monkeypatch):
    _isolate(tmp_path, monkeypatch)
    _approved(SOPHIE_OLD, "sophie")
    _ids("hall_of_tape", [(P1, "sophie"), (P1, SOPHIE_OLD), (P1, SOPHIE_NEW)])
    assert db.set_group_current_name("sophie", SOPHIE_NEW, "owner") == SOPHIE_NEW
    for n in ("sophie", SOPHIE_OLD, SOPHIE_NEW):
        assert db.canonical_username(n) == SOPHIE_NEW
    _flat()
    assert db.set_group_current_name(SOPHIE_NEW, "sophie", "owner") == "sophie"
    for n in ("sophie", SOPHIE_OLD, SOPHIE_NEW):
        assert db.canonical_username(n) == "sophie"
    _flat()


def test_set_current_name_michael_group(tmp_path, monkeypatch):
    _isolate(tmp_path, monkeypatch)
    _approved("MichaeI", "🥷🍗")
    _ids("hall_of_tape", [(P1, ".Michael."), (P1, "MichaeI"), (P1, "🥷🍗")])
    assert db.set_group_current_name("🥷🍗", ".Michael.", "owner") == ".Michael."
    assert {db.canonical_username(n) for n in ("MichaeI", "🥷🍗", ".Michael.")} == {".Michael."}
    _flat()


def test_set_current_name_replaces_a_rejected_row_for_the_old_canonical(tmp_path, monkeypatch):
    _isolate(tmp_path, monkeypatch)
    _approved("X", "S")
    db.record_rename_candidate("S", "Q", 50.0, 50.0, 50.0)
    db.reject_rename("S", "owner")
    db.set_group_current_name("S", "X", "owner")
    assert _links()["S"][:2] == ("X", "approved")
    _flat()


def test_set_current_name_refuses_unconfirmed_new_name(tmp_path, monkeypatch):
    _isolate(tmp_path, monkeypatch)
    _approved("X", "S")
    before = _links()
    with pytest.raises(db.RenameGroupError) as e:
        db.set_group_current_name("S", "Z", "owner")
    assert e.value.code == "not_id_confirmed"
    assert _links() == before


def test_set_current_name_refuses_cut_over_member(tmp_path, monkeypatch):
    _isolate(tmp_path, monkeypatch)
    _approved("X", "S", "2026-11-01T00:00:00")
    with pytest.raises(db.RenameGroupError) as e:
        db.set_group_current_name("S", "X", "owner")
    assert e.value.code == "cut_over_name"


def test_set_current_name_already_current(tmp_path, monkeypatch):
    _isolate(tmp_path, monkeypatch)
    _approved("X", "S")
    with pytest.raises(db.RenameGroupError) as e:
        db.set_group_current_name("X", "s", "owner")   # group resolves to S
    assert e.value.code == "already_current"


def test_set_current_name_keeps_cutovers(tmp_path, monkeypatch):
    _isolate(tmp_path, monkeypatch)
    _approved("X", "S")
    _approved("OLD", "S", "2026-11-01T00:00:00")
    db.set_group_current_name("S", "X", "owner")
    assert _links()["OLD"] == ("X", "approved", "2026-11-01T00:00:00")
    _flat()


def test_add_group_name_as_old_name(tmp_path, monkeypatch):
    _isolate(tmp_path, monkeypatch)
    _ids("hall_of_tape", [(P1, "C"), (P1, "D")])
    db.record_rename_candidate("D", "Q", 50.0, 50.0, 50.0)   # a pending row is replaced
    assert db.add_group_name("C", "D", "owner") == "C"
    assert db.canonical_username("D") == "C"
    assert _links()["D"][:2] == ("C", "approved")
    _flat()


def test_add_group_name_refusals(tmp_path, monkeypatch):
    _isolate(tmp_path, monkeypatch)
    _ids("hall_of_tape", [(P1, "C"), (P1, "D"), (P1, "E"), (P1, "F"), (P2, "G"), (P2, "H")])
    _approved("D", "G")                               # D belongs to G's group
    _approved("F", "E")                               # E is a group canonical
    for group, name, code in [("C", "C", "same_name"), ("C", "D", "in_another_group"), ("C", "E", "is_a_group"),
                              ("C", "G", "not_id_confirmed")]:
        with pytest.raises(db.RenameGroupError) as e:
            db.add_group_name(group, name, "owner")
        assert e.value.code == code
    _approved("H", "C")
    with pytest.raises(db.RenameGroupError) as e:
        db.add_group_name("C", "h", "owner")
    assert e.value.code == "already_current"


def test_group_actions_use_shared_ids_even_when_the_old_name_was_reused(tmp_path, monkeypatch):
    _isolate(tmp_path, monkeypatch)
    _approved("X", "S")
    _ids("hall_of_tape", [(P1, "S"), (P1, "X")])
    _ids("lounge_search", [(P2, "S")])
    _lookup("S", "found", P2, "2026-11-27T10:00:00Z")
    db.refresh_link_evidence()
    assert db.set_group_current_name("S", "X", "owner") == "X"


def test_set_current_name_refuses_when_canon_is_a_cutover_old_name(tmp_path, monkeypatch):
    _isolate(tmp_path, monkeypatch)
    _approved("C", "Z", "2026-11-01T00:00:00")   # C was reused after Z left it; C is its own group's canonical
    _ids("hall_of_tape", [(P1, "C"), (P1, "N")])
    before = _links()
    with pytest.raises(db.RenameGroupError) as e:
        db.set_group_current_name("C", "N", "owner")
    assert e.value.code == "in_another_group"
    assert _links() == before


def test_cutover_applies_for_loopiez_when_old_name_has_a_different_id(tmp_path, monkeypatch):
    _isolate(tmp_path, monkeypatch)
    _approved("Loopiez", "😈Loopiez😈")
    _ids("hall_of_tape", [(P1, "Loopiez"), (P1, "😈Loopiez😈")], "2026-11-01T00:00:00Z")
    _ids("lounge_search", [(P2, "Loopiez")], "2026-11-27T10:00:00Z")
    _lookup("Loopiez", "found", P2, "2026-11-27T10:00:00Z")
    _lookup("😈Loopiez😈", "found", P1, "2026-11-27T10:00:00Z")
    db.refresh_link_evidence()
    assert _links()["Loopiez"][1] == "approved"
    assert db.set_link_cutover("Loopiez", "2026-11-10T00:00:00", "owner") == "ok"
    assert db.canonical_username("Loopiez") == "Loopiez"


# --- T8: weekly re-check of approved links -------------------------------------

def _looked_up(name, checked_at, next_check, status="found", pid=None):
    with db.get_conn() as conn:
        conn.execute(
            "INSERT OR REPLACE INTO player_lookup_state (name, status, playfab_id, result_count, checked_at, next_check) "
            "VALUES (?, ?, ?, 1, ?, ?)", (name, status, pid, checked_at, next_check))


def test_next_lookup_names_rechecks_approved_links_weekly(tmp_path, monkeypatch):
    _isolate(tmp_path, monkeypatch)
    _approved("AA", "BB")
    now = "2026-11-27T12:00:00+00:00"
    for n in ("AA", "BB"):
        _looked_up(n, "2026-11-19T12:00:00+00:00", "2026-12-19T12:00:00+00:00", pid=P1)   # 8 days ago
    assert db.next_lookup_names(10, now) == ["AA", "BB"]
    for n in ("AA", "BB"):
        _looked_up(n, "2026-11-21T12:00:00+00:00", "2026-12-21T12:00:00+00:00", pid=P1)   # 6 days ago
    assert db.next_lookup_names(10, now) == []


def test_recheck_flags_a_broken_link_without_changing_it(tmp_path, monkeypatch):
    _isolate(tmp_path, monkeypatch)
    _ids("hall_of_tape", [(P1, "A"), (P1, "B")])
    _approved("A", "B")
    db.refresh_link_evidence()
    assert _links()["A"][1] == "approved"
    assert db.store_player_lookup("A", [{"id": P2, "name": "A", "reputation": 1}], "2026-11-27T10:00:00Z") == "found"
    with db.get_conn() as conn:
        row = dict(conn.execute("SELECT * FROM player_identity_links WHERE old_username = 'A'").fetchone())
    assert row["id_verdict"] == "different_accounts"
    assert row["proposed_valid_until"] or row["id_evidence"]
    assert (row["status"], row["valid_until"]) == ("approved", None)
    assert db.canonical_username("A") == "B"


def test_sophie_add_name_then_make_it_current(tmp_path, monkeypatch):
    _isolate(tmp_path, monkeypatch)
    _approved(SOPHIE_OLD, "sophie")
    _ids("hall_of_tape", [(P1, "sophie"), (P1, SOPHIE_OLD), (P1, SOPHIE_NEW)])
    assert db.add_group_name("sophie", SOPHIE_NEW, "owner") == "sophie"
    assert db.set_group_current_name("sophie", SOPHIE_NEW, "owner") == SOPHIE_NEW
    _flat()
    assert {db.canonical_username(n) for n in ("sophie", SOPHIE_OLD)} == {SOPHIE_NEW}


def test_add_group_name_refuses_when_group_is_a_cutover_old_name(tmp_path, monkeypatch):
    _isolate(tmp_path, monkeypatch)
    _approved("Loop", "Carl", "2026-11-01T00:00:00")   # Loop now belongs to a new holder
    _ids("hall_of_tape", [(P1, "Loop"), (P1, "Carl"), (P1, "Xold")])
    before = _links()
    with pytest.raises(db.RenameGroupError) as e:
        db.add_group_name("Loop", "Xold", "owner")
    assert e.value.code == "in_another_group"
    assert _links() == before


def test_reapprove_refuses_a_self_link(tmp_path, monkeypatch):
    _isolate(tmp_path, monkeypatch)
    db.record_rename_candidate("A", "B", 80.0, 80.0, 80.0)
    db.approve_rename("A", "owner")
    db.reject_rename("A", "owner")                       # Undo
    db.record_rename_candidate("B", "A", 80.0, 80.0, 80.0)
    db.approve_rename("B", "owner")                      # B -> A approved
    before = _links()
    with pytest.raises(db.RenameGroupError) as e:
        db.approve_rename("A", "owner")                  # would hop A -> B -> A
    assert e.value.code == "would_link_to_itself"
    assert _links() == before


def test_refresh_reads_every_link_before_opening_a_write(tmp_path, monkeypatch):
    _isolate(tmp_path, monkeypatch)
    db.record_rename_candidate("A", "B", 80.0, 80.0, 80.0)
    db.record_rename_candidate("C", "D", 80.0, 80.0, 80.0)
    real, open_writes = db.link_id_evidence, []

    def spy(conn, old, canon):
        open_writes.append(conn.in_transaction)
        return real(conn, old, canon)

    monkeypatch.setattr(db, "link_id_evidence", spy)
    assert db.refresh_link_evidence() == 2
    assert open_writes == [False, False]
