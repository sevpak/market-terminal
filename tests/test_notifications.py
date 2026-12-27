def test_notify_writes_a_notification(tmp_path, monkeypatch):
    import db
    monkeypatch.setattr(db, "DB_PATH", str(tmp_path / "notif.db"))
    db.init_db()

    import notifications

    notifications.notify("player-1", "pro_activated", "Pro activated.")

    items = db.list_notifications("player-1")
    assert len(items) == 1
    assert items[0]["type"] == "pro_activated"
    assert items[0]["message"] == "Pro activated."


def test_notify_swallows_db_errors(tmp_path, monkeypatch):
    import notifications

    def raise_error(*a, **k):
        raise Exception("simulated db failure")

    monkeypatch.setattr("db.create_notification", raise_error)
    notifications.notify("player-1", "pro_activated", "msg")  # must not raise


def test_notification_icons_cover_every_type_used_in_this_repo():
    import notifications

    expected_types = {
        "pro_activated", "pro_expiring", "pro_adjusted", "pro_revoked",
        "admin_granted", "admin_revoked",
        "secret_granted", "secret_revoked",
        "stock_granted", "stock_revoked",
        "gem_granted", "gem_revoked",
    }
    assert expected_types.issubset(notifications.NOTIFICATION_ICONS.keys())
