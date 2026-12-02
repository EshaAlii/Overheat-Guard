# Test plan - Overheat Guard (Team T12)

What we test, how, and what "pass" means. Automated tests cover the server; hardware tests are manual
and are run on the kit with a phone hotspot (campus Wi-Fi isolates clients). Record results in the
"Result" column with the date and who ran it. **Do not fill in a result you did not observe.**

## 1. Automated server tests (no hardware)

```bash
cd server
python3 -m venv .venv && source .venv/bin/activate     # Windows: .venv\Scripts\activate
pip install -r requirements.txt
python3 -m unittest discover -s tests -v
```

Expected: `Ran 36 tests ... OK` (36 tests in `server/tests/test_server.py`, verified on a clean clone
with Python 3.13 on Linux, Dec 1 2026). The "devices.json not found" warnings printed by the hardening
tests are expected.

| Area | Tests (class) | What they prove |
|------|---------------|-----------------|
| Signing and replay | `IngestTests` (14) | valid reading accepted and reply signed; wrong key, tampered field, unknown device -> 401 (same answer); reused seq -> 409; malformed -> 400; stale live / future or >48 h buffered -> 400; every request logged with a reason; audit tables refuse UPDATE/DELETE; rate limit counts only rejections |
| Alerts | `AlertTests` (7) | overheat pushes once then re-notifies after 15 min; cleared push; normal reading sends nothing; old buffered readings never alert, recent newest ones do; silence alert fires once and "back online" follows |
| Dashboard | `DashboardTests` (7) | login required for pages and API; wrong password and lockout; state API; threshold needs CSRF and range and reaches the device; security headers + CSP nonce; Secure cookie default |
| Hardening | `HardeningTests` (6) | short `GUARD_PASSWORD`/`GUARD_SECRET_KEY` refused; JSON content type required; bad `hours` -> 400; invalid fields; buffered replay does not replace live state; `no-store` caching |
| Files | `FileTests` (2) | `guard.db` and its WAL files are created 0600; an existing world-readable DB is fixed |

## 2. Server smoke test against a running server (no hardware)

Use a **separate database** so the simulator never touches the real device's anti-replay counter
(see `docs/runbook.md`, "Real device gets 409 on every reading").

```bash
cd server
export GUARD_DB=/tmp/guard-smoke.db GUARD_DEVICES=/tmp/devices-smoke.json
python3 setup_device.py                         # prints a test secret (for this smoke DB only)
export GUARD_PASSWORD="$(python3 -c 'import secrets;print(secrets.token_urlsafe(16))')"
python3 app.py --host 127.0.0.1 --port 5055 &
SECRET=$(python3 -c "import json;print(json.load(open('/tmp/devices-smoke.json'))['guard-01'])")
curl -s http://127.0.0.1:5055/healthz                                                  # ok
python3 tools/simulate_device.py --url http://127.0.0.1:5055 --secret "$SECRET" --count 3   # 200 x3
python3 tools/simulate_device.py --url http://127.0.0.1:5055 --secret "$SECRET" --wrong-key # 401
python3 tools/simulate_device.py --url http://127.0.0.1:5055 --secret "$SECRET" --seq 5     # 409
kill %1
```

Observed on a clean clone (Linux, Dec 1 2026): `ok`, three `200`, `401`, `409`; `GET /` redirects to
`/login`; `/api/state` without login -> `401`.

## 3. Firmware build (no hardware)

```bash
cd firmware && pio run          # compile only; does not upload
```

Observed on a clean clone (PlatformIO Core 6.2.0, Linux, Dec 1 2026): `SUCCESS`, no warnings,
RAM 14.9 %, flash 79.8 % of the 1.25 MB app partition.

## 4. Hardware tests (kit + phone hotspot)

Setup: server on the laptop (`--port 5055` on macOS), laptop and ESP32 on the same 2.4 GHz hotspot,
Serial Monitor open, dashboard open, ntfy subscribed on a phone. Threshold 30 C unless stated.

| ID | Test | Steps | Pass criteria | Result |
|----|------|-------|---------------|--------|
| H1 | Power-on self test | Plug in | red, yellow, green LED in turn, short beep; OLED shows "Overheat Guard T12" | |
| H2 | Sensor + units | `STATUS` | `temp` in C, `sensor ok`; OLED value matches dashboard within one refresh | |
| H3 | Calibration | Reference thermometer next to the BMP280 for 10 min; Button-1 boot; `OFFSET <c>` | OLED within 0.5 C of the reference **[NEEDS DATA: reference thermometer model and reading]** | |
| H4 | End to end | Warm the BMP280 with fingers | value rises on OLED, then dashboard (<= ~3 s later); chart shows it | |
| H5 | Warning | Dashboard limit ~1 C above current temp | OLED limit updates within ~3 s; yellow LED; OLED "WARNING" | |
| H6 | Danger + push | Limit just below current temp | red LED, ~6 s buzzer burst, OLED "DANGER!", dashboard OVERHEAT, ntfy push on phone | |
| H7 | Silence | Press Button 1 during the burst | buzzer stops, OLED "DANGER (muted)"; red LED stays | |
| H8 | Clear | Raise limit back to 30 | green LED; "Temperature back to normal" push | |
| H9 | Wi-Fi drop | Hotspot off 2 min, then on | OLED `Wi-Fi --`, `Buf`; alarm still works; after reconnect `Queue drained.` on serial and the gap filled on the chart (buffered points) | |
| H10 | Server down | Stop `app.py` 2 min, restart | OLED `Srv --`, `Buf`; queue drains on restart; no duplicate rows (409s are fine) | |
| H11 | Silence alert | Unplug ESP32 > 5 min | "Guard stopped reporting" push; on replug "Guard back online" | |
| H12 | Overheat during outage | Hotspot off, warm sensor past limit, hotspot on | local alarm during outage; overheat push arrives after reconnect (recent buffered reading) | |
| H13 | Reboot keeps seq | Press EN/reset twice | no 409 storm; `seq` jumps to the next block of 50 | |
| H14 | Wrong secret | Provision a wrong secret (test only) | `STATUS` shows last HTTP 401; `rejected` counts; dashboard shows nothing new | |
| H15 | Privileged console locked | Normal boot, type `FORGET` | `LOCKED`; credentials still present | |
| H16 | Long Wi-Fi loss | Hotspot off > 15 min | serial "Wi-Fi down for 15 min: rebooting to recover." then reconnects when the hotspot returns | |
| H17 | Current draw | USB meter inline, NORMAL state, 10 min | record average mA and peak **[NEEDS DATA]** | |
| H18 | 72 h unattended run | See section 5 | see section 5 | |

## 5. Reliability test (72 h, unattended)

1. Pick a place with reliable power and a network you control; confirm the device connects there.
2. Note the start time (local) and leave the laptop awake (macOS: `caffeinate -dimsu &`, lid open,
   power connected) with the server running on port 5055.
3. Do not touch the device for 72 h. Keep the serial log if a laptop is attached
   (`pio device monitor --raw | tee logs/run.log`) and keep `server/guard.db`.
4. Afterwards run `python3 tools/reliability_report.py --start "<start>" --end "<start + 72 h>"` (or the
   SQL in `docs/sql/reliability.sql`) and paste Q1, Q2, Q3/Q4, Q5, Q8 into the report.

Pass: >= 72 h span; every gap > 15 s listed with a cause; the number of readings received compared
with the 3 s expectation (`expected = seconds / 3`); measured current compared with the Progress Report
prediction (34 mA predicted at a 30 s interval).

**Counting rules (from the code):** live readings every 3 s; while offline the queue keeps one reading
per ~12 s (`QUEUE_EVERY_MS` = 10 s, checked on the 3 s send tick), up to ~1 MB; a reboot skips up to 49
`seq` numbers (NVS blocks of 50). So use timestamps (`ts_epoch`), not `seq`, to count missing data.
