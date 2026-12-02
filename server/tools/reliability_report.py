#!/usr/bin/env python3
"""Print the reliability-test numbers from guard.db (read-only; safe while the server runs).

Runs every query in docs/sql/reliability.sql for one device and one time window.

  cd server
  python3 tools/reliability_report.py --start "2026-11-20 10:00" --end "2026-11-23 10:00"
  python3 tools/reliability_report.py --start ... --end ... --db /path/to/guard.db --device guard-01
  python3 tools/reliability_report.py ... --csv out_dir      # also write one CSV per query

--start/--end are LOCAL time (the laptop's time zone) unless you add --utc.
Nothing is written to the database: it is opened with mode=ro.
"""
import argparse
import csv
import os
import re
import sqlite3
import sys
from datetime import datetime, timezone

HERE = os.path.dirname(os.path.abspath(__file__))
SQL = os.path.join(HERE, "..", "..", "docs", "sql", "reliability.sql")

ap = argparse.ArgumentParser()
ap.add_argument("--start", required=True, help='e.g. "2026-11-20 10:00"')
ap.add_argument("--end", required=True)
ap.add_argument("--utc", action="store_true", help="--start/--end are UTC, not local time")
ap.add_argument("--device", default="guard-01")
ap.add_argument("--db", default=os.environ.get("GUARD_DB", os.path.join(HERE, "..", "guard.db")))
ap.add_argument("--csv", help="directory to write one CSV per query")
args = ap.parse_args()


def epoch(text):
    for fmt in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%d %H:%M", "%Y-%m-%d"):
        try:
            dt = datetime.strptime(text, fmt)
            break
        except ValueError:
            continue
    else:
        sys.exit("Bad time %r; use YYYY-MM-DD HH:MM" % text)
    if args.utc:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.timestamp() if dt.tzinfo else dt.astimezone().timestamp()


params = {"dev": args.device, "start": epoch(args.start), "end": epoch(args.end)}
if params["end"] <= params["start"]:
    sys.exit("--end must be after --start")
if not os.path.exists(args.db):
    sys.exit("No database at %s" % args.db)
db = sqlite3.connect("file:%s?mode=ro" % os.path.abspath(args.db), uri=True)

text = open(SQL).read()
# Split on the "-- Qn." headers; each block holds exactly one SELECT/WITH statement.
blocks = re.split(r"\n(?=-- Q\d+\.)", text)[1:]
if args.csv:
    os.makedirs(args.csv, exist_ok=True)
for block in blocks:
    title = block.splitlines()[0].lstrip("- ").strip()
    stmt = "\n".join(l for l in block.splitlines() if not l.lstrip().startswith("--")).strip()
    cur = db.execute(stmt, params)
    cols = [c[0] for c in cur.description]
    rows = cur.fetchall()
    print("\n== %s  (%d row%s)" % (title, len(rows), "" if len(rows) == 1 else "s"))
    print(" | ".join(cols[1:]))
    for r in rows:
        print(" | ".join("" if v is None else str(v) for v in r[1:]))
    if args.csv:
        name = re.match(r"(Q\d+)", title).group(1)
        with open(os.path.join(args.csv, name + ".csv"), "w", newline="") as fh:
            w = csv.writer(fh)
            w.writerow(cols[1:])
            w.writerows([r[1:] for r in rows])
