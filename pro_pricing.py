"""Cash-anchored Pro pricing (spec 2026-12-10 §5.1).

config.PRO_PLANS is priced in cash; the site charges ELIX = cash / the live
ELIX price, rounded UP to 3 significant figures so it is never cheaper than
the in-game app's fixed cash price. The price comes from the latest overview
snapshot and is refused when that is older than MAX_PRICE_AGE, or (given
enough samples) more than MAX_MEDIAN_DEVIATION away from the last 24h's
median, so a bad print can't sell Pro for a fraction of its cash price."""

import math
import statistics
from datetime import timedelta

import config
import db

MAX_PRICE_AGE = timedelta(minutes=10)
MEDIAN_WINDOW = timedelta(hours=24)
MEDIAN_MIN_SAMPLES = 10
MAX_MEDIAN_DEVIATION = 0.5


class PriceUnavailable(Exception):
    pass


def round_up_sig(x: float, sig: int = 3) -> int:
    digits = len(str(int(x)))
    step = 10 ** max(digits - sig, 0)
    return math.ceil(x / step) * step


def elix_for_cash(cash: int, elix_price: float) -> int:
    return round_up_sig(cash / elix_price)


def current_elix_price(now_iso: str) -> float | None:
    """Latest snapshots.elix_price if its `at` is within MAX_PRICE_AGE of now
    and passes the 24h-median sanity check."""
    row = db.latest_elix_price()
    if row is None:
        return None
    at, price = row
    now = db._parse_iso(now_iso)
    if not price or price <= 0 or now - db._parse_iso(at) > MAX_PRICE_AGE:
        return None
    recent = db.elix_prices_since(db._fmt_iso(now - MEDIAN_WINDOW))
    if len(recent) >= MEDIAN_MIN_SAMPLES:
        median = statistics.median(recent)
        if median <= 0 or abs(price - median) / median > MAX_MEDIAN_DEVIATION:
            return None
    return price


def quote(plan: str, now_iso: str) -> dict:
    if plan not in config.PRO_PLANS:
        raise ValueError("unknown_plan")
    price = current_elix_price(now_iso)
    if price is None:
        raise PriceUnavailable()
    cash, days = config.PRO_PLANS[plan]
    return {"plan": plan, "cash": cash, "days": days,
            "elix": elix_for_cash(cash, price), "elix_price": price}
