# Overheat Guard (Team T12): silent demo video, EDL, voiceover script and shot list

**File:** `OverheatGuard_T12_demo_silent.mp4`, 1920×1080, 30 fps, H.264, no audio, **4:59.5**.
**Rubric:** Final Report video (25 pts). The Project Guidelines ask for "a narrated demo video of about 5 minutes (silent videos lose marks)". C17 asks for a "narrated demo video showing the device working end to end, with an explanation of what is happening". The video structure and narration below are new and built from those requirements. They do not use `docs/demo-video-script.md`.

**What is real:** every screen clip shows commands that actually ran, or code from the repo at `main` 93a1c69. Nothing in a terminal was typed after the fact or edited. The only additions are cuts, speed-ups (marked ×N), crops and yellow caption labels.
- **Dashboard clips (3:29–3:43):** the real server code running on a **copy** of your real `server/guard.db`. The readings come from guard-01, fw 0.4.0, Nov 17–18. The chart says "No readings in the last 24 hours" because that data is 13 days old.
- **Security clips (4:00–4:22):** these hit a **scratch** server with its own throwaway database, using the repo's `tools/simulate_device.py`. The video says so on screen, so it isn't presented as sensor data.
- **Not shown anywhere:** no secret, real password or ntfy topic is on screen.

**Placeholders:** six cards (P1, P2, P3, P3b, P4, P5) mark the board and phone shots only you can film. Each card has a countdown, so you can drop a clip of the same length straight in.

## Timeline / EDL
| Time | Scene | Source (raw take, range) | On-screen caption |
|---|---|---|---|
| 0:00–0:05 | Title card | — | Overheat Guard · Team T12 · names |
| 0:05–0:25 | **P1 placeholder**: device on desk | film | — |
| 0:25–0:55 | **P2 placeholder**: component close-ups | film | — |
| 0:55–1:00.5 | README architecture diagram | take6_vscode 3.1–8.6 | README.md: sensor → ESP32 → Wi-Fi → Flask + SQLite → dashboard + ntfy |
| 1:00.5–1:06 | Pin map | take6_vscode 11.2–16.7 | iot_pins.h: LEDs 2/4/15, buzzer 27, Button 1 32, I2C 21/22 |
| 1:06–1:11.5 | main.cpp header (behaviour) | take6_vscode 19.3–24.8 | sample 2 s, send 3 s, local alarm |
| 1:11.5–1:17.5 | sampleTick / evaluateAlarm | take6_vscode 35.5–41.5 | decision on the board (2 °C hysteresis) |
| 1:17.5–1:23 | alarmTick / Button 1 ISR | take6_vscode 44.6–50.1 | LEDs + 6 s buzzer burst; Button 1 mutes |
| 1:23–1:28.5 | setup(): self-test + button-held provisioning | take6_vscode 80.0–85.5 | provisioning only with Button 1 held |
| 1:28.5–1:34.5 | HMAC signing | take6_vscode 52.7–58.7 | hmacB64 + canonicalString |
| 1:34.5–1:40.5 | sendTick | take6_vscode 61.8–67.8 | signed reading every 3 s; queue if down |
| 1:40.5–1:46.5 | LittleFS queue + drainTick | take6_vscode 70.9–76.9 | queue replayed in order with back-off |
| 1:46.5–1:53.5 | app.py /ingest checks | take6_vscode 105.3–112.3 | 429 / 401 / 400 checks |
| 1:53.5–1:59.5 | evaluate_live + ntfy | take6b_vscode 3.0–9.0 | overheat / cleared / silent → ntfy |
| 1:59.5–2:04.5 | SQLite schema | take6_vscode 89.1–94.1 | readings, append-only request_log, alerts |
| 2:04.5–2:59.5 | **P3 placeholder**: live demo end to end | film | — |
| 2:59.5–3:09.5 | **P3b placeholder**: live dashboard screen recording | screen-record | — |
| 3:09.5–3:29.5 | **P4 placeholder**: outage + replay | film | — |
| 3:29.5–3:39.5 | Dashboard, real stored data (cropped) | take7_login 88.5–98.5 | copy of our real guard.db, last reading Nov 18 |
| 3:39.5–3:43 | Dashboard alert history | take7_login 107.5–111.0 | overheat, cleared, silent, back online |
| 3:43–3:50.3 | guard.db readings + request_log | take3_db 4.0–15.0 ×1.5 | every request logged with its reason |
| 3:50.3–4:00.8 | guard.db alerts + gaps > 30 s | take3b_db 1.5–17.2 ×1.5 | evidence for the reliability report |
| 4:00.8–4:10.8 | Signed readings → 200 | take2_security 1.0–11.0 | correctly signed → 200, signed reply |
| 4:10.8–4:14.3 | Wrong key → 401 | take2_security 13.5–17.0 | 401 unauthorized |
| 4:14.3–4:17.8 | Replay → 409 | take2_security 19.5–23.0 | 409 |
| 4:17.8–4:19.3 | Flood command | take2_security 25.5–27.0 | flood from one IP |
| 4:19.3–4:22 | Flood result: 118×400, 12×429 | take2b_flood_result 0.2–2.9 | rate-limited → 429 |
| 4:22–4:30.8 | Login: wrong password ×6 → "Too many attempts" | take7_login 0.5–22.5 ×2.5 (cropped) | locked out after 5 tries |
| 4:30.8–4:38.5 | git ls-files / check-ignore | take5_repo 1.0–16.4 ×2 | secrets, db, keys git-ignored |
| 4:38.5–4:46.5 | unittest: 36 tests OK | take1_tests 2.0–14.0 ×1.5 | 36 server tests pass |
| 4:46.5–4:54.5 | **P5 placeholder**: wrap-up shot | film | — |
| 4:54.5–4:59.5 | End card | — | repo URL |


---

## Voiceover script (about 700 words, three voices)

| Speaker | Sections & Timestamps | Approx. Time |
|---|---|---|
| **Anish** | Intro (`0:00–0:25`), Live demo (`2:04–3:09`), Wrap-up (`4:46–5:00`) | ~1:44 |
| **Sahil** | Components (`0:25–0:55`), Outage & replay (`3:09–3:29`), Reliability evidence (`3:29–4:00`) | ~1:21 |
| **Esha** | Architecture & firmware (`0:55–1:28`), Signing, queue & server (`1:28–2:04`), Security (`4:00–4:46`) | ~1:55 |

Read it at a relaxed pace. Every number in **[brackets]** has to come from your own measurement. Don't say a number you didn't measure.

**0:00–0:25 · Intro · ANISH** (P1: device on the desk)
> Hi, we're Team T12: I'm Anish, and I'm here with Sahil and Esha. This is Overheat Guard. The idea is simple: if you leave a pet alone in an apartment and the AC quits, the room can get dangerously hot, and nobody finds out until it's too late. Our device sits in that room, keeps an eye on the temperature, sounds an alarm right there, and sends a push notification to your phone, even when you're miles away. A phone app alone can't do that, because your phone leaves with you. The sensor has to stay behind.

**0:25–0:55 · Components · SAHIL** (P2: close-ups)
> Here's what's on the board. The brain is an ESP32 DevKit. The BMP280 is our temperature sensor, on the I2C bus on pins 21 and 22. The small OLED is on SPI and shows the current reading, the limit, and whether Wi-Fi and the server are reachable. These three LEDs are the status lights: green means normal, yellow means we're within two degrees of the limit, and red means danger. The buzzer on pin 27 is the local alarm, and Button 1 on pin 32 silences it. Everything else runs on a laptop: a small Flask server with a SQLite database, a login-protected dashboard, and phone pushes through ntfy.

**0:55–1:28 · Architecture and firmware · ESHA** (README, pin map, main.cpp)
> This diagram from our README is the whole system in one line: sensor, ESP32, Wi-Fi, server, dashboard and phone. And this is the pin map we just walked through. In the firmware, the board reads the sensor every two seconds and makes the decision right there on the ESP32, so the alarm works even if the network is completely down. The alarm turns on at the limit and doesn't clear until the room is two degrees cooler, so it won't flicker on and off right at the threshold. Here's where the LEDs and the six-second buzzer burst are driven, and Button 1 is caught by an interrupt, so a press is never missed. When the board boots it runs a quick self-test, and you can only change its Wi-Fi or secrets over serial if you're physically holding Button 1 at power-on.

**1:28–2:04 · Signing, offline queue, server · ESHA** (HMAC, sendTick, queue, app.py)
> Every three seconds the board sends one reading to the server, and each reading is signed with HMAC-SHA256 using a secret that's unique to this device, plus a sequence number that only ever goes up. If Wi-Fi or the server is down, the reading goes into a queue in flash instead, and when the connection comes back, the queue replays in order. On the server side, the ingest route checks everything before it trusts a reading: is this IP flooding us, is the signature right, is the timestamp sane, and has this sequence number been seen before? Good readings go into SQLite, and the alert logic decides when to push to your phone: overheat, back to normal, or "this device has gone quiet."

**2:04–3:09 · Live demo · ANISH** (P3 + P3b)
> Now let's watch it run end to end. When I power it on, you can see the self-test: red, yellow, green, and a short beep. The OLED reads **[ ]** degrees, and the dashboard on the laptop shows the same value, updated just a few seconds ago. I'm going to warm the sensor between my fingers, and you can see the number climb on the OLED first and then on the dashboard and its chart. Next I'll set the limit on the dashboard to just above the current temperature. Within about three seconds the new limit shows up on the OLED, and the yellow warning light comes on. Now I'll drop the limit below the room temperature. The red LED comes on, the buzzer goes off, the OLED says DANGER, the dashboard switches to OVERHEAT, and here's the push notification arriving on my phone. Pressing Button 1 silences the buzzer, and when I raise the limit back to thirty, everything clears and we're back to green.

**3:09–3:29 · Outage · SAHIL** (P4)
> The goal of this course was a device that's still working three days after you stop looking at it, so let's break the network on purpose. I'm turning the hotspot off. The local alarm still works, and the OLED shows the server is unreachable and that it's buffering. When the hotspot comes back, the queued readings replay, and you can see the gap in the chart fill back in.

**3:29–4:00 · Reliability evidence · SAHIL** (dashboard + guard.db queries)
> Everything the server sees is logged, which is how we explain every gap in our reliability report. This is our dashboard running on a copy of our real database, with the alert history from our test sessions: overheat, cleared, silent for more than five minutes, and back online. These queries count our readings, show every request with the reason it was accepted or rejected, and list every gap longer than thirty seconds. In our 72-hour unattended run we got **[ ]** of **[ ]** expected readings, the gaps were caused by **[ ]**, and we measured **[ ]** milliamps against the **[ ]** we predicted in our progress report.

**4:00–4:46 · Security · ESHA** (terminal, login, repo, tests)
> On security, here's the server under attack, using the test client from our repo, which signs readings exactly the way the ESP32 does. A correctly signed reading gets a 200, and the server's reply is signed too, so the board can't be fed a fake limit. The same reading signed with the wrong key gets a 401, a replayed sequence number gets a 409, and a flood of junk requests gets cut off with 429s. The dashboard needs a password and locks you out after five wrong tries. Our repository has no Wi-Fi passwords, device secrets or database in it; those files are git-ignored. And our automated suite of thirty-six server tests passes. To be honest about the weak spots: by default the traffic is plain HTTP on the local network, and the ESP32's flash isn't encrypted. Both are in our threat model.

**4:46–5:00 · Wrap-up · ANISH** (P5 + end card)
> So that's Overheat Guard. It senses the room, decides locally, alerts you remotely, and recovers on its own when the network comes back. The code, README and docs are in our repository. Thanks for watching.

---

## Board and phone clips you still need to film (before the kit goes back)
Film in landscape (16:9) with room lights on, and hold each shot steady for 2–3 s. **Never show the Serial Monitor:** it prints the Wi-Fi network name and the server URL. Setup: Mac and ESP32 on your hotspot, the server running on :5055, dashboard open and signed in, the ntfy app subscribed with notifications on, limit at 30 °C.

| # | Length | What to capture |
|---|---|---|
| P1 | 20 s | The finished device on the desk, powered, green LED on, OLED showing the temperature. Slow push-in, then pan to the laptop dashboard and the phone. |
| P2 | 30 s | Close-ups, about 4 s each, pointing with a pen: ESP32, BMP280, OLED, the three LEDs, buzzer, Button 1. |
| P3 | 55 s | One continuous take with the OLED and the laptop dashboard in frame together: (1) power on: red → yellow → green self-test + beep; (2) OLED matches the dashboard; (3) pinch the BMP280, value climbs; (4) set the limit ≈1 °C above the reading → OLED limit updates, YELLOW; (5) set it below the reading → RED + buzzer + OLED "DANGER!" + dashboard OVERHEAT; (6) phone lock screen with the ntfy push; (7) press Button 1 → buzzer stops; set the limit back to 30 → GREEN. |
| P3b | 10 s | Mac screen recording (Cmd+Shift+5 → record selected window, browser only, already signed in): live readings arriving, "Last seen" counting, chart filling. |
| P4 | 20 s | Turn the hotspot off on camera → OLED shows the server/Wi-Fi down and buffering → wait about 30 s → hotspot on → dashboard gap fills in. |
| P5 | 8 s | The device on the desk, green LED, slow pull-back. |

Also measure: the 72 h run numbers (uptime, expected vs received, every gap and its cause), the current draw in mA (USB meter), and the OLED temperature for the P3 line.

---

## How the system works, in plain English
1. **Hardware.** The ESP32 is a small Wi-Fi microcontroller. The BMP280 reports temperature over I2C (two wires, pins 21/22). The OLED shows status over SPI. Three LEDs give a glanceable status, a passive buzzer is the local alarm, and Button 1 mutes it.
2. **Firmware loop (main.cpp).** `loop()` never blocks. Every 2 s `sampleTick()` reads the sensor and `evaluateAlarm()` decides: DANGER at or above the limit, clearing only 2 °C below it (hysteresis); WARNING within 2 °C of the limit; otherwise NORMAL. `alarmTick()` drives the LEDs and a 6 s buzzer burst. Button 1 is latched by an interrupt, so presses aren't missed during network calls. The decision happens on the board, so the alarm works with no Wi-Fi at all.
3. **Signing (HMAC-SHA256).** Every 3 s `sendTick()` builds a reading: device id, sequence number, UTC time, temperature, limit, alert flag, buffered flag, firmware version. It signs that with a per-device secret. Anyone can read the message, but no one without the secret can forge or alter it. The sequence number is reserved in NVS in blocks of 50, so even a reboot never reuses one.
4. **Offline queue (LittleFS).** If Wi-Fi or the server is down, readings (one per 10 s, about 12 h max) are appended to a file in flash. When the link returns, `drainTick()` replays them oldest-first with back-off. The server de-duplicates by sequence number, so nothing is counted twice.
5. **Server (Flask + SQLite, app.py).** `/ingest` checks, in order: rate limit (429 after 120 rejected requests per IP per minute), JSON shape (400), known device + valid signature (401, same answer for both so attackers learn nothing), timestamp sanity (400), and replay (409 if the sequence number isn't newer). Accepted readings go into `readings`. Every request, accepted or not, goes into the append-only `request_log`. The reply carries the user's limit and is signed too, so the board ignores a forged limit.
6. **Dashboard.** Password login with lockout after 5 failures, CSRF-protected limit changes, strict security headers. It shows the live temperature, last seen, a chart, and the alert history.
7. **Alerts (ntfy).** The server pushes to your phone on overheat, when it clears, when the device has been silent for 5 min, and when it comes back. Overheat re-notifies every 15 min.
8. **Provisioning.** The Wi-Fi name and password, server URL, device id and device secret are typed once over USB serial and stored in NVS flash, never in code. The PROVISION/FORGET commands only work if Button 1 is held at power-on, so someone who just plugs into USB can't change them.
9. **Known limits (say these openly).** Plain HTTP on the LAN by default (HTTPS is optional, and server certificate pinning isn't set up). NVS flash isn't encrypted. The device needs NTP time before it will send.
