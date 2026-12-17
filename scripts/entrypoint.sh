#!/bin/bash
set -e
umask 077

# ~/jelly -> /app so all Path.home()/"jelly"/... script paths resolve correctly
ln -sfn /app ~/jelly 2>/dev/null || true

# Persistent directories (on Railway volume mounted at /home/lumine)
mkdir -p ~/memory ~/data ~/.openclaw
chmod 700 ~/.openclaw 2>/dev/null || true

# Write secrets.json from Railway environment variables (overwritten on every boot)
python3 - << 'PYEOF'
import json, os, pathlib

required = ["DISCORD_BOT_TOKEN", "OPENCLAW_GATEWAY_TOKEN"]
for key in required:
    if not os.environ.get(key):
        raise RuntimeError(f"Required env var {key} is not set")

# Fall back to the persistent token file on the volume so a GitHub token
# survives restarts even when no Railway env var is configured.
gh_file = pathlib.Path.home() / ".openclaw" / "github-token"
gh_token = os.environ.get("GITHUB_TOKEN", "") or (gh_file.read_text().strip() if gh_file.exists() else "")

secrets = {
    "DISCORD_BOT_TOKEN":      os.environ["DISCORD_BOT_TOKEN"],
    "OPENCLAW_GATEWAY_TOKEN": os.environ["OPENCLAW_GATEWAY_TOKEN"],
    "BRAVE_API_KEY":          os.environ.get("BRAVE_API_KEY", ""),
    "GEMINI_API_KEY":         os.environ.get("GEMINI_API_KEY", ""),
    "GITHUB_TOKEN":           gh_token,
}
p = pathlib.Path.home() / ".openclaw" / "secrets.json"
p.parent.chmod(0o700)
p.write_text(json.dumps(secrets, indent=2))
p.chmod(0o600)
print("[entrypoint] secrets.json written")
PYEOF

# Write Telegram bot token to its own plain file (channels.telegram.tokenFile
# needs a regular file containing just the raw token, not a JSON store).
# Optional: telegram channel simply won't start if this var isn't set yet.
python3 - << 'PYEOF'
import os, pathlib

token = os.environ.get("TELEGRAM_BOT_TOKEN", "")
p = pathlib.Path.home() / ".openclaw" / "telegram-bot-token"
if token:
    p.write_text(token)
    p.chmod(0o600)
    print("[entrypoint] telegram-bot-token written")
else:
    print("[entrypoint] TELEGRAM_BOT_TOKEN not set, skipping telegram token file")
PYEOF

# Write openclaw.json from Railway template, injecting API keys from env
python3 - << 'PYEOF'
import json, os, pathlib

cfg = json.loads(pathlib.Path("/app/config/openclaw.railway.json").read_text())

# Sanitize legacy keys that the volume script (install_memory_continuity.py)
# re-adds to the config on every boot. OpenClaw 2026.12.13 rejects both.
defaults = cfg.get("agents", {}).get("defaults", {})

if "memorySearch" in defaults:
    legacy_search = defaults.pop("memorySearch")
    search = cfg.setdefault("memory", {}).setdefault("search", {})
    if isinstance(legacy_search, dict):
        for k, v in legacy_search.items():
            search.setdefault(k, v)
    print("[entrypoint] migrated agents.defaults.memorySearch -> memory.search")

if "systemPromptOverride" in defaults:
    legacy_prompt = defaults.pop("systemPromptOverride")
    text = legacy_prompt.strip() if isinstance(legacy_prompt, str) else ""
    soul_path = pathlib.Path.home() / "SOUL.md"
    if not text:
        print("[entrypoint] dropped empty agents.defaults.systemPromptOverride")
    elif not soul_path.exists():
        print("[entrypoint] WARNING: dropped agents.defaults.systemPromptOverride; SOUL.md not found, not migrated")
    else:
        soul_text = soul_path.read_text()
        if text.splitlines()[0] in soul_text:
            print("[entrypoint] dropped agents.defaults.systemPromptOverride (already in SOUL.md)")
        else:
            soul_path.write_text(
                soul_text.rstrip("\n")
                + "\n\n## Retired systemPromptOverride (migrated at boot)\n\n"
                + text + "\n"
            )
            print("[entrypoint] migrated agents.defaults.systemPromptOverride -> SOUL.md")

# Inject keys that must not appear in git
vars_ = cfg.setdefault("env", {}).setdefault("vars", {})
vars_["DEEPSEEK_API_KEY"] = os.environ.get("DEEPSEEK_API_KEY", "")
vars_["BRAVE_API_KEY"]    = os.environ.get("BRAVE_API_KEY", "")
vars_["GEMINI_API_KEY"]   = os.environ.get("GEMINI_API_KEY", "")

# Inject user-preferred name stored on the volume (written by /name command).
# The personality now lives in SOUL.md (workspace bootstrap file); the retired
# systemPromptOverride config key is no longer accepted by OpenClaw 2026.12.13.
name_file = pathlib.Path.home() / "memory" / "user-name.txt"
soul = pathlib.Path.home() / "SOUL.md"
if name_file.exists() and soul.exists():
    preferred_name = name_file.read_text().strip()
    if preferred_name and "Ellis" in soul.read_text():
        soul.write_text(soul.read_text().replace("Ellis", preferred_name))
        print(f"[entrypoint] name injected: {preferred_name}")

p = pathlib.Path.home() / ".openclaw" / "openclaw.json"
p.write_text(json.dumps(cfg, indent=2))
print("[entrypoint] openclaw.json written")
print("[entrypoint] SOUL.md kept as persistent personality")
PYEOF

# Migrate legacy config keys (memorySearch -> memory.search, Skill Workshop
# plugin policy, llm-task permissions, ...) before any other openclaw command
# runs. Plugin installs below refuse to run against a config that is invalid.
echo "[entrypoint] running openclaw doctor --fix"
if openclaw doctor --fix --non-interactive; then
    echo "[entrypoint] openclaw doctor --fix completed"
else
    echo "[entrypoint] WARNING: openclaw doctor --fix exited non-zero (status $?); validating config anyway" >&2
fi

# Doctor's exit code alone is not authoritative; the validator decides. Warnings
# exit 0 and let the container start, invalid config stops it with a clear error.
if openclaw config validate; then
    echo "[entrypoint] openclaw config validate: OK"
else
    echo "[entrypoint] ERROR: openclaw config is still invalid after doctor --fix; refusing to start" >&2
    exit 1
fi

# Verify the official Discord integration instead of deleting it each boot.
python3 /app/scripts/ensure-discord.py
python3 /app/scripts/ensure-brave.py
python3 /app/scripts/ensure-deepseek.py

# health-logger: local plugin — reinstall from image on every deploy
# --dangerously-force-unsafe-install: the scanner flags ANY child_process
# call (exec/execFile/spawn, etc.) regardless of whether the command is
# attacker-influenced. health-logger's two calls both run fixed, hardcoded
# script paths (enrich.py, report-send.py) with no unsanitized user input
# reaching the shell — reviewed 2026-11-24, this is the documented bypass
# for exactly that case, not a blanket "ignore security" flag.
rm -rf ~/.openclaw/extensions/health-logger 2>/dev/null || true
openclaw plugins install /app/plugins/health-logger --force --accept-capabilities 2>&1 \
    || echo "[entrypoint] health-logger install failed (non-fatal)"

export TZ=Europe/Zagreb

# Start scheduler daemon (replaces all systemd timers)
USDA_API_KEY="${USDA_API_KEY:-FTsrEmDvqthdBVQx1eBxhGIieKOhqG8w9JlilHY9}" \
    python3 /app/scripts/scheduler.py >> ~/memory/scheduler.log 2>&1 &
echo "[entrypoint] scheduler started (PID $!)"

# Read-only channel readiness check; never sends a Discord message.
python3 /app/scripts/deployment-health.py &

# openclaw gateway — foreground without systemd (container mode)
exec openclaw gateway run
