#!/usr/bin/env -S uv run --quiet --script
# /// script
# requires-python = ">=3.11"
# dependencies = [
#   "icalendar",
#   "recurring-ical-events",
# ]
# ///
import datetime as dt
import gzip
import os
import pathlib
import socket
import sys
import time
import urllib.parse
import urllib.request
from zoneinfo import ZoneInfo

import icalendar
import recurring_ical_events

BASE_DIR = pathlib.Path(__file__).resolve().parent.parent
ENV_FILE = BASE_DIR / ".env.local"
CACHE_ICS = pathlib.Path("/tmp/pocuter_cal.ics")
CACHE_SENT = pathlib.Path("/tmp/pocuter_cal_sent")
CAL_LATEST = pathlib.Path("/tmp/pocuter_cal_latest")
BLE_SOCK = "/tmp/pocuter-ble.sock"
ICS_TTL_SECS = 240
TZ = ZoneInfo("Europe/Zurich")


def load_env():
    if not ENV_FILE.exists():
        return
    for line in ENV_FILE.read_text().splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        k, v = line.split("=", 1)
        os.environ.setdefault(k.strip(), v.strip().strip('"').strip("'"))


def fetch_ics(url: str) -> bytes:
    if CACHE_ICS.exists() and (time.time() - CACHE_ICS.stat().st_mtime) < ICS_TTL_SECS:
        return CACHE_ICS.read_bytes()
    req = urllib.request.Request(
        url,
        headers={
            "User-Agent": "pocuter-calendar/1.0",
            "Accept-Encoding": "gzip",
        },
    )
    with urllib.request.urlopen(req, timeout=45) as resp:
        data = resp.read()
        if resp.headers.get("Content-Encoding") == "gzip":
            data = gzip.decompress(data)
    tmp = CACHE_ICS.with_suffix(".tmp")
    tmp.write_bytes(data)
    os.replace(tmp, CACHE_ICS)
    return data


def is_declined(ev, self_email: str) -> bool:
    if not self_email:
        return False
    attendees = ev.get("ATTENDEE")
    if not attendees:
        return False
    if not isinstance(attendees, list):
        attendees = [attendees]
    target = self_email.lower()
    for att in attendees:
        if target in str(att).lower():
            if str(att.params.get("PARTSTAT", "")).upper() == "DECLINED":
                return True
    return False


def get_next_meeting(ics_bytes: bytes, self_email: str):
    now = dt.datetime.now(TZ)
    window_start = now - dt.timedelta(minutes=5)
    window_end = now + dt.timedelta(hours=18)

    cal = icalendar.Calendar.from_ical(ics_bytes)
    events = recurring_ical_events.of(cal).between(window_start, window_end)

    upcoming = []
    for ev in events:
        if str(ev.get("STATUS", "")).upper() == "CANCELLED":
            continue
        if str(ev.get("TRANSP", "")).upper() == "TRANSPARENT":
            continue
        if is_declined(ev, self_email):
            continue

        dtstart = ev.get("DTSTART")
        if not dtstart:
            continue
        start = dtstart.dt
        # Skip all-day events (date without time)
        if not isinstance(start, dt.datetime):
            continue
        if start.tzinfo is None:
            start = start.replace(tzinfo=TZ)
        else:
            start = start.astimezone(TZ)

        dtend = ev.get("DTEND")
        end = dtend.dt if dtend else start + dt.timedelta(minutes=30)
        if not isinstance(end, dt.datetime):
            continue
        end = end.replace(tzinfo=TZ) if end.tzinfo is None else end.astimezone(TZ)

        # Skip events that already ended or started more than 5 minutes ago
        if end <= now or start < now - dt.timedelta(minutes=5):
            continue

        summary = " ".join(str(ev.get("SUMMARY", "Meeting")).split()).strip()
        if not summary:
            summary = "Meeting"
        upcoming.append((start, summary))

    if not upcoming:
        return None
    upcoming.sort(key=lambda x: x[0])
    start, summary = upcoming[0]
    epoch = int(start.timestamp())
    return start.strftime("%H:%M"), epoch, summary[:32]


def post(host: str, path: str, value: str):
    qs = urllib.parse.urlencode({"value": value})
    req = urllib.request.Request(
        f"{host}{path}?{qs}",
        method="POST",
        data=b"",
        headers={"Content-Length": "0"},
    )
    with urllib.request.urlopen(req, timeout=4):
        pass


def main():
    load_env()
    url = os.environ.get("CALENDAR_ICS_URL", "")
    if not url:
        sys.exit(0)
    host = os.environ.get("POCUTER_HOST", "http://192.168.188.154")
    self_email = os.environ.get("CALENDAR_SELF_EMAIL", "")
    dry_run = "--dry-run" in sys.argv

    try:
        ics = fetch_ics(url)
        nxt = get_next_meeting(ics, self_email)
    except Exception as e:
        if dry_run:
            print(f"Error: {e}", file=sys.stderr)
            sys.exit(1)
        sys.exit(0)

    if nxt:
        t_str, epoch, title = nxt
    else:
        t_str, epoch, title = "", 0, ""

    if dry_run:
        print(f"Next: time={t_str!r} epoch={epoch} title={title!r}")
        return

    key = f"{t_str}|{epoch}|{title}"
    CAL_LATEST.write_text(key)
    prev = CACHE_SENT.read_text() if CACHE_SENT.exists() else ""
    if key == prev:
        return

    try:
        post(host, "/text/Next%20Meeting/set", title)
        post(host, "/text/Next%20Meeting%20Time/set", t_str)
        post(host, "/text/Meeting%20Epoch/set", str(epoch))
        CACHE_SENT.write_text(key)
    except Exception:
        try:
            with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as s:
                s.settimeout(1.0)
                s.connect(BLE_SOCK)
                s.sendall(f"MEET:{key}\n".encode("utf-8"))
            CACHE_SENT.write_text(key)
        except Exception:
            pass


if __name__ == "__main__":
    main()
