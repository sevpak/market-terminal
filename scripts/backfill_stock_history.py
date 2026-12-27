#!/usr/bin/env python3
"""One-time (but safe to re-run) backfill of stock price history via
GET /prices/history/{symbol}?range=all for every ticker GET /prices
currently reports. See
the internal design notes.

Usage: python scripts/backfill_stock_history.py
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import db
import stock_poller


def main() -> None:
    db.init_db()
    results = stock_poller.run_stock_history_backfill()
    total = sum(results.values())
    print(f"Backfilled {len(results)} ticker(s), {total} point(s) total.")
    for symbol, count in sorted(results.items()):
        print(f"  {symbol}: {count} points")

    if not results:
        print("No tickers were backfilled -- check the errors above.", file=sys.stderr)
        sys.exit(1)


if __name__ == "__main__":
    main()
