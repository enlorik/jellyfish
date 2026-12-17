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
    install = subprocess.run(["openclaw", "plugins", "install", "npm:@openclaw/discord@" + VERSION, "--pin", "--force"])
    if install.returncode != 0:
        raise SystemExit(
            "Discord plugin install failed (exit " + str(install.returncode) + "). "
            "If the output above says the config is invalid, run 'openclaw doctor --fix' "
            "and 'openclaw config validate' against ~/.openclaw/openclaw.json, then retry."
        )
if not ready():
    raise SystemExit("Discord plugin did not pass the version, trust and load checks")
print("[entrypoint] Discord integration verified (" + VERSION + ")", flush=True)
