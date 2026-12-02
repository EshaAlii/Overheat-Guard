# Runbook - Overheat Guard (Team T12)

For whoever is on call for the device and the laptop server. Start at the symptom.
Never paste the Wi-Fi password, device secret (`server/devices.json`), dashboard password or ntfy topic
into chat, issues, commits or screenshots.

## 0. Normal state (what "healthy" looks like)

| Where | Healthy |
|-------|---------|
| OLED bottom line | `Wi-Fi ok  Srv ok` (no `Buf`) |
| LEDs | green (normal), yellow (within 2 C of limit), red only when over the limit |
| Dashboard | status NORMAL, "Last seen" a few seconds, chart updating |
| `curl http://<laptop-ip>:5055/healthz` | `ok` |
| Serial `STATUS` | `Wi-Fi up  time synced  last HTTP 200`, `sent ok` increasing, `queue empty` |

## 1. Start / stop the server

```bash
cd server
source .venv/bin/activate                       # created once: python3 -m venv .venv && pip install -r requirements.txt
export GUARD_PASSWORD='<at least 12 characters>'  # or omit: a random one is printed at start-up
export NTFY_TOPIC='<your long random topic>'      # optional: phone pushes
python3 app.py --host 0.0.0.0 --port 5055        # macOS: 5000 is taken by AirPlay Receiver
```

Stop with Ctrl+C. For an unattended run on macOS keep the laptop awake: `caffeinate -dimsu &`, power
connected, lid open. Find the laptop IP with `ipconfig getifaddr en0` (macOS) or `hostname -I` (Linux).

## 2. Symptoms and fixes

| Symptom | Check | Likely cause | Fix |
|---------|-------|--------------|-----|
| Phone: "Guard stopped reporting" | OLED bottom line; `STATUS` | (a) device unpowered, (b) Wi-Fi down, (c) server unreachable | (a) check USB power, replug; (b) check hotspot/router, the device retries every 20 s and reboots after 15 min without Wi-Fi; (c) see next rows. Readings queue on the device (~12 h) and replay automatically. |
| Dashboard "WAITING FOR DATA", OLED `Srv --` | `STATUS` -> last HTTP | `0` or negative: cannot reach server | Same network? Campus Wi-Fi isolates clients: use a hotspot. Laptop IP changed? Re-provision with the new URL. Firewall: allow Python. `/healthz` from the phone must say `ok`. |
| last HTTP `401` | `request_log` reason `bad signature` / `unknown device` | wrong device secret or device ID | Re-provision (Button-1 boot, `PROVISION`) with the secret for this device ID. If you ran `setup_device.py` again, it **rotated** the secret. |
| last HTTP `400` | reason in `request_log` | clock not synced (`time NOT synced`), or stale timestamp | Network must allow NTP (UDP 123). Hotspots normally do. Wait for `time synced`. |
| Real device gets `409` on every reading | `SELECT last_seq FROM device_state` is huge (~1.8e9) | `tools/simulate_device.py` was run against the real DB with the real device ID (its default seq is the Unix time) | Prevention: run the simulator only with a separate `GUARD_DB`. Recovery (destructive, do it only with the team's agreement, after backing up `guard.db`): stop the server, `cp guard.db guard.db.bak`, then `sqlite3 guard.db "UPDATE device_state SET last_seq=<real device seq - 1> WHERE device_id='guard-01';"` |
| `429` in `request_log` | `SELECT remote, COUNT(*) FROM request_log WHERE result='rejected' AND at > strftime('%s','now','-5 minutes') GROUP BY remote;` | > 120 rejected requests per minute from one IP (attack or a misconfigured device) | Valid readings are never throttled. Find and fix the sender; the limit clears after a minute. |
| No phone pushes, but alerts on the dashboard | server console prints `NTFY_TOPIC not set` or `ntfy push failed` | topic not set, wrong topic in the app, or no internet on the laptop | Set `NTFY_TOPIC` and restart; subscribe to the same topic in the ntfy app; check laptop internet. `alerts.push_attempted = 1` means the server tried. |
| OLED `SENSOR ERROR`, red LED | wiring | BMP280 lost on I2C (SDA 21, SCL 22, address 0x76) | Reseat wires; the firmware re-initialises the sensor every 2 s on its own. |
| Buzzer never sounds | `STATUS` alarm ON? | the burst is only ~6 s at the moment the limit is crossed; or muted | Expected behaviour. Red LED + OLED + push are the lasting alert. |
| Device reboots in a loop | serial log | watchdog (30 s) or Wi-Fi-down reboot (15 min) | Capture the serial log; check power supply/cable; check Wi-Fi credentials. |
| `LOCKED` when typing `PROVISION`/`FORGET`/`OFFSET` | - | privileged console needs Button 1 held at power-on | Hold Button 1, press EN (reset) or replug, release, type the command within 3 s. |
| Dashboard login "Too many attempts" | - | 5 wrong passwords from one IP within a minute | Wait a minute. |
| Server will not start: `GUARD_PASSWORD must be at least 12 characters` | - | short password in the environment | Use >= 12 characters, or unset it to get a random one. |
| Server will not start: `Address already in use` on 5000 | `lsof -nP -iTCP:5000 -sTCP:LISTEN` shows ControlCenter | macOS AirPlay Receiver | Use `--port 5055` (and provision the device with `:5055`). |

## 3. Useful queries (read-only)

```bash
cd server && sqlite3 -readonly -header -column guard.db
```
```sql
-- last 10 readings
SELECT seq, datetime(ts_epoch,'unixepoch','localtime') t, temp_c, alert, buffered FROM readings ORDER BY id DESC LIMIT 10;
-- rejected requests in the last hour, by reason
SELECT reason, COUNT(*) FROM request_log WHERE result='rejected' AND at > strftime('%s','now','-1 hour') GROUP BY reason;
-- recent alerts
SELECT datetime(at,'unixepoch','localtime') t, kind, message FROM alerts ORDER BY id DESC LIMIT 10;
-- device state
SELECT device_id, last_seq, datetime(last_seen,'unixepoch','localtime') last_seen, last_temp, over_active FROM device_state;
```
Full reliability queries: `docs/sql/reliability.sql` or `python3 tools/reliability_report.py`.

## 4. Routine tasks

- **Rotate a device secret:** `python3 setup_device.py guard-01` (prints the new secret once), restart
  the server, then re-provision the device. Old readings stay valid in the DB.
- **Add a device:** `python3 setup_device.py guard-02`, restart the server, provision the new board with
  device ID `guard-02`.
- **Change the threshold:** dashboard (15-50 C). The device picks it up on its next send (~3 s) and
  keeps it in NVS.
- **Back up data:** stop the server, copy `guard.db` (and any `-wal`/`-shm`), keep permissions 0600.
- **Before returning the kit:** Button-1 boot, type `FORGET` (erases Wi-Fi credentials, device secret,
  calibration offset, threshold and offline queue on the board), then remove the device from
  `server/devices.json`.

## 5. Escalation

| Who | Area (from git history and the Progress Report) |
|-----|-----------------------------------------------|
| Anish Shivamurthy | firmware: LEDs/buzzer/button, local alarm, provisioning script |
| Sahil Gupta | server hardening, firmware TLS/console hardening, dependency pinning |
| Esha Sarfraz | dashboard, ntfy alerts, initial repository |

**[TEAM: confirm owners and add a contact channel that is not a personal phone number.]**
