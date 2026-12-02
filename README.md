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

Pins are the Fall 2026 kit map (`firmware/include/iot_pins.h`, copied from the lab): BMP280 on I2C 21/22,
SPI OLED CS 5 / DC 16 / RST 17, buzzer 27, red/yellow/green LEDs 2/4/15, mute button 32.

## 1. Server (your laptop)

```bash
cd server
pip install -r requirements.txt           # Flask, pinned to exact versions
python3 setup_device.py                   # creates devices.json, prints the DEVICE SECRET once. Copy it.
export NTFY_TOPIC=pick-a-long-random-topic   # optional: phone pushes. Subscribe to it in the ntfy app.
export GUARD_PASSWORD=choose-one             # optional: otherwise a random one is printed at startup
python3 app.py --host 0.0.0.0 --port 5000
```

Open `http://localhost:5000/`, sign in. Find your laptop's IP (`ipconfig` / `ifconfig`); the ESP32 will use it.

## 2. Firmware

1. VS Code + PlatformIO, open `firmware/`. Build once (downloads libraries).
2. Upload. Open the Serial Monitor (115200). **Hold Button 1** while you press reset (or plug in), and type
   `PROVISION` within 3 s. Without the button held, `PROVISION`, `FORGET` and `OFFSET` are refused (`LOCKED`).
3. Enter: Wi-Fi SSID (2.4 GHz), Wi-Fi password, server URL `http://<laptop-ip>:5000`, device ID
   (`guard-01`), and the device secret from step 1. They are stored in NVS flash, not in the code.

Serial commands: `HELP`, `STATUS`, and (only after a Button-1 boot) `OFFSET <c>` (calibration vs a reference thermometer), `PROVISION`,
`FORGET` (erases credentials, calibration offset, threshold and the offline queue; do it before returning the kit).
The Serial Monitor does not echo what you type (`monitor_echo = no`); the firmware echoes it back, masking secrets. Crossing the threshold beeps the buzzer for about 6 s, then it stops (red LED and OLED "DANGER!" stay on, and the server sends a phone push if `NTFY_TOPIC` is set). Button 1 silences that beep early.

## 3. Slice check runbook (the whole test: one real sensor value reaches the dashboard)

**Do this at home first, not at the bench.**

1. Laptop and ESP32 on the **same network**. Campus Wi-Fi often isolates clients, so the board cannot see
   your laptop. Safest: a phone hotspot (2.4 GHz) with both on it. Check `http://<laptop-ip>:5000/healthz`
   from your phone first; it must say `ok`. Allow Python through the laptop firewall if asked.
2. Power the ESP32. `STATUS` in the Serial Monitor should show Wi-Fi up, **time synced** (NTP, UDP 123; the
   device will not send until the clock is valid) and `sent ok` counting up.
3. Dashboard shows the real temperature within about 3 s, Last seen counting, status NORMAL.
4. Show the end-to-end change: warm the BMP280 with your fingers (value rises on the OLED and dashboard).
5. Optional, to show the decision logic: set the threshold on the dashboard just below room temperature.
   Within ~30 s the device picks it up; buzzer + red LED + OLED "DANGER!" start (yellow = WARNING within 2 C of the limit, green = NORMAL), and the dashboard shows
   OVERHEAT. Set it back to 30 afterwards. The buzzer beeps for about 6 s; Button 1 silences it early.
6. Do not use `tools/simulate_device.py` for the check. It is for testing the server without hardware.

If the dashboard stays on "WAITING FOR DATA": `STATUS` -> last HTTP code. `0` or negative = cannot reach
server (wrong IP, client isolation, firewall); `401` = wrong device secret; `400` = clock not synced.

## 4. Tests

```bash
cd server && python3 -m unittest discover -s tests -v    # 30 tests: signing, replay, alerts, silence, login, rate limit, headers, file modes
python3 tools/simulate_device.py --secret <hex> --count 3          # live check of a running server
python3 tools/simulate_device.py --secret <hex> --wrong-key        # expect 401
```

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
- **Auth:** dashboard login with lockout after 5 failures; threshold changes need a CSRF token.
- **Web hardening:** CSP with a per-response script nonce, `X-Frame-Options: DENY`, `nosniff`,
  `Referrer-Policy: no-referrer`; the session cookie gets `Secure` when run with `--cert/--key`. `guard.db`
  (and its `-wal`/`-shm`) are owner-only (0600), like `devices.json`. Dependencies are pinned exactly.

## 6. Differences from the progress report, and known limitations

The report describes this design, but it was written before any of it was built. Be accurate at the checkoff:

- The device-to-server link works over **HTTP or HTTPS**. Over plain HTTP (easiest for a LAN demo) the HMAC
  still protects integrity and replay, but the traffic is not encrypted. For HTTPS use
  `python3 app.py --cert cert.pem --key key.pem`; the firmware then encrypts but does **not** verify the
  server unless you add `firmware/include/server_ca.h` (see `server_ca.h.example`).
- The device secret and Wi-Fi password sit unencrypted in NVS (flash encryption is off).
- Needs NTP. If UDP 123 is blocked on the network, the device samples and alarms but will not send.
- The firmware has **not been compiled or run on hardware** by the author of this code; expect to fix a
  small compile or wiring issue on first build. The server and signing format were tested (see section 4).
- The calibration offset, power-budget numbers, 72 h run and measured current are yours to measure; none
  were produced here. The optional servo was not implemented (the report already defers it).
