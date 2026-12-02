# Pet / Empty-Apartment Overheat Guard (Team T12)

An ESP32 + BMP280 that watches room temperature, sounds a local alarm when it gets too hot, and reports
signed readings to a Flask server. The server stores them, serves a login-protected dashboard, and sends
phone pushes (ntfy) when it is too hot or when the device goes silent.

```
BMP280 --I2C--> ESP32 --> buzzer + OLED + LEDs   (local alarm, works with no network)
                  |
                  +--Wi-Fi: POST /ingest, JSON signed with HMAC-SHA256--> Flask --> SQLite --> dashboard + ntfy push
                  +--LittleFS queue replays readings after a Wi-Fi/server outage
```

Pins are the Fall 2026 kit map (`firmware/include/iot_pins.h`, copied from the lab):

| Part | ESP32 pins |
|------|-----------|
| BMP280 (I2C, address 0x76) | SDA 21, SCL 22 |
| SSD1306 128x64 OLED (SPI) | SCK 18, MOSI 23, CS 5, DC 16, RST 17 |
| LEDs red / yellow / green (each with a series resistor) | 2 / 4 / 15 |
| Passive buzzer | 27 |
| Button 1 (to GND, internal pull-up) | 32 |

Power: USB from a wall adapter or the laptop. Full parts list: [`docs/bom.md`](docs/bom.md).

**Requirements:** Python 3.9+ for the server; VS Code + PlatformIO (or the `pio` CLI) for the firmware;
a 2.4 GHz network that both the laptop and the board can join (a phone hotspot works).

**Handoff docs:** [architecture decisions](docs/adr/README.md) · [test plan](docs/test-plan.md) ·
[runbook](docs/runbook.md) · [bill of materials](docs/bom.md) · [reliability queries](docs/sql/reliability.sql) ·
[demo video script](docs/demo-video-script.md)

## 1. Server (your laptop)

```bash
cd server
python3 -m venv .venv && source .venv/bin/activate   # Windows: .venv\Scripts\activate
pip install -r requirements.txt           # Flask, pinned to exact versions
python3 setup_device.py                   # creates devices.json, prints the DEVICE SECRET once. Copy it.
export NTFY_TOPIC=pick-a-long-random-topic   # optional: phone pushes. Subscribe to it in the ntfy app.
export GUARD_PASSWORD='at-least-12-characters'  # optional (min 12 chars); otherwise a random one is printed at startup
python3 app.py --host 0.0.0.0 --port 5055
```

Open `http://localhost:5055/`, sign in. Find your laptop's IP (macOS `ipconfig getifaddr en0`, Linux
`hostname -I`, Windows `ipconfig`); the ESP32 will use it.

Why 5055: on macOS the AirPlay Receiver (ControlCenter) already listens on port 5000. Any free port works
if you use the same one in the device's server URL. Without the venv, `pip install` fails on
Homebrew/Debian/Ubuntu Pythons ("externally-managed-environment", PEP 668).

## 2. Firmware

1. VS Code + PlatformIO, open `firmware/`. Build once (downloads libraries).
2. Upload. Open the Serial Monitor (115200). **Hold Button 1** while you press reset (or plug in), and type
   `PROVISION` within 3 s. Without the button held, `PROVISION`, `FORGET` and `OFFSET` are refused (`LOCKED`).
3. Enter: Wi-Fi SSID (2.4 GHz), Wi-Fi password, server URL `http://<laptop-ip>:5055`, device ID
   (`guard-01`), and the device secret from step 1. They are stored in NVS flash, not in the code.
   Plain `http://` is accepted only for localhost/private LAN addresses (10.x, 172.16-31.x, 192.168.x).
   On macOS you can instead run `python3 firmware/tools/provision.py` (needs `pip install pyserial`;
   still hold Button 1 at reset). It is macOS-only: it looks for `/dev/cu.*` ports and uses
   `ipconfig getifaddr en0`, and it defaults to server port 5055.

Serial commands: `HELP`, `STATUS`, and (only after a Button-1 boot) `OFFSET <c>` (calibration vs a reference thermometer), `PROVISION`,
`FORGET` (erases credentials, calibration offset, threshold and the offline queue; do it before returning the kit).
The Serial Monitor does not echo what you type (`monitor_echo = no`); the firmware echoes it back, masking secrets. Crossing the threshold beeps the buzzer for about 6 s, then it stops (red LED and OLED "DANGER!" stay on, and the server sends a phone push if `NTFY_TOPIC` is set). Button 1 silences that beep early.

## 3. Slice check runbook (the whole test: one real sensor value reaches the dashboard)

**Do this at home first, not at the bench.**

1. Laptop and ESP32 on the **same network**. Campus Wi-Fi often isolates clients, so the board cannot see
   your laptop. Safest: a phone hotspot (2.4 GHz) with both on it. Check `http://<laptop-ip>:5055/healthz`
   from your phone first; it must say `ok`. Allow Python through the laptop firewall if asked.
2. Power the ESP32. `STATUS` in the Serial Monitor should show Wi-Fi up, **time synced** (NTP, UDP 123; the
   device will not send until the clock is valid) and `sent ok` counting up.
3. Dashboard shows the real temperature within about 3 s, Last seen counting, status NORMAL.
4. Show the end-to-end change: warm the BMP280 with your fingers (value rises on the OLED and dashboard).
5. Optional, to show the decision logic: set the threshold on the dashboard just below room temperature.
   Within ~3 s (the next send) the device picks it up; buzzer + red LED + OLED "DANGER!" start (yellow = WARNING within 2 C of the limit, green = NORMAL), and the dashboard shows
   OVERHEAT. Set it back to 30 afterwards. The buzzer beeps for about 6 s; Button 1 silences it early.
6. Do not use `tools/simulate_device.py` for the check. It is for testing the server without hardware.

If the dashboard stays on "WAITING FOR DATA": `STATUS` -> last HTTP code. `0` or negative = cannot reach
server (wrong IP, client isolation, firewall); `401` = wrong device secret; `400` = clock not synced.

## 4. Tests

```bash
cd server && python3 -m unittest discover -s tests -v    # 36 tests: signing, replay, alerts, silence, login, rate limit, headers, file modes
# Live check of a running server. Use a separate test database: the simulator's default seq is the Unix
# time, so running it against the real guard.db as guard-01 makes the real board's readings 409 forever.
#   GUARD_DB=/tmp/guard-smoke.db GUARD_DEVICES=/tmp/devices-smoke.json python3 setup_device.py, then start app.py the same way.
python3 tools/simulate_device.py --url http://127.0.0.1:5055 --secret <hex> --count 3     # expect 200
python3 tools/simulate_device.py --url http://127.0.0.1:5055 --secret <hex> --wrong-key   # expect 401
```

Full test plan (automated + hardware + 72 h run): [`docs/test-plan.md`](docs/test-plan.md).
Reliability numbers from `guard.db`: `python3 tools/reliability_report.py --start "YYYY-MM-DD HH:MM" --end "..."`.

## 5. Design notes (for the checkoff and the report)

- **Signing:** HMAC-SHA256 over `device_id|seq|ts|temp(%.2f)|threshold(%.1f)|alert|buffered|fw`, base64.
  Server rejects bad signatures (401), reused/old `seq` (409), malformed data (400), stale live timestamps
  (400), buffered readings dated in the future or more than 48 h old (400), and floods (429: more than
  120 *rejected* requests per IP per minute; valid posts never count, so a backlog drains at full speed). Every request and its reason goes to an append-only table. The server's reply
  carrying the threshold is signed too, so the device ignores a forged threshold.
- **Replay/reboots:** `seq` is reserved in NVS in blocks of 50, so a reboot never reuses a number.
  `FORGET` keeps the counter.
- **Offline:** unsent readings are queued in LittleFS (max about 12 h) and replayed in order; the server
  de-duplicates by `seq`. When the queue is full, new readings are dropped and counted (`STATUS`).
- **Alerts:** hysteresis (clears 2 C below the limit), 15 min re-notify, push if silent for 5 min. Buffered
  readings from the last 10 min that are the newest the server holds are alerted on like live ones, so an
  overheat during a Wi-Fi outage is pushed as soon as the backlog catches up; older history never alerts.
- **Auth:** dashboard login, locked for a minute after 5 wrong passwords from one IP; threshold changes need a CSRF token.
- **Web hardening:** CSP with a per-response script nonce, `X-Frame-Options: DENY`, `nosniff`,
  `Referrer-Policy: same-origin`; the session cookie gets `Secure` when run with `--cert/--key`. `guard.db`
  (and its `-wal`/`-shm`) are owner-only (0600), like `devices.json`. Dependencies are pinned exactly.

## 6. Differences from the progress report, and known limitations

The report describes this design, but it was written before any of it was built. Be accurate at the checkoff:

- The device-to-server link works over **HTTP or HTTPS**. Over plain HTTP (easiest for a LAN demo) the HMAC
  still protects integrity and replay, but the traffic is not encrypted. For HTTPS use
  `python3 app.py --cert cert.pem --key key.pem` and add `firmware/include/server_ca.h` (see
  `server_ca.h.example`) before building: without it the firmware **refuses** to send over HTTPS
  (it never skips certificate verification).
- The device secret and Wi-Fi password sit unencrypted in NVS (flash encryption is off).
- Needs NTP. If UDP 123 is blocked on the network, the device samples and alarms but will not send.
- The firmware has **not been compiled or run on hardware** by the author of this code; expect to fix a
  small compile or wiring issue on first build. The server and signing format were tested (see section 4).
- The calibration offset, power-budget numbers, 72 h run and measured current are yours to measure; none
  were produced here. The optional servo was not implemented (the report already defers it).
