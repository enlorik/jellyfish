import { definePluginEntry } from "openclaw/plugin-sdk/plugin-entry";
import { readFileSync, writeFileSync, existsSync, mkdirSync } from "fs";
import { dirname } from "path";

const SECRETS_FILE  = "/home/lumine/.openclaw/secrets.json";
// On the volume (persists across restarts/redeploys) — /home/lumine/jelly/config
// resolves to /app, which is rebuilt fresh on every deploy and wipes this cache,
// forcing the slow discordRequest() path again on every restart.
const CACHE_FILE    = "/home/lumine/memory/claude-relay-channels.json";
const GUILD_ID      = "1046792408530169876";
const RELAY_CHANNEL_NAME = "claude-relay";
const OWNER_ID      = "798103829844328498";
const UA            = "DiscordBot (https://github.com/enlorik/jellyfish, 1.0)";
const DISCORD_API   = "https://discord.com/api/v10";

// Prefix markers — deterministic routing, no LLM involved, same philosophy as
// health-logger's regex-driven todo/shopping parsing. These stay in the
// backend bus channel only (#claude-relay) — never shown to Ana directly.
const OUT_PREFIX    = "→ worker:";  // posted when Ana sends /claude, for the local router to pick up
const RESULT_PREFIX = "← result:";  // posted by the local router, forwarded into Ana's DM as a plain embed

const TRIGGER = "/claude ";          // plain-text prefix, NOT a registered slash command —
                                      // avoids Discord's "X used /command" interaction UI
const REPLY_COLOR = 0xE89BBC;        // soft pink, matches Ana's Pastel Sugar cursor color

function botToken() {
  try { return JSON.parse(readFileSync(SECRETS_FILE, "utf8")).DISCORD_BOT_TOKEN; }
  catch { return null; }
}

function loadCache() {
  try { return JSON.parse(readFileSync(CACHE_FILE, "utf8")); }
  catch { return {}; }
}

function saveCache(c) {
  try {
    mkdirSync(dirname(CACHE_FILE), { recursive: true });
    writeFileSync(CACHE_FILE, JSON.stringify(c));
  } catch {}
}

async function discordRequest(method, path, payload) {
  const token = botToken();
  if (!token) return null;
  try {
    const res = await fetch(`${DISCORD_API}${path}`, {
      method,
      headers: {
        Authorization: `Bot ${token}`,
        "Content-Type": "application/json",
        "User-Agent": UA,
      },
      body: payload ? JSON.stringify(payload) : undefined,
      // Without this, a stalled Discord API call hangs forever — and since
      // message_received has no default hook timeout in openclaw's hook
      // runner, that permanently jams ALL inbound message processing, not
      // just this handler.
      signal: AbortSignal.timeout(8000),
    });
    if (!res.ok) {
      console.warn("[claude-relay] Discord API", method, path, "HTTP", res.status);
      return null;
    }
    return await res.json();
  } catch (e) {
    console.warn("[claude-relay] Discord API", method, path, e.message);
    return null;
  }
}

async function getOrCreateRelayChannel() {
  const cache = loadCache();
  if (cache.relayChannelId) return cache.relayChannelId;

  // look for an existing channel with this name first (survives cache loss)
  const existing = await discordRequest("GET", `/guilds/${GUILD_ID}/channels`);
  const found = existing?.find?.(c => c.name === RELAY_CHANNEL_NAME);
  if (found) {
    cache.relayChannelId = found.id;
    saveCache(cache);
    return found.id;
  }

  const created = await discordRequest("POST", `/guilds/${GUILD_ID}/channels`, {
    name: RELAY_CHANNEL_NAME,
    type: 0, // GUILD_TEXT
    topic: "Bus channel: jellyfish <-> local Claude router. Not for casual reading.",
  });
  if (!created?.id) return null;
  cache.relayChannelId = created.id;
  saveCache(cache);
  return created.id;
}

async function getOwnerDmChannel() {
  const cache = loadCache();
  if (cache.ownerDmChannelId) return cache.ownerDmChannelId;

  const dm = await discordRequest("POST", `/users/@me/channels`, { recipient_id: OWNER_ID });
  if (!dm?.id) return null;
  cache.ownerDmChannelId = dm.id;
  saveCache(cache);
  return dm.id;
}

export default definePluginEntry({
  id: "claude-relay",
  name: "Claude Relay",
  description: "Relays /claude messages to a local Claude router session via Discord, forwards results back",
  register(api) {
    console.log("[claude-relay] register(api) called — wiring hooks now");
    // Plain-text trigger instead of a registered slash command — Ana still
    // types "/claude <message>" exactly as before, but since it's not a real
    // Discord interaction, there's no "Ana used /claude" header, and the
    // normal jellyfish agent turn is suppressed via `handled: true` below
    // (same mechanism health-logger uses for its reaction-ack handler).
    api.on("inbound_claim", async (event) => {
      console.log("[claude-relay] inbound_claim fired:", JSON.stringify(event?.content || ""));
      const content = event?.content || "";
      if (!content.startsWith(TRIGGER)) return;
      if (!event.senderId?.includes(OWNER_ID)) return;

      const text = content.slice(TRIGGER.length).trim();
      if (!text) return { handled: true, reply: { text: "usage: /claude <what you want done>" } };

      const channelId = await getOrCreateRelayChannel();
      if (!channelId) return { handled: true, reply: { text: "couldn't reach the relay channel — check Discord bot perms." } };

      const posted = await discordRequest("POST", `/channels/${channelId}/messages`, {
        content: `${OUT_PREFIX} ${text}`,
      });
      if (!posted) return { handled: true, reply: { text: "couldn't send that to the relay channel, try again?" } };

      return { handled: true, reply: { text: "sent to the router. it'll reply here once it's handled." } };
    });

    // forward router results (posted to the relay channel by the local poller)
    // back into Ana's DM as a plain embed — no prefix, no echo of what she
    // sent, just the reply itself. Ignore anything else in that channel,
    // including the echo of her own /claude posts (OUT_PREFIX).
    api.on("message_received", async (event, ctx) => {
      console.log("[claude-relay] message_received:", JSON.stringify(event?.content || ""), "channel:", ctx?.channelId);
      const channelId = await getOrCreateRelayChannel();
      if (!channelId || ctx?.channelId !== channelId) return;

      const content = event?.content || "";
      if (!content.startsWith(RESULT_PREFIX)) return;

      const dmChannelId = await getOwnerDmChannel();
      if (!dmChannelId) return;

      const body = content.slice(RESULT_PREFIX.length).trim();
      await discordRequest("POST", `/channels/${dmChannelId}/messages`, {
        embeds: [{ description: body, color: REPLY_COLOR }],
      });
    });
  },
});
