#!/usr/bin/env python3
"""
Send a LITERAL weekly laundry reminder via jelly-notify.py (no AI agent).
Invoked by a systemd timer per task:  laundry-reminder.py <task-key>

Task keys and their weekly slots (configured in the .timer files):
    underwear-soak       Mon 20:00
    underwear-wash       Tue 09:00
    cotton-clothes       Wed 09:00
    silk-duvet-pillows   Fri 09:00
"""

import random
import subprocess
import sys
from pathlib import Path

NOTIFY = str(Path.home() / "jelly" / "scripts" / "jelly-notify.py")

# Literal, emoji-free reminder pools per task.
TASKS = {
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
        "laundry: cotton clothes day — chuck a load in when you can",
        "cotton wash day. even just starting one load counts",
        "time for the cotton clothes wash if you're up for it",
    ],
    "silk-duvet-pillows": [
        "laundry: silk duvet and pillows day, ideally before the weekend",
        "silk duvet + pillows wash day — nice fresh bed for the weekend",
        "gentle wash for the silk duvet and pillows today if you can",
    ],
}


def main():
    if len(sys.argv) < 2 or sys.argv[1] not in TASKS:
        sys.stderr.write(f"usage: laundry-reminder.py <{'|'.join(TASKS)}>\n")
        sys.exit(2)
    task = sys.argv[1]
    msg = random.choice(TASKS[task])
    r = subprocess.run(["python3", NOTIFY, msg], capture_output=True, text=True)
    if r.returncode == 0:
        print(f"sent laundry:{task}: {msg}")
        sys.exit(0)
    sys.stderr.write(f"failed laundry:{task}: {r.stderr.strip() or r.stdout.strip()}\n")
    sys.exit(1)


if __name__ == "__main__":
    main()
