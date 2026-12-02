# Architecture decision records

Short records of the design choices behind Overheat Guard, in the format: context, decision,
alternatives, consequences.

| ADR | Decision | Status |
|-----|----------|--------|
| [0001](0001-wifi-vs-lora-ble.md) | Built-in 2.4 GHz Wi-Fi as the only radio (not BLE, not LoRa) | Accepted |
| [0002](0002-http-hmac-vs-mqtt.md) | HTTP(S) POST with an HMAC-SHA256-signed JSON body (not MQTT) | Accepted |
| [0003](0003-flask-sqlite-vs-cloud.md) | Self-hosted Flask + SQLite on a laptop (not a managed cloud IoT platform) | Accepted |
| [0004](0004-local-first-alarm.md) | The alarm decision runs on the ESP32; the network only reports | Accepted |

**Where the reasoning comes from.** The course requires design justifications to be the team's own
reasoning. Each ADR's "Context" and "Decision" restate what Team T12 wrote in its Progress Report
(Nov 13) and what the code actually does. Lines marked **[TEAM: ...]** are places where the team must
confirm or write the reason in its own words before the final submission. Numbers in these files come
from the Progress Report (predictions) or the code; none are new measurements.
