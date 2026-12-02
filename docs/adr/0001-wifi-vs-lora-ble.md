# ADR 0001: Wi-Fi as the only radio (not BLE, not LoRa)

- **Status:** Accepted (Progress Report, Nov 13 2026; unchanged in firmware 0.4.0)
- **Deciders:** Team T12 (Anish Shivamurthy, Sahil Gupta, Esha Sarfraz)

## Context

The device sits in one room of an apartment, normally within a few meters of the home router, and must
alert an owner who is **away from home**. Each reading is a small JSON object (about 230 bytes signed,
per the `QUEUE_MAX_BYTES` comment in `firmware/src/main.cpp`). The kit offers three radios: the ESP32's
built-in Wi-Fi and BLE, and a separate LoRa (SX1276/RFM95-style) module on the shared SPI bus
(`firmware/include/iot_pins.h`). The device runs from a USB wall adapter, not a battery.

## Decision

Use the ESP32's built-in 2.4 GHz Wi-Fi, station mode, to reach the server directly.

Reasons as stated in our Progress Report ("Radio choice"):
- Built into the ESP32: no extra module, no extra cost.
- Range: one room near the router, so indoor range is not a concern.
- Data rate: one small reading per send interval is far below what Wi-Fi provides.
- Power: Wi-Fi is the most power-hungry option, but the device is mains-powered (USB adapter).
- BLE needs a phone nearby, which defeats the purpose when the owner is away.
- LoRa has long range and low power, but reaching our server would need a LoRa gateway that is not in
  the kit, which is unnecessary for one room that already has Wi-Fi.

## Alternatives considered

| Option | Why not (from the Progress Report) |
|--------|-------------------------------------|
| BLE to a phone | Phone must be in range; the owner is away by definition. |
| LoRa / LoRaWAN | Needs a gateway we do not have; range is not our problem. |
| Wi-Fi (chosen) | Already on the board; the apartment already has it. |

## Consequences

- Wi-Fi outages are a real failure mode, so the firmware reconnects every 20 s (`WIFI_RETRY_MS`),
  reboots after 15 min without Wi-Fi (`WIFI_REBOOT_MS`), and queues readings in LittleFS (see ADR 0004).
- Only 2.4 GHz networks work (ESP32 limitation); provisioning says so.
- Campus Wi-Fi isolates clients, so demos and tests use a phone hotspot (README section 3).
- The radio draws the most current; the Progress Report predicted ~180 mA while transmitting and
  ~34 mA average at a 30 s send interval. Firmware 0.4.0 sends every **3 s**, not 30 s, and never
  enters light sleep, so the real average must be measured (reliability section). **[NEEDS DATA:
  USB-meter average current over >= 10 min in NORMAL state]**
- **[TEAM: confirm]** Wi-Fi is also what lets the device talk to an ordinary HTTP server with no
  gateway; say in your own words whether that mattered to you.
