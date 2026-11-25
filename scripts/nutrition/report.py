"""
Health report generator.
Reads health-log.jsonl + health-log-enriched.jsonl and produces a
structured Markdown report covering meals, hydration, workouts, and nutrition.

Usage:
    python3 report.py                  # last 7 days
    python3 report.py --period monthly # last 30 days
    python3 report.py --period yearly  # last 365 days
    python3 report.py --doctor         # clinical tone, save as .md file
"""

import json
import sys
from collections import defaultdict
from datetime import datetime, timezone, timedelta
from pathlib import Path

HEALTH_LOG      = Path.home() / "data" / "health-log.jsonl"
ENRICHED_LOG    = Path.home() / "data" / "health-log-enriched.jsonl"
REPORT_OUT      = Path.home() / "data" / "health-report.md"

PERIOD_DAYS = {"daily": 1, "weekly": 7, "monthly": 30, "yearly": 365}

PERIOD   = "weekly"
DOCTOR   = "--doctor" in sys.argv
for arg in sys.argv[1:]:
    if arg in PERIOD_DAYS:
        PERIOD = arg
    elif arg.startswith("--period="):
        PERIOD = arg.split("=")[1]

DAYS = PERIOD_DAYS.get(PERIOD, 7)


# ── helpers ──────────────────────────────────────────────────────────────────

def load_jsonl(path):
    if not path.exists():
        return []
    entries = []
    with open(path) as f:
        for line in f:
            line = line.strip()
            if line:
                try:
                    entries.append(json.loads(line))
                except Exception:
                    pass
    return entries


def parse_ts(ts_str):
    if not ts_str:
        return None
    ts_str = str(ts_str).strip()
    for fmt in (
        "%Y-%m-%dT%H:%M:%S.%f%z",
        "%Y-%m-%dT%H:%M:%S%z",
        "%Y-%m-%dT%H:%M:%S.%fZ",
        "%Y-%m-%dT%H:%M:%SZ",
        "%Y-%m-%d",
    ):
        try:
            dt = datetime.strptime(ts_str, fmt)
            if dt.tzinfo is None:
                dt = dt.replace(tzinfo=timezone.utc)
            return dt
        except ValueError:
            continue
    return None


def in_period(entry, since):
    dt = parse_ts(entry.get("ts"))
    return dt and dt >= since


# ── load data ─────────────────────────────────────────────────────────────────

now    = datetime.now(timezone.utc)
since  = now - timedelta(days=DAYS)

all_entries      = load_jsonl(HEALTH_LOG)
enriched_entries = load_jsonl(ENRICHED_LOG)

# build lookup: ts → enriched entry (support both old and new schema)
enriched_by_ts = {
    e["ts"]: e for e in enriched_entries
    if "total_nutrition" in e or "nutrition" in e
}

# filter to period
period_entries = [e for e in all_entries if in_period(e, since)]

meals    = [e for e in period_entries if e.get("kind") == "meal"]
waters   = [e for e in period_entries if e.get("kind") == "water"]
proteins = [e for e in period_entries if e.get("kind") == "protein_milk"]
workouts = [e for e in period_entries if e.get("kind") == "workout"]
vitamins = [e for e in period_entries if e.get("kind") == "vitamins"]


# ── nutrition aggregation ─────────────────────────────────────────────────────

def get_meal_nutrition(entry) -> dict:
    """Return actual nutrition dict for a meal (real mg/g/kcal for portions eaten)."""
    enriched = enriched_by_ts.get(entry.get("ts"))
    if not enriched:
        return {}
    # new schema: total_nutrition is already aggregated and portion-scaled
    if "total_nutrition" in enriched:
        return enriched["total_nutrition"]
    # old schema: sum per_100g values across items (less accurate)
    result: dict = {}
    for n in enriched.get("nutrition", []):
        for k, v in n.get("per_100g", {}).items():
            result[k] = round(result.get(k, 0) + v, 2)
    return result


def get_meal_food_names(entry) -> list[str]:
    """Return food names for display in the daily log."""
    enriched = enriched_by_ts.get(entry.get("ts"))
    if enriched:
        items = enriched.get("items", [])
        names = []
        for item in items:
            if isinstance(item, dict):
                names.append(item.get("usda_match") or item.get("name", "?"))
            else:
                names.append(str(item))
        return names
    # fallback to raw items
    return [str(i) for i in entry.get("items", [])]


NUTRIENT_LABELS = {
    "calories_kcal": ("Calories",    "kcal"),
    "protein_g":     ("Protein",     "g"),
    "fat_g":         ("Fat",         "g"),
    "carbs_g":       ("Carbs",       "g"),
    "fiber_g":       ("Fiber",       "g"),
    "sugar_g":       ("Sugar",       "g"),
    "calcium_mg":    ("Calcium",     "mg"),
    "iron_mg":       ("Iron",        "mg"),
    "sodium_mg":     ("Sodium",      "mg"),
    "vitamin_c_mg":  ("Vitamin C",   "mg"),
    "potassium_mg":  ("Potassium",   "mg"),
    "sat_fat_g":     ("Sat. Fat",    "g"),
}

# aggregate actual nutrition per day (real portions, not per-100g estimates)
daily_nutrition = defaultdict(lambda: defaultdict(float))
daily_foods = defaultdict(list)

for meal in meals:
    dt = parse_ts(meal.get("ts"))
    if not dt:
        continue
    day = dt.strftime("%Y-%m-%d")
    nut = get_meal_nutrition(meal)
    for key, val in nut.items():
        daily_nutrition[day][key] += val
    daily_foods[day].extend(get_meal_food_names(meal))

# overall averages
all_days_with_data = list(daily_nutrition.keys())
num_days_with_data = max(len(all_days_with_data), 1)

avg_nutrition = {}
for key in NUTRIENT_LABELS:
    total = sum(daily_nutrition[d].get(key, 0) for d in all_days_with_data)
    avg_nutrition[key] = round(total / num_days_with_data, 1)


# ── hydration stats ───────────────────────────────────────────────────────────

water_by_day = defaultdict(int)
for w in waters:
    dt = parse_ts(w.get("ts"))
    if dt:
        water_by_day[dt.strftime("%Y-%m-%d")] += 1

protein_by_day = defaultdict(int)
for p in proteins:
    dt = parse_ts(p.get("ts"))
    if dt:
        protein_by_day[dt.strftime("%Y-%m-%d")] += 1

vitamins_by_day = defaultdict(int)
for v in vitamins:
    dt = parse_ts(v.get("ts"))
    if dt:
        vitamins_by_day[dt.strftime("%Y-%m-%d")] += 1

days_with_water    = len([d for d, c in water_by_day.items() if c > 0])
avg_water_per_day  = round(sum(water_by_day.values()) / max(DAYS, 1), 1)
days_with_vitamins = len([d for d, c in vitamins_by_day.items() if c > 0])


# ── workout stats ─────────────────────────────────────────────────────────────

workout_by_day = defaultdict(int)
for w in workouts:
    dt = parse_ts(w.get("ts"))
    if dt:
        workout_by_day[dt.strftime("%Y-%m-%d")] += 1

total_workouts   = len(workout_by_day)
target_workouts  = DAYS // 2  # every other day
workout_rate_pct = round(total_workouts / max(target_workouts, 1) * 100)


# ── report builder ────────────────────────────────────────────────────────────

lines = []

def h(text, level=2):
    lines.append(f"\n{'#' * level} {text}\n")

def p(text):
    lines.append(text)

def table(headers, rows):
    widths = [max(len(str(r[i])) for r in ([headers] + rows)) for i in range(len(headers))]
    fmt = " | ".join(f"{{:<{w}}}" for w in widths)
    lines.append(fmt.format(*headers))
    lines.append("-+-".join("-" * w for w in widths))
    for row in rows:
        lines.append(fmt.format(*[str(c) for c in row]))
    lines.append("")


# Title
period_label = PERIOD.capitalize()
date_from = since.strftime("%d %b %Y")
date_to   = now.strftime("%d %b %Y")

lines.append(f"# Jellyfish Health Report — {period_label}")
lines.append(f"**Period:** {date_from} → {date_to}  ")
lines.append(f"**Generated:** {now.strftime('%d %b %Y %H:%M UTC')}  ")
if DOCTOR:
    lines.append(f"**Patient note:** Data auto-logged via chat. Nutritional values per 100g from USDA FoodData Central.  ")
lines.append("")


# Summary
h("Summary", 2)
p(f"- **Meals logged:** {len(meals)}")
p(f"- **Water check-ins:** {len(waters)} ({days_with_water} days with water logged, avg {avg_water_per_day}/day)")
p(f"- **Protein milk:** {len(proteins)} times")
p(f"- **Vitamins logged:** {len(vitamins)} times ({days_with_vitamins} days)")
p(f"- **Workouts:** {total_workouts} (target: {target_workouts} for {DAYS}-day period = {workout_rate_pct}% consistency)")
p("")


# Nutrition
h("Nutrition Averages (actual portions, per meal day)", 2)

if not all_days_with_data:
    p("_No enriched nutritional data for this period yet._")
else:
    rows = []
    for key, (label, unit) in NUTRIENT_LABELS.items():
        val = avg_nutrition.get(key, 0)
        if val > 0:
            rows.append((label, f"{val} {unit}"))
    table(["Nutrient", "Daily Average"], rows)

    if DOCTOR:
        p("_Note: values are USDA FoodData Central data scaled to reported portion sizes._")
        p("_Items logged without a portion (e.g. 'ate some pasta') use per-100g values as-is._")
        p("")


# Per-day breakdown
h("Daily Meal Log", 2)

if not meals:
    p("_No meals logged this period._")
else:
    meal_rows = []
    all_meal_days = sorted(set(
        parse_ts(m.get("ts")).strftime("%Y-%m-%d")
        for m in meals if parse_ts(m.get("ts"))
    ))
    for day in all_meal_days:
        day_meals = [m for m in meals if parse_ts(m.get("ts")) and parse_ts(m.get("ts")).strftime("%Y-%m-%d") == day]
        foods_logged = []
        for m in day_meals:
            foods_logged.extend(daily_foods.get(day, []) or [str(i) for i in m.get("items", [])])
        nut = daily_nutrition.get(day, {})
        cal = round(nut.get("calories_kcal", 0))
        prot = round(nut.get("protein_g", 0), 1)
        fib = round(nut.get("fiber_g", 0), 1)
        foods_str = ", ".join(foods_logged[:4]) + ("..." if len(foods_logged) > 4 else "")
        meal_rows.append((day, foods_str or "—", f"{cal} kcal" if cal else "—", f"{prot}g" if prot else "—", f"{fib}g" if fib else "—"))
    table(["Date", "Foods", "Calories", "Protein", "Fiber"], meal_rows)


# Hydration
h("Hydration", 2)

if not waters and not proteins and not vitamins:
    p("_No hydration data this period._")
else:
    hyd_rows = []
    all_hyd_days = sorted(set(
        list(water_by_day.keys()) + list(protein_by_day.keys()) + list(vitamins_by_day.keys())
    ))
    for day in all_hyd_days:
        w  = water_by_day.get(day, 0)
        pr = protein_by_day.get(day, 0)
        vi = vitamins_by_day.get(day, 0)
        flag = " !" if w == 0 else ""
        hyd_rows.append((day, w, pr, "yes" if vi else "—", flag))
    table(["Date", "Water", "Protein milk", "Vitamins", "Note"], hyd_rows)
    p(f"**Days with no water logged:** {DAYS - days_with_water} of {DAYS}")
    p("")


# Workouts
h("Workout Log", 2)

p(f"**Goal:** every other day ({target_workouts} workouts over {DAYS} days)")
p(f"**Achieved:** {total_workouts} workouts ({workout_rate_pct}%)")
if workouts:
    workout_days = sorted(set(
        parse_ts(w.get("ts")).strftime("%Y-%m-%d")
        for w in workouts if parse_ts(w.get("ts"))
    ))
    p(f"**Workout days:** {', '.join(workout_days)}")
else:
    p("_No workouts logged this period._")
p("")


# Doctor flags
if DOCTOR:
    h("Clinical Observations", 2)
    flags = []

    if avg_nutrition.get("fiber_g", 0) < 10:
        flags.append("⚠️ Low dietary fiber (avg <10g per logged meal day) — consider increasing vegetables, legumes, whole grains")
    if avg_nutrition.get("protein_g", 0) < 20:
        flags.append("⚠️ Low protein intake in logged meals — may reflect incomplete logging rather than true deficiency")
    if avg_water_per_day < 3:
        flags.append("⚠️ Hydration check-ins below 3/day — patient may be underhydrating on some days")
    if workout_rate_pct < 50:
        flags.append(f"⚠️ Workout consistency {workout_rate_pct}% of target — below recommended frequency")
    if days_with_water < DAYS // 2:
        flags.append(f"⚠️ Water was logged on only {days_with_water}/{DAYS} days — gaps in hydration tracking")

    if flags:
        for f in flags:
            p(f)
    else:
        p("✅ No major flags for this period.")
    p("")
    p("_This report was auto-generated from self-reported chat data. Not a substitute for clinical assessment._")


# ── output ────────────────────────────────────────────────────────────────────

report_text = "\n".join(lines)

if DOCTOR:
    REPORT_OUT.write_text(report_text)
    print(f"Report saved to {REPORT_OUT}")
else:
    print(report_text)
