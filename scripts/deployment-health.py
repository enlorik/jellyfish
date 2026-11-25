#!/usr/bin/env python3
"""Report a bounded, read-only Discord readiness check after startup."""
import json
import subprocess
import time

for attempt in range(12):
    time.sleep(5)
    result = subprocess.run(["openclaw", "channels", "status", "--channel", "discord", "--probe", "--json", "--timeout", "10000"], capture_output=True, text=True, timeout=30)
    try:
        raw = result.stdout
        data = json.loads(raw[raw.index("{"):])
    except (ValueError, TypeError):
        continue
    def summarize(value):
        if isinstance(value, dict):
            return {k: (v if isinstance(v, (bool, int, type(None))) else summarize(v)) for k, v in value.items() if k in ("channels", "channelAccounts", "discord", "running", "connected", "configured", "enabled", "probe", "ok", "status") or isinstance(v, (dict, list))}
        if isinstance(value, list):
            return [summarize(v) for v in value]
        return None
    summary = summarize(data)
    print("[deployment-health] " + json.dumps(summary, separators=(",", ":")), flush=True)
    def connected(value):
        if isinstance(value, dict):
            return value.get("connected") is True or any(connected(v) for v in value.values())
        return isinstance(value, list) and any(connected(v) for v in value)
    if connected(data):
        print("[deployment-health] Discord connected", flush=True)
        break
else:
    print("[deployment-health] Discord connection not yet confirmed", flush=True)
