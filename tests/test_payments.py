# tests/test_payments.py
import db
import payments


def _fresh(tmp_path, monkeypatch):
    monkeypatch.setattr(db, "DB_PATH", str(tmp_path / "t.db"))
    db.init_db()


def _rows():
    with db.get_conn() as conn:
        return [dict(r) for r in conn.execute("SELECT * FROM payment_transactions ORDER BY id")]


def test_start_transfer_request_writes_created_in_row(tmp_path, monkeypatch):
    _fresh(tmp_path, monkeypatch)
    monkeypatch.setattr("partner_api.create_transfer_request",
                        lambda **kw: {"id": "req-1", "deepLink": "game://x", "expiresAt": "z"})
    out = payments.start_transfer_request("pro_purchase", 50000, external_ref="n1", memo="market-terminal pro week")
    assert out == {"id": "req-1", "deepLink": "game://x", "expiresAt": "z"}
    r = _rows()
    assert len(r) == 1 and r[0]["direction"] == "in" and r[0]["status"] == "created"
    assert r[0]["purpose"] == "pro_purchase" and r[0]["transfer_request_id"] == "req-1"
    assert r[0]["external_ref"] == "n1" and r[0]["amount"] == 50000


def test_start_transfer_request_none_writes_nothing(tmp_path, monkeypatch):
    _fresh(tmp_path, monkeypatch)
    monkeypatch.setattr("partner_api.create_transfer_request", lambda **kw: None)
    assert payments.start_transfer_request("login_buyin", 0.0001, external_ref="n", memo="m") is None
    assert _rows() == []


def test_poll_transfer_request_settles_on_confirmed(tmp_path, monkeypatch):
    _fresh(tmp_path, monkeypatch)
    monkeypatch.setattr("partner_api.create_transfer_request",
                        lambda **kw: {"id": "req-2", "deepLink": "d", "expiresAt": "z"})
    payments.start_transfer_request("pro_purchase", 1, external_ref="n2", memo="m")

    monkeypatch.setattr("partner_api.get_transfer_request", lambda rid: {"status": "pending"})
    assert payments.poll_transfer_request("req-2") == {"status": "pending"}
    assert _rows()[0]["status"] == "created"  # no change on pending

    monkeypatch.setattr("partner_api.get_transfer_request",
                        lambda rid: {"status": "confirmed", "fromPlayFabId": "payer-2"})
    payments.poll_transfer_request("req-2")
    r = _rows()[0]
    assert r["status"] == "confirmed" and r["playfab_id"] == "payer-2" and r["settled_at"]
    assert r["raw_response"] == '{"status": "confirmed", "fromPlayFabId": "payer-2"}'


def test_poll_transfer_request_unknown_status_settles_as_expired(tmp_path, monkeypatch):
    _fresh(tmp_path, monkeypatch)
    monkeypatch.setattr("partner_api.create_transfer_request",
                        lambda **kw: {"id": "req-9", "deepLink": "d", "expiresAt": "z"})
    payments.start_transfer_request("pro_purchase", 1, external_ref="n9", memo="m")

    monkeypatch.setattr("partner_api.get_transfer_request",
                        lambda rid: {"status": "cancelled", "fromPlayFabId": "payer-9"})
    payments.poll_transfer_request("req-9")
    r = _rows()[0]
    assert r["status"] == "expired" and r["playfab_id"] == "payer-9" and r["settled_at"]


def test_poll_transfer_request_confirmed_with_no_row_writes_recovery(tmp_path, monkeypatch):
    _fresh(tmp_path, monkeypatch)
    monkeypatch.setattr("partner_api.get_transfer_request",
                        lambda rid: {"status": "confirmed", "fromPlayFabId": "p9"})
    payments.poll_transfer_request("ghost-req")
    r = _rows()
    assert len(r) == 1 and r[0]["purpose"] == "unknown" and r[0]["playfab_id"] == "p9"


def test_pay_out_writes_paid_then_error(tmp_path, monkeypatch):
    _fresh(tmp_path, monkeypatch)
    monkeypatch.setattr("partner_api.create_payout", lambda **kw: {"ok": True})
    assert payments.pay_out("login_refund", "p1", 0.0001, external_ref="refund_r", idempotency_key="r") == {"ok": True}
    monkeypatch.setattr("partner_api.create_payout", lambda **kw: None)
    assert payments.pay_out("login_refund", "p1", 0.0001, external_ref="refund_r", idempotency_key="r") is None
    r = _rows()
    assert [x["status"] for x in r] == ["paid", "error"]
    assert all(x["direction"] == "out" and x["purpose"] == "login_refund" for x in r)


def test_ledger_write_failure_never_propagates(tmp_path, monkeypatch):
    _fresh(tmp_path, monkeypatch)
    monkeypatch.setattr("partner_api.create_transfer_request", lambda **kw: {"id": "req-3"})
    def boom(**kw):
        raise RuntimeError("db is on fire")
    monkeypatch.setattr(db, "record_payment_transaction", boom)
    assert payments.start_transfer_request("pro_purchase", 1, external_ref="n", memo="m") == {"id": "req-3"}


def test_configured_delegates(monkeypatch):
    monkeypatch.setattr("partner_api.configured", lambda: True)
    assert payments.configured() is True
    monkeypatch.setattr("partner_api.configured", lambda: False)
    assert payments.configured() is False


def test_payments_is_only_partner_api_importer():
    import pathlib, re
    root = pathlib.Path(__file__).resolve().parent.parent
    hits = []
    for p in root.glob("*.py"):
        if re.search(r"^(import|from) partner_api\b", p.read_text(), re.M):
            hits.append(p.name)
    assert hits == ["payments.py"], hits
