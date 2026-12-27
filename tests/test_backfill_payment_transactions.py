import db


def _seed_and_init(tmp_path, monkeypatch):
    monkeypatch.setattr(db, "DB_PATH", str(tmp_path / "t.db"))
    db.init_db()  # creates the empty schema
    with db.get_conn() as conn:
        conn.executescript("""
            INSERT INTO login_requests (transfer_request_id, nonce, status, playfab_id, refund_status, created_at, resolved_at) VALUES
              ('lr-conf', 'n1', 'confirmed', 'p1', 'done',           '2026-01-01T00:00:00.000Z', '2026-01-01T00:01:00.000Z'),
              ('lr-fail', 'n2', 'confirmed', 'p2', 'failed',         '2026-01-02T00:00:00.000Z', '2026-01-02T00:01:00.000Z'),
              ('lr-pend', 'n3', 'pending',   NULL, 'not_applicable', '2026-01-03T00:00:00.000Z', NULL),
              ('lr-flgt', 'n4', 'confirmed', 'p4', 'pending',        '2026-01-04T00:00:00.000Z', '2026-01-04T00:01:00.000Z'),
              ('lr-deny', 'n5', 'denied',    NULL, 'not_applicable', '2026-01-05T00:00:00.000Z', '2026-01-05T00:01:00.000Z');
            INSERT INTO pro_purchases (transfer_request_id, playfab_id, plan, amount_elix, status, created_at, confirmed_at) VALUES
              ('pp-conf', 'p1', 'week',  50000, 'confirmed', '2026-01-06T00:00:00.000Z', '2026-01-06T00:02:00.000Z'),
              ('pp-exp',  'p6', 'month', 100000, 'expired',  '2026-01-07T00:00:00.000Z', NULL);
        """)


def test_backfill_maps_rows_and_is_idempotent(tmp_path, monkeypatch):
    _seed_and_init(tmp_path, monkeypatch)
    db.init_db()  # run the migrate chain again -- this is where the backfill fires

    with db.get_conn() as conn:
        rows = [dict(r) for r in conn.execute("SELECT * FROM payment_transactions ORDER BY id")]

    by = {(r["direction"], r["purpose"], r["transfer_request_id"], r["external_ref"]): r for r in rows}
    # 5 login 'in' rows + 2 login refund 'out' rows (done->paid, failed->error; pend/flight skipped) + 2 pro 'in'
    assert len(rows) == 5 + 2 + 2

    assert by[("in", "login_buyin", "lr-conf", "n1")]["status"] == "confirmed"
    assert by[("in", "login_buyin", "lr-conf", "n1")]["amount"] == 0.0001
    assert by[("in", "login_buyin", "lr-pend", "n3")]["status"] == "created"
    assert by[("in", "login_buyin", "lr-deny", "n5")]["status"] == "denied"
    assert by[("out", "login_refund", None, "refund_lr-conf")]["status"] == "paid"
    assert by[("out", "login_refund", None, "refund_lr-fail")]["status"] == "error"
    assert ("out", "login_refund", None, "refund_lr-flgt") not in by  # in-flight refund skipped
    assert ("out", "login_refund", None, "refund_lr-pend") not in by  # not_applicable
    assert by[("in", "pro_purchase", "pp-conf", None)]["status"] == "confirmed"
    assert by[("in", "pro_purchase", "pp-conf", None)]["memo"] == "market-terminal pro week"
    assert by[("in", "pro_purchase", "pp-exp", None)]["status"] == "expired"

    # idempotent: a third run adds nothing
    db.init_db()
    with db.get_conn() as conn:
        assert conn.execute("SELECT COUNT(*) AS c FROM payment_transactions").fetchone()["c"] == 9


def test_backfill_self_heals_a_new_source_row(tmp_path, monkeypatch):
    _seed_and_init(tmp_path, monkeypatch)
    db.init_db()
    with db.get_conn() as conn:
        conn.execute(
            "INSERT INTO pro_purchases (transfer_request_id, playfab_id, plan, amount_elix, status, created_at, confirmed_at) "
            "VALUES ('pp-new', 'p9', 'day', 10000, 'confirmed', '2026-02-01T00:00:00.000Z', '2026-02-01T00:01:00.000Z')",
        )
    db.init_db()
    with db.get_conn() as conn:
        assert conn.execute(
            "SELECT COUNT(*) AS c FROM payment_transactions WHERE transfer_request_id = 'pp-new'"
        ).fetchone()["c"] == 1


def test_backfill_noop_on_empty_sources(tmp_path, monkeypatch):
    monkeypatch.setattr(db, "DB_PATH", str(tmp_path / "t.db"))
    db.init_db()
    db.init_db()
    with db.get_conn() as conn:
        assert conn.execute("SELECT COUNT(*) AS c FROM payment_transactions").fetchone()["c"] == 0


def test_backfill_skips_null_transfer_request_id_without_duplicating(tmp_path, monkeypatch):
    monkeypatch.setattr(db, "DB_PATH", str(tmp_path / "t.db"))
    db.init_db()
    with db.get_conn() as conn:
        conn.execute(
            "INSERT INTO login_requests (transfer_request_id, nonce, status, playfab_id, refund_status, "
            "created_at, resolved_at) VALUES (NULL, 'n-null', 'confirmed', 'p-null', 'not_applicable', "
            "'2026-01-08T00:00:00.000Z', '2026-01-08T00:01:00.000Z')",
        )
    db.init_db()
    with db.get_conn() as conn:
        first = conn.execute("SELECT COUNT(*) AS c FROM payment_transactions").fetchone()["c"]
    db.init_db()
    with db.get_conn() as conn:
        second = conn.execute("SELECT COUNT(*) AS c FROM payment_transactions").fetchone()["c"]
    assert first == 0
    assert second == first
