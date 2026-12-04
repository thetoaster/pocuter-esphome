#!/usr/bin/env bash
set -euo pipefail

REPO_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
NOTIFY="${REPO_DIR}/scripts/pocuter-notify.sh"
RELAY="${REPO_DIR}/scripts/pocuter-ble-relay.py"

export PATH="/opt/homebrew/bin:/usr/local/bin:${HOME}/.local/bin:${PATH}"

for bin in uv jq; do
  if ! command -v "$bin" >/dev/null 2>&1; then
    if command -v brew >/dev/null 2>&1; then
      echo "Installing $bin via Homebrew..."
      brew install "$bin"
    else
      echo "Missing dependency: $bin (install Homebrew or $bin manually)" >&2
      exit 1
    fi
  fi
done

UV_BIN="$(command -v uv)"
chmod +x "${REPO_DIR}/scripts/"*.sh "${REPO_DIR}/scripts/"*.py

# Create local venv using Homebrew/system Python >= 3.11 so LaunchAgent runs python
# directly (inherits Python's macOS Local Network permission instead of uv's).
pick_python() {
  for p in /opt/homebrew/bin/python3 /usr/local/bin/python3 "$(command -v python3 2>/dev/null || true)"; do
    [ -n "$p" ] && [ -x "$p" ] || continue
    if "$p" -c 'import sys; sys.exit(0 if sys.version_info >= (3, 11) else 1)' 2>/dev/null; then
      echo "$p"
      return 0
    fi
  done
  return 1
}

VENV_DIR="${REPO_DIR}/.venv"
VENV_PY="${VENV_DIR}/bin/python"
PY_BASE="$(pick_python || true)"
if [ ! -x "$VENV_PY" ]; then
  if [ -n "$PY_BASE" ]; then
    "$UV_BIN" venv --quiet --python "$PY_BASE" "$VENV_DIR"
  else
    "$UV_BIN" venv --quiet --python 3.12 "$VENV_DIR"
  fi
fi
"$UV_BIN" pip install --python "$VENV_PY" --quiet bleak icalendar recurring-ical-events

# 1. Claude Code hooks + statusLine
CLAUDE_DIR="${HOME}/.claude"
CLAUDE_CFG="${CLAUDE_DIR}/settings.json"
mkdir -p "$CLAUDE_DIR"
[ -f "$CLAUDE_CFG" ] || printf '{}\n' > "$CLAUDE_CFG"

TMP="$(mktemp)"
jq --arg notify "$NOTIFY" '
  .statusLine = {
    type: "command",
    command: ($notify + " claude-statusline")
  }
  | .hooks = ((.hooks // {}) * {
      UserPromptSubmit:  [{ hooks: [{ type: "command", command: ($notify + " claude-prompt") }] }],
      PreToolUse:        [{ hooks: [{ type: "command", command: ($notify + " claude-tool") }] }],
      PermissionRequest: [{ hooks: [{ type: "command", command: ($notify + " claude-permission") }] }],
      Notification:      [{ hooks: [{ type: "command", command: ($notify + " claude-notify") }] }],
      Stop:              [{ hooks: [{ type: "command", command: ($notify + " claude-stop") }] }],
      SessionEnd:        [{ hooks: [{ type: "command", command: ($notify + " claude-stop") }] }]
    })
' "$CLAUDE_CFG" > "$TMP" && mv "$TMP" "$CLAUDE_CFG"
echo "Updated ${CLAUDE_CFG}"

# 2. Antigravity hooks
AGY_DIR="${HOME}/.gemini/config"
AGY_CFG="${AGY_DIR}/hooks.json"
mkdir -p "$AGY_DIR"
[ -f "$AGY_CFG" ] || printf '{}\n' > "$AGY_CFG"

TMP="$(mktemp)"
jq --arg notify "$NOTIFY" '
  .["pocuter-display"] = {
    PreInvocation: [{ type: "command", timeout: 3, command: ($notify + " agy-pre") }],
    PreToolUse:    [{ matcher: "ask_question", hooks: [{ type: "command", timeout: 3, command: ($notify + " agy-input") }] }],
    PostToolUse:   [{ matcher: "*", hooks: [{ type: "command", timeout: 3, command: ($notify + " agy-tool") }] }],
    Stop:          [{ type: "command", timeout: 3, command: ($notify + " agy-stop") }]
  }
' "$AGY_CFG" > "$TMP" && mv "$TMP" "$AGY_CFG"
echo "Updated ${AGY_CFG}"

# 3. Relay + Dashboard + Calendar background service
LC_CONF="${HOME}/workspace/localhost-control/servers.conf"
if [ -f "$LC_CONF" ] && [ "$REPO_DIR" = "${HOME}/workspace/pocuter-esphome" ]; then
  if ! grep -q '| pocuter-esphome ' "$LC_CONF"; then
    printf 'on  | %-27s | %-4s | %-76s | .venv/bin/python scripts/pocuter-ble-relay.py\n' \
      "pocuter-esphome" "8154" "http://localhost:8154" >> "$LC_CONF"
    echo "Added pocuter-esphome to ${LC_CONF}"
  else
    echo "Already registered in ${LC_CONF}"
  fi
  curl -sf -X POST http://localhost/api/action \
    -H 'Content-Type: application/json' \
    -d '{"action":"restart","folder":"pocuter-esphome","port":8154}' >/dev/null 2>&1 || true
else
  PLIST="${HOME}/Library/LaunchAgents/ch.unicapps.pocuter-relay.plist"
  mkdir -p "${HOME}/Library/LaunchAgents"
  launchctl unload "$PLIST" >/dev/null 2>&1 || true
  cat > "$PLIST" <<EOF
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
  <key>Label</key>
  <string>ch.unicapps.pocuter-relay</string>
  <key>ProgramArguments</key>
  <array>
    <string>${VENV_PY}</string>
    <string>${RELAY}</string>
  </array>
  <key>WorkingDirectory</key>
  <string>${REPO_DIR}</string>
  <key>EnvironmentVariables</key>
  <dict>
    <key>PATH</key>
    <string>/opt/homebrew/bin:/usr/local/bin:${HOME}/.local/bin:/usr/bin:/bin</string>
  </dict>
  <key>KeepAlive</key>
  <true/>
  <key>RunAtLoad</key>
  <true/>
  <key>StandardOutPath</key>
  <string>/tmp/pocuter-relay.log</string>
  <key>StandardErrorPath</key>
  <string>/tmp/pocuter-relay.log</string>
</dict>
</plist>
EOF
  launchctl load "$PLIST"
  echo "Loaded LaunchAgent ${PLIST}"
fi

if [ ! -f "${REPO_DIR}/.env.local" ]; then
  echo ""
  echo "Optional: copy ${REPO_DIR}/.env.example to ${REPO_DIR}/.env.local for Google Calendar sync."
fi

echo ""
echo "Ready. Dashboard: http://localhost:8154"
