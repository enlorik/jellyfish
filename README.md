# Jellyfish 🪼

A personal Discord care bot built on [OpenClaw](https://openclaw.ai), running a local LLM via Ollama. Jellyfish acts as a loyal best friend who tracks water, food, protein milk, and workouts — and sends gentle reminders without being annoying.

Built for personal use. Open-sourced as a reference for building care-focused bots with local models.

---

## What it does

- **Health tracking** — automatically logs food, water, protein milk, and workouts from chat (no model tool-calling required — uses an openclaw plugin hook)
- **Reminders** — nudges about water every hour, food/protein every 3 hours, workouts every other day
- **Sunset reminders** — sends a reminder 30min, 10min, and at sunset each day (astronomically calculated for your location)
- **Emoji allowlist** — enforces a strict emoji palette on all outbound messages
- **Personality** — casual, sharp, funny, loyal; roasts problems with specific jabs; never sounds like a helpdesk

---

## Stack

| Component | What it is |
|-----------|-----------|
| [OpenClaw](https://openclaw.ai) | Local AI gateway that connects models to Discord |
| [Ollama](https://ollama.ai) | Runs the local LLM |
| Local LLM | Any Qwen3 or similar 8B model works well |
| Discord bot | Standard Discord bot token, DM-only |
| Python + astral | Calculates sunset times astronomically |
| systemd timer | Fires sunset scheduler at 08:05 each morning |

---

## Setup

### 1. Prerequisites

- OpenClaw installed (`npm install -g openclaw`)
- Ollama installed and running
- A Discord bot token (DM-only, Message Content Intent enabled)
- Python 3.11+ with `astral` (`pip install astral`)

### 2. Clone and install

```bash
git clone https://github.com/enlorik/jellyfish
cd jellyfish
./setup.sh
```

### 3. Configure

Copy the template config and fill in your details:

```bash
cp config/openclaw.template.json ~/.openclaw/openclaw.json
```

Edit `~/.openclaw/openclaw.json` and replace:
- `YOUR_BRAVE_API_KEY` — get one free at https://brave.com/search/api/
- Discord bot token (set up via openclaw secrets)
- Your Discord user ID in `commands.ownerAllowFrom`
- Your local model name in `agents.defaults.model.primary`
- Your location coordinates in `scripts/schedule-sunset-reminders.py`

### 4. Start

```bash
openclaw gateway start
```

---

## Plugins

### `plugins/health-logger`

Intercepts inbound messages in the `message_received` hook. Detects food, water, protein milk, and workout mentions using regex — no model tool-calling involved. Writes JSONL entries to `~/memory/health-log.jsonl` and `~/data/health-log.jsonl`.

This bypasses the model entirely for logging, which is the reliable approach for small local models that don't consistently call tools for side effects.

### `plugins/emoji-filter`

Enforces a strict allowlist on all outbound messages via the `message_sending` hook. Any emoji not in the allowlist is stripped before the message is sent.

---

## File layout

```
jelly/
├── config/
│   └── openclaw.template.json   # Config template (fill in secrets)
├── plugins/
│   ├── health-logger/           # Auto-logs health events from chat
│   └── emoji-filter/            # Strips disallowed emoji from replies
├── workspace/
│   ├── CARE.md                  # Reminder rules for the bot
│   ├── HEARTBEAT.md             # Heartbeat check logic
│   └── HEALTH_TRACKING.md       # Health data format docs
├── scripts/
│   ├── schedule-sunset-reminders.py
│   └── systemd/
│       ├── sunset-scheduler.service
│       └── sunset-scheduler.timer
├── setup.sh                     # Deploys everything to the right places
└── .gitignore
```

---

## Data format

Health events are stored as JSONL — one JSON object per line:

```json
{"ts":"2026-06-25T18:59:29Z","kind":"meal","items":["donut"],"notes":"I had a donut and some water","source":"chat-hook"}
{"ts":"2026-06-25T18:59:29Z","kind":"water","items":["water"],"source":"chat-hook"}
```

Load in pandas:
```python
import pandas as pd
df = pd.read_json('~/data/health-log.jsonl', lines=True)
df['ts'] = pd.to_datetime(df['ts'], utc=True).dt.tz_convert('Europe/Zagreb')
```

---

## Local dashboard

`dashboard.html` — open in a browser for a local status page showing what's connected, build checklist, and soft notes. No server needed, uses localStorage.
