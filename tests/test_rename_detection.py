import db


def _isolate(tmp_path, monkeypatch):
    monkeypatch.setattr(db, "DB_PATH", str(tmp_path / "test.db"))
    db.init_db()


def _snap(username, ts, elix, portfolio):
    with db.get_conn() as conn:
        conn.execute(
            "INSERT OR IGNORE INTO player_snapshots "
            "(username, fetched_at, elix_balance, portfolio_elix) VALUES (?, ?, ?, ?)",
            (username, ts, elix, portfolio),
        )


NOW = "2026-09-10T00:00:00Z"


def test_clean_rename_is_detected(tmp_path, monkeypatch):
    _isolate(tmp_path, monkeypatch)
    # old name last seen 2026-09-05, silent since; new near-identical name
    # appears 2026-09-06 with matching balances.
    _snap(".Michael.", "2026-09-01T00:00:00Z", 1000.0, 5000.0)
    _snap(".Michael.", "2026-09-05T00:00:00Z", 1200.0, 5200.0)
    _snap("MichaeI", "2026-09-06T00:00:00Z", 1200.0, 5200.0)
    _snap("MichaeI", "2026-09-09T00:00:00Z", 1300.0, 5400.0)

    inserted = db.detect_rename_candidates(now=NOW)
    assert inserted == 1
    cand = db.list_rename_candidates("pending")[0]
    assert cand["old_username"] == ".Michael."
    assert cand["canonical_username"] == "MichaeI"
    assert cand["confidence_pct"] >= db.RENAME_CONFIDENCE_FLOOR


def test_balance_match_with_unrelated_name_still_detected(tmp_path, monkeypatch):
    _isolate(tmp_path, monkeypatch)
    _snap("alpha", "2026-09-05T00:00:00Z", 800.0, 2000.0)
    _snap("zzptrq", "2026-09-06T00:00:00Z", 800.0, 2000.0)
    _snap("zzptrq", "2026-09-09T00:00:00Z", 810.0, 2100.0)
    inserted = db.detect_rename_candidates(now=NOW)
    assert inserted == 1  # balance weight alone clears the floor


def test_name_match_with_divergent_balance_below_floor(tmp_path, monkeypatch):
    _isolate(tmp_path, monkeypatch)
    _snap("Trader.One", "2026-09-05T00:00:00Z", 1000.0, 5000.0)
    _snap("TraderOne", "2026-09-06T00:00:00Z", 50.0, 100.0)  # nowhere near
    _snap("TraderOne", "2026-09-09T00:00:00Z", 55.0, 120.0)
    inserted = db.detect_rename_candidates(now=NOW)
    assert inserted == 0


def test_two_zero_balance_players_not_matched(tmp_path, monkeypatch):
    _isolate(tmp_path, monkeypatch)
    # Old account went quiet at ~zero; an unrelated fresh account also sits at
    # zero. Balance contributes no continuity evidence, and the names are
    # dissimilar, so nothing should cross the confidence floor.
    _snap("qwxzptr", "2026-09-05T00:00:00Z", 0.0, 0.0)
    _snap("mnbvck", "2026-09-06T00:00:00Z", 0.0, 0.0)
    _snap("mnbvck", "2026-09-09T00:00:00Z", 0.0, 0.0)
    assert db.detect_rename_candidates(now=NOW) == 0


def test_only_top_scoring_new_username_kept_per_gone(tmp_path, monkeypatch):
    _isolate(tmp_path, monkeypatch)
    _snap("ghost", "2026-09-05T00:00:00Z", 1000.0, 5000.0)
    _snap("ghosty", "2026-09-06T00:00:00Z", 1000.0, 5000.0)   # perfect balance + close name
    _snap("ghosty", "2026-09-09T00:00:00Z", 1010.0, 5100.0)
    _snap("random", "2026-09-06T12:00:00Z", 999.0, 5001.0)    # near-perfect balance, unrelated name
    _snap("random", "2026-09-09T00:00:00Z", 1005.0, 5050.0)
    inserted = db.detect_rename_candidates(now=NOW)
    assert inserted == 1
    assert db.list_rename_candidates("pending")[0]["canonical_username"] == "ghosty"


def test_recently_active_old_name_not_considered_gone(tmp_path, monkeypatch):
    _isolate(tmp_path, monkeypatch)
    _snap("active", "2026-09-09T00:00:00Z", 1000.0, 5000.0)  # seen yesterday
    _snap("newish", "2026-09-09T06:00:00Z", 1000.0, 5000.0)
    assert db.detect_rename_candidates(now=NOW) == 0


def test_already_linked_old_name_is_skipped(tmp_path, monkeypatch):
    _isolate(tmp_path, monkeypatch)
    _snap("waslinked", "2026-09-05T00:00:00Z", 1000.0, 5000.0)
    _snap("nowname", "2026-09-06T00:00:00Z", 1000.0, 5000.0)
    db.record_rename_candidate("waslinked", "somethingelse", 70.0, 70.0, 70.0)
    assert db.detect_rename_candidates(now=NOW) == 0


def test_check_rename_candidate_scores_pair_ignoring_timing_windows(tmp_path, monkeypatch):
    _isolate(tmp_path, monkeypatch)
    # No "gone" 3-day silence and no 48h window overlap -- detect_rename_
    # candidates would never pair these, but a manual check still scores them.
    _snap("YEZ", "2026-09-01T00:00:00Z", 3300000.0, 5200000.0)
    _snap("bbc", "2026-09-09T00:00:00Z", 3300000.0, 5200000.0)
    result = db.check_rename_candidate("YEZ", "bbc")
    assert result["balance_match_pct"] == 100.0
    assert result["existing_link"] is None
    assert result["confidence_pct"] >= db.RENAME_CONFIDENCE_FLOOR


def test_check_rename_candidate_missing_snapshot_has_no_balance_signal(tmp_path, monkeypatch):
    _isolate(tmp_path, monkeypatch)
    _snap("onlyold", "2026-09-01T00:00:00Z", 1000.0, 5000.0)
    result = db.check_rename_candidate("onlyold", "nosnapshot")
    assert result["balance_match_pct"] is None
    assert result["confidence_pct"] == result["name_similarity_pct"]


def test_check_rename_candidate_surfaces_existing_link(tmp_path, monkeypatch):
    _isolate(tmp_path, monkeypatch)
    db.record_rename_candidate("old", "canon", 70.0, 70.0, 70.0)
    result = db.check_rename_candidate("old", "canon")
    assert result["existing_link"]["status"] == "pending"
    assert result["existing_link"]["canonical_username"] == "canon"
