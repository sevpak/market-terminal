import logging

import config
import db

NOTIFICATION_ICONS = {
    "pro_activated": "sparkles",
    "pro_extended": "sparkles",
    "pro_expiring": "clock",
    "pro_adjusted": "sparkles",
    "pro_revoked": "sparkles",
    "admin_granted": "shield",
    "admin_revoked": "shield",
    "secret_granted": "key",
    "secret_revoked": "key",
    "stock_granted": "trending-up",
    "stock_revoked": "trending-up",
    "gem_granted": "gem",
    "gem_revoked": "gem",
    "stock_trader_type_new": "trending-up",
    "stock_delisted": "trending-up",
    "stock_relisted": "trending-up",
}


def notify(playfab_id: str, type: str, message: str) -> None:
    """Best-effort -- a notification failure never changes the outcome of the
    action that triggered it (same posture as payments.py's ledger writes)."""
    try:
        db.create_notification(playfab_id, type, message, db._now_iso())
    except Exception:
        logging.exception("notify failed: %s / %s", playfab_id, type)


def notify_owner_once(alert_key: str, type: str, message: str) -> None:
    """Bell both owner identities -- the Admin/TOTP sign-in's shared id and
    config.OWNER_PLAYFAB_ID (when set) -- at most once per alert_key each,
    ever (owner_alerts_sent survives restarts). Claimed before sending, so a
    failed send is not retried rather than risking a repeat."""
    import auth   # auth imports this module

    for recipient in (auth.ADMIN_SESSION_PLAYFAB_ID, config.OWNER_PLAYFAB_ID):
        if not recipient:
            continue
        try:
            claimed = db.claim_owner_alert(alert_key, recipient, db._now_iso())
        except Exception:
            logging.exception("owner alert claim failed: %s / %s", alert_key, recipient)
            continue
        if claimed:
            notify(recipient, type, message)
