#!/usr/bin/env python3
"""
Runs every 30 min via systemd care-reminder.timer.
Checks heartbeat-state.json for overdue water / food / protein milk and sends a
LITERAL Discord nudge for each via jelly-notify.py — the AI model is never
involved, so nudges can't hallucinate, switch language, or turn into "how much?"
interrogations. When Ellis replies, that reply goes to the agent normally.

Night mode:
- 21:00-06:00 Zagreb: HARD silence — no reminders at all, even if Ellis texts.
  (She gets a literal "go to bed" nudge from the health-logger plugin instead.)
- 06:00-09:00: quiet unless Ellis has texted since 06:00 (she's up early).
- 09:00-21:00: normal reminders.
lastUserMessage is written by the health-logger plugin on every message.
"""

import json
import random
import subprocess
from datetime import datetime, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

TZ        = ZoneInfo("Europe/Zagreb")
HEARTBEAT = Path.home() / "memory" / "heartbeat-state.json"
NOTIFY    = str(Path.home() / "jelly" / "scripts" / "jelly-notify.py")

QUIET_START = 21  # 21:00 Zagreb — hard silence begins
QUIET_END   =  6  # 06:00 Zagreb — hard silence ends
SOFT_END    =  9  # 06:00-09:00: quiet unless she's texted since 06:00

# hours:       how long after the last log before a nudge is due
# re_remind_h: minimum gap between nudges for the same category
THRESHOLDS = {
    "water":        {"hours": 1.5, "re_remind_h": 1.5},
    "food":         {"hours": 3.0, "re_remind_h": 2.5},
    "protein_milk": {"hours": 3.0, "re_remind_h": 3.0},
}

# Literal nudges — warm, short, varied, emoji-free. No "how much?" here; that's
# the agent's job if Ellis actually reports eating.
MSGS = {
    "water": [
        "hey, water break?",
        "quick sip of water when you get a sec",
        "hydration nudge — grab some water",
        "water check, love. go drink a bit",
        "psst. water.",
    ],
    "food": [
        "been a few hours — eat something when you can",
        "food nudge: don't skip a meal on me",
        "hey, have you eaten? grab a bite",
        "time for some food, i think",
        "checking in — food in you yet today?",
    ],
    "protein_milk": [
        "protein milk when you get a chance",
        "protein milk nudge — easy win",
        "don't forget the protein milk today",
        "quick one: protein milk?",
    ],
}


def load_state() -> dict:
    try:
        return json.loads(HEARTBEAT.read_text())
    except Exception:
        return {}


def save_state(state: dict):
    HEARTBEAT.write_text(json.dumps(state, indent=2))


def hours_since(ts_str) -> float:
    if not ts_str:
        return float("inf")
    try:
        ts = datetime.fromisoformat(str(ts_str).replace("Z", "+00:00"))
        if ts.tzinfo is None:
            ts = ts.replace(tzinfo=timezone.utc)
        return (datetime.now(timezone.utc) - ts).total_seconds() / 3600
    except Exception:
        return float("inf")


def is_quiet_hours(state: dict) -> bool:
    """21:00-06:00: always quiet (texting does NOT wake reminders — she should
    be in bed). 06:00-09:00: quiet unless she's texted since 06:00 today."""
    now = datetime.now(TZ)
    h = now.hour

    if h >= QUIET_START or h < QUIET_END:
        return True  # hard night silence, no override

    if h < SOFT_END:  # 06:00-09:00 soft morning window
        last_msg = state.get("lastUserMessage")
        if not last_msg:
            return True
        try:
            ts = datetime.fromisoformat(str(last_msg).replace("Z", "+00:00"))
            if ts.tzinfo is None:
                ts = ts.replace(tzinfo=timezone.utc)
            morning = now.replace(hour=QUIET_END, minute=0, second=0, microsecond=0)
            return ts.astimezone(TZ) < morning  # no text since 06:00 = asleep
        except Exception:
            return True

    return False


def send_reminder(kind: str, msg: str) -> bool:
    """Deliver a literal DM via jelly-notify. Returns True only if it sent."""
    r = subprocess.run(["python3", NOTIFY, msg], capture_output=True, text=True)
    if r.returncode == 0:
        print(f"  ✓ {kind}: {msg}")
        return True
    print(f"  ✗ {kind} failed: {r.stderr.strip() or r.stdout.strip()}")
    return False


def main():
    # /morning enables this timer, /night disables it — no time-gating here anymore.
    state = load_state()
    last     = state.setdefault("lastChecks", {})
    reminded = state.setdefault("lastReminded", {})
    changed  = False

    for kind, cfg in THRESHOLDS.items():
        overdue_h = hours_since(last.get(kind))
        if overdue_h < cfg["hours"]:
            print(f"  {kind}: {overdue_h:.1f}h ago — ok")
            continue

        re_remind_h = hours_since(reminded.get(kind))
        if re_remind_h < cfg["re_remind_h"]:
            print(f"  {kind}: overdue but nudged {re_remind_h:.1f}h ago — throttled")
            continue

        # Only record the nudge if it actually went out.
        if send_reminder(kind, random.choice(MSGS[kind])):
            reminded[kind] = datetime.now(timezone.utc).isoformat()
            changed = True

    if changed:
        save_state(state)
    else:
        print("Nothing to nudge.")


if __name__ == "__main__":
    main()
