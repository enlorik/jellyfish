#!/usr/bin/env python3
"""
Send a LITERAL good-night DM at 22:00 Zagreb via jelly-notify.py (no AI agent).
After this, care-reminder.py stays silent until Ellis texts first (or 09:00).
Invoked by systemd jelly-goodnight.timer.
"""

import random
import subprocess
import sys
from pathlib import Path

NOTIFY = str(Path.home() / "jelly" / "scripts" / "jelly-notify.py")

MSGS = [
    "good night, love. i'll be quiet now — text me when you're up",
    "good night. going quiet until you need me",
    "night night. i'm here if you want me, otherwise silent until morning",
    "good night, sleep well. no more pings from me tonight",
    "10pm — good night. i'll shush until you text",
]


def main():
    msg = random.choice(MSGS)
    r = subprocess.run(["python3", NOTIFY, msg], capture_output=True, text=True)
    if r.returncode == 0:
        print(f"sent goodnight: {msg}")
        sys.exit(0)
    sys.stderr.write(f"goodnight failed: {r.stderr.strip() or r.stdout.strip()}\n")
    sys.exit(1)


if __name__ == "__main__":
    main()
