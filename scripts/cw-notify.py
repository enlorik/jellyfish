#!/usr/bin/env python3
"""
cw-notify.py — post a cw pipeline status update to the repo's Discord thread.

Literal send only, same pattern as jelly-notify.py: goes straight through
`openclaw message ...`, never through the AI model, so it can't be riffed on.

One persistent thread per repo under the #github channel. First call for a
repo creates the thread and remembers its id in THREAD_MAP; later calls for
the same repo reuse it.

Usage:
    cw-notify.py <repo> "<message text>"
    echo "message" | cw-notify.py <repo>

Env:
    CW_NOTIFY_DRYRUN=1   print the payload and skip sending (for testing)

Exit: 0 on success, 1 on send/create failure, 2 on bad usage.
"""

import fcntl
import json
import os
import subprocess
import sys
import time
import urllib.error
import urllib.request

DISCORD_CHANNEL   = "discord"
PARENT_CHANNEL_ID = "1509092185419681852"   # #github
RETRIES     = 3
RETRY_DELAY = 5

THREAD_MAP  = "/home/lumine/jelly/config/cw-notify-threads.json"
LOCK_FILE   = "/home/lumine/jelly/config/.cw-notify-threads.lock"
SECRETS_FILE = "/home/lumine/.openclaw/secrets.json"

FNM_BIN  = "/home/lumine/.local/share/fnm/aliases/default/bin"
OPENCLAW = os.path.join(FNM_BIN, "openclaw")
GATEWAY  = "http://127.0.0.1:18789"
DISCORD_API = "https://discord.com/api/v10"


def _env() -> dict:
    env = dict(os.environ)
    env["PATH"] = FNM_BIN + os.pathsep + env.get("PATH", "/usr/local/bin:/usr/bin:/bin")
    env.setdefault("HOME", "/home/lumine")
    return env


def _gateway_up() -> bool:
    """True if the local openclaw gateway is reachable."""
    try:
        urllib.request.urlopen(GATEWAY, timeout=2)
        return True
    except Exception:
        return False


def _bot_token() -> str | None:
    try:
        return json.loads(open(SECRETS_FILE).read()).get("DISCORD_BOT_TOKEN")
    except Exception:
        return None


def _discord_request(method: str, path: str, payload: dict | None = None):
    token = _bot_token()
    if not token:
        return None
    data = json.dumps(payload).encode() if payload else None
    req = urllib.request.Request(
        f"{DISCORD_API}{path}",
        data=data,
        headers={"Authorization": f"Bot {token}", "Content-Type": "application/json"},
        method=method,
    )
    try:
        with urllib.request.urlopen(req, timeout=10) as r:
            return json.loads(r.read())
    except urllib.error.HTTPError as e:
        sys.stderr.write(f"[cw-notify] Discord API {method} {path}: HTTP {e.code}\n")
        return None
    except Exception as e:
        sys.stderr.write(f"[cw-notify] Discord API {method} {path}: {e}\n")
        return None


def _create_thread_direct(repo: str) -> str | None:
    data = _discord_request("POST", f"/channels/{PARENT_CHANNEL_ID}/threads", {
        "name": repo,
        "type": 11,  # PUBLIC_THREAD
        "message": {"content": f"cw pipeline notifications for enlorik/{repo} will land here."},
        "auto_archive_duration": 10080,
    })
    return data.get("id") if data else None


def _send_direct(thread_id: str, message: str) -> bool:
    for chunk in _chunks(message):
        data = _discord_request("POST", f"/channels/{thread_id}/messages", {"content": chunk})
        if data is None:
            return False
    return True


def _run(cmd: list) -> subprocess.CompletedProcess:
    return subprocess.run(cmd, capture_output=True, text=True, env=_env())


def _dry_run() -> bool:
    return os.environ.get("CW_NOTIFY_DRYRUN") == "1"


def _load_map() -> dict:
    try:
        with open(THREAD_MAP) as f:
            return json.load(f)
    except (FileNotFoundError, json.JSONDecodeError):
        return {}


def _save_map(m: dict) -> None:
    os.makedirs(os.path.dirname(THREAD_MAP), exist_ok=True)
    tmp = THREAD_MAP + ".tmp"
    with open(tmp, "w") as f:
        json.dump(m, f, indent=2)
    os.replace(tmp, THREAD_MAP)


def get_or_create_thread(repo: str) -> str | None:
    """Returns the Discord thread channel id for repo, creating it if needed."""
    os.makedirs(os.path.dirname(LOCK_FILE), exist_ok=True)
    with open(LOCK_FILE, "w") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        try:
            m = _load_map()
            if repo in m:
                return m[repo]

            exe = OPENCLAW if os.path.exists(OPENCLAW) else "openclaw"
            cmd = [
                exe, "message", "thread", "create",
                "--channel", DISCORD_CHANNEL,
                "--target", f"channel:{PARENT_CHANNEL_ID}",
                "--thread-name", repo,
                "--message", f"cw pipeline notifications for enlorik/{repo} will land here.",
                "--json",
            ]
            if _dry_run():
                cmd.append("--dry-run")
                print(f"[cw-notify] DRY RUN thread create: {' '.join(cmd)}")
                return "DRYRUN-THREAD-ID"

            r = _run(cmd)
            if r.returncode != 0:
                sys.stderr.write(f"[cw-notify] thread create failed: {r.stderr.strip()}\n")
                return None
            try:
                data = json.loads(r.stdout)
                thread_id = data["payload"]["thread"]["id"]
            except (json.JSONDecodeError, KeyError) as e:
                sys.stderr.write(f"[cw-notify] could not parse thread id: {e}\n{r.stdout}\n")
                return None

            m[repo] = thread_id
            _save_map(m)
            return thread_id
        finally:
            fcntl.flock(lock, fcntl.LOCK_UN)


DISCORD_MAX = 1900  # leave headroom under Discord's 2000-char limit


def _chunks(text: str) -> list[str]:
    """Split text into ≤DISCORD_MAX-char chunks, preferring newline boundaries."""
    if len(text) <= DISCORD_MAX:
        return [text]
    parts = []
    while text:
        if len(text) <= DISCORD_MAX:
            parts.append(text)
            break
        cut = text.rfind("\n", 0, DISCORD_MAX)
        if cut <= 0:
            cut = DISCORD_MAX
        parts.append(text[:cut].rstrip())
        text = text[cut:].lstrip("\n")
    return parts


def send(repo: str, message: str) -> bool:
    if _dry_run():
        print(f"[cw-notify] DRY RUN: repo={repo} message={message[:80]!r}")
        return True

    # Direct Discord API path — used when Railway runs the gateway (local gateway is down)
    if not _gateway_up():
        sys.stderr.write("[cw-notify] local gateway not available — using Discord API directly\n")
        os.makedirs(os.path.dirname(THREAD_MAP), exist_ok=True)
        with open(LOCK_FILE, "w") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            try:
                m = _load_map()
                if repo not in m:
                    tid = _create_thread_direct(repo)
                    if not tid:
                        sys.stderr.write(f"[cw-notify] could not create thread for {repo}\n")
                        return False
                    m[repo] = tid
                    _save_map(m)
                thread_id = m[repo]
            finally:
                fcntl.flock(lock, fcntl.LOCK_UN)
        return _send_direct(thread_id, message)

    # Gateway path — local openclaw is running
    thread_id = get_or_create_thread(repo)
    if thread_id is None:
        return False

    exe = OPENCLAW if os.path.exists(OPENCLAW) else "openclaw"

    for chunk in _chunks(message):
        cmd = [
            exe, "message", "send",
            "--channel", DISCORD_CHANNEL,
            "--target", f"channel:{thread_id}",
            "--message", chunk,
        ]
        env = _env()
        for attempt in range(1, RETRIES + 1):
            r = subprocess.run(cmd, capture_output=True, text=True, env=env)
            if r.returncode == 0:
                print(f"[cw-notify] sent to {repo} thread: {chunk[:60]!r}")
                break
            sys.stderr.write(
                f"[cw-notify] attempt {attempt}/{RETRIES} failed: {r.stderr.strip()}\n"
            )
            if attempt < RETRIES:
                time.sleep(RETRY_DELAY)
        else:
            return False

    return True


def main():
    if len(sys.argv) < 2:
        sys.stderr.write("usage: cw-notify.py <repo> \"<message>\"\n")
        sys.exit(2)
    repo = sys.argv[1]
    msg = " ".join(sys.argv[2:]).strip()
    if not msg and not sys.stdin.isatty():
        msg = sys.stdin.read().strip()
    if not msg:
        sys.stderr.write("usage: cw-notify.py <repo> \"<message>\"\n")
        sys.exit(2)
    sys.exit(0 if send(repo, msg) else 1)


if __name__ == "__main__":
    main()
