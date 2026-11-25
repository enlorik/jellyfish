#!/usr/bin/env python3
"""
Run at 08:05 Europe/Zagreb every morning via systemd sunset-scheduler.timer
(Persistent=true, so a missed run is caught up on boot).

Calculates today's Karlovac sunset and schedules three LITERAL Discord reminders
(30 min before, 10 min before, at sunset) as systemd-run transient one-shot
timers that call jelly-notify.py. No openclaw cron, no AI agent — the exact text
is delivered, so reminders can't hallucinate or riff.

Transient timers are created with --on-active=<seconds-from-now>, which is
timezone-independent, and RemainAfterElapse=no so they self-clean after firing.
"""
import subprocess
import sys
import json
import random
import urllib.request
from datetime import date, datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

from astral import LocationInfo
from astral.sun import sun

KARLOVAC = LocationInfo("Karlovac", "Croatia", "Europe/Zagreb", 45.4929, 15.5553)
TZ       = ZoneInfo("Europe/Zagreb")
NOTIFY   = str(Path.home() / "jelly" / "scripts" / "jelly-notify.py")
SUNSET_WEBHOOK = "http://127.0.0.1:9876/sunset-log"

# Literal, emoji-free reminder pools.
MESSAGES_30MIN = [
    "sunset in 30 minutes — good time to find a window",
    "30 min till sunset. grab your spot when you can",
    "sunset's about half an hour out. worth a look today",
    "heads up: sunset in 30. front door, window, balcony, your pick",
]
MESSAGES_10MIN = [
    "sunset in 10 minutes. window check before it fades",
    "10 minutes to sunset — one quick glance is all it takes",
    "sunset almost here, 10 min left",
    "10 minutes. seriously, look up in a bit",
]
MESSAGES_NOW = [
    "sunset is now. one sky glance counts",
    "it's sunset. go look",
    "the sky's doing its thing right now",
    "sunset, right now. even 10 seconds counts",
]

REMINDERS = [
    ("30min", -30, MESSAGES_30MIN),
    ("10min", -10, MESSAGES_10MIN),
    ("now",     0, MESSAGES_NOW),
]


def timer_scheduled(unit: str) -> bool:
    """True if a transient timer with this name is already waiting to fire."""
    r = subprocess.run(
        ["systemctl", "--user", "list-timers", "--all", "--no-legend"],
        capture_output=True, text=True,
    )
    return f"{unit}.timer" in r.stdout


def schedule_send(unit: str, fire_at: datetime, message: str) -> bool:
    # Use @<unix-timestamp> (real-clock, not monotonic) so WSL2 sleep/resume
    # doesn't delay the reminder — --on-active is monotonic and pauses when suspended.
    ts = int(fire_at.timestamp())
    cmd = [
        "systemd-run", "--user",
        f"--on-calendar=@{ts}",
        f"--unit={unit}",
        "--timer-property=AccuracySec=30s",
        "--timer-property=RemainAfterElapse=no",
        "/usr/bin/python3", NOTIFY, message,
    ]
    r = subprocess.run(cmd, capture_output=True, text=True)
    if r.returncode != 0:
        print(f"Failed to schedule {unit}: {r.stderr.strip()}", file=sys.stderr)
        return False
    print(f"Scheduled {unit} at {fire_at.astimezone(TZ).strftime('%H:%M')} Zagreb: {message!r}")
    return True


def log_to_webhook(event: dict):
    try:
        req = urllib.request.Request(
            SUNSET_WEBHOOK,
            data=json.dumps(event).encode(),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        urllib.request.urlopen(req, timeout=2)
    except Exception as e:
        print(f"Webhook log failed (non-fatal): {e}", file=sys.stderr)


def main():
    today = date.today()
    s = sun(KARLOVAC.observer, date=today, tzinfo=KARLOVAC.timezone)
    sunset_dt = s["sunset"]
    now = datetime.now(tz=TZ)

    scheduled = []
    for label, offset_min, messages in REMINDERS:
        unit = f"jelly-sunset-{today.strftime('%Y%m%d')}-{label}"
        if timer_scheduled(unit):
            print(f"Already scheduled: {unit}")
            continue
        fire_at = sunset_dt + timedelta(minutes=offset_min)
        if fire_at <= now:
            print(f"Skipping {unit} — time already passed ({fire_at.astimezone(TZ).strftime('%H:%M')})")
            continue
        message = random.choice(messages)
        if schedule_send(unit, fire_at, message):
            scheduled.append({"label": label, "fire_at": fire_at.isoformat(), "message": message})

    if scheduled:
        log_to_webhook({
            "ts": now.isoformat(),
            "kind": "sunset_scheduled",
            "sunset_time": sunset_dt.isoformat(),
            "date": today.isoformat(),
            "reminders_created": len(scheduled),
            "notes": f"Sunset at {sunset_dt.strftime('%H:%M')} Zagreb",
        })

    print(f"Sunset today: {sunset_dt.strftime('%H:%M')} Zagreb. Scheduled {len(scheduled)} reminder(s).")


if __name__ == "__main__":
    main()
