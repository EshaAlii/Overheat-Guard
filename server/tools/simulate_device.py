#!/usr/bin/env python3
"""Test client that signs readings exactly like the ESP32 firmware does.

FOR SERVER TESTING ONLY. Do not use it in place of the real device at the slice check:
the check requires a real sensor value.

  python3 simulate_device.py --secret <hex> --count 3 --temp 24.5
  python3 simulate_device.py --secret <hex> --temp 33 --alert      # trigger overheat push
  python3 simulate_device.py --secret <hex> --wrong-key            # expect 401
  python3 simulate_device.py --secret <hex> --seq 5 --count 1      # reuse a seq: expect 409
"""
import argparse
import json
import os
import sys
import time
import urllib.error
import urllib.request

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
from app import canonical, sign  # noqa: E402  (shares the exact canonical format with the server)

ap = argparse.ArgumentParser()
ap.add_argument("--url", default="http://127.0.0.1:5000")
ap.add_argument("--device", default="guard-01")
ap.add_argument("--secret", required=True)
ap.add_argument("--temp", type=float, default=24.5)
ap.add_argument("--threshold", type=float, default=30.0)
ap.add_argument("--alert", action="store_true")
ap.add_argument("--count", type=int, default=1)
ap.add_argument("--interval", type=float, default=1.0)
ap.add_argument("--seq", type=int, default=int(time.time()), help="first sequence number")
ap.add_argument("--wrong-key", action="store_true")
args = ap.parse_args()

key = "0" * 64 if args.wrong_key else args.secret
for i in range(args.count):
    r = {"device_id": args.device, "seq": args.seq + i,
         "ts": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
         "temp_c": round(args.temp, 2), "threshold_c": round(args.threshold, 1),
         "alert": args.alert, "buffered": False, "fw": "sim"}
    r["sig"] = sign(key, canonical(r))
    req = urllib.request.Request(args.url + "/ingest", data=json.dumps(r).encode(),
                                 headers={"Content-Type": "application/json"}, method="POST")
    try:
        with urllib.request.urlopen(req, timeout=5) as resp:
            print(resp.status, resp.read().decode())
    except urllib.error.HTTPError as e:
        print(e.code, e.read().decode())
    if i + 1 < args.count:
        time.sleep(args.interval)
