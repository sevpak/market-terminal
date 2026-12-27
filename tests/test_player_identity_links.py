import db


def _isolate(tmp_path, monkeypatch):
    monkeypatch.setattr(db, "DB_PATH", str(tmp_path / "test.db"))
    db.init_db()


def test_resolve_alias_set_no_link_returns_self(tmp_path, monkeypatch):
    _isolate(tmp_path, monkeypatch)
    assert db.resolve_alias_set("solo") == ["solo"]


def test_resolve_alias_set_ignores_pending_and_rejected(tmp_path, monkeypatch):
    _isolate(tmp_path, monkeypatch)
    db.record_rename_candidate("oldA", "newA", 90.0, 95.0, 80.0)
    db.record_rename_candidate("oldB", "newB", 90.0, 95.0, 80.0)
    db.reject_rename("oldB", "owner", "2026-09-10T00:00:00Z")
    assert db.resolve_alias_set("newA") == ["newA"]  # still only pending
    assert set(db.resolve_alias_set("newB")) == {"newB"}


def test_resolve_alias_set_after_approval_merges_both_directions(tmp_path, monkeypatch):
    _isolate(tmp_path, monkeypatch)
    db.record_rename_candidate(".Michael.", "MichaeI", 90.0, 95.0, 85.0)
    db.approve_rename(".Michael.", "owner", "2026-09-10T00:00:00Z")
    assert set(db.resolve_alias_set("MichaeI")) == {"MichaeI", ".Michael."}
    assert set(db.resolve_alias_set(".Michael.")) == {"MichaeI", ".Michael."}
    assert db.canonical_username(".Michael.") == "MichaeI"
    assert db.canonical_username("MichaeI") == "MichaeI"


def test_approve_flattens_chain(tmp_path, monkeypatch):
    _isolate(tmp_path, monkeypatch)
    db.record_rename_candidate("name1", "name2", 90.0, 95.0, 85.0)
    db.approve_rename("name1", "owner", "2026-09-10T00:00:00Z")
    db.record_rename_candidate("name2", "name3", 90.0, 95.0, 85.0)
    final = db.approve_rename("name2", "owner", "2026-09-10T00:01:00Z")
    assert final == "name3"
    assert db.canonical_username("name1") == "name3"   # inbound link re-pointed
    assert db.canonical_username("name2") == "name3"
    assert set(db.resolve_alias_set("name3")) == {"name1", "name2", "name3"}
    assert set(db.resolve_alias_set("name1")) == {"name1", "name2", "name3"}


def test_record_rename_candidate_is_idempotent_on_old_username(tmp_path, monkeypatch):
    _isolate(tmp_path, monkeypatch)
    assert db.record_rename_candidate("dup", "target1", 80.0, 80.0, 80.0) is True
    assert db.record_rename_candidate("dup", "target2", 90.0, 90.0, 90.0) is False
    assert db.list_rename_candidates("pending")[0]["canonical_username"] == "target1"


def test_reject_after_approve_unmerges(tmp_path, monkeypatch):
    _isolate(tmp_path, monkeypatch)
    db.record_rename_candidate("oldn", "newn", 90.0, 95.0, 85.0)
    db.approve_rename("oldn", "owner", "2026-09-10T00:00:00Z")
    assert db.canonical_username("oldn") == "newn"
    assert set(db.resolve_alias_set("newn")) == {"oldn", "newn"}

    assert db.reject_rename("oldn", "owner", "2026-09-10T01:00:00Z") is True
    assert db.canonical_username("oldn") == "oldn"
    assert db.resolve_alias_set("newn") == ["newn"]


def test_approve_after_reject_remerges(tmp_path, monkeypatch):
    _isolate(tmp_path, monkeypatch)
    db.record_rename_candidate("oldn", "newn", 90.0, 95.0, 85.0)
    db.reject_rename("oldn", "owner", "2026-09-10T00:00:00Z")
    assert db.approve_rename("oldn", "owner", "2026-09-10T01:00:00Z") == "newn"
    assert db.canonical_username("oldn") == "newn"
    assert set(db.resolve_alias_set("newn")) == {"oldn", "newn"}


def test_reject_then_no_resuggest_via_record(tmp_path, monkeypatch):
    _isolate(tmp_path, monkeypatch)
    db.record_rename_candidate("x", "y", 80.0, 80.0, 80.0)
    db.reject_rename("x", "owner", "2026-09-10T00:00:00Z")
    assert db.record_rename_candidate("x", "y", 80.0, 80.0, 80.0) is False
    assert db.list_rename_candidates("rejected")[0]["old_username"] == "x"
