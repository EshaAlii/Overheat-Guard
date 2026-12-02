# Bill of materials - Overheat Guard (Team T12)

One device. Everything on the device side comes from the CS244P Fall 2026 course kit (department-owned,
returned at the final checkoff). Pins are from `firmware/include/iot_pins.h`.

Prices are **not** filled in: the kit was provided and the team has not recorded prices.
**[NEEDS DATA: unit price at qty 1 and at qty 1,000 for each line, with the supplier link and the date
you looked it up (e.g. DigiKey/Mouser/LCSC volume breaks, or AliExpress for modules).]** Do not guess.

## Device

| # | Part | Qty | Interface / pins | Notes | Unit price (qty 1) | Unit price (qty 1k) | Source link |
|---|------|-----|------------------|-------|--------------------|---------------------|-------------|
| 1 | ESP32 DevKit V1 (ESP32-WROOM-32) | 1 | USB serial, Wi-Fi 2.4 GHz | MCU + radio | [NEEDS DATA] | [NEEDS DATA] | |
| 2 | BMP280 breakout (temperature/pressure) | 1 | I2C SDA 21, SCL 22, addr 0x76 | only temperature is used | [NEEDS DATA] | [NEEDS DATA] | |
| 3 | SSD1306 128x64 OLED, **SPI** | 1 | SCK 18, MOSI 23, CS 5, DC 16, RST 17 | status display | [NEEDS DATA] | [NEEDS DATA] | |
| 4 | LED, red | 1 | GPIO 2 | DANGER / sensor fault | [NEEDS DATA] | [NEEDS DATA] | |
| 5 | LED, yellow | 1 | GPIO 4 | WARNING | [NEEDS DATA] | [NEEDS DATA] | |
| 6 | LED, green | 1 | GPIO 15 | NORMAL | [NEEDS DATA] | [NEEDS DATA] | |
| 7 | Resistor for each LED | 3 | in series with LEDs | **[NEEDS DATA: value used, e.g. read the colour bands]** | [NEEDS DATA] | [NEEDS DATA] | |
| 8 | Passive buzzer | 1 | GPIO 27 (LEDC tone, 2 kHz) | local alarm | [NEEDS DATA] | [NEEDS DATA] | |
| 9 | Push button ("Button 1") | 1 | GPIO 32 to GND, internal pull-up | silence; held at boot = provisioning unlock | [NEEDS DATA] | [NEEDS DATA] | |
| 10 | Breadboard | 1 | - | prototype only | [NEEDS DATA] | n/a (PCB at volume) | |
| 11 | Jumper wires | [NEEDS DATA: count] | - | prototype only | [NEEDS DATA] | n/a | |
| 12 | USB cable (data-capable) | 1 | - | power + serial | [NEEDS DATA] | [NEEDS DATA] | |
| 13 | 5 V USB wall adapter | 1 | - | power (Progress Report: "powered by a USB wall adapter") **[NEEDS DATA: rating]** | [NEEDS DATA] | [NEEDS DATA] | |

Kit parts **not used** in the final build: MPU-6050, ATECC608A secure element (planned for signing, not
implemented), servo (deferred), LoRa module, potentiometer, Button 2.

## Server and user side (no purchase)

| Part | Qty | Notes |
|------|-----|-------|
| Laptop running `server/app.py` (Python 3.9+: the team Mac runs it on 3.9; tests pass on 3.13 Linux) | 1 | team-owned |
| Phone with the ntfy app (free) | 1+ | push alerts; optional |
| Phone hotspot or home router (2.4 GHz) | 1 | campus Wi-Fi isolates clients |
| ntfy.sh public server | - | free tier; or self-host ntfy |

## Test equipment used

| Item | Used for |
|------|----------|
| Reference thermometer | BMP280 calibration offset (Progress Report) **[NEEDS DATA: model]** |
| USB power meter | current draw for the reliability section **[NEEDS DATA: model]** |

## At volume (for the Final Report's unit-cost estimate)

A product would replace items 1-13 with one PCB: an ESP32 module (not a DevKit), a temperature
sensor, three LEDs, a buzzer, a button, a small display (optional), a USB-C connector and an enclosure,
plus assembly and test. **[NEEDS DATA: price each line at qty 1,000 from a real supplier quote; add
PCB, assembly, enclosure, packaging, certification (FCC/RED) amortisation. Mark every number with its
source.]**
