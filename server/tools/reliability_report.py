"""Summarise a long reliability run (e.g. 72 h) from guard.db.

Read-only: opens the database in read-only mode, so it is safe to run while the server is up.

  python3 tools/reliability_report.py --start "2026-12-02 18:00"            # start to now
  python3 tools/reliability_report.py --start "2026-12-02 18:00" --hours 72  # fixed 72 h window

Times are local. Coverage counts a minute as covered if at least one reading (live or replayed
from the device's offline queue) was taken in it, so it measures data completeness; "live" counts
only readings that arrived in real time.
"""
import argparse
import math
import sqlite3
import time
from datetime import datetime
from pathlib import Path

DEFAULT_DB = Path(__file__).resolve().parent.parent / "guard.db"


def parse_local(s):
    for fmt in ("%Y-%m-%d %H:%M", "%Y-%m-%d %H:%M:%S", "%Y-%m-%dT%H:%M", "%Y-%m-%d"):
        try:
            return datetime.strptime(s, fmt).timestamp()
        except ValueError:
            pass
    raise SystemExit("Could not read time %r; use YYYY-MM-DD HH:MM" % s)


def fmt(t):
    return datetime.fromtimestamp(t).strftime("%Y-%m-%d %H:%M:%S")


def dur(s):
    s = int(s)
    return "%dh %02dm %02ds" % (s // 3600, s % 3600 // 60, s % 60)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--db", default=str(DEFAULT_DB))
    ap.add_argument("--device", default="guard-01")
    ap.add_argument("--start", required=True, help='local time the run started, "YYYY-MM-DD HH:MM"')
    ap.add_argument("--hours", type=float, help="window length (default: until now)")
    ap.add_argument("--gap", type=float, default=60, help="report gaps longer than this many seconds")
    ap.add_argument("--exclude", nargs=2, action="append", default=[], metavar=("FROM", "TO"),
                    help="a planned pause to leave out of the run (repeatable), local times")
    a = ap.parse_args()

    start = parse_local(a.start)
    now = time.time()
    # --hours counts running time, so excluded pauses push the end of the window later.
    pauses = sorted((parse_local(f), parse_local(t)) for f, t in a.exclude)
    for f, t in pauses:
        if t <= f:
            raise SystemExit("Each --exclude needs FROM before TO.")
    segments, cur, left = [], start, a.hours * 3600 if a.hours else float("inf")
    for f, t in pauses + [(float("inf"), float("inf"))]:
        if t <= cur:
            continue
        seg_end = min(max(f, cur), cur + left, now)
        if seg_end > cur:
            segments.append((cur, seg_end))
            left -= seg_end - cur
        cur = max(cur, t)
        if left <= 0 or cur >= now:
            break
    if not segments:
        raise SystemExit("The window has not started yet.")
    end = segments[-1][1]

    d = sqlite3.connect("file:%s?mode=ro" % a.db, uri=True)
    rows = []
    for s, e in segments:
        rows += d.execute("SELECT ts_epoch, received_at, temp_c, buffered, seq FROM readings "
                          "WHERE device_id=? AND ts_epoch>=? AND ts_epoch<? ORDER BY ts_epoch",
                          (a.device, s, e)).fetchall()
    span = sum(e - s for s, e in segments)
    print("Device %s   window %s -> %s  (running time %s)" % (a.device, fmt(start), fmt(end), dur(span)))
    for f, t in pauses:
        if f < end and t > start:
            print("   excluded pause %s -> %s  (%s)" % (fmt(f), fmt(t), dur(t - f)))
    if not rows:
        print("No readings in this window.")
        return

    ts = [r[0] for r in rows]
    live = sum(1 for r in rows if not r[3])
    minutes = covered = 0
    gaps = []
    for s, e in segments:
        seg_ts = [t for t in ts if s <= t < e]
        minutes += math.ceil((e - s) / 60)   # a partial last minute still counts as a minute
        covered += len({int((t - s) // 60) for t in seg_ts})
        edges = [s] + seg_ts + [e]
        for prev, nxt in zip(edges, edges[1:]):
            if nxt - prev > a.gap:
                gaps.append((prev, nxt - prev))
    print("Readings: %d  (live %d, replayed from offline queue %d)" % (len(rows), live, len(rows) - live))
    print("Coverage: %d / %d minutes = %.2f%%" % (covered, minutes, 100.0 * covered / minutes))
    print("Gaps over %ds: %d, total %s" % (a.gap, len(gaps), dur(sum(g for _, g in gaps))))
    for at, g in sorted(gaps, key=lambda x: -x[1])[:10]:
        print("   %s  %s" % (fmt(at), dur(g)))

    # The firmware reserves sequence numbers in blocks of 50, so a reboot skips ahead by up to 50.
    # Small skips are readings not kept while offline (the queue keeps one per 10 s) or failed sends.
    seqs = sorted(r[4] for r in rows)
    steps = [n - p for p, n in zip(seqs, seqs[1:])]
    print("Likely reboots (seq jump >= 20): %d" % sum(1 for s in steps if s >= 20))
    print("Small seq skips (readings not kept while offline): %d, %d numbers"
          % (sum(1 for s in steps if 1 < s < 20), sum(s - 1 for s in steps if 1 < s < 20)))

    temps = [r[2] for r in rows]
    print("Temperature: min %.2f  max %.2f  mean %.2f C" % (min(temps), max(temps), sum(temps) / len(temps)))
    lat = sorted(r[1] - r[0] for r in rows if not r[3])
    if lat:
        print("Live delivery delay: median %.2fs  max %.2fs" % (lat[len(lat) // 2], lat[-1]))

    print("Requests and alerts below cover the whole window, pauses included:")
    for result, n in d.execute("SELECT result, COUNT(*) FROM request_log WHERE device_id=? AND at>=? AND at<? "
                               "GROUP BY result", (a.device, start, end)):
        print("Requests %-9s %d" % (result, n))
    for kind, n in d.execute("SELECT kind, COUNT(*) FROM alerts WHERE device_id=? AND at>=? AND at<? "
                             "GROUP BY kind", (a.device, start, end)):
        print("Alerts   %-9s %d" % (kind, n))


if __name__ == "__main__":
    main()
