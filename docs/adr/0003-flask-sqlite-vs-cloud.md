# ADR 0003: Self-hosted Flask + SQLite (not a managed cloud IoT platform)

- **Status:** Accepted (Progress Report, Nov 13 2026)
- **Deciders:** Team T12

## Context

The course allows "any platform on a free tier, or a self-hosted server" and says we should not need to
spend money. We have one device. The server must verify signatures, store history, serve a dashboard
with live and historical values, keep an audit trail, and push alerts to a phone.

## Decision

A single Python Flask app (`server/app.py`, Flask 3.1.3 pinned in `server/requirements.txt`) on a team
laptop, with SQLite (`server/guard.db`, WAL mode, owner-only 0600 permissions) and phone pushes via
ntfy (`NTFY_TOPIC`, optional). Tables: `readings`, `request_log` (append-only), `alerts` (append-only),
`settings`, `device_state`. The dashboard is login-protected (password from `GUARD_PASSWORD`, >= 12
characters, or a random one printed at start-up) and threshold changes need a CSRF token.

From our Progress Report ("Cloud cost at ten times your scale"): at 10 devices the cost is driven by one
always-on server (estimated about $7-$15/month), not by data volume; ntfy is $0; even AWS IoT Core
messaging would be under $1/month at that volume. *(These are the Progress Report's estimates at a 30 s
send interval; firmware 0.4.0 sends every 3 s, i.e. 10x the messages. [TEAM: re-check the estimate].)*

## Alternatives considered

| Option | Trade-off (facts) |
|--------|-------------------|
| AWS IoT Core / Azure IoT Hub | Managed device identity and rules; needs an account, certificates per device, and has a free tier with limits. C17 notes platforms disappear (Google Cloud IoT Core closed 2023). |
| Managed MQTT (EMQX/HiveMQ, Lab 5) | See ADR 0002. |
| ThingsBoard / Home Assistant | Ready-made dashboards; another system to install and secure. |
| Flask + SQLite (chosen) | Free, runs anywhere Python 3.9+ runs, every line is ours and testable (36 unit tests). |

**[TEAM: write in your own words]** why self-hosting fit this project better than a managed platform.

## Consequences

- **Single point of failure:** if the laptop sleeps, loses Wi-Fi or changes IP, readings queue on the
  device (up to ~12 h) and no pushes go out. The silence alert itself runs on the same laptop, so a dead
  server cannot report that it is dead.
- The device URL contains the laptop's LAN IP; a DHCP change breaks delivery until re-provisioned.
- Flask's built-in development server is used (it prints a warning); fine for one device, not for 100.
- On macOS, port 5000 is taken by the AirPlay Receiver (ControlCenter), so we run on **5055**.
- SQLite with one writer is plenty for one device; see the scale analysis in the Final Report.
