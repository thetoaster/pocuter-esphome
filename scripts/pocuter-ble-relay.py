#!/usr/bin/env -S uv run --quiet --script
# /// script
# requires-python = ">=3.11"
# dependencies = [
#   "bleak",
# ]
# ///
import asyncio
import json
import os
import pathlib
import shutil
import socket
import subprocess
import sys
import time
import urllib.parse
import urllib.request

from bleak import BleakClient, BleakScanner

SERVICE_UUID = "706f6375-7465-7200-0001-000000000001"
CMD_CHAR_UUID = "706f6375-7465-7200-0001-000000000002"
STATUS_CHAR_UUID = "706f6375-7465-7200-0001-000000000003"
SOCK_PATH = "/tmp/pocuter-ble.sock"
CAL_LATEST = pathlib.Path("/tmp/pocuter_cal_latest")
CAL_SCRIPT = pathlib.Path(__file__).resolve().parent / "pocuter-calendar.py"
ENV_FILE = pathlib.Path(__file__).resolve().parent.parent / ".env.local"


def _load_env_host() -> str:
    if os.environ.get("POCUTER_HOST"):
        return os.environ["POCUTER_HOST"]
    if ENV_FILE.exists():
        for line in ENV_FILE.read_text().splitlines():
            line = line.strip()
            if line.startswith("POCUTER_HOST="):
                return line.split("=", 1)[1].strip().strip('"').strip("'")
    return "http://192.168.188.154"


WIFI_HOST = _load_env_host()
DASH_PORT = int(os.environ.get("POCUTER_DASH_PORT") or os.environ.get("PORT", "8154"))

IDLE_DISCONNECT_SECS = 900
SCAN_COOLDOWN_SECS = 10
CAL_SYNC_INTERVAL_SECS = 300

DASHBOARD_HTML = """<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Pocuter One</title>
<style>
  :root { color-scheme: dark; --bg:#0d1117; --card:#161b22; --bd:#30363d; --fg:#e6edf3; --dim:#8b949e; --cyan:#22d3ee; --coral:#d97757; --green:#3fb950; --amber:#f59e0b; }
  * { box-sizing:border-box; font-family:-apple-system,BlinkMacSystemFont,"Segoe UI",sans-serif; }
  body { margin:0; background:var(--bg); color:var(--fg); display:flex; justify-content:center; padding:24px 16px; }
  .wrap { width:100%; max-width:440px; display:flex; flex-direction:column; gap:14px; }
  .hdr { display:flex; align-items:center; justify-content:space-between; }
  h1 { margin:0; font-size:20px; font-weight:600; }
  .badge { font-size:12px; font-weight:600; padding:4px 10px; border-radius:999px; border:1px solid var(--bd); }
  .b-ble { color:var(--cyan); border-color:var(--cyan); }
  .b-wifi { color:var(--green); border-color:var(--green); }
  .b-off { color:var(--amber); border-color:var(--amber); }
  .grid { display:grid; grid-template-columns:repeat(3,1fr); gap:10px; }
  .card { background:var(--card); border:1px solid var(--bd); border-radius:12px; padding:12px; }
  .lbl { font-size:11px; color:var(--dim); text-transform:uppercase; letter-spacing:.04em; }
  .val { font-size:18px; font-weight:600; margin-top:4px; }
  .row { display:flex; align-items:center; justify-content:space-between; padding:10px 0; border-bottom:1px solid var(--bd); }
  .row:last-child { border-bottom:none; padding-bottom:0; }
  .row:first-child { padding-top:0; }
  button { background:#21262d; color:var(--fg); border:1px solid var(--bd); border-radius:8px; padding:7px 12px; font-size:13px; font-weight:500; cursor:pointer; }
  button:hover { border-color:var(--cyan); }
  button.on { background:var(--cyan); color:#041218; border-color:var(--cyan); }
  button.coral { border-color:var(--coral); color:var(--coral); }
  .btns { display:grid; grid-template-columns:repeat(2,1fr); gap:8px; margin-top:8px; }
  .meet { font-size:14px; margin-top:4px; }
  .note { font-size:11px; color:var(--dim); text-align:center; }
</style></head><body>
<div class="wrap">
  <div class="hdr">
    <h1>Pocuter One</h1>
    <span id="mode" class="badge b-off">Connecting...</span>
  </div>
  <div class="grid">
    <div class="card"><div class="lbl">Battery</div><div class="val" id="bat">--</div></div>
    <div class="card"><div class="lbl">Chip Temp</div><div class="val" id="temp">--</div></div>
    <div class="card"><div class="lbl">Radio</div><div class="val" id="radio">--</div></div>
  </div>
  <div class="card">
    <div class="lbl">Next Meeting</div>
    <div class="meet" id="meet">None</div>
  </div>
  <div class="card">
    <div class="row"><span>Display Power</span><button id="b-disp" onclick="tog('DISP','disp')">--</button></div>
    <div class="row"><span>Eco Mode</span><button id="b-eco" onclick="tog('ECO','eco')">--</button></div>
    <div class="row"><span>Analog Watch</span><button id="b-analog" onclick="tog('ANALOG','analog')">--</button></div>
    <div class="row"><span>Rotate 180&deg;</span><button id="b-rot" onclick="tog('ROT','rot')">--</button></div>
    <div class="row"><span>Wi-Fi Radio</span><button id="b-wifi" onclick="togWifi()">--</button></div>
  </div>
  <div class="card">
    <div class="lbl">Quick Actions</div>
    <div class="btns">
      <button class="coral" onclick="send('CLAUDE:Working')">Test Claude</button>
      <button onclick="send('AGY:Working')">Test AGY</button>
      <button onclick="send('USAGE_SHOW')">Show Usage</button>
      <button onclick="send('STOP_ALL')">Back to Watch</button>
      <button onclick="send('SYNC')" style="grid-column:span 2">Sync Clock &amp; Calendar</button>
    </div>
  </div>
  <div class="note" id="note">Auto-refreshing every 3s</div>
</div>
<script>
let st = {};
function setBtn(id, on, onLbl='ON', offLbl='OFF') {
  const b = document.getElementById(id);
  b.textContent = on ? onLbl : offLbl;
  b.classList.toggle('on', !!on);
}
async function refresh() {
  try {
    const r = await fetch('/api/status');
    const d = await r.json();
    st = d;
    const m = document.getElementById('mode');
    if (d.transport === 'wifi') { m.textContent = 'Wi-Fi'; m.className = 'badge b-wifi'; }
    else if (d.transport === 'ble' && d.wifi === 2) { m.textContent = 'Wi-Fi (BLE)'; m.className = 'badge b-wifi'; }
    else if (d.transport === 'ble' && d.wifi === 1) { m.textContent = 'Wi-Fi Joining'; m.className = 'badge b-off'; }
    else if (d.transport === 'ble') { m.textContent = 'BLE Only'; m.className = 'badge b-ble'; }
    else { m.textContent = 'Offline'; m.className = 'badge b-off'; }
    document.getElementById('bat').textContent = (d.bat >= 0 ? d.bat + '%' : '--');
    document.getElementById('temp').textContent = (d.temp ? d.temp.toFixed(1) + '°C' : '--');
    document.getElementById('radio').textContent = d.wifi === 2 ? (d.rssi + ' dBm') : (d.wifi === 1 ? 'Joining' : 'BLE');
    document.getElementById('meet').textContent = d.m ? ((d.mt ? d.mt + ' — ' : '') + d.m) : 'No upcoming meeting';
    setBtn('b-disp', d.disp);
    setBtn('b-eco', d.eco);
    setBtn('b-analog', d.analog);
    setBtn('b-rot', d.rot);
    setBtn('b-wifi', d.wifi > 0, 'Wi-Fi ON', 'BLE Only');
    document.getElementById('note').textContent = (d.transport === 'offline' && d.err)
      ? ('Offline — ' + d.err)
      : ('Updated ' + new Date().toLocaleTimeString());
  } catch (e) {
    document.getElementById('mode').textContent = 'Relay error';
  }
}
async function send(cmd) {
  await fetch('/api/cmd', { method:'POST', body:cmd });
  setTimeout(refresh, 400);
}
function tog(prefix, key) { send(prefix + ':' + (st[key] ? '0' : '1')); }
function togWifi() { send('WIFI:' + (st.wifi > 0 ? '0' : '1')); }
refresh();
setInterval(refresh, 3000);
</script></body></html>
"""


_LAST_WIFI_ERR = ""


def wifi_post(path: str, val: str = "", timeout: float = 2.0) -> bool:
    url = f"{WIFI_HOST}{path}"
    if val:
        url += "?" + urllib.parse.urlencode({"value": val})
    req = urllib.request.Request(url, method="POST", data=b"", headers={"Content-Length": "0"})
    try:
        with urllib.request.urlopen(req, timeout=timeout):
            return True
    except Exception:
        pass
    try:
        r = subprocess.run(
            ["/usr/bin/curl", "-sf", "--max-time", str(timeout), "-X", "POST", "-H", "Content-Length: 0", url],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        return r.returncode == 0
    except Exception:
        return False


def _parse_events(raw: bytes) -> dict | None:
    states = {}
    for line in raw.decode("utf-8", errors="ignore").splitlines():
        if line.startswith("data: {"):
            try:
                ev = json.loads(line[6:])
            except Exception:
                continue
            eid = ev.get("id")
            if eid:
                states[eid] = ev.get("value")
    if not states:
        return None
    return {
        "transport": "wifi",
        "bat": round(float(states.get("sensor/Battery Level", -1))),
        "temp": round(float(states.get("sensor/Chip Temperature", 0)), 1),
        "rssi": round(float(states.get("sensor/WiFi Signal", 0))),
        "disp": 1 if states.get("switch/Display Power") else 0,
        "eco": 1 if states.get("switch/Eco Mode") else 0,
        "rot": 1 if states.get("switch/Rotate 180") else 0,
        "analog": 1 if states.get("switch/Analog Watch") else 0,
        "wifi": 2,
        "mt": str(states.get("text/Next Meeting Time", "") or ""),
        "m": str(states.get("text/Next Meeting", "") or ""),
    }


def _fetch_events_curl() -> bytes | None:
    p = subprocess.Popen(
        ["/usr/bin/curl", "-sN", "--connect-timeout", "2", "--max-time", "3", f"{WIFI_HOST}/events"],
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
    )
    buf = bytearray()
    try:
        if p.stdout is not None:
            for line in p.stdout:
                buf.extend(line)
                if b'"text/AGY Status"' in line:
                    break
    finally:
        p.terminate()
        try:
            p.wait(timeout=0.5)
        except Exception:
            p.kill()
    return bytes(buf) if buf else None


def wifi_status_snapshot():
    global _LAST_WIFI_ERR
    try:
        u = urllib.parse.urlparse(WIFI_HOST)
        host = u.hostname or "192.168.188.154"
        port = u.port or 80
        buf = bytearray()
        with socket.create_connection((host, port), timeout=2.0) as s:
            s.sendall(f"GET /events HTTP/1.1\r\nHost: {host}\r\nConnection: close\r\n\r\n".encode())
            s.settimeout(1.0)
            deadline = time.monotonic() + 2.5
            while time.monotonic() < deadline:
                try:
                    chunk = s.recv(4096)
                except TimeoutError:
                    break
                if not chunk:
                    break
                buf.extend(chunk)
                if b'"text/AGY Status"' in buf:
                    break
        parsed = _parse_events(bytes(buf))
        if parsed is not None:
            _LAST_WIFI_ERR = ""
            return parsed
    except Exception as e:
        _LAST_WIFI_ERR = str(e)
    try:
        raw = _fetch_events_curl()
        if raw:
            parsed = _parse_events(raw)
            if parsed is not None:
                _LAST_WIFI_ERR = ""
                return parsed
    except Exception as e:
        if not _LAST_WIFI_ERR:
            _LAST_WIFI_ERR = str(e)
    return None


def wifi_dispatch(cmd: str) -> bool:
    if cmd == "ECO:1":
        return wifi_post("/switch/Eco%20Mode/turn_on")
    if cmd == "ECO:0":
        return wifi_post("/switch/Eco%20Mode/turn_off")
    if cmd == "ROT:1":
        return wifi_post("/switch/Rotate%20180/turn_on")
    if cmd == "ROT:0":
        return wifi_post("/switch/Rotate%20180/turn_off")
    if cmd == "ANALOG:1":
        return wifi_post("/switch/Analog%20Watch/turn_on")
    if cmd == "ANALOG:0":
        return wifi_post("/switch/Analog%20Watch/turn_off")
    if cmd == "DISP:1":
        return wifi_post("/switch/Display%20Power/turn_on")
    if cmd == "DISP:0":
        return wifi_post("/switch/Display%20Power/turn_off")
    if cmd == "WIFI:0":
        return wifi_post("/button/BLE%20Only%20Mode/press")
    if cmd == "INPUT:1":
        return wifi_post("/switch/Needs%20Input/turn_on")
    if cmd == "INPUT:0":
        return wifi_post("/switch/Needs%20Input/turn_off")
    if cmd == "CLAUDE_OFF":
        return wifi_post("/switch/Claude%20Working/turn_off")
    if cmd == "AGY_OFF":
        return wifi_post("/switch/AGY%20Working/turn_off")
    if cmd.startswith("CLAUDE:"):
        return wifi_post("/text/Claude%20Status/set", cmd[7:])
    if cmd.startswith("AGY:"):
        return wifi_post("/text/AGY%20Status/set", cmd[4:])
    if cmd == "STOP_ALL":
        return wifi_post("/switch/Claude%20Working/turn_off") and wifi_post("/switch/AGY%20Working/turn_off")
    return False


class BleRelay:
    def __init__(self):
        self.client: BleakClient | None = None
        self.lock = asyncio.Lock()
        self.queue: asyncio.Queue[str] = asyncio.Queue(maxsize=64)
        self.last_scan_fail = 0.0
        self.last_activity = 0.0
        self.last_time_sync = 0.0

    async def write_cmd(self, cmd: str) -> bool:
        if not self.client or not self.client.is_connected:
            return False
        try:
            await self.client.write_gatt_char(CMD_CHAR_UUID, cmd.encode("utf-8")[:180], response=False)
            self.last_activity = time.monotonic()
            return True
        except Exception:
            await self.disconnect()
            return False

    async def read_status(self) -> dict | None:
        async with self.lock:
            if not await self.ensure_connected():
                return None
            try:
                raw = await self.client.read_gatt_char(STATUS_CHAR_UUID)
                self.last_activity = time.monotonic()
                data = json.loads(raw.decode("utf-8", errors="ignore") or "{}")
                data["transport"] = "ble"
                return data
            except Exception:
                await self.disconnect()
                return None

    async def disconnect(self):
        if self.client:
            try:
                await self.client.disconnect()
            except Exception:
                pass
            self.client = None

    async def ensure_connected(self) -> bool:
        if self.client and self.client.is_connected:
            if time.monotonic() - self.last_time_sync > 600:
                await self.write_cmd(f"TIME:{int(time.time())}")
                self.last_time_sync = time.monotonic()
            return True

        now = time.monotonic()
        if now - self.last_scan_fail < SCAN_COOLDOWN_SECS:
            return False

        try:
            dev = await BleakScanner.find_device_by_filter(
                lambda d, adv: (
                    (d.name or "").lower() == "pocuter-one"
                    or SERVICE_UUID in [u.lower() for u in (adv.service_uuids or [])]
                ),
                timeout=5.0,
            )
            if not dev:
                self.last_scan_fail = time.monotonic()
                return False

            client = BleakClient(dev, timeout=8.0)
            await client.connect()
            self.client = client
            self.last_activity = time.monotonic()

            await self.write_cmd(f"TIME:{int(time.time())}")
            self.last_time_sync = time.monotonic()
            if CAL_LATEST.exists():
                cal = CAL_LATEST.read_text().strip()
                if cal:
                    await self.write_cmd(f"MEET:{cal}")
            return True
        except Exception:
            self.last_scan_fail = time.monotonic()
            await self.disconnect()
            return False

    async def send_now(self, cmd: str):
        async with self.lock:
            if not await self.ensure_connected():
                return False
            if not await self.write_cmd(cmd):
                if await self.ensure_connected():
                    return await self.write_cmd(cmd)
                return False
            return True

    async def worker(self):
        while True:
            try:
                cmd = await asyncio.wait_for(self.queue.get(), timeout=30.0)
            except asyncio.TimeoutError:
                async with self.lock:
                    if self.client and (time.monotonic() - self.last_activity > IDLE_DISCONNECT_SECS):
                        await self.disconnect()
                continue

            batch = [cmd]
            while not self.queue.empty():
                batch.append(self.queue.get_nowait())

            async with self.lock:
                if not await self.ensure_connected():
                    continue
                for item in batch:
                    if not await self.write_cmd(item):
                        if await self.ensure_connected():
                            await self.write_cmd(item)

    async def handle_unix(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter):
        try:
            data = await asyncio.wait_for(reader.read(4096), timeout=2.0)
            for line in data.decode("utf-8", errors="ignore").splitlines():
                line = line.strip()
                if line:
                    if self.queue.full():
                        try:
                            self.queue.get_nowait()
                        except asyncio.QueueEmpty:
                            pass
                    self.queue.put_nowait(line)
        except Exception:
            pass
        finally:
            try:
                writer.close()
                await writer.wait_closed()
            except Exception:
                pass

    async def handle_http(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter):
        try:
            head = await asyncio.wait_for(reader.readuntil(b"\r\n\r\n"), timeout=3.0)
            lines = head.decode("utf-8", errors="ignore").splitlines()
            first = lines[0]
            parts = first.split(" ")
            method, path = parts[0], parts[1]
            clen = 0
            for ln in lines[1:]:
                if ln.lower().startswith("content-length:"):
                    clen = int(ln.split(":", 1)[1].strip() or "0")
            body = await asyncio.wait_for(reader.readexactly(clen), timeout=3.0) if clen > 0 else b""

            if method == "GET" and path == "/":
                resp_body = DASHBOARD_HTML.encode("utf-8")
                ctype = "text/html; charset=utf-8"
            elif method == "GET" and path == "/api/status":
                st = await asyncio.to_thread(wifi_status_snapshot)
                if st is not None:
                    if self.client and self.client.is_connected:
                        async with self.lock:
                            await self.disconnect()
                else:
                    st = await self.read_status()
                if st is None:
                    st = {"transport": "offline", "bat": -1, "temp": 0, "wifi": 0, "err": _LAST_WIFI_ERR}
                resp_body = json.dumps(st).encode("utf-8")
                ctype = "application/json"
            elif method == "POST" and path == "/api/cmd":
                cmd = body.decode("utf-8", errors="ignore").strip()
                ok = False
                if cmd == "SYNC":
                    await self.send_now(f"TIME:{int(time.time())}")
                    if CAL_SCRIPT.exists():
                        subprocess.Popen(
                            cal_cmd(),
                            stdout=subprocess.DEVNULL,
                            stderr=subprocess.DEVNULL,
                        )
                    ok = True
                elif cmd == "STOP_ALL":
                    ok = await asyncio.to_thread(wifi_dispatch, cmd)
                    if not ok:
                        await self.send_now("CLAUDE_OFF")
                        ok = await self.send_now("AGY_OFF")
                elif cmd:
                    ok = await asyncio.to_thread(wifi_dispatch, cmd)
                    if not ok:
                        ok = await self.send_now(cmd)
                resp_body = json.dumps({"ok": ok}).encode("utf-8")
                ctype = "application/json"
            else:
                writer.write(b"HTTP/1.1 404 Not Found\r\nContent-Length: 0\r\n\r\n")
                await writer.drain()
                return

            hdr = (
                f"HTTP/1.1 200 OK\r\nContent-Type: {ctype}\r\n"
                f"Content-Length: {len(resp_body)}\r\nConnection: close\r\n\r\n"
            ).encode("utf-8")
            writer.write(hdr + resp_body)
            await writer.drain()
        except Exception:
            pass
        finally:
            try:
                writer.close()
                await writer.wait_closed()
            except Exception:
                pass


def send_via_socket(cmd: str) -> bool:
    try:
        with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as s:
            s.settimeout(1.0)
            s.connect(SOCK_PATH)
            s.sendall((cmd + "\n").encode("utf-8"))
        return True
    except Exception:
        return False


def find_uv() -> str:
    found = shutil.which("uv")
    if found:
        return found
    for candidate in ("/opt/homebrew/bin/uv", "/usr/local/bin/uv", os.path.expanduser("~/.local/bin/uv")):
        if os.path.exists(candidate):
            return candidate
    return "uv"


UV_BIN = find_uv()


def cal_cmd() -> list[str]:
    try:
        import icalendar  # noqa: F401
        return [sys.executable, str(CAL_SCRIPT)]
    except Exception:
        return [UV_BIN, "run", "--quiet", "--script", str(CAL_SCRIPT)]


async def calendar_loop():
    while True:
        if CAL_SCRIPT.exists():
            try:
                proc = await asyncio.create_subprocess_exec(
                    *cal_cmd(),
                    stdout=asyncio.subprocess.DEVNULL,
                    stderr=asyncio.subprocess.DEVNULL,
                )
                await proc.wait()
            except Exception:
                pass
        await asyncio.sleep(CAL_SYNC_INTERVAL_SECS)


async def main():
    if len(sys.argv) >= 3 and sys.argv[1] == "--send":
        cmd = sys.argv[2]
        if send_via_socket(cmd):
            return
        relay = BleRelay()
        await relay.send_now(cmd)
        await asyncio.sleep(0.2)
        await relay.disconnect()
        return

    if os.path.exists(SOCK_PATH):
        os.unlink(SOCK_PATH)

    relay = BleRelay()
    unix_srv = await asyncio.start_unix_server(relay.handle_unix, path=SOCK_PATH)
    os.chmod(SOCK_PATH, 0o600)
    http_srv = await asyncio.start_server(relay.handle_http, "127.0.0.1", DASH_PORT)
    asyncio.create_task(relay.worker())
    asyncio.create_task(calendar_loop())
    async with unix_srv, http_srv:
        await asyncio.gather(unix_srv.serve_forever(), http_srv.serve_forever())


if __name__ == "__main__":
    asyncio.run(main())
