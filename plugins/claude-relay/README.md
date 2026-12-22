# Claude Relay

A tiny OpenClaw plugin that lets you type `/claude <task>` in your Discord DM and get the answer back from a local Claude session — the transport end of a multi-session setup where one bot manages several Claude workers without the chat model in your DM ever seeing the handoff.

## How it works

```
DM: "/claude summarize this"  →  inbound_claim hook
        ↓
bus channel #claude-relay:  "→ worker: summarize this"
        ↓
your local Claude router picks it up, does the work
        ↓
bus channel:  "← result: <answer>"
        ↓
message_received hook forwards it to your DM as an embed
```

Two channels, two prefixes, no ambiguity about which message is a request and which is a result.

## Technical decisions

**Management lives in the worker, transport stays dumb.** The plugin does not decide what the task needs; it posts the request, lets the local router pick the right Claude session, and forwards whatever comes back. That keeps the bot free to fan out across sessions, queue tasks and switch panes without changing the DM side.

**Plain-text trigger, not a slash command.** Discord's registered commands add an interaction header and UI; a plain `/claude ` prefix keeps the flow identical to typing to the bot, and the agent turn is suppressed with `handled: true` — the same pattern the health-logger uses.

**Prefix markers do the routing.** `→ worker:` and `← result:` stay in the bus channel. The bot only forwards messages starting with `← result:`, so ordinary chatter in that channel never leaks back into the DM. No model is involved in deciding what to forward.

**Channel IDs are cached on the volume.** `~/memory/claude-relay-channels.json` survives redeploys; if it's missing the plugin searches the guild by channel name and recreates the channel only if absent.

**Every Discord call has an 8-second timeout.** `message_received` hooks have no default timeout in the OpenClaw hook runner, so one stalled request would block all inbound processing. `AbortSignal.timeout(8000)` turns a hang into a logged warning.

**Owner-only trigger.** Only the configured owner's DM can post to the bus; everything else is ignored before any network call.

## Install

Drop this folder into your OpenClaw `plugins/` directory and enable it, or copy `plugins/claude-relay/` from the Jellyfish repo.

Configure `GUILD_ID`, `OWNER_ID` and the bus channel name at the top of `index.js` (or wire them to your own config). The bot needs permission to read/send messages in the bus channel and to DM the owner.
