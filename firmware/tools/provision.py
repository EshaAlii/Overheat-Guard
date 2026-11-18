#!/usr/bin/env python3
"""One-command provisioning for the ESP32 (no VS Code / PlatformIO UI needed).

Asks only for your Wi-Fi name and password. The server URL and device secret are filled in for you
from this laptop. Run with the Python that has pyserial (pip install pyserial).

  python3 provision.py [--port /dev/cu.usbserial-0001] [--server-port 5055]
"""
import argparse
import getpass
import glob
import json
import os
import subprocess
import sys
import time

try:
    import serial
except ImportError:
    sys.exit("pyserial missing. Run:  pip3 install pyserial")

ap = argparse.ArgumentParser()
ap.add_argument("--port", default=None)
ap.add_argument("--server-port", type=int, default=5055)
ap.add_argument("--device", default="guard-01")
args = ap.parse_args()

port = args.port or next(iter(sorted(glob.glob("/dev/cu.usbserial*") + glob.glob("/dev/cu.SLAB*") +
                                     glob.glob("/dev/cu.wchusbserial*"))), None)
if not port:
    sys.exit("No ESP32 serial port found. Plug it in with a data USB cable.")

here = os.path.dirname(os.path.abspath(__file__))
with open(os.path.join(here, "..", "..", "server", "devices.json")) as f:
    secret = json.load(f)[args.device]
ip = subprocess.run(["ipconfig", "getifaddr", "en0"], capture_output=True, text=True).stdout.strip()
if not ip:
    sys.exit("Could not find this laptop's Wi-Fi IP. Connect the laptop to Wi-Fi first.")
url = "http://%s:%d" % (ip, args.server_port)

ssid = input("Wi-Fi name (2.4 GHz, same network as this laptop): ").strip()
password = getpass.getpass("Wi-Fi password (hidden, blank if open): ")
print("Server URL will be %s  (device %s)" % (url, args.device))

s = serial.Serial(port, 115200, timeout=0.2, dsrdtr=False, rtscts=False)
buf = ""


def wait_for(text, timeout=15):
    global buf
    end = time.time() + timeout
    while time.time() < end:
        buf += s.read(256).decode(errors="replace")
        if text in buf:
            buf = buf.split(text, 1)[1]
            return
    sys.exit("Timed out waiting for: %r" % text)


print("Resetting the board...")
s.setDTR(False); s.setRTS(True); time.sleep(0.2); s.setRTS(False)
wait_for("within 3 s")
s.write(b"PROVISION\n")
for prompt, answer in (("Wi-Fi SSID", ssid), ("Wi-Fi password", password), ("Server URL", url),
                       ("Device ID", args.device), ("Device secret", secret)):
    wait_for(prompt)
    wait_for(":")
    s.write((answer + "\n").encode())
wait_for("Saved:")
time.sleep(1)
print("Done. The board is rebooting; within ~15 s the OLED should show Wi-Fi ok / Srv ok.")
