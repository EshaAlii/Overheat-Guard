# Pet / Empty-Apartment Overheat Guard (Team T12)
 
An ESP32 + BMP280 that watches room temperature, sounds a local alarm when it gets too hot, and reports
signed readings to a Flask server. The server stores them, serves a login-protected dashboard, and sends
phone pushes (ntfy) when it is too hot or when the device goes silent.
 
Team: Anish Shivamurthy, Sahil Gupta, Esha Sarfraz (CS244P, Fall 2026).
 
```
BMP280 --I2C--> ESP32 --SPI--> OLED;  ESP32 --> buzzer + LEDs   (local alarm, works with no network)
                  |
                  +--Wi-Fi, every 3 s: POST /ingest, JSON signed with HMAC-SHA256--> Flask --> SQLite --> dashboard + ntfy push
                  +--LittleFS queue (1 reading / 10 s, ~12 h) replays readings after a Wi-Fi/server outage
```
 
The device samples every 2 s and decides the alarm on the board; it sends one signed reading every 3 s.
 
Pins are the Fall 2026 kit map (`firmware/include/iot_pins.h`, copied from the lab): BMP280 on I2C 21/22,
SPI OLED CS 5 / DC 16 / RST 17, buzzer 27, red/yellow/green LEDs 2/4/15, mute button (Button 1) 32.
 
Contents: [1. Server](#1-server-your-laptop) · [2. Firmware](#2-firmware) · [3. Slice check](#3-slice-check-the-whole-test-one-real-sensor-value-reaches-the-dashboard) ·
[4. Tests](#4-tests) · [5. Design notes](#5-design-notes) · [6. Limitations](#6-differences-from-the-progress-report-and-known-limitations) ·
[7. Bill of materials](#7-bill-of-materials) · [8. Test plan](#8-test-plan) · [9. 72-hour reliability test](#9-72-hour-reliability-test-results) ·
[10. Runbook](#10-runbook-operations-and-on-call) · [11. Architecture decision records](#11-architecture-decision-records)
 
## 1. Server (your laptop)
 
```bash
cd server
pip install -r requirements.txt           # Flask, pinned to exact versions
python3 setup_device.py                   # creates devices.json, prints the DEVICE SECRET once. Copy it.
export NTFY_TOPIC=pick-a-long-random-topic   # optional: phone pushes. Subscribe to it in the ntfy app.
export GUARD_PASSWORD=choose-one             # optional: otherwise a random one is printed at startup
python3 app.py --host 0.0.0.0 --port 5000
```
 
Open `http://localhost:5000/`, sign in. Find your laptop's IP (`ipconfig` / `ifconfig`, or
`ipconfig getifaddr en0` on a Mac); the ESP32 will use it.
 
For a long run, keep the laptop awake and keep the log:
`caffeinate -dims python3 app.py --host 0.0.0.0 --port 5000 2>&1 | tee -a run.log` (macOS). Do not stop
this process during a run (see section 9).
 
## 2. Firmware
 
1. VS Code + PlatformIO, open `firmware/`. Build once (downloads libraries).
2. Upload. Open the Serial Monitor (115200). **Hold Button 1** while you press reset (or plug in), and type
   `PROVISION` within 3 s. Without the button held, `PROVISION`, `FORGET` and `OFFSET` are refused (`LOCKED`).
3. Enter: Wi-Fi SSID (2.4 GHz), Wi-Fi password, server URL `http://<laptop-ip>:5000`, device ID
   (`guard-01`), and the device secret from step 1. They are stored in NVS flash, not in the code.
 
On boot the board runs a self-test: red, yellow, green LEDs, then a short beep, so wiring can be checked by eye and ear.
 
Serial commands: `HELP`, `STATUS`, and (only after a Button-1 boot) `OFFSET <c>` (calibration vs a reference thermometer), `PROVISION`,
`FORGET` (erases credentials, calibration offset, threshold and the offline queue; do it before returning the kit).
The Serial Monitor does not echo what you type (`monitor_echo = no`); the firmware echoes it back, masking secrets. Crossing the threshold beeps the buzzer for about 6 s, then it stops (red LED and OLED "DANGER!" stay on, and the server sends a phone push if `NTFY_TOPIC` is set). Button 1 silences that beep early.
 
If Wi-Fi stays down, the firmware reboots only after **6 h** (raised from 15 min in firmware 0.4.0), so it keeps its NTP clock and keeps queuing through normal outages.
 
To update firmware later: close the Serial Monitor and use **Upload** only. Never use Erase Flash or Upload
Filesystem Image; they wipe the stored settings and the offline queue.
 
## 3. Slice check (the whole test: one real sensor value reaches the dashboard)
 
**Do this at home first, not at the bench.**
 
1. Laptop and ESP32 on the **same network**. Campus Wi-Fi often isolates clients, and the ESP32 cannot join
   UCI's enterprise login network without storing personal credentials. Safest: a phone hotspot (2.4 GHz)
   with both on it. Check `http://<laptop-ip>:5000/healthz` from your phone first; it must say `ok`. Allow
   Python through the laptop firewall if asked.
2. Power the ESP32. `STATUS` in the Serial Monitor should show Wi-Fi up, **time synced** (NTP, UDP 123; the
   device will not send until the clock is valid) and `sent ok` counting up.
3. Dashboard shows the real temperature within about 3 s, Last seen counting, status NORMAL.
4. Show the end-to-end change: warm the BMP280 with your fingers (value rises on the OLED and dashboard).
5. Optional, to show the decision logic: set the threshold on the dashboard just below room temperature.
   The device picks it up on its next report (within about 3 s); buzzer + red LED + OLED "DANGER!" start
   (yellow = WARNING within 2 C of the limit, green = NORMAL), and the dashboard shows OVERHEAT. It stays
   DANGER until the temperature is 2 C below the limit. Set it back to 30 afterwards. The buzzer beeps for
   about 6 s; Button 1 silences it early.
6. Do not use `tools/simulate_device.py` for the check. It is for testing the server without hardware.
 
If the dashboard stays on "WAITING FOR DATA": `STATUS` -> last HTTP code. `0` or negative = cannot reach
server (wrong IP, client isolation, firewall); `401` = wrong device secret; `400` = clock not synced.
 
## 4. Tests
 
```bash
cd server && python3 -m unittest discover -s tests -v    # 36 tests: signing, replay, buffered readings, alerts, silence, login, CSRF, rate limit, headers, file modes
python3 tools/simulate_device.py --secret <hex> --count 3          # live check of a running server: expect 200 and a signed reply
python3 tools/simulate_device.py --secret <hex> --wrong-key        # expect 401
python3 tools/simulate_device.py --secret <hex> --seq 200          # run twice: the second run reuses seq 200, expect 409
```
 
The full test plan, including the hardware checks, is in section 8.
 
## 5. Design notes
 
- **Signing:** HMAC-SHA256 over `device_id|seq|ts|temp(%.2f)|threshold(%.1f)|alert|buffered|fw`, base64.
  Server rejects bad signatures (401), reused/old `seq` (409), malformed data (400), stale live timestamps
  (400), buffered readings dated in the future or more than 48 h old (400), and floods (429: more than
  120 *rejected* requests per IP per minute; valid posts never count, so a backlog drains at full speed). Every request and its reason goes to an append-only table. The server's reply
  carrying the threshold is signed too, so the device ignores a forged threshold.
- **Replay/reboots:** `seq` is reserved in NVS in blocks of 50, so a reboot never reuses a number.
  `FORGET` keeps the counter.
- **Offline:** unsent readings are queued in LittleFS (one every 10 s, max about 12 h) and replayed in order
  with back-off; the server de-duplicates by `seq`. When the queue is full, new readings are dropped and
  counted (`STATUS`).
- **Alerts:** hysteresis (clears 2 C below the limit), 15 min re-notify, push if silent for 5 min. Buffered
  readings from the last 10 min that are the newest the server holds are alerted on like live ones, so an
  overheat during a Wi-Fi outage is pushed as soon as the backlog catches up; older history never alerts.
- **Auth:** dashboard login with lockout after 5 failures; threshold changes need a CSRF token.
- **Web hardening:** CSP with a per-response script nonce, `X-Frame-Options: DENY`, `nosniff`,
  `Referrer-Policy: no-referrer`; the session cookie gets `Secure` when run with `--cert/--key`. `guard.db`
  (and its `-wal`/`-shm`) are owner-only (0600), like `devices.json`. Dependencies are pinned exactly.
- **Not in git:** `server/devices.json`, `server/guard.db` and `firmware/include/server_ca.h` are git-ignored,
  so the repository holds no credentials, keys or data.
 
## 6. Differences from the progress report, and known limitations
 
The progress report was written before the system was built. Where they differ, this README is current:
 
- Sampling is every 2 s and sending every 3 s (the progress report planned 10 s and 30 s).
- The OLED is on SPI, not on the I2C bus with the BMP280.
- The device-to-server link works over **HTTP or HTTPS**. Over plain HTTP (easiest for a LAN demo, and what
  the 72 h test used) the HMAC still protects integrity and replay, but the traffic is not encrypted. For
  HTTPS use `python3 app.py --cert cert.pem --key key.pem`; the firmware then encrypts but does **not**
  verify the server unless you add `firmware/include/server_ca.h` (see `server_ca.h.example`).
- The device secret and Wi-Fi password sit unencrypted in NVS (flash encryption is off).
- Needs NTP. If UDP 123 is blocked, or the device cold-boots with no Wi-Fi, it samples and alarms but does
  not record readings until the clock syncs.
- **Known bug (found in the 72 h run):** after an outage, a recent replayed reading marks the device online
  but does not refresh last-seen, so the server sends a duplicate silent/online alert pair. Fix: refresh
  last-seen when a recent replayed reading clears the silent state.
- Pushes sent while the server has no internet are recorded as attempted but are not retried.
- Current draw was **not measured**, so the power budget and any battery-life estimate are unverified.
  The calibration offset against a reference thermometer was also not measured.
- The optional servo was not implemented (the report already defers it).
 
## 7. Bill of materials
 
Prototype (one unit, built from the Fall 2026 kit):
 
| Part | Qty | Connection |
| --- | --- | --- |
| ESP32 DevKit V1 | 1 | USB power and programming |
| BMP280 temperature/pressure breakout (I2C, address 0x76) | 1 | SDA 21, SCL 22 |
| SSD1306 0.96" 128x64 OLED (SPI) | 1 | CS 5, DC 16, RST 17, SCK 18, MOSI 23 |
| Passive piezo buzzer | 1 | GPIO 27 (LEDC tone) |
| LEDs: red, yellow, green, with current-limiting resistors | 3 | GPIO 2, 4, 15 |
| Push button (Button 1: mute, and unlocks provisioning at boot) | 1 | GPIO 32 to GND, internal pull-up |
| Breadboard and jumper wires | 1 set | |
| 5 V USB wall adapter and USB cable | 1 | Use a wall adapter, not a laptop port (see section 9) |
 
Other kit parts on the breadboard (MPU6050, ATECC608A, LoRa module, servo, potentiometer) are not used.
 
Estimated cost per unit at 1,000 units:
 
| Part | Unit cost |
| --- | --- |
| ESP32-WROOM module (on a custom board instead of a DevKit) | $1.80 |
| BMP280 sensor | $0.85 |
| 0.96" OLED | $1.45 |
| Passive buzzer, LEDs, buttons, resistors | $0.35 |
| PCB and assembly | $2.25 |
| Enclosure | $1.50 |
| 5 V USB power adapter and cable | $1.80 |
| **Hardware total** | **$10.00** |
| Server, storage and pushes per device per month | $0.12 |
 
## 8. Test plan
 
| # | What | How | Pass when |
| --- | --- | --- | --- |
| 1 | Server unit tests | `cd server && python3 -m unittest discover -s tests -v` | All 36 tests pass |
| 2 | Valid signed reading | `simulate_device.py --secret <hex> --seq 200 --count 2` | `200` with a signed reply carrying the threshold |
| 3 | Wrong key | `simulate_device.py --secret <hex> --wrong-key` | `401 unauthorized` |
| 4 | Replay | Re-send an already used seq: `simulate_device.py --secret <hex> --seq 200` | `409 duplicate or replayed seq` |
| 5 | Dashboard login | Enter a wrong password 5 times | Locked out after 5 failures |
| 6 | Power-on self-test | Plug in or press EN | Red, yellow, green LEDs, then a beep; OLED shows reading, limit, Wi-Fi and server status |
| 7 | End to end | Warm the BMP280 with a finger | Value rises on the OLED and on the dashboard within about 3 s |
| 8 | Local alarm | Set the threshold just below room temperature on the dashboard | Within about 3 s: red LED, buzzer, OLED "DANGER!", dashboard OVERHEAT, ntfy push |
| 9 | Hysteresis and clear | Let the sensor cool | Stays DANGER until 2 C below the limit, then a "cleared" push |
| 10 | Mute | Press Button 1 during an alarm | Buzzer stops; red LED and OLED stay on |
| 11 | Silent alert | Turn the hotspot off for more than 5 min | "Guard stopped reporting" push (if the server still has internet); local alarm keeps working |
| 12 | Offline replay | Turn the hotspot back on | `STATUS` queue drains to "empty"; the chart gap fills in; "back online" alert |
| 13 | 72 h reliability | Run for 72 h, then `python3 tools/reliability_report.py --start "<start>" [--exclude "<from>" "<to>"]` | Data coverage ≥ 99%, every gap explained (results in section 9) |
 
## 9. 72-hour reliability test results
 
Device `guard-01`, firmware 0.4.0, on an iPhone hotspot with the server on a MacBook (port 5055), alarm
limit 27.0 C. Wed 2 Dec 20:20 to Sat 5 Dec 22:09, as two runs with a planned 1 h 49 m break excluded:
**72 h 00 m of running time**.
 
| Measure | Result |
| --- | --- |
| Data coverage (minutes with a stored reading) | 94.70% (4,091 / 4,320 min) |
| Real-time link uptime | 87.8% |
| Messages expected (one per 3 s) / received | 86,400 / 77,124 (89.3%): 75,606 live + 1,518 replayed |
| Requests rejected (bad signature, replay, malformed) | 0 |
| Live delivery delay | median 0.62 s, max 4.07 s |
| Network outages recovered with no data gap | 7 (10.7 min to 1 h 34 m) |
| Gaps in stored data over 60 s | 1 (3 h 49 m) |
| Overheat events | 5, all cleared |
| Watchdog resets | 0 |
 
The one gap came from the test setup: the server process was stopped and the laptop then slept, and the
ESP32 was powered from that laptop's USB. The phone hotspot caused 7 of the 9 outages because it left the
building with the operator. After the firmware change on day 3 (reboot timeout 15 min to 6 h), every
outage was fully backfilled from the flash queue.
 
Lessons: power the ESP32 from a wall adapter, host the server on an always-on machine, and use a fixed
router instead of a phone hotspot.
 
## 10. Runbook (operations and on-call)
 
**Alert: "Guard stopped reporting" (silent)**
 
1. If an `online` alert followed within about 15 s, it is the known duplicate alert (section 6). Ignore it.
2. Is the server running? `pgrep -f app.py` and `curl http://<host>:5000/healthz`. If not, restart it
   with the command in section 1, using `tee -a` so the log is appended to.
3. Is the network up? Check the hotspot or router is on and in range, and that the host IP has not changed
   (`ipconfig getifaddr en0`). If it changed, re-provision the device with the new server URL.
4. Does the device have power? The OLED should be on. If it is off, check the power supply.
5. On the Serial Monitor, type `STATUS`: Wi-Fi up, time synced, last HTTP result 200. If time is
   "NOT synced", check that NTP (UDP 123) is reachable.
6. After recovery, check the queue replayed: backfilled readings on the dashboard and the queue "empty" in `STATUS`.
 
**Alert: Overheat**
 
1. Check the room or pet right away. The device's buzzer will already have sounded.
2. If it is a false alarm, compare against a reference thermometer and set `OFFSET <c>` (needs a Button 1 boot).
3. Confirm a `cleared` alert follows once the temperature drops 2 C below the limit.
 
**Many 401 or 409 rejections in the request log**
 
1. 401 means a wrong key: the device was re-provisioned with the wrong secret, or something is forging
   requests. Check the sending address.
2. 409 means a replayed or old sequence number: a replay attempt, or a device restored from an old backup.
3. If it is an attack, block the address and rotate the device's secret: `python3 setup_device.py`, then
   `PROVISION` on the device.
 
**Planned firmware update**
 
1. Close the Serial Monitor. Use **Upload** only; never Erase Flash or Upload Filesystem Image.
2. Write down the time. Expect about 1 minute without data and one reboot.
3. Confirm `POST /ingest 200` resumes in the server log.
 
## 11. Architecture decision records
 
**ADR-1: Decide the alarm on the device.** The ESP32 compares each 2 s sample with the threshold and drives
the buzzer, LEDs and OLED itself. A pet is in danger whether or not the internet works, so the alarm must
not depend on the network. Cost: the threshold has to be synced to the device (signed server reply, section 5).
 
**ADR-2: HMAC-SHA256 per device, with sequence numbers and timestamps.** Every reading is signed with a
per-device secret; the server checks the signature, a strictly increasing `seq` (reserved in NVS in blocks
of 50) and the timestamp. This protects integrity and replay even over plain HTTP on a LAN. Cost: the device
needs a valid NTP clock, and the secret is only as safe as the flash (encryption is off).
 
**ADR-3: Queue readings in LittleFS while offline.** When Wi-Fi or the server is down, the firmware keeps one
reading every 10 s (about 12 h) and replays them oldest-first when the link returns; the server de-duplicates
by `seq`. Thinning to 10 s trades detail for a longer outage window. The 72 h test confirmed every outage
after day 3 was backfilled.
 
**ADR-4: Reboot after 6 h without Wi-Fi, not 15 min.** The original 15 min reboot cleared the clock during
short outages, and a cold boot without Wi-Fi cannot sync NTP, so readings stopped being recorded. Raising it
to 6 h (firmware 0.4.0) keeps the clock through normal outages; a 30 s watchdog still covers real hangs.
 
**ADR-5: Flask + SQLite on one host.** Simple to run on a laptop for one device, with WAL mode, owner-only
file permissions and an append-only audit table. It does not scale past about 100 devices or survive the
host sleeping; production would use an always-on host, PostgreSQL/TimescaleDB and a message broker.
 
**ADR-6: ntfy for phone pushes, plus a 5-minute silence alert.** ntfy needs no app account and works with
one HTTP call. A silence alert covers the case where the device stops reporting entirely. Cost: one shared
topic for all users, and pushes fail without retry when the server has no internet.
 
**ADR-7: Send every 3 s.** Fast enough for a live demo and a dashboard that reacts within seconds. At scale it
is wasteful: reporting every 60 s, or on a 0.2 C or alarm change, would cut traffic and storage by about 95%.
