"""
USDA FoodData Central lookup.
Returns nutritional data for a food query from the official USDA database.
Values are per 100g unless a serving size is found.

API key: free at https://fdc.nal.usda.gov/api-key-signup.html
Set env var USDA_API_KEY or pass api_key= directly.
DEMO_KEY works but is rate-limited (1000 req/hr).
"""

import os
import pathlib
import urllib.error
import urllib.parse
import urllib.request
import json

BASE_URL = "https://api.nal.usda.gov/fdc/v1"

# Common short/vague food names → better USDA search terms
FOOD_ALIASES = {
    "donut":         "glazed donut pastry",
    "donuts":        "glazed donut pastry",
    "doughnut":      "glazed donut pastry",
    "veggies":       "mixed vegetables cooked",
    "veggie":        "mixed vegetables cooked",
    "veg":           "mixed vegetables",
    "vegetable":     "mixed vegetables cooked",
    "vegetables":    "mixed vegetables cooked",
    "nuggets":       "chicken nuggets",
    "fries":         "french fries",
    "chips":         "potato chips",
    "pasta":         "pasta cooked",
    "rice":          "white rice cooked",
    "bread":         "white bread",
    "chicken":       "chicken breast cooked",
    "salad":         "garden salad",
    "pizza":         "cheese pizza",
    "burger":        "beef hamburger",
    "sandwich":      "turkey sandwich",
    "yogurt":        "plain yogurt",
    "milk":          "whole milk",
    "egg":           "scrambled egg",
    "eggs":          "scrambled eggs",
    "banana":        "banana raw",
    "apple":         "apple raw with skin",
    "green apple":   "apple raw with skin",
    "red apple":     "apple raw with skin",
    "lentil":        "lentils mature seeds cooked boiled",
    "lentils":       "lentils mature seeds cooked boiled",
    "green lentils": "lentils mature seeds cooked boiled",
    "red lentils":   "lentils mature seeds cooked boiled",
    "cocoa":         "cocoa powder unsweetened",
    "cocoa powder":  "cocoa powder unsweetened",
    "coconut cream": "coconut cream raw",
    "orange":        "orange raw",
    "soup":          "chicken soup",
    "oats":          "oatmeal cooked",
    "cereal":        "corn flakes cereal",
    "protein milk":  "protein shake milk",
    "kulen":         "dry cured pork sausage spicy",
    "kobasica":      "pork sausage",
}

# Nutrients we care about — USDA nutrient IDs
NUTRIENTS = {
    "calories_kcal":  {"names": ["Energy", "Energy (Atwater General Factors)", "Energy (Atwater Specific Factors)"], "unit": "KCAL"},
    "protein_g":      {"names": ["Protein"],                             "unit": "G"},
    "fat_g":          {"names": ["Total lipid (fat)"],                   "unit": "G"},
    "carbs_g":        {"names": ["Carbohydrate, by difference"],         "unit": "G"},
    "fiber_g":        {"names": ["Fiber, total dietary"],                "unit": "G"},
    "sugar_g":        {"names": ["Total Sugars", "Sugars, Total"],       "unit": "G"},
    "calcium_mg":     {"names": ["Calcium, Ca"],                         "unit": "MG"},
    "iron_mg":        {"names": ["Iron, Fe"],                            "unit": "MG"},
    "sodium_mg":      {"names": ["Sodium, Na"],                          "unit": "MG"},
    "vitamin_c_mg":   {"names": ["Vitamin C, total ascorbic acid"],      "unit": "MG"},
    "vitamin_d_iu":   {"names": ["Vitamin D (D2 + D3)"],                "unit": "IU"},
    "potassium_mg":   {"names": ["Potassium, K"],                        "unit": "MG"},
    "sat_fat_g":      {"names": ["Fatty acids, total saturated"],        "unit": "G"},
}

# Bonus scores by data type — Foundation/SR Legacy win decisively over Branded
# for whole foods; Branded only wins if it matches many more query words
DATA_TYPE_BONUS = {
    "Foundation": 10,
    "SR Legacy": 8,
    "Survey (FNDDS)": 2,
    "Branded": 0,
}


def _get_api_key(api_key=None):
    return api_key or os.environ.get("USDA_API_KEY", "DEMO_KEY")


def _get_gemini_key():
    key = os.environ.get("GEMINI_API_KEY", "")
    if not key:
        try:
            secrets = pathlib.Path.home() / ".openclaw" / "secrets.json"
            key = json.loads(secrets.read_text()).get("GEMINI_API_KEY", "")
        except Exception:
            pass
    return key


def _validate_match(original_query: str, usda_match: str, data_type: str, kcal: float | None) -> bool:
    """Ask Gemini Flash if this USDA match makes sense for the queried food.

    Only runs for Branded results — Foundation/SR Legacy/Survey are curated and
    trusted. Returns True (accept) or False (reject and retry). Fails open so a
    Gemini outage never blocks enrichment.
    """
    if data_type != "Branded":
        return True

    api_key = _get_gemini_key()
    if not api_key:
        return True

    kcal_str = f"{kcal} kcal/100g" if kcal is not None else "unknown kcal"
    prompt = (
        f'Food being looked up: "{original_query}". '
        f'USDA matched: "{usda_match}" ({data_type}, {kcal_str}). '
        f'Is this a reasonable nutritional match for the actual food? '
        f'Reply YES or NO only.'
    )
    payload = {
        "contents": [{"parts": [{"text": prompt}]}],
        "generationConfig": {"maxOutputTokens": 5, "temperature": 0},
    }
    try:
        url = (
            "https://generativelanguage.googleapis.com/v1beta/models"
            "/gemini-flash-lite-latest:generateContent?key=" + api_key
        )
        req = urllib.request.Request(
            url,
            data=json.dumps(payload).encode(),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with urllib.request.urlopen(req, timeout=15) as r:
            answer = json.loads(r.read())["candidates"][0]["content"]["parts"][0]["text"]
            verdict = answer.strip().upper()
            accepted = verdict.startswith("YES")
            if not accepted:
                print(f"  [usda/validate] Gemini rejected '{usda_match}' for '{original_query}' ({verdict})")
            return accepted
    except Exception as e:
        print(f"  [usda/validate] check failed ({e}), accepting anyway")
        return True


def _fetch(path, params):
    url = f"{BASE_URL}{path}?" + urllib.parse.urlencode(params)
    with urllib.request.urlopen(url, timeout=10) as r:
        return json.loads(r.read())


def _extract_nutrients(food_nutrients):
    result = {}
    for key, meta in NUTRIENTS.items():
        for n in food_nutrients:
            if n.get("nutrientName") in meta["names"] and n.get("unitName") == meta["unit"]:
                val = n.get("value")
                if val is not None:
                    result[key] = round(float(val), 2)
                    break
    return result


def _score_food(food, query):
    """Score a food result by relevance to the query."""
    desc = food.get("description", "").lower()
    query_words = query.lower().split()
    score = sum(1 for w in query_words if w in desc)
    dt = food.get("dataType", "")
    score += DATA_TYPE_BONUS.get(dt, -5)
    return score


def _search(query: str, key: str) -> list:
    try:
        data = _fetch("/foods/search", {"query": query, "api_key": key, "pageSize": 10})
        return data.get("foods", [])
    except urllib.error.HTTPError as e:
        if e.code == 429:
            print(f"  [usda] rate limited — wait a moment, then retry")
        else:
            print(f"  [usda] HTTP {e.code} fetching '{query}'")
        return []
    except Exception as e:
        print(f"  [usda] error fetching '{query}': {e}")
        return []


def lookup(food_name: str, api_key: str = None) -> dict | None:
    """Look up nutritional data for a food item.

    Returns a dict with nutritional values per 100g, or None if not found.
    Runs an AI sanity check on Branded results and retries with a more specific
    query if the match looks wrong.
    """
    original = food_name.lower().strip()
    resolved = FOOD_ALIASES.get(original, food_name)
    key = _get_api_key(api_key)

    foods = _search(resolved, key)
    if not foods:
        return None

    best = max(foods, key=lambda f: _score_food(f, resolved))
    nutrients = _extract_nutrients(best.get("foodNutrients", []))
    if not nutrients:
        return None

    # AI sanity check — only triggers for Branded results
    if not _validate_match(original, best.get("description", ""), best.get("dataType", ""), nutrients.get("calories_kcal")):
        retry_query = resolved + " whole food"
        retry_foods = _search(retry_query, key)
        if retry_foods:
            best = max(retry_foods, key=lambda f: _score_food(f, retry_query))
            retry_nutrients = _extract_nutrients(best.get("foodNutrients", []))
            if retry_nutrients:
                nutrients = retry_nutrients
                print(f"  [usda/validate] retry matched '{best.get('description')}' ({best.get('dataType')})")

    if not nutrients:
        return None

    return {
        "usda_match": best.get("description"),
        "usda_fdc_id": best.get("fdcId"),
        "usda_data_type": best.get("dataType"),
        "per_100g": nutrients,
    }


if __name__ == "__main__":
    import sys
    query = " ".join(sys.argv[1:]) or "glazed donut"
    print(f"Looking up: {query!r}")
    result = lookup(query)
    if result:
        print(f"Match: {result['usda_match']} ({result['usda_data_type']})")
        print(f"FDC ID: {result['usda_fdc_id']}")
        print("Per 100g:")
        for k, v in result["per_100g"].items():
            print(f"  {k}: {v}")
    else:
        print("Not found.")
