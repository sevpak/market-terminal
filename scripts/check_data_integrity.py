#!/usr/bin/env python3
"""Schema-driven scan for type-confused rows: any row whose declared
REAL/INTEGER column holds a TEXT/BLOB value. This is exactly the shape of
corruption sqlite3's .recover tool can silently introduce -- during the
2026-08-16 recovery it misassigned rows from one table's data into another
table's columns twice, both times caught only by checking EVERY numeric
column, not just the ones a visible symptom pointed at (see
docs/incident-report-2026-08-16-db-corruption.md, Bug 1). A narrower,
symptom-scoped check missed the second batch entirely.

Exits non-zero if anything is found, so this is safe to wire into a cron
job/CI step later without extra plumbing -- not currently scheduled
anywhere, just a re-runnable version of what was previously ad hoc SQL
typed into an SSH session.

Usage: python scripts/check_data_integrity.py
"""

import sqlite3
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import config


def main() -> int:
    con = sqlite3.connect(config.DB_PATH)
    con.row_factory = sqlite3.Row
    tables = [
        r["name"] for r in con.execute(
            "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'"
        ).fetchall()
    ]

    found_bad = False
    for table in tables:
        cols = con.execute(f"PRAGMA table_info({table})").fetchall()
        numeric_cols = [c["name"] for c in cols if c["type"].upper() in ("REAL", "INTEGER")]
        if not numeric_cols:
            continue
        conds = " OR ".join(f"typeof({c}) NOT IN ('real','integer','null')" for c in numeric_cols)
        total = con.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]  # noqa: S608
        bad = con.execute(f"SELECT COUNT(*) FROM {table} WHERE {conds}").fetchone()[0]  # noqa: S608
        flag = "  <<<< BAD ROWS FOUND" if bad else ""
        print(f"{table}: {bad}/{total} type-confused row(s){flag}")
        if bad:
            found_bad = True

    con.close()
    return 1 if found_bad else 0


if __name__ == "__main__":
    sys.exit(main())
