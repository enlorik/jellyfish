#!/usr/bin/env bash
# Jellyfish setup — deploys plugins, workspace docs, and scripts to where openclaw expects them.
# Run once after cloning, re-run to update after changes.

set -e

OPENCLAW_DIR="$HOME/.openclaw"
WORKSPACE_DIR="$OPENCLAW_DIR/workspace"
SCRIPTS_DIR="$HOME/scripts"
SYSTEMD_DIR="$HOME/.config/systemd/user"

REPO_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

echo "==> Creating directories..."
mkdir -p "$WORKSPACE_DIR" "$SCRIPTS_DIR" "$SYSTEMD_DIR"

echo "==> Installing plugins..."
openclaw plugins install "$REPO_DIR/plugins/health-logger"
openclaw plugins install "$REPO_DIR/plugins/emoji-filter"

echo "==> Copying workspace docs..."
cp "$REPO_DIR/workspace/CARE.md"           "$WORKSPACE_DIR/CARE.md"
cp "$REPO_DIR/workspace/HEALTH_TRACKING.md" "$WORKSPACE_DIR/HEALTH_TRACKING.md"
cp "$REPO_DIR/workspace/HEARTBEAT.md"      "$HOME/HEARTBEAT.md"
[ -f "$REPO_DIR/workspace/LAUNDRY.md" ] && cp "$REPO_DIR/workspace/LAUNDRY.md" "$WORKSPACE_DIR/LAUNDRY.md"

echo "==> Copying scripts..."
cp "$REPO_DIR/scripts/schedule-sunset-reminders.py" "$SCRIPTS_DIR/schedule-sunset-reminders.py"

echo "==> Installing systemd timer..."
cp "$REPO_DIR/scripts/systemd/sunset-scheduler.service" "$SYSTEMD_DIR/"
cp "$REPO_DIR/scripts/systemd/sunset-scheduler.timer"   "$SYSTEMD_DIR/"
systemctl --user daemon-reload
systemctl --user enable --now sunset-scheduler.timer

echo ""
echo "==> Done. Next steps:"
echo "    1. Copy config/openclaw.template.json to ~/.openclaw/openclaw.json"
echo "    2. Fill in your Discord bot token and other secrets"
echo "    3. Install your local model: ollama pull <your-model>"
echo "    4. Start the gateway: openclaw gateway start"
