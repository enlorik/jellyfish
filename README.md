# Jellyfish 🪼

A personal Discord companion built on [OpenClaw](https://openclaw.ai) — part care-tracking bot, part loyal best friend. She lives in one Discord DM, keeps quiet track of water, food and workouts, nudges you like a friend would, and never sounds like a help desk.

Built for one person's daily life; open-sourced as a reference for small, local, care-focused agents.

---

## What it does

- **Care tracking** — logs food, water, protein milk and workouts straight from chat, no model tool-calling needed
- **Food from photos** — a Gemini Vision pass reads the picture, estimates items and portions, and logs them via a hidden tag that's stripped before the reply is shown
- **Gentle reminders** — water about hourly, food/protein every ~3 hours, workouts every other day, shopping and laundry on their own schedules
- **Sunset reminders** — 30 min, 10 min and at sunset, calculated from your own coordinates
- **A consistent voice** — emoji allowlist enforced on every outbound message, short casual replies, no help-desk phrasing
- **Claude session relay** — `/claude <task>` hands work to a local Claude worker and routes results back into the DM, so one bot can manage several Claude sessions without the chat model ever seeing the handoff (see [`plugins/claude-relay`](plugins/claude-relay/README.md))
- **Character / lore books** — Discord messages, screenshots and linked Reddit posts (Genshin leaks, renders, lore) become paged, button-driven books rendered as Discord components
- **Recipe cards** — button-tabbed cards (recipe · groceries · map/places) built from `memory/recipe-cards.json`, with tab switching handled by an interactive component handler

---

## Stack

| Piece | Role |
|---|---|
| [OpenClaw](https://openclaw.ai) | Gateway that connects models, plugins and Discord |
| Ollama + local model | Runs the chat model locally (any Qwen3-class 8B works well) |
| Discord bot | DM-only, Message Content intent |
| Python 3.11 + `astral` | Sunrise/sunset maths and scheduled reminders |
| systemd timers | Fire the daily sunset and care schedules |
| Node 24 | Plugins (health-logger, emoji-filter, claude-relay, brave-digest) |

---

## Technical decisions

These are the choices that shaped the repo, and why they're the way they are.

**Hooks before tool-calling.** Logging food and water doesn't ask the model to call a tool — `plugins/health-logger` pattern-matches inbound messages in the `message_received` hook. Small local models forget tool calls exactly when it matters, and a missed log is silent data loss; regex is boring and reliable.

**Session management stays out of the chat model.** The relay is a thin transport: `/claude ` in, `→ worker:` / `← result:` on a dedicated bus channel, with the LLM kept out of the routing loop so one bot can fan work out to several local Claude sessions and bring each result back as an embed. Plain text instead of a registered slash command avoids Discord's "X used /command" header and lets the normal agent turn be suppressed cleanly.

**Photos are read by a vision pass, not guessed by the chat model.** Gemini Vision turns the image into a plain description; the food logger parses a hidden `<<FOODLOG>>` tag with items, amounts and units, logs it, then strips the tag so she never sees it. If no food is visible the tag is simply absent.

**Allowlists over filters.** The emoji filter strips anything outside a fixed palette rather than trying to clean up known-bad output. Outbound text is easier to guarantee by construction than by correction.

**Append-only JSONL for health data.** One JSON object per line in `~/data/health-log.jsonl` — crash-safe, readable with `tail`, and trivially loadable in pandas. No database for what is a personal log.

**Everything network has a timeout.** Discord calls in hooks carry an 8-second `AbortSignal.timeout`; without it one stalled request can jam all inbound message handling, since the hook runner has no default timeout.

**Caches live on the volume, code stays disposable.** The relay caches channel IDs under `~/memory/` rather than the app directory, because deploys rebuild the app directory and would otherwise force slow channel lookups on every restart.

**Secrets stay out of git.** Tokens and API keys are read from `~/.openclaw/secrets.json` or the config template at runtime; nothing sensitive is committed.

---

## Setup

### Prerequisites
- OpenClaw installed (`npm install -g openclaw`)
- Ollama running with a local model
- A Discord bot token (DM-only, Message Content intent on)
- Python 3.11+ with `astral` (`pip install astral`)

### Install
```bash
git clone https://github.com/enlorik/jellyfish
cd jellyfish
./setup.sh
```

### Configure
```bash
cp config/openclaw.template.json ~/.openclaw/openclaw.json
```
Then fill in your own values: Brave API key, Discord bot token (via `openclaw secrets`), your Discord user ID in `commands.ownerAllowFrom`, your model name, and your coordinates in `scripts/schedule-sunset-reminders.py` and `scripts/scheduler.py`.

### Run
```bash
openclaw gateway start
```

---

## Plugins

| Plugin | Hook | What it does |
|---|---|---|
| `health-logger` | `message_received` | Regex-detects food/water/workout mentions and appends JSONL entries |
| `emoji-filter` | `message_sending` | Strips any emoji outside the allowed palette |
| `claude-relay` | `inbound_claim`, `message_received` | `/claude` → bus channel → local Claude worker → reply embed in DM |
| `health-logger` / lore books | buttons + message hooks | Builds paged character/lore books from messages, media and Reddit links |
| `brave-digest` | — | Formats search-grounded replies into a tidy digest |

---

## File layout

```
jelly/
├── config/                  openclaw.railway.json, template, thread map
├── plugins/
│   ├── health-logger/       auto-logging + character/lore book
│   ├── emoji-filter/        outbound emoji allowlist
│   ├── claude-relay/        /claude task relay to a local worker
│   └── brave-digest/        search summary formatter
├── scripts/
│   ├── scheduler.py         care/sunset scheduling (astral)
│   ├── ensure-*.py          per-service bootstrap
│   ├── nutrition/           USDA lookups and weekly report
│   └── systemd/             timers and units
├── workspace/               behaviour docs (CARE, HEARTBEAT, HEALTH_TRACKING)
├── dashboard.html           local status page (no server)
└── setup.sh                 deploy helper
```

---

## Data format

Health events are JSONL, one object per line:

```json
{"ts":"2026-06-25T18:59:29Z","kind":"meal","items":["donut"],"notes":"I had a donut and some water","source":"chat-hook"}
{"ts":"2026-06-25T18:59:29Z","kind":"water","items":["water"],"source":"chat-hook"}
```

```python
import pandas as pd
df = pd.read_json('~/data/health-log.jsonl', lines=True)
df['ts'] = pd.to_datetime(df['ts'], utc=True)
```

---

## Local dashboard

`dashboard.html` opens in any browser: connection status, build checklist, soft notes. No server, state in localStorage.
