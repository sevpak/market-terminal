#!/usr/bin/env python3
"""One-time (but safe to re-run) backfill of token price history via
GET /obsidian/tokens/token/{ticker}/chart?range={all,1w} for every ticker
discovered via token_owner.discover_tickers() and db.known_tickers(). See
docs/incident-report-2026-08-16-db-corruption.md's addendum -- this
restores pre-2026-08-16 token_prices history that the corruption
recovery never reconciled.

Usage: python scripts/backfill_token_price_history.py
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import db
import token_owner


def main() -> None:
    db.init_db()
    results = token_owner.run_token_price_history_backfill()
    total = sum(results.values())
    print(f"Backfilled {len(results)} ticker(s), {total} point(s) total.")
    for ticker, count in sorted(results.items()):
        print(f"  {ticker}: {count} points")

    if not results:
        print("No tickers were backfilled -- check the errors above.", file=sys.stderr)
        sys.exit(1)


if __name__ == "__main__":
    main()
