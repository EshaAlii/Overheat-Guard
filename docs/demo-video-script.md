# Demo video script (about 5 minutes) - Team T12, Overheat Guard

Rubric (Final Report, 25 pts): "a narrated demo video (about 5 minutes) showing the setup, the components and
the system working end to end. Silent videos lose marks." C17 adds: "end to end, explained as it runs".

Plan: record the footage first, silent, following the shot list. Then add the three voiceovers in iMovie.
Narration below is about 680 words, which fits 5:00 at a normal speaking pace. Speak a bit slower than feels natural.

**Before you film**
- Record all footage before the kit is returned. Kits go back at the end of the graded checkoff.
- Mac and ESP32 on the phone hotspot (Maximize Compatibility on). Server running, dashboard open on laptop AND phone.
- Subscribe to the ntfy topic on the phone, with notifications on, so the push shows up on camera.
- Set the dashboard limit to 30 C before filming. Note the room temperature on the OLED.
- Record the screen (dashboard, terminal) with QuickTime or Cmd+Shift+5. Film the board and phone with a second phone.
- Fill in every `[ ]` with your real numbers. Don't read out a number you didn't measure.

---

## 0:00 - 0:25 | Intro | ANISH
**Shot:** the finished device on the desk, then a quick pan to the laptop dashboard and the phone.

> Hi, we're Team T12: Anish, Sahil and Esha. This is Overheat Guard. If you leave a pet alone in an apartment
> and the AC fails, the room can get dangerously hot and nobody knows. Our device measures the room temperature,
> sounds a local alarm, and pushes an alert to your phone, even when you're not home. A phone app can't do this,
> because your phone isn't in the room. The sensor has to stay there.

## 0:25 - 1:15 | Setup and components | SAHIL
**Shot:** slow close-ups of each part as you name it. Point at each one with a pen.

> Here's the hardware, all from the course kit. The ESP32 DevKit is the brain. The BMP280 temperature sensor
> is on the I2C bus, pins 21 and 22. The OLED display is on SPI and shows the reading, the limit and the
> connection status. These three LEDs are the status lights: green is normal, yellow is a warning within two
> degrees of the limit, and red is danger. The buzzer on pin 27 is the local alarm, and Button 1 on pin 32
> silences it. On the other side, a Flask server on the laptop stores every reading in SQLite and serves the
> dashboard. Phone alerts go through ntfy.

## 1:15 - 1:55 | Architecture | ESHA
**Shot:** the block diagram full screen (the ASCII diagram from the README redrawn, or a slide).

> End to end, the sensor reading goes to the ESP32, which decides normal, warning or danger right there on the
> board, so the alarm works even with no network. Every three seconds it sends a reading over Wi-Fi to the
> server. Each reading is signed with HMAC-SHA256 using a per-device secret, and it carries a sequence number,
> so the server rejects forged or replayed data. The server's reply carries the user's threshold, and that reply
> is signed too. If Wi-Fi or the server goes down, readings queue in flash and replay in order when it comes back.

## 1:55 - 3:25 | Live demo, end to end | ANISH
**Shot:** split screen or cut between the board and the dashboard. Keep the OLED and the dashboard in frame
together whenever you can.

1. **Boot** (show the self-test: red, yellow, green, beep).
   > When it powers on, it runs a self-test: each LED lights in turn, then a short beep.
2. **Matching readings.**
   > The OLED reads [ ] degrees, and the dashboard shows the same value. Last seen is a couple of seconds.
3. **Warm the sensor** (pinch the BMP280 between your fingers).
   > I'm warming the sensor with my fingers. The number climbs on the OLED, and a few seconds later on the
   > dashboard. The chart shows the history.
4. **Threshold change** (on the dashboard, set the limit about 1 C above the current reading).
   > Now I'll lower the limit from the dashboard. Within about three seconds the OLED limit updates, and the
   > yellow warning light comes on.
5. **Danger** (set the limit just below the current reading; show the phone).
   > Now the limit is below the room temperature. Red LED, the buzzer goes off, the OLED says DANGER, the dashboard
   > shows OVERHEAT, and here's the push on my phone.
6. **Silence and clear** (press Button 1, then set the limit back to 30).
   > Button 1 silences the buzzer. When I raise the limit again, it clears and goes back to green.

## 3:25 - 4:10 | Reliability | SAHIL
**Shot:** turn the hotspot off (or stop the server) on camera. Show OLED "Srv --" / "Buf". Turn it back on and show
the dashboard filling the gap. Then show your 72 h results (a chart or a table on screen).

> The goal was a device that still works three days after you stop looking at it. Here I'm cutting the network.
> The local alarm keeps working, and the OLED shows it's buffering. When the network comes back, the queued
> readings replay and fill the gap on the chart. If the device goes silent for five minutes, the server pushes
> a "stopped reporting" alert. In our 72-hour unattended run we had [ ] hours of uptime, received [ ] of
> [ ] expected readings, and the gaps were caused by [ ]. We measured [ ] milliamps against the [ ] we predicted.

## 4:10 - 4:45 | Security | ESHA
**Shot:** terminal running the simulator with a wrong key (401), then a reused sequence number (409). Then the login
page, and the repo showing no secrets.

> For security: a message signed with the wrong key gets rejected with a 401, and a replayed sequence number gets
> a 409. The dashboard needs a login, and it locks out after five wrong passwords. No Wi-Fi password or device
> secret is in the code. They're entered over serial into flash, and only when Button 1 is held at boot.
> Our known weak points: the traffic is plain HTTP on the LAN, and flash isn't encrypted. Both are in our
> threat model.

## 4:45 - 5:00 | Wrap-up | ANISH
**Shot:** back to the device on the desk, green LED on.

> So that's Overheat Guard: it senses, decides locally, alerts you remotely, and recovers on its own. The code,
> README and runbook are in our repository. Thanks for watching.

---

## iMovie steps
1. Import the footage, then lay the clips in the order above. Trim to about 5:00.
2. Record each voiceover with the microphone button (Record Voiceover) while that section plays. One person per section.
3. Lower the clip audio, or mute it, under the voiceover. Keep the buzzer audible in the danger shot.
4. Add a title card at 0:00 (team, names) and labels for the components ("BMP280", "ESP32").
5. Export at 1080p. Upload it as unlisted on YouTube or as a Drive link the graders can open, and paste the link into the report.
