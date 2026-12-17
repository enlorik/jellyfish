#!/usr/bin/env python3
"""Ensure the Discord integration matches the pinned OpenClaw runtime."""
import json
import subprocess

VERSION = "2026.12.13"

def ready():
    result = subprocess.run(["openclaw", "plugins", "inspect", "discord", "--json"], capture_output=True, text=True)
    try:
        info = json.loads(result.stdout)
        plugin = info.get("plugin", {})
        return result.returncode == 0 and plugin.get("version") == VERSION and plugin.get("trustedOfficialInstall") is True and plugin.get("status") == "loaded" and plugin.get("enabled") is True
    except (ValueError, TypeError):
        return False

if not ready():
    subprocess.run(["openclaw", "plugins", "install", "npm:@openclaw/discord@" + VERSION, "--pin", "--force"], check=True)
if not ready():
    raise SystemExit("Discord plugin did not pass the version, trust and load checks")
print("[entrypoint] Discord integration verified (" + VERSION + ")", flush=True)
