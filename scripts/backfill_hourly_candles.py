#!/usr/bin/env python3
"""One-time (safe to re-run) backfill of hourly candles older than the game's
own, built from stock_prices.

Usage: python scripts/backfill_hourly_candles.py
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import db


def main() -> None:
    db.init_db()
    with db.get_conn() as conn:
        symbols = [r["symbol"] for r in conn.execute("SELECT DISTINCT symbol FROM stock_hourly_bars ORDER BY symbol")]
    for symbol in symbols:
        print(f"{symbol}: {db.backfill_hourly_bars(symbol)} hours added")


if __name__ == "__main__":
    main()
