# ladis-ups-daemon

Lightweight, zero-dependency Rust drop-in replacement for the **read-only status API backend** of the official LADIS (雷迪司) ViewPower Linux client (`ViewPowerHTML` / `LADIS 1.4.0`), verified on **LADIS D1000 600W** (USB VID:PID `0665:5161`).

It talks directly to the UPS over Linux `usbfs` HID transfers (supporting both `PMV_Simplify` binary `M -> P` and standard ASCII `PMV` `M -> V` protocols) and exposes the ViewPower-compatible JSON status endpoint `GET /ViewPower/workstatus/reqMonitorData` on port `15178`.

> **Scope**: Read-only telemetry daemon. It replaces ViewPower's Java monitor + Tomcat backend for status polling (`reqMonitorData`), and does **not** include the ViewPower Web UI, remote control/shutdown actions, email/SMS alerts, or Derby history database.

## Comparison vs. Official LADIS Java Client

| Metric | Official LADIS / ViewPower (Java + Tomcat) | `ladis-ups-daemon` (Rust static musl) |
| --- | --- | --- |
| Memory (RSS) | ~650–790 MiB RSS (+ ~600 MiB swap over time) | **~0.4 MiB RSS** (~408 KiB) |
| Runtime dependencies | Bundled JRE + Apache Tomcat + Derby DB | **None** (single static binary) |
| Binary size | Hundreds of MB (`/opt/ladis`) | ~533 KB stripped static binary |
| Status API | `GET :15178/ViewPower/workstatus/reqMonitorData` | Drop-in compatible (`workInfo` JSON) |
| Failure behavior | Java/Tomcat lifecycle | Returns HTTP `503` if USB telemetry is stale/unavailable |

## Build

Requires Rust on Linux `x86_64` (zero external crates). For a portable static binary that runs on any Linux distribution regardless of glibc version:

```bash
rustup target add x86_64-unknown-linux-musl
cargo build --release --target x86_64-unknown-linux-musl
strip target/x86_64-unknown-linux-musl/release/ladis-ups-daemon
```

Run unit tests:

```bash
cargo test
```

## Usage

```bash
# Default: USB VID:PID 0665:5161, listen on 0.0.0.0:15178
sudo ./ladis-ups-daemon

# Custom USB ID or listen address (CLI flags or env vars)
sudo ./ladis-ups-daemon --usb-id 0665:5161 --listen 0.0.0.0:15178
# or: LADIS_USB_ID=0665:5161 LADIS_LISTEN=0.0.0.0:15178 ./ladis-ups-daemon
```

Query live status:

```bash
curl -s http://127.0.0.1:15178/ViewPower/workstatus/reqMonitorData
```

### Deploy with systemd

```bash
sudo install -m 0755 ladis-ups-daemon /usr/local/bin/ladis-ups-daemon
sudo install -m 0644 ladis-ups-daemon.service /etc/systemd/system/ladis-ups-daemon.service
sudo systemctl daemon-reload
sudo systemctl disable --now upsMonitor.service   # stop official ViewPower first (exclusive USB access)
sudo systemctl enable --now ladis-ups-daemon.service
```

## Protocol Notes

See [PROTOCOL.md](PROTOCOL.md) for the reverse-engineered USB HID framing, `PMV_Simplify` binary decoding formulas, and battery capacity calculation.
