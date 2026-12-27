#!/usr/bin/env python3
"""One-time (but safe to re-run) deep backfill of gem price history via
GET /terminal/chart/gem/{gemType}?range={1y,3m,1m,1w,1d} for every gem
type GET /gems/prices currently reports. See
the internal design notes.

Usage: python scripts/backfill_gem_history.py
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import db
import gem_poller


def main() -> None:
    db.init_db()
    results = gem_poller.run_gem_history_backfill()
    total = sum(results.values())
    print(f"Backfilled {len(results)} gem type(s), {total} point(s) total.")
    for gem_type, count in sorted(results.items()):
        print(f"  {gem_type}: {count} points")

    if not results:
        print("No gem types were backfilled -- check the errors above.", file=sys.stderr)
        sys.exit(1)


if __name__ == "__main__":
    main()
