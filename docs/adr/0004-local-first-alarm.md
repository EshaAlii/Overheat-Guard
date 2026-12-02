# ADR 0004: Local-first alarm (the decision runs on the ESP32)

- **Status:** Accepted (Proposal/Progress Report; firmware 0.4.0)
- **Deciders:** Team T12

## Context

The failure we care about (a hot room with a pet inside) can coincide with the failures that take the
network down (power or router problems, Wi-Fi drops). The Progress Report lists "Remote alerts are
unavailable during a Wi-Fi outage; local alarms still work" as a known challenge.

## Decision

The ESP32 decides NORMAL / WARNING / DANGER itself every 2 s (`SAMPLE_MS`) from the BMP280 reading,
with no network involved:

- DANGER turns on at `temp >= threshold` and clears below `threshold - 2 C` (hysteresis, `HYST_C`).
- WARNING = within 2 C of the limit. LEDs: green normal, yellow warning, red danger (or sensor fault).
- On entering DANGER the passive buzzer beeps for about 6 s (`BUZZ_BURST_MS`), then stops; the red LED
  and OLED "DANGER!" stay on. Button 1 (interrupt-latched) silences the beep early.
- The last threshold received from the server is stored in NVS, so the alarm keeps the user's limit
  across reboots and outages (default 30 C).
- The network path only **reports**: a state change forces an immediate send so the server can push;
  readings that cannot be sent are queued in LittleFS (one per 10 s while offline, about 1 MB / ~12 h)
  and replayed in order. The server alerts on a replayed reading only if it is from the last 10 min and
  newer than anything it holds, so an overheat during an outage is pushed as soon as the device
  reconnects, while old history never triggers new pushes.

## Alternatives considered

| Option | Trade-off (facts) |
|--------|-------------------|
| Server decides, device only senses | One place to change logic; no alarm at all when the network is down. |
| Continuous buzzer until silenced | Louder, but the Progress Report flags alert fatigue; firmware 0.4.0 chose a 6 s burst plus phone push. |
| Servo/vent actuator | Deferred in the Progress Report; not implemented. |

**[TEAM: confirm in your own words]** why a 6 s burst (rather than a continuous alarm) is right for a
pet owner who is away, and how someone who cannot see the OLED or hear the buzzer is served (C17 ethics
slide: accessibility).

## Consequences

- The device is useful with no Wi-Fi at all (LOCAL-ONLY mode when not provisioned).
- Because the buzzer stops after ~6 s, the lasting alert is the phone push, which needs the network and
  the laptop server. During an outage the only lasting signal is the red LED/OLED in an empty room.
- Threshold changes from the dashboard reach the device on its next successful send (~3 s).
- A BMP280 fault turns the red LED on and shows "SENSOR ERROR", and the sensor is re-initialised on
  every sample until it returns.
