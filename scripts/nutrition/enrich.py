"""
Enrich health-log.jsonl with nutritional data from USDA FoodData Central.

Pipeline:
1. Reads ~/data/health-log.jsonl (raw entries from the Jellyfish plugin)
2. For each unenriched meal, asks a local LLM to extract structured items + amounts
3. Converts amounts (bowls, slices, pieces...) to grams via unit lookup table
4. Looks up each item in USDA FoodData Central
5. Scales per-100g values to actual consumed grams → real kcal/mg/g per meal
6. Writes results to ~/data/health-log-enriched.jsonl

Usage:
    python3 enrich.py                  # enrich all unenriched meals
    python3 enrich.py --dry-run        # preview without writing
    USDA_API_KEY=your_key python3 enrich.py
"""

import json
import os
import re
import sys
import time
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
import usda

HEALTH_LOG    = Path.home() / "data" / "health-log.jsonl"
ENRICHED_LOG  = Path.home() / "data" / "health-log-enriched.jsonl"
OLLAMA_URL    = "http://localhost:11434/api/generate"
EXTRACT_MODEL = "huihui_ai/qwen3-abliterated:4b"
DEEPSEEK_URL  = "https://api.deepseek.com/chat/completions"

DRY_RUN = "--dry-run" in sys.argv


# ── unit → approximate grams ──────────────────────────────────────────────────
# These are realistic averages, not exact — good enough for dietary tracking.
UNIT_TO_GRAMS = {
    "ml": 1.0,
    "l": 1000.0, "liter": 1000.0, "liters": 1000.0,
    "cup": 240.0, "cups": 240.0,
    "glass": 250.0, "glasses": 250.0,
    "bottle": 500.0, "bottles": 500.0,
    "sip": 10.0, "sips": 10.0,
    "g": 1.0, "gram": 1.0, "grams": 1.0,
    "kg": 1000.0,
    "slice": 28.0, "slices": 28.0,       # bread/cheese slice
    "piece": 100.0, "pieces": 100.0,      # last-resort fallback; LLM should prefer g
    "bowl": 250.0, "bowls": 250.0,        # standard bowl
    "plate": 350.0, "plates": 350.0,      # standard dinner plate
    "serving": 100.0, "servings": 100.0,
    "handful": 40.0, "handfuls": 40.0,
    "bite": 15.0, "bites": 15.0,
    "donut": 50.0, "donuts": 50.0,
    "tablespoon": 15.0, "tablespoons": 15.0, "tbsp": 15.0,
    "teaspoon": 5.0, "teaspoons": 5.0, "tsp": 5.0,
    "spoon": 15.0, "spoons": 15.0,
}


_UNIT_NAMES = "|".join(re.escape(u) for u in sorted(UNIT_TO_GRAMS, key=len, reverse=True))
_ITEM_RE = re.compile(
    rf'^(?:(\d+(?:\.\d+)?)\s+({_UNIT_NAMES})\s+)?(.+)$', re.IGNORECASE
)

def parse_item_string(s: str) -> dict:
    """Parse '1 piece apple' or '2 slices bread' → {name, amount, unit}."""
    m = _ITEM_RE.match(s.strip())
    if not m:
        return {"name": s.strip(), "amount": None, "unit": None}
    amount_str, unit, name = m.groups()
    return {
        "name": name.strip(),
        "amount": float(amount_str) if amount_str else None,
        "unit": unit.lower() if unit else None,
    }


def weight_grams(amount, unit: str | None) -> float | None:
    if amount is None or unit is None:
        return None
    factor = UNIT_TO_GRAMS.get(str(unit).lower())
    return round(float(amount) * factor, 1) if factor else None


# ── LLM-based item extraction ─────────────────────────────────────────────────

_EXTRACT_PROMPT = (
    'Extract food items from this message. Return JSON with key "items".\n'
    'Each item: {{"name": "food name", "amount": number_or_null, "unit": "unit_or_null"}}\n'
    'Allowed units: g, kg, ml, l, cup, glass, bowl, plate, slice, piece, serving, bite, donut, spoon, tablespoon, teaspoon\n'
    'For whole foods (fruits, vegetables, eggs, bread items), estimate the typical gram weight '
    'and use unit="g" — do not use unit="piece". '
    'Examples: apple→182g | banana→120g | egg→50g | grape→5g | orange→130g | '
    'strawberry→12g | kiwi→70g | peach→150g | slice of bread→30g.\n'
    'Only fall back to unit="piece" when you truly cannot estimate grams.\n'
    '"a bowl"→amount=1,unit="bowl" | "a few slices"→amount=3,unit="slice" | '
    '"one"/"a"→amount=1 | "some"→amount=null,unit=null\n'
    'When a homemade or composite dish lists its ingredients with proportions '
    '(e.g. "it\'s 50%% lentils, 50%% cocoa"), split into one item per ingredient and '
    'divide the stated portion by the proportion. '
    'Example: "5 spoons of a cake that\'s 50%% lentils and 50%% cocoa" → '
    '[{{"name":"lentils","amount":2.5,"unit":"spoon"}}, '
    '{{"name":"cocoa powder","amount":2.5,"unit":"spoon"}}]. '
    'If a dish has an ingredient list but no proportions, split into equal parts.\n'
    'Skip water. Strip adjectives (melted/spicy/grilled/fried/fresh) from food names.\n\n'
    'Message: "{text}"\n\nJSON:'
)


def _parse_items(raw_json: str) -> list[dict]:
    try:
        parsed = json.loads(raw_json)
        items = parsed.get("items", parsed) if isinstance(parsed, dict) else parsed
        if isinstance(items, list):
            return [i for i in items if isinstance(i, dict) and i.get("name")]
    except Exception:
        pass
    return []


def _extract_via_ollama(text: str) -> list[dict] | None:
    """Returns list (possibly empty) on success, None on connection error."""
    prompt = _EXTRACT_PROMPT.format(text=text)
    payload = {
        "model": EXTRACT_MODEL,
        "prompt": prompt,
        "stream": False,
        "format": "json",
        "options": {"temperature": 0, "top_k": 1, "num_predict": 300},
    }
    try:
        req = urllib.request.Request(
            OLLAMA_URL,
            data=json.dumps(payload).encode(),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with urllib.request.urlopen(req, timeout=15) as r:
            return _parse_items(json.loads(r.read()).get("response", "{}"))
    except OSError:
        return None  # Ollama not running
    except Exception as e:
        print(f"  [llm/ollama] failed: {e}")
        return None


def _extract_via_gemini(text: str) -> list[dict] | None:
    """Calls Gemini Flash Lite (free tier) — primary cloud fallback when Ollama is unavailable."""
    api_key = os.environ.get("GEMINI_API_KEY", "")
    if not api_key:
        try:
            secrets = Path.home() / ".openclaw" / "secrets.json"
            api_key = json.loads(secrets.read_text()).get("GEMINI_API_KEY", "")
        except Exception:
            pass
    if not api_key:
        return None
    payload = {
        "contents": [{"parts": [{"text": _EXTRACT_PROMPT.format(text=text)}]}],
        "generationConfig": {
            "response_mime_type": "application/json",
            "maxOutputTokens": 300,
            "temperature": 0,
        },
    }
    try:
        url = (
            "https://generativelanguage.googleapis.com/v1beta/models"
            f"/gemini-flash-lite-latest:generateContent?key={api_key}"
        )
        req = urllib.request.Request(
            url,
            data=json.dumps(payload).encode(),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with urllib.request.urlopen(req, timeout=30) as r:
            data = json.loads(r.read())
            content = data["candidates"][0]["content"]["parts"][0]["text"]
            return _parse_items(content)
    except Exception as e:
        print(f"  [llm/gemini] failed: {e}")
        return None


def _extract_via_deepseek(text: str) -> list[dict]:
    api_key = os.environ.get("DEEPSEEK_API_KEY", "")
    if not api_key:
        return []
    prompt = _EXTRACT_PROMPT.format(text=text)
    payload = {
        "model": "deepseek-chat",
        "messages": [{"role": "user", "content": prompt}],
        "response_format": {"type": "json_object"},
        "max_tokens": 300,
        "temperature": 0,
    }
    try:
        req = urllib.request.Request(
            DEEPSEEK_URL,
            data=json.dumps(payload).encode(),
            headers={
                "Content-Type": "application/json",
                "Authorization": f"Bearer {api_key}",
            },
            method="POST",
        )
        with urllib.request.urlopen(req, timeout=30) as r:
            data = json.loads(r.read())
            content = data["choices"][0]["message"]["content"]
            return _parse_items(content)
    except Exception as e:
        print(f"  [llm/deepseek] failed: {e}")
        return []


def extract_items_llm(text: str) -> list[dict]:
    """Extract food items: Ollama (local) → Gemini Flash (cloud free) → DeepSeek (fallback)."""
    result = _extract_via_ollama(text)
    if result is not None:
        return result
    print("  [llm] Ollama unavailable, trying Gemini...")
    result = _extract_via_gemini(text)
    if result is not None:
        return result
    print("  [llm] Gemini unavailable, trying DeepSeek...")
    return _extract_via_deepseek(text)


# ── file helpers ──────────────────────────────────────────────────────────────

def load_jsonl(path: Path) -> list[dict]:
    if not path.exists():
        return []
    entries = []
    with open(path) as f:
        for line in f:
            line = line.strip()
            if line:
                try:
                    entries.append(json.loads(line))
                except json.JSONDecodeError:
                    pass
    return entries


def already_enriched_ts(enriched: list[dict]) -> set:
    done = set()
    for e in enriched:
        tn = e.get("total_nutrition")
        if tn and "calories_kcal" in tn:  # fully enriched = has macros incl. calories
            done.add(e["ts"])
        elif "nutrition" in e and any(n.get("usda_match") for n in e.get("nutrition", [])):
            done.add(e["ts"])
    return done


# ── enrichment ────────────────────────────────────────────────────────────────

def enrich_entry(entry: dict) -> dict:
    notes    = entry.get("notes", "")
    raw_items = entry.get("items", [])

    # Step 1: structured extraction via LLM
    _UNINFORMATIVE = {"", "logged from photo", "logged from image"}
    llm_text = notes if notes and notes.lower() not in _UNINFORMATIVE else ""
    if not llm_text and raw_items:
        llm_text = ", ".join(str(i) for i in raw_items if i)
    print(f"  Extracting via LLM...")
    extracted = extract_items_llm(llm_text) if llm_text else []

    if not extracted:
        # fallback: parse item strings like "1 piece apple" → structured dict
        extracted = [
            parse_item_string(str(item))
            for item in raw_items
            if isinstance(item, str) and str(item).lower() not in ("water", "protein milk")
        ]

    if not extracted:
        return entry

    print(f"  Got: {extracted}")

    # Step 2: USDA lookup + scale to actual portion
    item_results: list[dict] = []
    total_nutrition: dict[str, float] = {}

    for item_data in extracted:
        name   = (item_data.get("name") or "").strip()
        amount = item_data.get("amount")
        unit   = item_data.get("unit")

        if not name or name.lower() in ("water", "protein milk"):
            continue

        weight_g = weight_grams(amount, unit)
        print(f"  → {name!r}  {amount} {unit}  =  {weight_g}g")

        result = None
        for attempt in range(3):
            result = usda.lookup(name)
            if result is not None:
                break
            if attempt < 2:
                wait = 2 ** (attempt + 1)
                print(f"    retry in {wait}s...")
                time.sleep(wait)
        time.sleep(1.0)  # stay under ~60 req/min

        if result:
            per_100g = result["per_100g"]
            # use actual weight if known, else assume 100g as rough default
            scale_g = weight_g if weight_g else 100.0
            actual = {k: round(v * scale_g / 100, 2) for k, v in per_100g.items()}
            if weight_g:
                print(f"    {result['usda_match']} × {weight_g}g  →  {actual.get('calories_kcal', '?')} kcal")
            else:
                print(f"    {result['usda_match']} (no portion — using 100g default)  →  {actual.get('calories_kcal', '?')} kcal")
            for k, v in actual.items():
                total_nutrition[k] = round(total_nutrition.get(k, 0) + v, 2)

            item_results.append({
                "name": name,
                "amount": amount,
                "unit": unit,
                "weight_g": weight_g,
                "usda_match": result["usda_match"],
                "usda_data_type": result["usda_data_type"],
                "per_100g": per_100g,      # always keep raw per-100g for reference
                "nutrition": actual,        # scaled to actual portion (or per-100g if unknown)
                "nutrition_is_per_100g": weight_g is None,
            })
        else:
            print(f"    not found in USDA")
            item_results.append({
                "name": name, "amount": amount, "unit": unit,
                "weight_g": weight_g, "usda_match": None,
            })

    if not any(i.get("usda_match") for i in item_results):
        return entry  # all failed — don't mark as enriched

    return {
        **entry,
        "items": item_results,
        "total_nutrition": total_nutrition,  # actual kcal/mg/g for this meal
    }


# ── main ──────────────────────────────────────────────────────────────────────

def main():
    all_entries  = load_jsonl(HEALTH_LOG)
    enriched     = load_jsonl(ENRICHED_LOG)
    done_ts      = already_enriched_ts(enriched)

    meal_entries = [e for e in all_entries if e.get("kind") == "meal"]
    to_enrich    = [e for e in meal_entries if e.get("ts") not in done_ts]

    print(f"Health log: {len(all_entries)} total, {len(meal_entries)} meals")
    print(f"Already enriched: {len(done_ts)}")
    print(f"To enrich now: {len(to_enrich)}")

    if not to_enrich:
        print("Nothing to do.")
        return

    new_enriched = []
    for i, entry in enumerate(to_enrich, 1):
        print(f"\n[{i}/{len(to_enrich)}] {entry.get('ts')}")
        print(f"  Notes: {entry.get('notes', '')[:100]}")
        new_enriched.append(enrich_entry(entry))

    # deduplicate by ts — new always overwrites old (re-enrichment)
    merged = {e["ts"]: e for e in enriched}
    for e in new_enriched:
        merged[e["ts"]] = e
    all_enriched = sorted(merged.values(), key=lambda e: e.get("ts", ""))

    if DRY_RUN:
        print("\n--- DRY RUN (not writing) ---")
        for e in new_enriched[:2]:
            print(json.dumps(e, indent=2))
        return

    ENRICHED_LOG.parent.mkdir(parents=True, exist_ok=True)
    with open(ENRICHED_LOG, "w") as f:
        for e in all_enriched:
            f.write(json.dumps(e) + "\n")

    print(f"\nWrote {len(all_enriched)} entries to {ENRICHED_LOG}")


if __name__ == "__main__":
    main()
