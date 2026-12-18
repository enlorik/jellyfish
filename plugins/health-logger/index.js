import { registerCharacterBook } from "./character-book.js";
import { stripStaleListSuffix } from "./reply-replay-guard.js";
import { definePluginEntry } from "openclaw/plugin-sdk/plugin-entry";
import { readFile, writeFile, appendFile } from "fs/promises";
import { execFile } from "child_process";
import { promisify } from "util";
import { createRequire } from "node:module";
import { globSync, readFileSync } from "node:fs";

// execFile instead of exec — no shell, no injection surface
const execFileAsync = promisify(execFile);

const ENRICH_PY     = "/app/scripts/nutrition/enrich.py";
const OLLAMA_URL    = "http://localhost:11434/api/generate";
const EXTRACT_MODEL = "huihui_ai/qwen3-abliterated:4b";
const NOTIFY_QUEUE  = "/home/lumine/memory/notify-queue.json";
const SECRETS_FILE  = "/home/lumine/.openclaw/secrets.json";
const DISCORD_IMAGE_RE = /https:\/\/(?:cdn|media)\.discordapp\.(?:com|net)\/[^\s]+\.(?:png|jpg|jpeg|webp|gif)(?:\?[^\s]*)?/i;

async function queueNotify(msg) {
  try {
    let q = [];
    try { q = JSON.parse(await readFile(NOTIFY_QUEUE, "utf8")); } catch {}
    q.push(msg);
    await writeFile(NOTIFY_QUEUE, JSON.stringify(q));
  } catch {}
}

const MEAL_PROMPT = (text) =>
  `Did this person just eat or drink food (not water)? Answer ONLY with JSON.\n` +
  `If yes: {"food":true,"items":[{"name":"...","amount":"...","unit":"..."}]}\n` +
  `If no:  {"food":false}\n\n` +
  `Rules:\n- Only actual consumption counts. "I want X" or "I should eat X" = false.\n` +
  `- Dreams, nightmares, hypotheticals = false.\n` +
  `- Water-only messages = false (handled separately).\n` +
  `- Protein milk = false (handled separately).\n` +
  `- If amount/unit unknown, use empty string.\n\n` +
  `Message: "${text.slice(0, 300).replace(/"/g, "'")}"`;

const LLM_ERROR = Symbol("llm-error");

async function llmMealCheckOllama(text) {
  try {
    const res = await fetch(OLLAMA_URL, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        model: EXTRACT_MODEL,
        prompt: MEAL_PROMPT(text),
        stream: false,
        format: "json",
        options: { temperature: 0, num_predict: 200, num_ctx: 1024 },
      }),
      signal: AbortSignal.timeout(10000),
    });
    if (!res.ok) return LLM_ERROR;
    const { response } = await res.json();
    const parsed = JSON.parse(response);
    return parsed?.food === true ? parsed : null;
  } catch {
    return LLM_ERROR;
  }
}

async function llmMealCheckGemini(text) {
  try {
    let apiKey = process.env.GEMINI_API_KEY || "";
    if (!apiKey) {
      const { readFile } = await import("fs/promises");
      try {
        const s = JSON.parse(await readFile(SECRETS_FILE, "utf8"));
        apiKey = s.GEMINI_API_KEY || "";
      } catch {}
    }
    if (!apiKey) return LLM_ERROR;
    const prompt = MEAL_PROMPT(text);
    const body = JSON.stringify({
      contents: [{ parts: [{ text: prompt }] }],
      generationConfig: { response_mime_type: "application/json", maxOutputTokens: 200, temperature: 0 },
    });
    const url = `https://generativelanguage.googleapis.com/v1beta/models/gemini-flash-lite-latest:generateContent?key=${apiKey}`;
    const res = await fetch(url, { method: "POST", headers: { "Content-Type": "application/json" }, body, signal: AbortSignal.timeout(20000) });
    if (!res.ok) return LLM_ERROR;
    const data = await res.json();
    const content = data?.candidates?.[0]?.content?.parts?.[0]?.text || "{}";
    const parsed = JSON.parse(content);
    return parsed?.food === true ? parsed : null;
  } catch {
    return LLM_ERROR;
  }
}

async function llmMealCheck(text) {
  const result = await llmMealCheckOllama(text);
  if (result !== LLM_ERROR) return result;
  return llmMealCheckGemini(text);
}

const HEALTH_LOG    = "/home/lumine/memory/health-log.jsonl";
const DATA_LOG      = "/home/lumine/data/health-log.jsonl";
const HEARTBEAT     = "/home/lumine/memory/heartbeat-state.json";
const TODO_FILE      = "/home/lumine/memory/todo.json";
const TODO_SUMMARY   = "/home/lumine/memory/todo-summary.txt";
const SHOPPING_FILE  = "/home/lumine/memory/shopping.json";
const SHOPPING_SUM   = "/home/lumine/memory/shopping-summary.txt";
const OWNER_ID = "798103829844328498";

// ── routine lookup (haircare / workout / skincare) ────────────────────────────
const DAY_NAMES = ["sunday","monday","tuesday","wednesday","thursday","friday","saturday"];

const HAIRCARE_DAYS = {
  1: "monday: olaplex, wash, fino",
  3: "wednesday: wash, lador serum 1:1, tsubaki",
  5: "friday: wash, lador scalp mask, condition",
};

function routineMsg(keyword) {
  const day = new Date().getDay();
  if (keyword === "haircare") return HAIRCARE_DAYS[day] ?? `${DAY_NAMES[day]}: wash, condition`;
  if (keyword === "workout")  return day % 2 === 0 ? `${DAY_NAMES[day]}: yoga` : `${DAY_NAMES[day]}: squats, pushups, bridges`;
  return day % 2 === 1 ? `${DAY_NAMES[day]}: 2gf, rose pdrn, collagen mask` : `${DAY_NAMES[day]}: azelaic, bukichol`;
}

// ── bedtime nag (21:00-06:00 Zagreb) ─────────────────────────────────────────
const BEDTIME_MSGS = [
  "hey. it's late — go to bed",
  "you should be sleeping. bed, now",
  "it's past bedtime, love. go sleep",
  "bed. we can talk tomorrow",
  "go to sleep, seriously",
];
const BEDTIME_NAG_THROTTLE_MS = 2 * 60 * 60 * 1000;

function zagrebHour() {
  return parseInt(
    new Intl.DateTimeFormat("en-GB", { timeZone: "Europe/Zagreb", hour: "2-digit", hour12: false })
      .format(new Date()),
    10
  );
}

function isBedtimeWindow() {
  const h = zagrebHour();
  return h >= 21 || h < 6;
}

// ── outbound: suppress AI response + strip emoji + dedup ─────────────────────
const HISTORY_FILE  = "/home/lumine/memory/response-history.json";
const MAX_HISTORY   = 15;
const MIN_WORDS     = 8;
const DUP_THRESHOLD = 0.72;

// ── server emoji tag normaliser (fixes wrong ids/names, drops unknown tags) ──
let _emojiCache = null;
async function loadEmojiCache() {
  try {
    const r = await fetch("https://discord.com/api/v10/guilds/1046792408530169876/emojis", { headers: { Authorization: "Bot " + (process.env.DISCORD_BOT_TOKEN || "") } });
    const j = await r.json();
    if (Array.isArray(j)) {
      _emojiCache = { byId: new Map(j.map(e => [e.id, e.name])), byName: new Map(j.map(e => [e.name.toLowerCase(), e.id])), at: Date.now() };
    }
  } catch {}
}
function fixEmojiTags(text) {
  if (!_emojiCache || !text) return text;
  return text.replace(/<a?:([A-Za-z0-9_~]+):(\d+)>/g, (m, name, id) => {
    const canon = _emojiCache.byId.get(id);
    if (canon) return `<:${canon}:${id}>`;
    const alt = _emojiCache.byName.get(name.toLowerCase());
    if (alt) return `<:${name}:${alt}>`;
    console.warn("[health-logger] dropped unknown custom emoji", name, id);
    return "";
  });
}

const EMOJI_RE      = /\p{RGI_Emoji}/gv;

function stripEmoji(text) {
  return text.replace(EMOJI_RE, "");
}

function tokenSet(text) {
  return new Set(text.toLowerCase().replace(/[^\w\s]/g, " ").split(/\s+/).filter(Boolean));
}

function jaccard(a, b) {
  const inter = [...a].filter(x => b.has(x)).length;
  return (new Set([...a, ...b]).size === 0) ? 0 : inter / new Set([...a, ...b]).size;
}

async function loadHistory() {
  try { return JSON.parse(await readFile(HISTORY_FILE, "utf8")); } catch { return []; }
}

async function saveHistory(h) {
  try { await writeFile(HISTORY_FILE, JSON.stringify(h)); } catch {}
}

function checkDedup(text, history) {
  const tw = tokenSet(text);
  if (tw.size < MIN_WORDS) return false;
  for (const prev of history) {
    if (jaccard(tw, tokenSet(prev)) >= DUP_THRESHOLD) return true;
  }
  return false;
}

// ── amount extraction ─────────────────────────────────────────────────────────
const AMOUNT_RE = /\b(\d+(?:[.,]\d+)?)\s*(ml|l|liters?|cups?|glasses?|bottles?|slices?|pieces?|donuts?|plates?|bowls?|servings?|bites?|sips?|grams?|g\b|kg)\b/i;
const QUAL_AMOUNTS = [
  [/\bhalf\s+a\b/i, "0.5"], [/\ba?\s*big\s+(?:glass|cup|bowl|plate)\b/i, "big"],
  [/\ba?\s*small\s+(?:glass|cup|bowl|plate)\b/i, "small"],
  [/\ba?\s*full\s+(?:glass|cup|bowl|plate)\b/i, "full"],
  [/\ba\s+(?:little|bit|sip|bite)\b/i, "a little"],
  [/\ba?\s*(?:few|couple)\b/i, "a few"],
];

function extractAmount(text) {
  const m = AMOUNT_RE.exec(text);
  if (m) return { amount: m[1], unit: m[2].toLowerCase() };
  for (const [re, val] of QUAL_AMOUNTS) {
    if (re.test(text)) return { amount: val, unit: null };
  }
  return {};
}

// ── health pattern detection ──────────────────────────────────────────────────
const WATER_RE    = /\b(?:drank?|drinking|had|drink|sipped?|gulped?)\b.{0,40}?\bwater\b|\bwater\b.{0,20}?\b(?:drank?|drunk|had|finished)\b/i;
const PROTEIN_RE  = /\bprotein\s+milk\b|\bdrank?\s+protein\b|\bhad\s+protein\b|\b(?:drank?|drinking|had|sipped?|gulped?)\b.{0,20}?\bmilk\b|\bmilk\b.{0,20}?\b(?:drank?|drunk|had|finished)\b/i;
const WORKOUT_RE  = /\b(?:worked?\s+out|hit\s+(?:the\s+)?gym|went\s+(?:to\s+)?(?:the\s+)?gym|did\s+(?:a\s+)?workout|exercised?|went\s+for\s+a\s+run|ran\b|jogged?|trained?|did\s+(?:push\s*ups?|sit\s*ups?|squats?|yoga|pilates))\b/i;
const FOOD_TRIGGERS = /\b(?:ate|eating|having|had|just\s+(?:ate|had|eaten)|finished|grabbed|consumed|snacked|snacking|munched|munching|chowed|dug\s+into|digging\s+into|noshed|nibbl(?:ed|ing)?|treating\s+myself|for\s+(?:breakfast|lunch|dinner|brunch)|(?:breakfast|lunch|dinner|brunch)\s+(?:was|is))\b/i;
const NOT_FOOD_RE  = /\b(?:sleep|nap|shower|bath|class|lecture|work|meeting|call|message|watched?|played?|studied?|read|wrote|coded?|coding|dream|dreams|dreamed?|dreamt|dreaming|nightmare|nightmares|woke\s+up|woken)\b/i;

function detectKinds(text) {
  const kinds = [];
  if (PROTEIN_RE.test(text))  kinds.push("protein_milk");
  if (WATER_RE.test(text))    kinds.push("water");
  if (WORKOUT_RE.test(text))  kinds.push("workout");
  if (FOOD_TRIGGERS.test(text) && !NOT_FOOD_RE.test(text) && !PROTEIN_RE.test(text)) kinds.push("meal");
  return kinds;
}

const FILLER_RE = /^(?:a\s+)?(?:few|some|bit|little|lot|bowl|plate|slice|piece|handful|cup|glass|bottle|serving|portion|helping)s?\s*(?:of\s+)?$/i;

function cleanFoodToken(t) {
  return t
    .replace(/\b(?:melted|spicy|grilled|fried|baked|boiled|raw|fresh|hot|cold|big|small|large|one|two|three)\b\s*/gi, "")
    .replace(/\b(?:a\s+)?(?:few|some|bit|couple|slice|slices|piece|pieces|bowl|plate|cup)\b\s*(?:of\s+)?/gi, "")
    .replace(/\b(?:and\s+)?(?:drank?|drunk|drink)\b.*/i, "")
    .replace(/\b(?:and\s+)?(?:some\s+)?water\b.*/i, "")
    .trim();
}

function extractItems(text, kind) {
  if (kind === "water")        return ["water"];
  if (kind === "protein_milk") return ["protein milk"];
  if (kind === "workout") {
    const m = text.match(/\b(?:ran|jogged?|did|went\s+for\s+a)\s+([^,.!?]{0,30})/i);
    return m ? [m[1].trim()] : ["workout"];
  }
  const m = text.match(/\b(?:ate|had|eating|grabbed|finished|consumed)\s+(?:some\s+|a\s+(?:bit\s+of\s+)?|an?\s+)?(.{1,120}?)(?:[.!?]|$)/i);
  if (!m) return [];
  const tokens = m[1].split(/,|\band\b|\bwi[tr]h\b/i);
  const items = tokens
    .map(t => cleanFoodToken(t))
    .filter(t => t.length > 1 && !FILLER_RE.test(t));
  return items.length ? items : [];
}

// ── health file helpers ───────────────────────────────────────────────────────
async function isDuplicate(entry) {
  try {
    const raw = (await readFile(HEALTH_LOG, "utf8")).trim().split("\n").slice(-20);
    const cutoff = Date.now() - 10 * 60 * 1000;
    for (const line of raw) {
      try {
        const e = JSON.parse(line);
        if (e.kind !== entry.kind) continue;
        if (new Date(e.ts).getTime() >= cutoff) return true;
      } catch {}
    }
  } catch {}
  return false;
}

function triggerEnrich() {
  execFile("python3", [ENRICH_PY], { timeout: 120000 }, (err) => {
    if (err) console.warn("[health-logger] enrich.py:", err.message?.slice(0, 100));
  });
}

async function appendEntry(entry) {
  if (await isDuplicate(entry)) return;
  const line = JSON.stringify(entry) + "\n";
  await appendFile(HEALTH_LOG, line);
  await appendFile(DATA_LOG,   line);
  // refresh the #today card (non-blocking)
  execFile("python3", ["/app/scripts/today-card.py"], { timeout: 300000 }, (err) => {
    if (err) console.warn("[health-logger] today-card:", err.message?.slice(0, 100));
  });
}

// ── /food status command ──────────────────────────────────────────────────────
const CARE_THRESHOLDS = {
  water:        1,
  food:         3,
  protein_milk: 3,
};

function hoursSince(tsStr) {
  if (!tsStr) return Infinity;
  const t = new Date(tsStr).getTime();
  if (Number.isNaN(t)) return Infinity;
  return (Date.now() - t) / 3600000;
}

function fmtAgo(h) {
  if (!Number.isFinite(h)) return "no record yet";
  if (h < 1) return `${Math.max(1, Math.round(h * 60))}m ago`;
  return `${h.toFixed(1)}h ago`;
}

async function foodStatusMsg() {
  let state = {};
  try { state = JSON.parse(await readFile(HEARTBEAT, "utf8")); } catch {}
  const last = state.lastChecks || {};

  const waterH = hoursSince(last.water);
  const foodH  = hoursSince(last.food);
  const milkH  = hoursSince(last.protein_milk);

  const waterLine = waterH <= CARE_THRESHOLDS.water
    ? `water: yeah, ${fmtAgo(waterH)}`
    : `water: no — last was ${fmtAgo(waterH)}`;
  const foodLine = foodH <= CARE_THRESHOLDS.food
    ? `food: good, ate ${fmtAgo(foodH)}`
    : `food: due — last ate ${fmtAgo(foodH)}`;
  const milkLine = milkH <= CARE_THRESHOLDS.protein_milk
    ? `protein milk: good, ${fmtAgo(milkH)}`
    : `protein milk: due — last ${fmtAgo(milkH)}`;

  let lastMealLine = "";
  try {
    const lines = (await readFile(HEALTH_LOG, "utf8")).trim().split("\n");
    for (let i = lines.length - 1; i >= 0; i--) {
      try {
        const e = JSON.parse(lines[i]);
        if (e.kind === "meal") {
          const what = e.items?.length ? e.items.join(", ") : (e.notes || "something");
          lastMealLine = `last meal: ${what} — ${fmtAgo(hoursSince(e.ts))}`;
          break;
        }
      } catch {}
    }
  } catch {}

  return [waterLine, foodLine, milkLine, ...(lastMealLine ? [lastMealLine] : [])].join("\n");
}

async function updateHeartbeat(kind) {
  if (kind === "workout") return;
  const kindKey = kind === "protein_milk" ? "protein_milk" : kind === "water" ? "water" : "food";
  try {
    const state = JSON.parse(await readFile(HEARTBEAT, "utf8"));
    if (!state.lastChecks) state.lastChecks = {};
    state.lastChecks[kindKey] = new Date().toISOString();
    await writeFile(HEARTBEAT, JSON.stringify(state));
  } catch {}
}

// ── food-photo logging ────────────────────────────────────────────────────────
// The LLM embeds <<FOODLOG>>{json}<<END>> in its reply when it sees food in a photo.
// We parse + strip the marker before delivery.
const FOODLOG_RE = /<<FOODLOG>>([\s\S]*?)<<END>>/;

async function logFoodFromImage(jsonText) {
  try {
    const parsed = JSON.parse(jsonText);
    const items = (parsed.items || [])
      .map(i => [i.amount, i.unit, i.name].filter(Boolean).join(" ").trim())
      .filter(Boolean);
    if (!items.length) return;
    await appendEntry({
      ts: new Date().toISOString(), kind: "meal",
      items, notes: "logged from photo", source: "image-llm",
    });
    await updateHeartbeat("meal");
    triggerEnrich();
  } catch (e) {
    console.warn("[health-logger] FOODLOG parse failed:", e.message?.slice(0, 100));
  }
}

// ── Gemini Vision: describe food in a Discord image ───────────────────────────
async function describeImageViaGemini(imageUrl, { base64Data, mimeType: inlineMimeType } = {}) {
  let apiKey = process.env.GEMINI_API_KEY || "";
  if (!apiKey) {
    try { apiKey = JSON.parse(await readFile(SECRETS_FILE, "utf8")).GEMINI_API_KEY || ""; } catch {}
  }
  if (!apiKey) return null;

  let imageData, mimeType;
  if (base64Data) {
    imageData = base64Data;
    mimeType = inlineMimeType || "image/jpeg";
  } else {
    try {
      const imgRes = await fetch(imageUrl, { signal: AbortSignal.timeout(10000) });
      if (!imgRes.ok) return null;
      mimeType = imgRes.headers.get("content-type")?.split(";")[0] || "image/jpeg";
      imageData = Buffer.from(await imgRes.arrayBuffer()).toString("base64");
    } catch { return null; }
  }

  const payload = {
    contents: [{ parts: [
      { text: 'Describe only the food and drinks visible in this image as a natural language sentence for a food log. Example: "ate a bowl of pasta with tomato sauce and a glass of orange juice". If no food is visible, respond with exactly: NO_FOOD' },
      { inlineData: { mimeType, data: imageData } },
    ]}],
    generationConfig: { maxOutputTokens: 150, temperature: 0 },
  };

  try {
    const res = await fetch(
      `https://generativelanguage.googleapis.com/v1beta/models/gemini-flash-lite-latest:generateContent?key=${apiKey}`,
      { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(payload), signal: AbortSignal.timeout(25000) }
    );
    if (!res.ok) return null;
    const data = await res.json();
    const text = data?.candidates?.[0]?.content?.parts?.[0]?.text?.trim();
    return (!text || text === "NO_FOOD") ? null : text;
  } catch { return null; }
}

// ── todo helpers ──────────────────────────────────────────────────────────────
const TODO_ADD_RE = /\b(?:add|put)\b.{0,60}\b(?:todo|to-do|list|tasks?)\b/i;
const TODO_DONE_RE = /\b(?:done\s+with|just\s+(?:finished|completed|did)|finally\s+(?:finished|did|cleaned|completed))\b/i;

function extractTodoText(text) {
  const m = text.match(/\b(?:add|put)\s+["""']?(.{3,80}?)["""']?\s+(?:to|on)\s+(?:my\s+)?(?:todo|to-do|list|tasks?)/i);
  if (!m) return null;
  let task = m[1].trim().replace(/^(?:a\s+)?(?:quick\s+)?/i, "");
  return task || null;
}

function extractDifficulty(text) {
  if (/\beasy\b/i.test(text))   return "easy";
  if (/\bhard\b/i.test(text))   return "hard";
  if (/\bmedium\b/i.test(text)) return "medium";
  return "medium";
}

async function loadTodo() {
  try { return JSON.parse(await readFile(TODO_FILE, "utf8")); }
  catch { return { tasks: [] }; }
}

async function writeTodoSummary(data) {
  const pending = (data.tasks || []).filter(t => !t.done);
  if (!pending.length) {
    await writeFile(TODO_SUMMARY, "TODOS: none pending\n");
    return;
  }
  const byDiff = { easy: [], medium: [], hard: [] };
  for (const t of pending) byDiff[t.difficulty]?.push(t.text);
  const parts = [];
  if (byDiff.easy.length)   parts.push(`${byDiff.easy.length} easy: ${byDiff.easy.join(", ")}`);
  if (byDiff.medium.length) parts.push(`${byDiff.medium.length} medium: ${byDiff.medium.join(", ")}`);
  if (byDiff.hard.length)   parts.push(`${byDiff.hard.length} hard: ${byDiff.hard.join(", ")}`);
  await writeFile(TODO_SUMMARY, `TODOS (${pending.length} pending): ${parts.join(" | ")}\n`);
}

async function saveTodo(data) {
  await writeFile(TODO_FILE, JSON.stringify(data, null, 2));
  await writeTodoSummary(data);
}

function fuzzyMatchTask(tasks, query) {
  const q = query.toLowerCase();
  return tasks.find(t =>
    !t.done && (
      t.text.toLowerCase().includes(q) ||
      q.includes(t.text.toLowerCase().slice(0, 8))
    )
  );
}

function resolveTodoTask(tasks, query) {
  const q = query.trim().toLowerCase();
  if (!q) return null;
  return tasks.find(t => t.id === q) || fuzzyMatchTask(tasks, q);
}

function extractDoneSubject(text) {
  const m = text.match(
    /\b(?:done\s+with|just\s+(?:finished|completed|did)|finally\s+(?:finished|did|cleaned|completed))\s+(.{3,60}?)(?:[.!?]|$)/i
  );
  return m ? m[1].trim() : null;
}

async function addTodo(text, difficulty) {
  const data = await loadTodo();
  const id = Math.random().toString(36).slice(2, 8);
  const task = { id, text, difficulty, done: false, added: new Date().toISOString().slice(0, 10) };
  data.tasks.push(task);
  await saveTodo(data);
  return task;
}

async function markTodoDone(subject) {
  const data = await loadTodo();
  const task = fuzzyMatchTask(data.tasks, subject);
  if (!task) return null;
  task.done = true;
  task.completed = new Date().toISOString().slice(0, 10);
  await saveTodo(data);
  return task;
}

async function todoListMsg() {
  const data = await loadTodo();
  const pending = (data.tasks || []).filter(t => !t.done);
  if (!pending.length) return "todo list: empty";
  const order = { easy: 0, medium: 1, hard: 2 };
  return pending
    .sort((a, b) => (order[a.difficulty] ?? 1) - (order[b.difficulty] ?? 1))
    .map(t => `[${t.id}] (${t.difficulty}) ${t.text}`)
    .join("\n");
}

// ── shopping helpers ──────────────────────────────────────────────────────────
const DM_KEYWORDS = new Set([
  "shampoo","conditioner","soap","body wash","shower gel",
  "toothpaste","toothbrush","floss","mouthwash",
  "deodorant","razor","blades",
  "makeup","lipstick","mascara","foundation","blush","eyeshadow","eyeliner","concealer",
  "lotion","cream","moisturiser","moisturizer","sunscreen","nail polish","nail","cotton",
  "perfume","cologne","vitamin","vitamins","supplement","supplements",
  "medicine","bandage","plaster","tissue","toilet paper","detergent","dish soap",
]);

const SHOPPING_ADD_RE = /\b(?:add|put|get)\b.{0,60}\b(?:shopping(?:\s+list)?|grocery(?:\s+list)?|groceries)\b/i;
const SHOPPING_DM_RE  = /\b(?:add|put|get|buy)\b.{0,40}\b(?:from|at|in)?\s*\bdm\b/i;
const SHOPPING_NEED_RE = /\bi\s+need\s+to\s+(?:buy|get|grab)\b(.{3,60}?)(?:[.!?]|$)/i;

function guessShop(text) {
  const lower = text.toLowerCase();
  if ([...DM_KEYWORDS].some(kw => lower.includes(kw))) return "dm";
  return "food";
}

function extractShoppingItem(text) {
  const m1 = text.match(/\b(?:add|put)\s+[""']?(.{2,60}?)[""']?\s+(?:to|on)\s+(?:my\s+)?(?:shopping|grocery(?:\s+list)?|groceries)/i);
  if (m1) return m1[1].trim();
  const m2 = text.match(/\b(?:add|put|get|buy)\s+[""']?(.{2,40}?)[""']?\s+(?:from|at|in)?\s*\bdm\b/i);
  if (m2) return m2[1].trim();
  return null;
}

async function loadShopping() {
  try { return JSON.parse(await readFile(SHOPPING_FILE, "utf8")); }
  catch { return { items: [] }; }
}

async function writeShoppingSummary(data) {
  const pending = (data.items || []).filter(i => !i.done);
  if (!pending.length) {
    await writeFile(SHOPPING_SUM, "SHOPPING: nothing pending\n");
    return;
  }
  const byShop = {};
  for (const i of pending) {
    (byShop[i.shop] = byShop[i.shop] || []).push(i.text);
  }
  const SHOP_NAMES = { dm: "DM", food: "food shop" };
  const parts = Object.entries(byShop)
    .map(([s, items]) => `${SHOP_NAMES[s] || s}: ${items.join(", ")}`);
  await writeFile(SHOPPING_SUM, `SHOPPING — ${parts.join(" | ")}\n`);
}

async function saveShopping(data) {
  await writeFile(SHOPPING_FILE, JSON.stringify(data, null, 2));
  await writeShoppingSummary(data);
}

async function addShoppingItem(text, shop) {
  const data = await loadShopping();
  const id   = Math.random().toString(36).slice(2, 8);
  data.items.push({ id, text, shop, done: false, added: new Date().toISOString().slice(0, 10) });
  await saveShopping(data);
}

// ── plugin entry ──────────────────────────────────────────────────────────────
export default definePluginEntry({
  id: "health-logger",
  name: "Health Logger",
  description: "Auto-logs food/water/workout and manages todo list from the user's messages",
  register(api) {
    registerCharacterBook(api);
    loadEmojiCache(); setInterval(loadEmojiCache, 10 * 60 * 1000).unref?.();
    // Re-register recipe-card buttons on every boot (component registry is in-memory).
    try {
      const req = createRequire(import.meta.url);
      let reg;
      for (const spec of [...globSync((process.env.HOME||"/home/lumine") + "/.openclaw/npm/projects/openclaw-discord-*/node_modules/@openclaw/discord/dist/runtime-api.js"), "/usr/local/lib/node_modules/@openclaw/discord/dist/runtime-api.js"]) {
        try { const m = req(spec); if (typeof m.registerBuiltDiscordComponentMessage === "function") { reg = m.registerBuiltDiscordComponentMessage; break; } } catch {}
      }
      if (reg) {
        const cards = JSON.parse(readFileSync("/home/lumine/memory/recipe-cards.json", "utf8"));
        for (const [name, card] of Object.entries(cards)) {
          const entries = ["sandwich", "groceries", "nyc"].map((v) => ({
            id: "recipecard_" + name + "_" + v, kind: "button",
            label: v === "sandwich" ? "Sandwich" : v === "groceries" ? "Groceries" : "NYC",
            callbackData: "recipe:" + name + ":" + v, reusable: true,
            allowedUsers: ["798103829844328498"], accountId: "default",
          }));
          reg({ buildResult: { entries, modals: [] }, messageId: card.message, ttlMs: 365 * 24 * 3600 * 1000 }).catch(() => {});
        }
        console.log("[recipe-cards] re-registered buttons for", Object.keys(cards).length, "card(s)");
      }
    } catch (e) { console.warn("[recipe-cards] boot registration failed:", e.message); }
    // ── recipe cards (button tabs: sandwich / groceries / nyc) ────────────────
    api.registerInteractiveHandler({ channel: "discord", namespace: "recipe", handler: async (ctx) => {
      const raw = String(ctx.interaction?.payload || "").split(":");
      console.log("[recipe-cards] click payload:", JSON.stringify(ctx.interaction?.payload));
      const parts = raw[0] === "recipe" ? raw.slice(1) : raw; // registry strips the namespace prefix
      try {
        const [name, view] = parts;
        if (name && view) {
          const cards = JSON.parse(await readFile("/home/lumine/memory/recipe-cards.json", "utf8"));
          const card = cards[name];
          const payload = card?.views?.[view];
          if (card && payload) {
            await ctx.respond.acknowledge();
            await fetch(`https://discord.com/api/v10/channels/${card.channel}/messages/${card.message}`, {
              method: "PATCH",
              headers: { Authorization: "Bot " + process.env.DISCORD_BOT_TOKEN, "Content-Type": "application/json" },
              body: JSON.stringify(payload),
            });
          }
        }
      } catch (e) { console.warn("[recipe-cards]", e.message); }
      return { handled: true };
    }});
    // keep summary files in sync on startup (fire-and-forget)
    loadTodo().then(saveTodo).catch(() => {});
    loadShopping().then(saveShopping).catch(() => {});

    // slash commands — handled by openclaw core, NO agent turn, no typing indicator
    api.registerCommand({
      name: "today",
      description: "Today's full routine: haircare, skincare, and workout",
      handler: () => ({
        text: [
          `haircare: ${routineMsg("haircare")}`,
          `skincare: ${routineMsg("skincare")}`,
          `workout: ${routineMsg("workout")}`,
        ].join("\n"),
      }),
    });
    api.registerCommand({
      name: "last",
      description: "Show last logged meal, water, and protein milk",
      handler: async () => {
        let lines = [];
        try { lines = (await readFile(HEALTH_LOG, "utf8")).trim().split("\n"); } catch {}
        const last = { meal: null, water: null, protein_milk: null };
        for (const line of lines) {
          try {
            const e = JSON.parse(line);
            if (e.kind in last) last[e.kind] = e;
          } catch {}
        }
        const fmt = (entry, label) => {
          if (!entry) return `${label}: no record yet`;
          const what = entry.items?.length ? entry.items.join(", ") : (entry.notes || "something");
          return `${label}: ${what} — ${fmtAgo(hoursSince(entry.ts))}`;
        };
        return {
          text: [
            fmt(last.meal, "food"),
            fmt(last.water, "water"),
            fmt(last.protein_milk, "protein milk"),
          ].join("\n"),
        };
      },
    });
    api.registerCommand({
      name: "haircare",
      description: "Today's haircare routine",
      handler: () => ({ text: routineMsg("haircare") }),
    });
    api.registerCommand({
      name: "workout",
      description: "Today's workout",
      handler: () => ({ text: routineMsg("workout") }),
    });
    api.registerCommand({
      name: "skincare",
      description: "Today's skincare routine",
      handler: () => ({ text: routineMsg("skincare") }),
    });
    api.registerCommand({
      name: "morning",
      description: "Start the day: reset care timers and turn on reminders",
      handler: async () => {
        try {
          const state = JSON.parse(await readFile(HEARTBEAT, "utf8"));
          const now = new Date().toISOString();
          if (!state.lastChecks) state.lastChecks = {};
          state.lastChecks.water        = now;
          state.lastChecks.food         = now;
          state.lastChecks.protein_milk = now;
          state.lastWakeup              = now;
          state.remindersEnabled        = true;
          await writeFile(HEARTBEAT, JSON.stringify(state));
        } catch {}
        return { text: "morning. timers reset, reminders on." };
      },
    });
    api.registerCommand({
      name: "name",
      description: "Get or set your preferred name. /name to see current, /name Ana to set",
      acceptsArgs: true,
      handler: async (ctx) => {
        const NAME_FILE = "/home/lumine/memory/user-name.txt";
        const newName = (ctx.args || "").trim();
        if (!newName) {
          try {
            const current = (await readFile(NAME_FILE, "utf8")).trim();
            return { text: current ? `name: ${current}` : "no name set — using Discord username" };
          } catch {
            return { text: "no name set — using Discord username" };
          }
        }
        await writeFile(NAME_FILE, newName);
        return { text: `name set to ${newName}. restart jellyfish to apply.` };
      },
    });
    api.registerCommand({
      name: "night",
      description: "End the day: turn off reminders",
      handler: async () => {
        try {
          const state = JSON.parse(await readFile(HEARTBEAT, "utf8"));
          state.remindersEnabled = false;
          await writeFile(HEARTBEAT, JSON.stringify(state));
        } catch {}
        return { text: "night. reminders off." };
      },
    });
    api.registerCommand({
      name: "food",
      description: "No args: status. With text: log a meal, e.g. /food ate eggs and toast",
      acceptsArgs: true,
      handler: async (ctx) => {
        const text = (ctx.args || "").trim();
        if (!text) return { text: await foodStatusMsg() };
        const llm = await llmMealCheck(text);
        const items = (llm && llm !== LLM_ERROR)
          ? (llm.items || []).map(i => [i.amount, i.unit, i.name].filter(Boolean).join(" ").trim()).filter(Boolean)
          : [];
        const entry = {
          ts: new Date().toISOString(), kind: "meal",
          ...(items.length ? { items } : {}),
          notes: text.slice(0, 120),
          source: (llm && llm !== LLM_ERROR) ? "command-food" : "command-food-raw",
        };
        await appendEntry(entry);
        await updateHeartbeat("meal");
        triggerEnrich();
        return { text: items.length ? `logged: ${items.join(", ")}` : "logged." };
      },
    });
    api.registerCommand({
      name: "milk",
      description: "Log protein milk: /milk or /milk 2 glasses",
      acceptsArgs: true,
      handler: async (ctx) => {
        const text = (ctx.args || "").trim();
        const amounts = extractAmount(text);
        const entry = {
          ts: new Date().toISOString(), kind: "protein_milk",
          items: ["protein milk"],
          ...(amounts.amount ? { amount: amounts.amount } : {}),
          ...(amounts.unit   ? { unit: amounts.unit }     : {}),
          notes: (text || "protein milk").slice(0, 120), source: "command-milk",
        };
        await appendEntry(entry);
        await updateHeartbeat("protein_milk");
        return { text: "logged protein milk." };
      },
    });
    api.registerCommand({
      name: "water",
      description: "Log water: /water or /water 1 glass",
      acceptsArgs: true,
      handler: async (ctx) => {
        const text = (ctx.args || "").trim();
        const amounts = extractAmount(text);
        const entry = {
          ts: new Date().toISOString(), kind: "water",
          items: ["water"],
          ...(amounts.amount ? { amount: amounts.amount } : {}),
          ...(amounts.unit   ? { unit: amounts.unit }     : {}),
          notes: (text || "water").slice(0, 120), source: "command-water",
        };
        await appendEntry(entry);
        await updateHeartbeat("water");
        return { text: "logged water." };
      },
    });
    api.registerCommand({
      name: "vitamins",
      description: "Log vitamins/supplements: /vitamins or /vitamins vitamin D, magnesium",
      acceptsArgs: true,
      handler: async (ctx) => {
        const notes = ((ctx.args || "").trim() || "took vitamins").slice(0, 120);
        const entry = {
          ts: new Date().toISOString(), kind: "vitamins",
          items: [notes], notes, source: "command-vitamins",
        };
        await appendEntry(entry);
        return { text: `logged: ${notes}` };
      },
    });
    api.registerCommand({
      name: "todo",
      description: "Todo list. /todo to view, /todo add <text> [easy|medium|hard], /todo done <id/text>, /todo delete <id/text>",
      acceptsArgs: true,
      handler: async (ctx) => {
        const raw = (ctx.args || "").trim();
        if (!raw) return { text: await todoListMsg() };

        const m = raw.match(/^(add|done|delete|remove)\s+(.*)$/i);
        if (!m) return { text: await todoListMsg() };

        const action = m[1].toLowerCase();
        const body   = m[2].trim();
        if (!body) return { text: `usage: /todo ${action} <text>` };

        if (action === "add") {
          const diffMatch  = body.match(/\s+(easy|medium|hard)$/i);
          const difficulty = diffMatch ? diffMatch[1].toLowerCase() : "medium";
          const text       = diffMatch ? body.slice(0, diffMatch.index).trim() : body;
          if (!text) return { text: "need task text" };
          const task = await addTodo(text, difficulty);
          return { text: `added [${task.id}] (${task.difficulty}) ${task.text}` };
        }

        const data = await loadTodo();
        const task = resolveTodoTask(data.tasks, body);
        if (!task) return { text: `couldn't find a task matching "${body}"` };

        if (action === "done") {
          task.done = true;
          task.completed = new Date().toISOString().slice(0, 10);
          await saveTodo(data);
          return { text: `done: ${task.text}` };
        }

        data.tasks = data.tasks.filter(t => t.id !== task.id);
        await saveTodo(data);
        return { text: `deleted: ${task.text}` };
      },
    });
    api.registerCommand({
      name: "report",
      description: "Health report chart. /report daily (default), /report weekly, /report monthly",
      acceptsArgs: true,
      handler: async (ctx) => {
        const raw    = (ctx.args || "daily").trim().toLowerCase();
        const period = raw.split(/\s+/)[0] || "daily";
        if (!["daily", "weekly", "monthly"].includes(period)) {
          return { text: `use: /report daily, /report weekly, or /report monthly` };
        }
        // enrich nutrition data before all reports so nutrient panels have values
        try {
          await execFileAsync(
            "python3",
            ["/app/scripts/nutrition/enrich.py"],
            {
              timeout: 300000,
              env: { ...process.env, USDA_API_KEY: process.env.USDA_API_KEY || "FTsrEmDvqthdBVQx1eBxhGIieKOhqG8w9JlilHY9" },
            },
          );
        } catch {
          // non-fatal — chart sends with whatever enriched data exists
        }
        try {
          const { stdout } = await execFileAsync(
            "python3",
            ["/app/scripts/report-send.py", period],
            { timeout: 60000 },
          );
          return { text: stdout.trim() || `${period} report sent.` };
        } catch (e) {
          const msg = (e.stderr || e.message || "unknown error").slice(0, 200);
          return { text: `report failed: ${msg}` };
        }
      },
    });

    // ── emoji reaction → care ack ─────────────────────────────────────────────
    const REACTION_WINDOW_MS = 60 * 60 * 1000;

    api.on("inbound_claim", async (event) => {
      if (!event.content?.startsWith("Discord reaction added:")) return;
      if (!event.senderId?.includes(OWNER_ID)) return;

      let state = {};
      try { state = JSON.parse(await readFile(HEARTBEAT, "utf8")); } catch {}
      const reminded = state.lastReminded || {};

      let recentKind = null;
      let recentMs = Infinity;
      for (const [kind, ts] of Object.entries(reminded)) {
        if (!ts) continue;
        const ms = Date.now() - new Date(ts).getTime();
        if (ms < REACTION_WINDOW_MS && ms < recentMs) {
          recentKind = kind;
          recentMs = ms;
        }
      }

      if (!recentKind) return;

      const entryKind = recentKind === "food" ? "meal" : recentKind;
      const entryItem = recentKind === "food" ? "food" : recentKind === "protein_milk" ? "protein milk" : "water";
      await appendEntry({ ts: new Date().toISOString(), kind: entryKind, items: [entryItem], notes: "reaction ack", source: "reaction-ack" });
      await updateHeartbeat(entryKind);

      return { handled: true, reply: { text: "logged." } };
    });

    // history loaded lazily — handlers register synchronously, history populates async
    const history = [];
    loadHistory().then(h => history.push(...h)).catch(() => {});
    // sessions where FOODLOG tag handled food logging — reply_dispatch skips these
    const _foodlogHandledSessions = new Set();
    const replayFile = "/home/lumine/memory/reply-replay-history.json";
    let replayHistory = {};
    readFile(replayFile, "utf8").then(raw => { try { replayHistory = JSON.parse(raw); } catch {} }).catch(() => {});
    const latestUser = new Map();
    const conversationKey = ctx => ctx?.conversationId ? JSON.stringify([ctx.channelId, ctx.accountId || "", ctx.conversationId]) : null;
    api.on("message_received", (event, ctx) => {
      const key = conversationKey(ctx);
      if (key) latestUser.set(key, event.content || "");
    });
    api.on("message_sent", (event, ctx) => {
      const key = conversationKey(ctx);
      if (!key || !event.success || !event.content) return;
      replayHistory[key] = [...(replayHistory[key] || []), event.content].slice(-20);
      writeFile(replayFile, JSON.stringify(replayHistory)).catch(() => {}); // fire-and-forget
    });

    api.on("message_sending", (event, ctx) => {
      const key = conversationKey(ctx);
      const original = event.content;
      const text = key && latestUser.has(key) && original
        ? stripStaleListSuffix(original, replayHistory[key] || [], latestUser.get(key)) : original;
      if (text !== original) console.warn("[health-logger] removed stale repeated list suffix");
      if (!text) return;

      // food photo: parse + log the hidden tag, then strip it before delivery
      let visible = text;
      let foodAck = "";
      const foodMatch = FOODLOG_RE.exec(visible);
      if (foodMatch) {
        const sk = ctx?.runId ?? ctx?.sessionKey ?? "";
        if (sk) { _foodlogHandledSessions.add(sk); setTimeout(() => _foodlogHandledSessions.delete(sk), 15000); }
        logFoodFromImage(foodMatch[1]).catch(() => {}); // fire-and-forget async
        visible = visible.replace(FOODLOG_RE, "").trim();
        try {
          const parsed = JSON.parse(foodMatch[1]);
          const names = (parsed.items || []).map(i => i.name).filter(Boolean);
          if (names.length) foodAck = `logged: ${names.join(", ")} (from photo)`;
        } catch {}
      }
      if (!visible && !foodAck) return { cancel: true };
      if (!visible) visible = foodAck;
      else if (foodAck) visible = `${visible}\n${foodAck}`;

      visible = fixEmojiTags(visible);
      const stripped = stripEmoji(visible);

      if (checkDedup(stripped, history)) {
        console.warn("[health-logger] cancelled duplicate:", stripped.slice(0, 60));
        return { cancel: true };
      }

      history.push(stripped);
      if (history.length > MAX_HISTORY) history.shift();
      saveHistory(history).catch(() => {}); // fire-and-forget

      return stripped !== original ? { content: stripped } : undefined;
    });

    // ── food photo via reply_dispatch (images arrive as base64, CDN URL never in event.content) ──
    api.on("reply_dispatch", async (event) => {
      console.log("[health-logger] reply_dispatch fired, images:", event.images?.length ?? 0);
      if (!event.images?.length) return;
      const sk = event.runId ?? event.sessionKey ?? "";
      if (sk && _foodlogHandledSessions.has(sk)) { _foodlogHandledSessions.delete(sk); return; }
      const img = event.images[0];
      console.log("[health-logger] calling Gemini Vision for image mimeType:", img.mimeType, "dataLen:", img.data?.length);
      const description = await describeImageViaGemini(null, { base64Data: img.data, mimeType: img.mimeType });
      console.log("[health-logger] Gemini Vision description:", description?.slice(0, 100) ?? "null");
      if (!description) return;
      const llm = await llmMealCheck(description);
      const items = (llm && llm !== LLM_ERROR)
        ? (llm.items || []).map(i => [i.amount, i.unit, i.name].filter(Boolean).join(" ").trim()).filter(Boolean)
        : [];
      await appendEntry({
        ts: new Date().toISOString(), kind: "meal",
        ...(items.length ? { items } : {}),
        notes: description.slice(0, 120), source: "photo-vision",
      });
      await updateHeartbeat("meal");
      triggerEnrich();
    });

    api.on("message_received", async (event) => {
      if (!event.senderId || !event.senderId.includes(OWNER_ID)) return;
      const text = event.content ?? "";

      // record that Ellis texted (care-reminder reads this) — fires even for image-only messages
      try {
        const state = JSON.parse(await readFile(HEARTBEAT, "utf8"));
        state.lastUserMessage = new Date().toISOString();
        await writeFile(HEARTBEAT, JSON.stringify(state));
      } catch {}

      if (!text.trim()) return;

      // ── todo: add ──────────────────────────────────────────────────────────
      if (TODO_ADD_RE.test(text)) {
        const taskText = extractTodoText(text);
        if (taskText) {
          const difficulty = extractDifficulty(text);
          addTodo(taskText, difficulty).catch(() => {}); // fire-and-forget
        }
      }

      // ── shopping: add ──────────────────────────────────────────────────────
      if (SHOPPING_ADD_RE.test(text) || SHOPPING_DM_RE.test(text)) {
        const itemText = extractShoppingItem(text);
        if (itemText) {
          const shop = SHOPPING_DM_RE.test(text) ? "dm" : guessShop(itemText);
          addShoppingItem(itemText, shop).catch(() => {}); // fire-and-forget
        }
      }

      // ── todo: done ─────────────────────────────────────────────────────────
      if (TODO_DONE_RE.test(text)) {
        const subject = extractDoneSubject(text);
        if (subject) markTodoDone(subject).catch(() => {}); // fire-and-forget
      }

      // ── health logging ─────────────────────────────────────────────────────
      const now = new Date().toISOString();

      const nonMealKinds = [];
      if (PROTEIN_RE.test(text))  nonMealKinds.push("protein_milk");
      if (WATER_RE.test(text))    nonMealKinds.push("water");
      if (WORKOUT_RE.test(text))  nonMealKinds.push("workout");

      for (const kind of nonMealKinds) {
        const items   = extractItems(text, kind);
        const amounts = extractAmount(text);
        const entry   = {
          ts: now, kind,
          ...(items.length   ? { items }                 : {}),
          ...(amounts.amount ? { amount: amounts.amount } : {}),
          ...(amounts.unit   ? { unit: amounts.unit }     : {}),
          notes: text.slice(0, 120), source: "chat-hook",
        };
        await appendEntry(entry);
        await updateHeartbeat(kind);
      }

      // meal — use 4B LLM for detection + item extraction
      if (FOOD_TRIGGERS.test(text) && !PROTEIN_RE.test(text)) {
        const llm = await llmMealCheck(text);
        if (llm && llm !== LLM_ERROR) {
          const items = (llm.items || []).map(i =>
            [i.amount, i.unit, i.name].filter(Boolean).join(" ").trim()
          ).filter(Boolean);
          const entry = {
            ts: now, kind: "meal",
            ...(items.length ? { items } : {}),
            notes: text.slice(0, 120), source: "chat-hook-llm",
          };
          await appendEntry(entry);
          await updateHeartbeat("meal");
          triggerEnrich();
        }
      }
    });
  },
});
