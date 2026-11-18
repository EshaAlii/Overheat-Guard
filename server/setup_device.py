#!/usr/bin/env python3
"""Create devices.json with a random per-device secret.

    python3 setup_device.py                # registers guard-01
    python3 setup_device.py guard-02       # adds/rotates another device

The secret is printed once so you can type it into the ESP32 during PROVISION.
devices.json is git-ignored: never commit it.
"""
import json
import os
import secrets
import sys

path = os.environ.get("GUARD_DEVICES", os.path.join(os.path.dirname(os.path.abspath(__file__)), "devices.json"))
device_id = sys.argv[1] if len(sys.argv) > 1 else "guard-01"

devices = {}
if os.path.exists(path):
    with open(path) as fh:
        devices = json.load(fh)
secret = secrets.token_hex(32)   # 64 hex characters = 256 bits
devices[device_id] = secret
fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
with os.fdopen(fd, "w") as fh:
    json.dump(devices, fh, indent=2)
print("Registered %s in %s" % (device_id, path))
print("Device secret (type this into the ESP32 PROVISION prompt):")
print(secret)
