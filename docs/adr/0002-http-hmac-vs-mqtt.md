# ADR 0002: HTTP(S) POST with HMAC-SHA256-signed JSON (not MQTT)

- **Status:** Accepted (Progress Report, Nov 13 2026; implemented in `server/app.py` and firmware 0.4.0)
- **Deciders:** Team T12

## Context

One device sends one small reading every few seconds to a server the team controls, and the server must
be able to tell a genuine reading from a forged, altered or replayed one. The server also needs to send
one value back (the user-set threshold). Labs 5/6 used MQTT over TLS to a managed broker (EMQX).

## Decision

The device sends `POST /ingest` with a JSON body; the body carries an HMAC-SHA256 signature over
`device_id|seq|ts|temp(%.2f)|threshold(%.1f)|alert|buffered|fw` using a 256-bit per-device secret
(`server/setup_device.py`). The server:

- rejects a bad signature or unknown device with the same `401` (no device-ID oracle),
- rejects a `seq` <= the last accepted one with `409` (replay),
- rejects malformed bodies, live readings more than 10 min off the server clock, and buffered readings
  that are future-dated or older than 48 h with `400`,
- rate-limits **rejected** requests to 120 per IP per minute (`429`); valid posts never count,
- logs every request and its reason in the append-only `request_log` table,
- replies with the threshold **signed with the same key** (`device_id|seq|threshold`), so the device
  ignores a forged threshold.

The URL may be `http://` (only to localhost/private LAN addresses; enforced by `allowedServerUrl()`)
or `https://`. HTTPS **requires** `firmware/include/server_ca.h`; without it the firmware refuses to
send rather than skipping certificate checks.

## Alternatives considered

| Option | Trade-off (facts) |
|--------|-------------------|
| MQTT over TLS to a managed broker (Lab 5 style) | Gives Last Will, retained status and QoS for free; adds a third party, broker credentials on the device, and a topic ACL to get right. Our replacement for Last Will is the server's 5-min silence check (`check_silence`). |
| Plain HTTP with no signature | No integrity or replay protection on the LAN. |
| HTTP + per-reading ATECC608A ECDSA signature | Stronger device identity (key cannot be read out of flash); planned but not implemented (see Implementation table). |

**[TEAM: write in your own words]** why you chose HTTP over MQTT for this project (e.g. what you wanted
from a server you run yourselves, and how much the request/response threshold reply mattered).

## Consequences

- Integrity and anti-replay hold even over plain HTTP, but **plain HTTP is not encrypted**: anyone on
  the same LAN can read the temperatures, and therefore infer occupancy. This is a known limitation.
- The anti-replay counter must survive reboots: `seq` is reserved in NVS in blocks of 50, so each reboot
  skips up to 49 numbers. **A gap in `seq` is not a lost message**; reliability analysis must use
  timestamps, not `seq` differences (see `docs/test-plan.md`).
- The device needs a valid clock (NTP) before it sends; if UDP 123 is blocked it alarms locally but does
  not send.
- Silence detection is server-side polling every 15 s with a 300 s threshold, not a broker feature.
- Running `server/tools/simulate_device.py` against the **real** database for `guard-01` sets `last_seq`
  to a Unix timestamp (~1.8 billion), after which every real reading is rejected as a replay. Use a
  separate `GUARD_DB` or device ID for simulator tests (`docs/runbook.md`).
