# Pocuter One — ESPHome Companion

ESPHome firmware (`pocuter-base.yaml` + ESPHome 2026 `aw9523` component) and macOS companion scripts for the **Pocuter One** (ESP32-C3 + SSD1331 96×64 RGB OLED):

- Digital & analog watch faces with battery, date, and next meeting countdown
- Live Claude Code & Antigravity animations + post-run usage bars
- Onboard meeting alerts (2 min before start) synced from Google Calendar (`.ics`)
- Wi-Fi at home + automatic BLE-only fallback on the go, with local web dashboard (`http://localhost:8154`)

## Quick Mac Setup (one-liner)

```bash
([ -d ~/workspace/pocuter-esphome ] && git -C ~/workspace/pocuter-esphome pull || git clone https://github.com/thetoaster/pocuter-esphome.git ~/workspace/pocuter-esphome) && ~/workspace/pocuter-esphome/scripts/setup-mac.sh
```

What `scripts/setup-mac.sh` does:
1. Installs `uv` and `jq` via Homebrew if missing.
2. Merges Claude Code (`~/.claude/settings.json`) and Antigravity (`~/.gemini/config/hooks.json`) hooks without overwriting existing settings.
3. Registers `scripts/pocuter-ble-relay.py` in `~/workspace/localhost-control/servers.conf` (if present) or installs a single LaunchAgent (`ch.unicapps.pocuter-relay`) that runs the BLE relay, web dashboard (`:8154`), and 5-minute calendar sync in one service.

### Optional: Calendar Sync

Create `.env.local` in the repo root (see [`.env.example`](.env.example)):

```bash
cp ~/workspace/pocuter-esphome/.env.example ~/workspace/pocuter-esphome/.env.local
```

Set `CALENDAR_ICS_URL`, `CALENDAR_SELF_EMAIL`, and (if different) `POCUTER_HOST`.

> On first BLE connection, macOS may prompt for Bluetooth permission. If the dashboard shows `Offline — No route to host` while on Wi-Fi, allow `uv`/`python` under **System Settings → Privacy & Security → Local Network**.

## Device Controls

- **Button 1 / 2:** Previous / Next display page (`Watch`, `Meeting`, `Sensors`, `Network`, `Usage`)
- **Button 3:** Toggle display power (on the `Network` page, toggles `Wi-Fi ON` / `BLE Only` without rebooting)
- **Wi-Fi / BLE power saving:** BLE advertising mutes once Wi-Fi connects; if Wi-Fi is unavailable for 30s, Wi-Fi auto-disables and switches to `BLE Only` (`max_connections: 1`).

## ESPHome Firmware (Home Assistant)

Minimal device YAML importing this repo:

```yaml
packages:
  pocuter:
    url: https://github.com/thetoaster/pocuter-esphome
    ref: main
    files: [pocuter-base.yaml]
    refresh: 1min

ota:
  - platform: esphome
    password: !secret ota_password

wifi:
  ssid: !secret wifi_ssid
  password: !secret wifi_password

api:
  encryption:
    key: !secret api_key
```
