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

secrets = {
    "DISCORD_BOT_TOKEN":      os.environ["DISCORD_BOT_TOKEN"],
    "OPENCLAW_GATEWAY_TOKEN": os.environ["OPENCLAW_GATEWAY_TOKEN"],
    "BRAVE_API_KEY":          os.environ.get("BRAVE_API_KEY", ""),
    "GEMINI_API_KEY":         os.environ.get("GEMINI_API_KEY", ""),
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

# Inject keys that must not appear in git
vars_ = cfg.setdefault("env", {}).setdefault("vars", {})
vars_["DEEPSEEK_API_KEY"] = os.environ.get("DEEPSEEK_API_KEY", "")
vars_["BRAVE_API_KEY"]    = os.environ.get("BRAVE_API_KEY", "")
vars_["GEMINI_API_KEY"]   = os.environ.get("GEMINI_API_KEY", "")

# Inject user-preferred name stored on the volume (written by /name command)
name_file = pathlib.Path.home() / "memory" / "user-name.txt"
if name_file.exists():
    preferred_name = name_file.read_text().strip()
    if preferred_name:
        prompt = cfg["agents"]["defaults"].get("systemPromptOverride", "")
        cfg["agents"]["defaults"]["systemPromptOverride"] = prompt.replace("Ellis", preferred_name)
        print(f"[entrypoint] name injected: {preferred_name}")

p = pathlib.Path.home() / ".openclaw" / "openclaw.json"
p.write_text(json.dumps(cfg, indent=2))
print("[entrypoint] openclaw.json written")

# Keep the persistent personality aligned with the configured preferences.
soul = pathlib.Path.home() / "SOUL.md"
personality = cfg["agents"]["defaults"]["systemPromptOverride"] + "\n"
if soul.exists() and soul.read_text() != personality:
    import shutil, datetime
    backups = pathlib.Path.home() / ".openclaw" / "personality-backups"
    backups.mkdir(exist_ok=True)
    shutil.copy2(soul, backups / ("SOUL-" + datetime.datetime.now().strftime("%Y%m%d-%H%M%S") + ".md"))
soul.write_text(personality)
print("[entrypoint] two-preference personality applied")
PYEOF

# Verify the official Discord integration instead of deleting it each boot.
python3 /app/scripts/ensure-discord.py
python3 /app/scripts/ensure-brave.py

# health-logger: local plugin — reinstall from image on every deploy
# --dangerously-force-unsafe-install: the scanner flags ANY child_process
# call (exec/execFile/spawn, etc.) regardless of whether the command is
# attacker-influenced. health-logger's two calls both run fixed, hardcoded
# script paths (enrich.py, report-send.py) with no unsanitized user input
# reaching the shell — reviewed 2026-11-24, this is the documented bypass
# for exactly that case, not a blanket "ignore security" flag.
rm -rf ~/.openclaw/extensions/health-logger 2>/dev/null || true
openclaw plugins install /app/plugins/health-logger --dangerously-force-unsafe-install 2>&1 \
    || echo "[entrypoint] health-logger install failed (non-fatal)"

export TZ=Europe/Zagreb

# Start scheduler daemon (replaces all systemd timers)
USDA_API_KEY="${USDA_API_KEY:-FTsrEmDvqthdBVQx1eBxhGIieKOhqG8w9JlilHY9}" \
    python3 /app/scripts/scheduler.py >> ~/memory/scheduler.log 2>&1 &
echo "[entrypoint] scheduler started (PID $!)"

# Read-only channel readiness check; never sends a Discord message.
python3 /app/scripts/deployment-health.py &

# openclaw gateway — foreground without systemd (container mode)
exec openclaw gateway
