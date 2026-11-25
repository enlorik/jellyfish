#!/usr/bin/env python3
"""
jelly-notify.py — send a LITERAL Discord DM to Ellis with NO agent involvement.

This is the single delivery path for every deterministic reminder (care, sunset,
shopping, laundry). It calls `openclaw message send`, which delivers the exact text
via the Discord bot directly — the AI model never sees it, so it can never riff,
hallucinate, switch to Chinese, add "how much?" spam, or replay an old message.

Usage:
    jelly-notify.py "your literal message"
    echo "message" | jelly-notify.py

Env:
    JELLY_NOTIFY_DRYRUN=1   print the payload and skip sending (for testing)

Exit: 0 on success, 1 on send failure, 2 on bad usage.
"""

import os
import subprocess
import sys
import time

CHANNEL     = "discord"
TARGET      = "user:798103829844328498"
RETRIES     = 3
RETRY_DELAY = 5  # seconds between retries (gateway may be mid-restart)

# Version-stable fnm path (the `default` alias follows node upgrades). Holds both
# `openclaw` and `node`. Using the absolute path + injecting this dir into PATH
# makes jelly-notify work from ANY caller env — systemd services, transient
# timers with no PATH, or an interactive shell.
FNM_BIN  = "/home/lumine/.local/share/fnm/aliases/default/bin"
OPENCLAW = os.path.join(FNM_BIN, "openclaw")


def _env() -> dict:
    env = dict(os.environ)
    env["PATH"] = FNM_BIN + os.pathsep + env.get("PATH", "/usr/local/bin:/usr/bin:/bin")
    env.setdefault("HOME", "/home/lumine")
    return env


def send(message: str) -> bool:
    exe = OPENCLAW if os.path.exists(OPENCLAW) else "openclaw"  # fallback to PATH
    cmd = [
        exe, "message", "send",
        "--channel", CHANNEL,
        "--target", TARGET,
        "--message", message,
    ]
    if os.environ.get("JELLY_NOTIFY_DRYRUN") == "1":
        cmd.append("--dry-run")

    env = _env()
    for attempt in range(1, RETRIES + 1):
        r = subprocess.run(cmd, capture_output=True, text=True, env=env)
        if r.returncode == 0:
            print(f"[jelly-notify] sent: {message[:60]!r}")
            return True
        sys.stderr.write(
            f"[jelly-notify] attempt {attempt}/{RETRIES} failed: {r.stderr.strip()}\n"
        )
        if attempt < RETRIES:
            time.sleep(RETRY_DELAY)
    return False


def main():
    msg = " ".join(sys.argv[1:]).strip()
    if not msg and not sys.stdin.isatty():
        msg = sys.stdin.read().strip()
    if not msg:
        sys.stderr.write("usage: jelly-notify.py <message>\n")
        sys.exit(2)
    sys.exit(0 if send(msg) else 1)


if __name__ == "__main__":
    main()
