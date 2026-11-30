#!/usr/bin/env python3
"""
Railway scheduler daemon — replaces all systemd timers.
Runs as a background process alongside openclaw gateway.
"""
import json
import os
import random
import subprocess
import sys
from datetime import date, datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

PIDFILE = Path.home() / "memory" / "scheduler.pid"


def _acquire_pid_lock() -> bool:
    """Return True if this process should run; False if another instance is live."""
    pid = os.getpid()
    if PIDFILE.exists():
        try:
            old_pid = int(PIDFILE.read_text().strip())
            # Check if old process is still alive
            os.kill(old_pid, 0)
            # It's alive — we're the duplicate, exit
            return False
        except PermissionError:
            return False  # process exists but different owner — still alive
        except ProcessLookupError:
            pass  # old process is gone, safe to take over
        except ValueError:
            pass  # corrupt pidfile, overwrite it
    PIDFILE.write_text(str(pid))
    return True

from apscheduler.schedulers.blocking import BlockingScheduler
from apscheduler.triggers.cron import CronTrigger
from apscheduler.triggers.date import DateTrigger
from apscheduler.triggers.interval import IntervalTrigger
from astral import LocationInfo
from astral.sun import sun

TZ       = ZoneInfo("Europe/Zagreb")
KARLOVAC = LocationInfo("Karlovac", "Croatia", "Europe/Zagreb", 45.4929, 15.5553)

HEARTBEAT    = Path.home() / "memory" / "heartbeat-state.json"
NOTIFY       = str(Path.home() / "jelly" / "scripts" / "jelly-notify.py")
NOTIFY_QUEUE = Path.home() / "memory" / "notify-queue.json"


# ── sunset reminder pools ─────────────────────────────────────────────────────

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

SUNSET_REMINDERS = [
    ("30min", -30, MESSAGES_30MIN),
    ("10min", -10, MESSAGES_10MIN),
    ("now",     0, MESSAGES_NOW),
]


# ── laundry message pools ─────────────────────────────────────────────────────

LAUNDRY_MSGS = {
    "underwear-soak": [
        "laundry: soak your underwear overnight in detergent water — easier to wash tomorrow",
        "before bed — pop your underwear in to soak so it's ready to wash tomorrow",
        "underwear soak time. detergent water overnight does the work for you",
    ],
    "underwear-wash": [
        "laundry: wash the underwear you soaked last night when you get a sec",
        "morning — that soaked underwear is ready to wash",
        "underwear wash day. it's been soaking, so it'll be quick",
    ],
    "cotton-clothes": [
        "laundry day: cotton clothes. chuck them in when you have a moment",
        "cotton clothes need washing today — shouldn't take long",
        "laundry nudge: cotton pile is ready for the machine",
    ],
    "silk-duvet-pillows": [
        "laundry: silk and duvet pillows today — gentle cycle, cold water",
        "silk and pillow wash day. gentle settings, don't rush it",
        "laundry reminder: silk items and duvet pillows need a wash",
    ],
}


# ── helpers ───────────────────────────────────────────────────────────────────

def log(msg: str):
    ts = datetime.now(TZ).strftime("%Y-%m-%d %H:%M:%S")
    print(f"[{ts}] {msg}", flush=True)


def notify(msg: str):
    try:
        subprocess.run(["python3", NOTIFY, msg], timeout=30, check=False)
    except Exception as e:
        log(f"notify failed: {e}")


def load_state() -> dict:
    try:
        return json.loads(HEARTBEAT.read_text())
    except Exception:
        return {}


# ── sunset scheduling ─────────────────────────────────────────────────────────

def schedule_sunset_reminders(scheduler: BlockingScheduler):
    today = date.today()
    try:
        s = sun(KARLOVAC.observer, date=today, tzinfo=KARLOVAC.timezone)
    except Exception as e:
        log(f"sunset calculation failed: {e}")
        return

    sunset_dt = s["sunset"]
    now = datetime.now(tz=TZ)
    log(f"Sunset today: {sunset_dt.strftime('%H:%M')} Zagreb")

    for label, offset_min, messages in SUNSET_REMINDERS:
        fire_at = sunset_dt + timedelta(minutes=offset_min)
        if fire_at <= now:
            log(f"  sunset-{label}: already past ({fire_at.strftime('%H:%M')}), skipping")
            continue
        msg     = random.choice(messages)
        job_id  = f"sunset-{today.isoformat()}-{label}"
        scheduler.add_job(
            notify,
            DateTrigger(run_date=fire_at),
            args=[msg],
            id=job_id,
            replace_existing=True,
        )
        log(f"  sunset-{label} scheduled at {fire_at.strftime('%H:%M')} Zagreb")


# ── recurring job handlers ────────────────────────────────────────────────────

def run_care_reminder():
    state = load_state()
    if not state.get("remindersEnabled", False):
        return
    try:
        subprocess.run(
            ["python3", str(Path.home() / "jelly" / "scripts" / "care-reminder.py")],
            timeout=60, check=False,
        )
    except Exception as e:
        log(f"care-reminder failed: {e}")


def run_shopping_check():
    try:
        subprocess.run(
            ["python3", str(Path.home() / "jelly" / "scripts" / "shopping-reminder.py")],
            timeout=60, check=False,
        )
    except Exception as e:
        log(f"shopping-check failed: {e}")


def run_weekly_report():
    env = os.environ.copy()
    env.setdefault("USDA_API_KEY", "FTsrEmDvqthdBVQx1eBxhGIieKOhqG8w9JlilHY9")
    enrich      = Path.home() / "jelly" / "scripts" / "nutrition" / "enrich.py"
    report      = Path.home() / "jelly" / "scripts" / "nutrition" / "report.py"
    report_send = Path.home() / "jelly" / "scripts" / "report-send.py"
    try:
        subprocess.run(["python3", str(enrich)], env=env, timeout=300, check=False)
    except Exception as e:
        log(f"enrich.py failed: {e}")
    if report.exists():
        try:
            subprocess.run(["python3", str(report), "weekly", "--doctor"], env=env, timeout=60, check=False)
        except Exception as e:
            log(f"report.py failed: {e}")
    if report_send.exists():
        try:
            subprocess.run(["python3", str(report_send), "weekly"], env=env, timeout=120, check=False)
            log("weekly chart sent to Discord")
        except Exception as e:
            log(f"report-send.py (weekly) failed: {e}")


def run_monthly_report():
    env = os.environ.copy()
    report_send = Path.home() / "jelly" / "scripts" / "report-send.py"
    if report_send.exists():
        try:
            subprocess.run(["python3", str(report_send), "monthly"], env=env, timeout=120, check=False)
            log("monthly chart sent to Discord")
        except Exception as e:
            log(f"report-send.py (monthly) failed: {e}")


def run_laundry(task: str):
    msgs = LAUNDRY_MSGS.get(task, [f"laundry reminder: {task}"])
    notify(random.choice(msgs))


def drain_notify_queue():
    """Send messages queued by the health-logger plugin (routine keywords)."""
    try:
        if not NOTIFY_QUEUE.exists():
            return
        raw = NOTIFY_QUEUE.read_text().strip()
        if not raw:
            return
        msgs = json.loads(raw)
        if not msgs:
            return
        NOTIFY_QUEUE.write_text("[]")
        for msg in msgs:
            if msg:
                notify(str(msg))
    except Exception as e:
        log(f"drain_notify_queue failed: {e}")


# ── main ──────────────────────────────────────────────────────────────────────

def main():
    if not _acquire_pid_lock():
        print(f"[scheduler] another instance is running, exiting", flush=True)
        sys.exit(0)

    scheduler = BlockingScheduler()

    # Daily sunset scheduler — fires at 08:05 Zagreb, then adds DateTrigger jobs
    def daily_sunset():
        schedule_sunset_reminders(scheduler)

    scheduler.add_job(
        daily_sunset,
        CronTrigger(hour=8, minute=5, timezone=TZ),
        id="sunset-daily",
    )

    # Care reminders — every 30 min; skipped when remindersEnabled=false in heartbeat
    scheduler.add_job(
        run_care_reminder,
        CronTrigger(minute="*/30", timezone=TZ),
        id="care-reminder",
    )

    # Shopping check — noon (proximity check), 18:00 (DM remind), 20:00 (food remind)
    for hour in (12, 18, 20):
        scheduler.add_job(
            run_shopping_check,
            CronTrigger(hour=hour, minute=0, timezone=TZ),
            id=f"shopping-{hour:02d}00",
        )

    # Weekly report — Sundays 10:00
    scheduler.add_job(
        run_weekly_report,
        CronTrigger(day_of_week="sun", hour=10, minute=0, timezone=TZ),
        id="weekly-report",
    )

    # Monthly report — 1st of each month 10:05
    scheduler.add_job(
        run_monthly_report,
        CronTrigger(day=1, hour=10, minute=5, timezone=TZ),
        id="monthly-report",
    )

    # Laundry reminders
    scheduler.add_job(
        run_laundry,
        CronTrigger(day_of_week="mon", hour=20, minute=0, timezone=TZ),
        id="laundry-underwear-soak", args=["underwear-soak"],
    )
    scheduler.add_job(
        run_laundry,
        CronTrigger(day_of_week="tue", hour=9, minute=0, timezone=TZ),
        id="laundry-underwear-wash", args=["underwear-wash"],
    )
    scheduler.add_job(
        run_laundry,
        CronTrigger(day_of_week="wed", hour=9, minute=0, timezone=TZ),
        id="laundry-cotton-clothes", args=["cotton-clothes"],
    )
    scheduler.add_job(
        run_laundry,
        CronTrigger(day_of_week="fri", hour=9, minute=0, timezone=TZ),
        id="laundry-silk-duvet-pillows", args=["silk-duvet-pillows"],
    )

    # Drain plugin notify queue every 15s (routine keyword messages from health-logger)
    scheduler.add_job(
        drain_notify_queue,
        IntervalTrigger(seconds=15),
        id="notify-queue-drain",
    )

    # On startup: catch up on sunset if past 08:05 today
    now = datetime.now(tz=TZ)
    if now.hour > 8 or (now.hour == 8 and now.minute >= 5):
        log("Startup past 08:05 Zagreb — catching up sunset reminders now")
        schedule_sunset_reminders(scheduler)

    log(f"All jobs scheduled: {[j.id for j in scheduler.get_jobs()]}")
    try:
        scheduler.start()
    finally:
        try:
            PIDFILE.unlink(missing_ok=True)
        except Exception:
            pass


if __name__ == "__main__":
    main()
