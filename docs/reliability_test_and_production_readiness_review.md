# Reliability Test and Production Readiness Review

## 1. Summary

The Overheat Guard (ESP32 + BMP280, device `guard-01`, firmware 0.4.0) **ran for 72 hours** in two runs. The runs were separated by a 1 h 49 m planned break, and the test **completed the full 72 h target**, ending on Sat 5 Dec at 22:09.

| Measure | Result |
|---|---|
| Running time | 72 h 00 m 00 s of 72 h target (100%) |
| Data coverage (minutes with at least one stored reading) | **94.70%** (4,091 / 4,320 min) |
| Real-time link uptime (minutes the server was receiving live) | **87.8%** |
| Messages expected (one per 3 s) | 86,400 |
| Messages received | **77,124 (89.3%)**: 75,606 live + 1,518 replayed from the device's offline queue |
| Gaps in stored data over 60 s | **1** (3 h 49 m, cause below) |
| Network outages recovered with no data gap | 7 (10.7 min to 1 h 34 m) |
| Device reboots | 5 (1 firmware update, 2 at the start of a run, 2 during the gap's recovery) |
| Requests rejected (bad signature, replay, malformed) | 0 |
| Live delivery delay (device timestamp to server receipt) | median 0.62 s, max 4.07 s |
| Overheat events | 5 (limit 27.0 °C), all cleared |

The one real data loss came from the test setup (the server host stopped and slept), not from the device. After a firmware change on day 3, every network outage was fully backfilled from the device's flash queue.

## 2. Test setup

- **Device:** ESP32 DevKit, BMP280 over I2C, OLED, buzzer, LEDs. It samples every 2 s and sends one HMAC-signed reading every 3 s.
- **Network:** iPhone Personal Hotspot (2.4 GHz), WPA2. The campus network (UCI) was not usable: the ESP32 can't join its enterprise login network without storing personal credentials on the device.
- **Server:** Flask + SQLite on a MacBook on the same hotspot (`172.20.10.8:5055`), kept awake with `caffeinate`. Logs were kept in `run72.log`, and all readings, requests and alerts in `guard.db`.
- **Location:** a room at home, alarm limit set to 27.0 °C.
- **Runs:**
  - Run 1: Wed 2 Dec 20:20 → Thu 3 Dec 15:07 (18 h 47 m)
  - Planned break: Thu 3 Dec 15:07 → 16:56 (1 h 49 m, ESP32 unplugged; excluded from running time)
  - Run 2: Thu 3 Dec 16:56 → Sat 5 Dec 22:09 (53 h 13 m)
- **Analysis:** `server/tools/reliability_report.py --start "2026-12-02 20:20" --exclude "2026-12-03 15:07" "2026-12-03 16:56"`. It reads the database in read-only mode.

## 3. Messages expected against received

The device sends every 3 s while online. While offline, it keeps one reading every 10 s in a flash queue (up to about 12 h) and replays them on reconnect. So an outage is expected to deliver about one third of its messages, late.

| | Messages |
|---|---|
| Expected (72.00 h ÷ 3 s) | 86,400 |
| Received | 77,124 (89.3%) |
| Missing | 9,276 |
| … lost in the 3 h 49 m gap (230.9 min, nothing stored) | ≈ 4,618 |
| … not kept during the 7 recovered outages (295.9 min; 1,479 of ≈ 5,918 replayed, by design) | ≈ 4,439 |
| … reboots, firmware update and send-timing jitter | ≈ 219 |

Every message received was accepted: 75,606 live and 1,518 replayed, with 0 signature, replay or format rejections.

## 4. Every gap and outage, with cause

"Outage" means the server received nothing for over 60 s. "Gap" means minutes with no stored reading after the device's queue replayed.

| # | Start → end | Length | Data stored? | Cause |
|---|---|---|---|---|
| 1 | Wed 2 Dec 20:34 → Thu 3 Dec 00:24 | **3 h 51 m** | **No: a 3 h 49 m gap** | The server was stopped at 20:34:04 (operator error; the `caffeinate` wrapper ended at that second). With nothing holding it awake, the Mac idle-slept from 21:51 to 00:22. The device should have queued readings, but replayed only 7. Either the ESP32 lost power (it was on the Mac's USB while the Mac slept), or the hotspot was also off and the firmware's 15-minute "no Wi-Fi" reboot left it without a valid clock, so it stopped recording. I could not determine which. **Fixes:** never stop the server during a run; power the ESP32 from a wall adapter; raise the reboot timeout (see #3). |
| — | Thu 3 Dec 15:07 → 16:56 | 1 h 49 m | Excluded | Planned break between runs (ESP32 unplugged). Not counted as running time. |
| 2 | Thu 3 Dec 20:42 → 20:53 | 10.7 min | Yes (54 replayed) | Hotspot connection dropped. Backfilled, no reboot. |
| 3 | Fri 4 Dec 11:49 → 11:50 | ≈ 35 s | 12 s missing (under the 60 s gap threshold) | **Planned firmware update:** the Wi-Fi-loss reboot timeout went from 15 min to 6 h, so the device keeps its clock and keeps queuing through normal outages. |
| 4 | Fri 4 Dec 11:54 → 13:28 | 1 h 34 m | Yes (469 replayed) | Operator left home with the phone (hotspot). There was no reboot under the new firmware. |
| 5 | Fri 4 Dec 20:06 → 20:39 | 33.3 min | Yes (166 replayed) | Hotspot out of range or off. |
| 6 | Fri 4 Dec 22:47 → 23:43 | 56.0 min | Yes (280 replayed) | Hotspot out of range or off. |
| 7 | Sat 5 Dec 08:57 → 10:10 | 1 h 13 m | Yes (367 replayed) | Hotspot out of range or off. |
| 8 | Sat 5 Dec 11:03 → 11:14 | 10.7 min | Yes (53 replayed) | Hotspot dropped. |
| 9 | Sat 5 Dec 11:29 → 11:47 | 17.9 min | Yes (90 replayed) | Hotspot dropped. |
| — | Sat 5 Dec 22:09 → | — | — | **End of test.** Completed the full 72 h reliability test. |

**Reboots** (sequence-number jumps; the firmware reserves sequence numbers in blocks of 50):
- Thu 3 Dec 00:23 and 00:24: recovery from gap #1. The second one is probably the Serial Monitor resetting the board when opened.
- Thu 3 Dec 16:56 and 16:57: start of run 2, from plugging in, then the Serial Monitor.
- Fri 4 Dec 11:50: the firmware update.

The watchdog (30 s) never fired.

**What the data shows:** the phone hotspot was the weakest part of the system. It caused 7 of the 9 outages, because the network left the building whenever I did. Once the firmware stopped rebooting after 15 minutes offline, the device rode out every one of those outages with no data loss.

## 5. Alerts

| Kind | Count | Notes |
|---|---|---|
| overheat / cleared | 5 / 5 | 4 were live crossings of 27.0 °C (Thu 08:46, Thu 13:06, Fri 09:28, Fri 18:55), each cleared within 40 s to 10.5 min. 1 (Fri 20:40) was raised from a replayed reading: the crossing happened during outage #5, so the alert arrived only when the device reconnected. |
| silent | 16 | 7 real outages (#2, #4–#9); 3 at server start-up, when the device hadn't reported yet; **6 false duplicates** (see below). |
| online | 16 | Paired with the silent alerts. |

**Known bug found by this test:** after an outage, a recent replayed reading marks the device `online` but does not refresh the server's last-seen time. The monitor fires `silent` again about 1–13 s later, and the next live reading fires `online` again. This produced 6 of the 16 silent alerts. Fix: refresh last-seen when a recent replayed reading clears the silent state. I didn't apply it during the run, to avoid restarting the server.

**Push delivery is not verified for outage alerts.** The server, on the Mac, shared the hotspot, so during an outage the Mac had no internet either. Pushes sent then could not reach ntfy.sh, even though the server records each as attempted.

## 6. Temperature data

The room temperature ranged from 22.38 to 27.72 °C, with a mean of 24.02 °C. The alarm limit was 27.0 °C throughout, and the alarm clears 2 °C below it.

| Day | Min °C | Max °C | Mean °C | Readings |
|---|---|---|---|---|
| Wed 2 Dec (from 20:20) | 24.57 | 24.69 | 24.64 | 264 |
| Thu 3 Dec | 22.53 | 27.41 | 24.11 | 25,912 |
| Fri 4 Dec | 23.25 | 27.72 | 24.29 | 25,949 |
| Sat 5 Dec (to 22:09) | 22.38 | 25.30 | 23.26 | 24,999 |

## 7. Current draw against the Progress Report prediction

**Not measured yet. Fill in before submitting.**

| | Progress Report prediction | Measured |
|---|---|---|
| Average current, normal operation | _[from Progress Report]_ mA | _[measured]_ mA |
| Peak current (Wi-Fi transmit) | _[ ]_ mA | _[ ]_ mA |
| Buzzer/alarm active | _[ ]_ mA | _[ ]_ mA |
| Energy per day at 5 V | _[ ]_ Wh | _[ ]_ Wh |

Method: a USB power meter in line with the ESP32's supply, or a multimeter in series on 5 V. Average over at least 10 minutes of normal operation, then 1 minute with the alarm active. Explain any difference from the prediction (for example: Wi-Fi is never put to sleep, and the OLED stays on).

## 8. Production readiness review

### 8.1 Service levels

| Service level | Target | This test |
|---|---|---|
| Local alarm: buzzer, LED and OLED respond to an overheat within 2 s of sampling, with no network needed | 99.9% of device-powered time | Met whenever powered: the alarm logic runs locally every 2 s. The 30 s watchdog never fired. |
| Data completeness: minutes with a stored reading | ≥ 99% | 94.70% (below target, because of gap #1) |
| Live freshness: a reading reaches the server within 10 s | ≥ 99% of readings while online | 100% (max 4.07 s) |
| Overheat push: phone notified within 60 s of a crossing, while the server has internet | ≥ 99% | 4 of 4 live crossings sent at once. 1 crossing during an outage was notified only on reconnect. |
| Silent-device push: within 6 min of the device going quiet | ≥ 99% | Fired 5 min after every outage, but delivery was unverified while the hotspot was down. |
| Offline tolerance: no data loss for network outages | up to 6 h | Met for every outage after the firmware update (longest 1 h 34 m). |

### 8.2 Failure-mode table

| Failure | Effect | How it's detected | Mitigation now | What's still needed |
|---|---|---|---|---|
| Wi-Fi or hotspot lost | No live data | Server `silent` alert after 5 min | Flash queue (1 per 10 s, about 12 h), replay on reconnect; reboot only after 6 h | Fixed Wi-Fi that doesn't move with the user |
| Server host stops or sleeps | No data stored; no pushes | Nothing: no outside monitor (this was gap #1) | Device queues up to about 12 h if powered | Host on an always-on machine or cloud VM; external uptime check on `/healthz` |
| Device loses power | No sensing **and no alarm** | `silent` alert | None | Wall power plus a small backup battery; a power-loss flag on the next boot |
| Device clock unset (no NTP after a cold boot without Wi-Fi) | Readings not recorded until time syncs | `STATUS` shows "time NOT synced" | 6 h reboot timeout keeps the clock through normal outages | An RTC module, or store readings with uptime and fix the timestamps once the clock syncs |
| Server has no internet | Pushes fail without anyone noticing | Server log only | — | Retry queue for pushes; flag pushes that failed |
| Sensor fault (BMP280 missing) | No readings; alarm can't trigger | Serial log; device keeps retrying | Retry every sample | Send a "sensor fault" status that raises its own alert |
| False duplicate silent/online alerts | Alert noise | Seen in this test | — | The last-seen fix described in §5 |
| Overheat during an outage | Phone not notified until reconnect | Alert on replay (seen Fri 20:40) | Local buzzer and LED still fire | Cellular fallback or a second network path |
| Forged or replayed readings | False data or false alarms | 401/409 rejections recorded in the request log | HMAC-SHA256 per device, sequence-number check, timestamp check | Per-device key rotation; HTTPS with certificate checking on |
| Device secret extracted from flash | Device can be impersonated | — | Secret entry needs Button 1 held at boot | Flash encryption and secure boot |
| Queue full (offline more than about 12 h) | Oldest or newest readings dropped (`droppedCount`) | `STATUS` | — | Larger queue; send fewer readings during long outages |

### 8.3 What breaks at 100 and at 1,000 devices

Load per device: one request every 3 s (0.33 requests/s), 28,800 rows/day, about 5 MB/day in SQLite (measured: 11.5 MB for 67k rows).

**At 100 devices** (33 requests/s, about 0.5 GB/day):
- **Flask's development server:** it isn't built for this load. Run it under a production server (gunicorn behind nginx).
- **SQLite:** about 33 writes/s works in WAL mode, but it's close to the limit when dashboard reads happen at the same time. The 0.5 GB/day growth needs a retention policy, for example keeping raw data 7 days and minute averages after that.
- **Provisioning:** each device's secret is created by hand with `setup_device.py` and typed in over the serial port. That's 100 manual sessions. It needs a factory provisioning step.
- **One ntfy topic and one dashboard password:** every user would see every device's alerts. Needs user accounts and a topic or channel per owner.
- **Silence checks:** a check of all devices every 15 s is still cheap.

**At 1,000 devices** (333 requests/s, about 5 GB/day, about 10 billion rows a year):
- **SQLite's single writer** becomes the bottleneck. Move to PostgreSQL or TimescaleDB, or a managed time-series database, with a queue in front (MQTT or a message broker).
- **Sending every 3 s is wasteful:** report every 60 s, or immediately on any change of more than 0.2 °C or an alarm change. That cuts traffic and storage by about 95%.
- **Shared-network rate limiting:** limits are per sender address. Devices behind one shared network address are fine today, because only rejected requests count, but one misbehaving device could block the rest.
- **Alert floods:** a regional power cut means hundreds of silent alerts at once. Needs grouping and quiet periods.
- **Keys and firmware:** 1,000 HMAC keys in a JSON file isn't manageable. Needs a key store, rotation, and over-the-air firmware updates (today's update needed a USB cable).
- **Operations:** a single laptop server is a single point of failure. Needs redundancy, monitoring and an on-call rota.

### 8.4 Unit cost at volume

**Fill in with real prices (per-unit at 1,000 units):**

| Part | Unit cost |
|---|---|
| ESP32-WROOM module (on a custom board instead of a DevKit) | _[ ]_ |
| BMP280 sensor | _[ ]_ |
| 0.96" OLED | _[ ]_ |
| Passive buzzer, 2 LEDs, 2 buttons, resistors | _[ ]_ |
| PCB and assembly | _[ ]_ |
| Enclosure | _[ ]_ |
| 5 V USB power adapter and cable | _[ ]_ |
| **Hardware total** | _[ ]_ |
| Server, storage and pushes per device per month (from the §8.3 load) | _[ ]_ |

### 8.5 On-call runbook

**Alert: "Guard stopped reporting" (silent)**
1. Check the dashboard: is "Last seen" still counting up? If an `online` alert followed within about 15 s, it's the known duplicate alert. Ignore it.
2. Is the server host awake and the server running? Run `pgrep -f app.py` and check `curl http://<host>:5055/healthz`. If not, restart it with the documented command, using `tee -a` so the log is appended to.
3. Is the network up? Check that the hotspot or router is on and in range, and that the host IP hasn't changed (`ipconfig getifaddr en0`). If it changed, re-provision the device.
4. Does the device have power? The OLED should be on. If it's off, check the power supply.
5. On the device's Serial Monitor, type `STATUS`. Wi-Fi should be up, time should be synced, and the last HTTP result should be 200. If time is "NOT synced", check that NTP (UDP port 123) is reachable.
6. After recovery, check that the queue replayed: the dashboard shows the backfilled readings, and `STATUS` shows the queue as "empty".

**Alert: Overheat**
1. Check the room or pet right away. The device's buzzer will already have sounded.
2. If it's a false alarm, compare against a reference thermometer and set a calibration offset with `OFFSET <c>` (needs a Button 1 boot).
3. Confirm a `cleared` alert follows once the temperature drops 2 °C below the limit.

**Many 401 or 409 rejections in the request log**
1. 401 means a wrong key. Was the device re-provisioned with the wrong secret, or is something forging requests? Check the sending address.
2. 409 means a replayed or old sequence number. Likely a replay attempt, or a device restored from an old backup.
3. If it's an attack, block the address and rotate the device's secret: run `setup_device.py`, then `PROVISION`.

**Planned firmware update**
1. Close the Serial Monitor. Use **Upload** only; never Erase Flash or Upload Filesystem Image, which would wipe the settings and the queue.
2. Write down the time. Expect about 1 minute without data and one reboot.
3. Confirm `POST /ingest 200` resumes in the server log.

## 9. Lessons learned

1. **The network should not travel with the operator.** A phone hotspot caused 7 of the 9 outages. A fixed router or a registered campus device network would remove most of them.
2. **The firmware change worked:** raising the Wi-Fi-loss reboot from 15 min to 6 h meant every later outage (up to 1 h 34 m) lost no data.
3. **The server host is the real single point of failure.** The only data loss came from the server stopping and the laptop sleeping, not from the device.
4. **Long runs find bugs that unit tests miss:** the duplicate silent/online alert, and the delayed overheat alert for a crossing during an outage.
5. **Maintaining a 72 h run on a mobile hotspot required careful coordination** because the operator had to keep the hotspot nearby; a fixed network would eliminate this operational constraint.