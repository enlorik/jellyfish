#!/usr/bin/env python3
"""
Generate a pastel health chart and upload it directly to Ana's Discord DM.

Usage:
    python3 report-send.py [daily|weekly|monthly]
"""

import json
import os
import sys
import tempfile
import urllib.error
import urllib.request
from collections import defaultdict
from datetime import datetime, timezone, timedelta
from pathlib import Path

try:
    import warnings
    import logging
    logging.getLogger("matplotlib").setLevel(logging.ERROR)
    warnings.filterwarnings("ignore", category=UserWarning, module="matplotlib")

    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    import matplotlib.patches as mpatches
    import matplotlib.ticker as mticker
    import numpy as np
except ImportError as e:
    print(f"matplotlib not available: {e}", file=sys.stderr)
    sys.exit(1)

HEALTH_LOG   = Path.home() / "data" / "health-log.jsonl"
ENRICHED_LOG = Path.home() / "data" / "health-log-enriched.jsonl"
DISCORD_API  = "https://discord.com/api/v10"
OWNER_ID     = "798103829844328498"

# ── nutrient daily reference values (FDA/USDA) ───────────────────────────────
DAILY_REF = {
    "vitamin_c_mg":  ("Vit. C",    "mg",  90.0),
    "calcium_mg":    ("Calcium",   "mg", 1300.0),
    "iron_mg":       ("Iron",      "mg",   18.0),
    "potassium_mg":  ("Potassium", "mg", 4700.0),
    "fiber_g":       ("Fiber",     "g",    28.0),
    "protein_g":     ("Protein",   "g",    50.0),
}

# ── Ana's personalized daily targets ─────────────────────────────────────────
# 28yo, 163cm, 58kg, goal 53kg, lightly active
# Mifflin-St Jeor BMR=1298, TDEE≈1784, 350kcal deficit → 1400kcal/day
ANA_DAILY_TARGETS = {
    "calories_kcal": 1400.0,
    "protein_g":      95.0,
    "carbs_g":       165.0,
    "fat_g":          40.0,
}

ARC_RINGS = [
    ("Calories", "calories_kcal", "kcal", "#C084FC", ANA_DAILY_TARGETS["calories_kcal"]),
    ("Protein",  "protein_g",     "g",    "#A78BFA", ANA_DAILY_TARGETS["protein_g"]),
    ("Carbs",    "carbs_g",       "g",    "#F472B6", ANA_DAILY_TARGETS["carbs_g"]),
    ("Fat",      "fat_g",         "g",    "#FB7185", ANA_DAILY_TARGETS["fat_g"]),
]

# ── pastel sugar palette ──────────────────────────────────────────────────────
BG        = "#FFF5F7"
CARD_BG   = "#FEF0F3"
PLUM      = "#C084FC"
ROSE      = "#FB7185"
LAVENDER  = "#A78BFA"
PINK      = "#F472B6"
DEEP      = "#4A1C40"
GRID      = "#F3E8F1"
TITLE_CLR = "#7C3AED"
FAINT     = "#E9D5FF"


# ── data helpers ──────────────────────────────────────────────────────────────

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
    for fmt in (
        "%Y-%m-%dT%H:%M:%S.%f%z",
        "%Y-%m-%dT%H:%M:%S%z",
        "%Y-%m-%dT%H:%M:%S.%fZ",
        "%Y-%m-%dT%H:%M:%SZ",
    ):
        try:
            dt = datetime.strptime(str(ts_str), fmt)
            if dt.tzinfo is None:
                dt = dt.replace(tzinfo=timezone.utc)
            return dt
        except ValueError:
            continue
    return None


def prep_data(period: str) -> dict:
    days = {"daily": 1, "weekly": 7, "monthly": 30}.get(period, 7)
    now  = datetime.now(timezone.utc)
    since = now - timedelta(days=days)

    all_entries      = load_jsonl(HEALTH_LOG)
    enriched_entries = load_jsonl(ENRICHED_LOG)
    enriched_by_ts   = {
        e["ts"]: e for e in enriched_entries
        if "total_nutrition" in e or "nutrition" in e
    }

    period_entries = [
        e for e in all_entries
        if (dt := parse_ts(e.get("ts"))) and dt >= since
    ]

    meals_by_day    = defaultdict(int)
    water_by_day    = defaultdict(int)
    milk_by_day     = defaultdict(int)
    vitamins_by_day = defaultdict(int)

    for e in period_entries:
        dt = parse_ts(e.get("ts"))
        if not dt:
            continue
        day  = dt.strftime("%Y-%m-%d")
        kind = e.get("kind")
        if kind == "meal":
            meals_by_day[day] += 1
        elif kind == "water":
            try:
                water_by_day[day] += int(float(e.get("amount") or 1)) or 1
            except (TypeError, ValueError):
                water_by_day[day] += 1
        if e.get("water_glasses"):
            try:
                water_by_day[day] += int(e.get("water_glasses") or 0)
            except (TypeError, ValueError):
                pass
        elif kind == "protein_milk":
            milk_by_day[day] += 1
        elif kind == "vitamins":
            vitamins_by_day[day] += 1

    # Nutrition averages (enriched, from meal entries only)
    daily_nut: dict[str, dict[str, float]] = defaultdict(lambda: defaultdict(float))
    for e in period_entries:
        if e.get("kind") != "meal":
            continue
        dt = parse_ts(e.get("ts"))
        if not dt:
            continue
        day = dt.strftime("%Y-%m-%d")
        enriched = enriched_by_ts.get(e.get("ts"))
        if not enriched:
            continue
        nut: dict[str, float] = enriched.get("total_nutrition") or {}
        if not nut:
            for n in enriched.get("nutrition", []):
                for k, v in n.get("per_100g", {}).items():
                    nut[k] = nut.get(k, 0) + v
        for k, v in nut.items():
            daily_nut[day][k] += v

    avg_nut: dict[str, float] = {}
    total_nut: dict[str, float] = {}
    days_with_nut = list(daily_nut.keys())
    if days_with_nut:
        all_keys = set(k for d in days_with_nut for k in daily_nut[d])
        for key in all_keys:
            t = sum(daily_nut[d].get(key, 0) for d in days_with_nut)
            total_nut[key] = round(t, 2)
            avg_nut[key]   = round(t / len(days_with_nut), 1)

    # food names per day — from raw items/notes, no enrichment needed
    foods_by_day: dict[str, list[str]] = defaultdict(list)
    for e in period_entries:
        if e.get("kind") != "meal":
            continue
        dt = parse_ts(e.get("ts"))
        if not dt:
            continue
        day = dt.strftime("%Y-%m-%d")
        raw = e.get("items") or []
        if raw:
            foods_by_day[day].extend(str(i).strip() for i in raw if i)
        elif e.get("notes"):
            foods_by_day[day].append(e["notes"][:60])

    return {
        "days":          days,
        "now":           now,
        "since":         since,
        "period":        period,
        "meals_by_day":    meals_by_day,
        "water_by_day":    water_by_day,
        "milk_by_day":     milk_by_day,
        "vitamins_by_day": vitamins_by_day,
        "foods_by_day":    dict(foods_by_day),
        "avg_nut":         avg_nut,
        "nut_by_day":      {d: dict(v) for d, v in daily_nut.items()},
        "total_nut":       total_nut,
        "total_meals":    sum(meals_by_day.values()),
        "total_water":    sum(water_by_day.values()),
        "total_milk":     sum(milk_by_day.values()),
        "total_vitamins": sum(vitamins_by_day.values()),
    }


# ── chart builders ────────────────────────────────────────────────────────────

def _style_ax(ax, title: str | None = None):
    ax.set_facecolor(BG)
    ax.spines["top"].set_visible(False)
    ax.spines["right"].set_visible(False)
    ax.spines["left"].set_color(FAINT)
    ax.spines["bottom"].set_color(FAINT)
    ax.tick_params(colors=DEEP, labelsize=9)
    ax.yaxis.grid(True, color=GRID, linewidth=0.7, zorder=0)
    ax.set_axisbelow(True)
    if title:
        ax.set_title(title, color=TITLE_CLR, fontsize=11, fontweight="bold", pad=8)


def add_nutrient_panel(ax, total_nut: dict, days: int):
    """
    Draw horizontal % of recommended bars in ax.
    Each bar = actual / (days × daily_ref) × 100.
    Shows actual taken, target for the period, and % as a label.
    """
    ax.set_facecolor(BG)
    ax.spines["top"].set_visible(False)
    ax.spines["right"].set_visible(False)
    ax.spines["left"].set_visible(False)
    ax.spines["bottom"].set_color(FAINT)
    ax.set_axisbelow(True)

    if not total_nut:
        ax.text(0.5, 0.5, "nutrition from food: not yet enriched\n(enrichment runs automatically each Sunday)",
                ha="center", va="center", fontsize=8.5, color=DEEP, alpha=0.7,
                style="italic", transform=ax.transAxes)
        ax.set_yticks([])
        ax.set_xticks([])
        return

    rows = []
    for key, (label, unit, daily) in DAILY_REF.items():
        actual  = total_nut.get(key, 0.0)
        target  = daily * days
        pct     = (actual / target * 100) if target > 0 else 0.0
        rows.append((label, unit, actual, target, pct))

    n = len(rows)
    y = np.arange(n)
    bar_h = 0.55

    for i, (label, unit, actual, target, pct) in enumerate(rows):
        # background track (100%)
        ax.barh(i, 100, bar_h, color=GRID, zorder=2)
        # filled bar — cap display at 120% so a 200% bar doesn't crowd the labels
        fill_pct  = min(pct, 120.0)
        bar_color = LAVENDER if pct >= 80 else (PLUM if pct >= 50 else ROSE)
        ax.barh(i, fill_pct, bar_h, color=bar_color, zorder=3, alpha=0.85)

        # right-side label: "actual / target unit  (xx%)"
        def fmt(v, u):
            return f"{int(v)}{u}" if u == "mg" or v >= 10 else f"{v:.1f}{u}"
        right_label = f"{fmt(actual, unit)} / {fmt(target, unit)}   {pct:.0f}%"
        ax.text(122, i, right_label, va="center", fontsize=7.5, color=DEEP)

    ax.set_yticks(y)
    ax.set_yticklabels([r[0] for r in rows], fontsize=8, color=DEEP)
    ax.set_xlim(0, 175)
    ax.set_xticks([0, 25, 50, 75, 100])
    ax.set_xticklabels(["0%", "25%", "50%", "75%", "100%"], fontsize=7, color=DEEP)
    ax.xaxis.grid(True, color=GRID, linewidth=0.6, zorder=0)
    ax.tick_params(axis="y", length=0)
    ax.axvline(100, color=FAINT, linewidth=1.2, linestyle="--", zorder=4)
    ax.set_title("nutrients from food  (% of recommended)", color=DEEP,
                 fontsize=8.5, fontweight="normal", pad=5, loc="left")


def add_food_journal_panel(ax, foods_by_day: dict, day_list: list, labels: list):
    """Compact text list: one row per day that had meals logged."""
    ax.set_facecolor(BG)
    for spine in ax.spines.values():
        spine.set_visible(False)
    ax.set_xticks([])
    ax.set_yticks([])

    rows = []
    for day, lbl in zip(day_list, labels):
        foods = foods_by_day.get(day, [])
        if not foods:
            continue
        seen, unique = set(), []
        for f in foods:
            fl = str(f).lower().strip()
            if fl and fl not in seen:
                seen.add(fl)
                unique.append(str(f).strip())
        if unique:
            rows.append((lbl or day[-5:], unique[:5]))

    if not rows:
        ax.text(0.5, 0.5, "no meals logged this period yet",
                ha="center", va="center", fontsize=8, color=DEEP,
                alpha=0.45, style="italic", transform=ax.transAxes)
    else:
        n = len(rows)
        for i, (lbl, foods) in enumerate(rows):
            y = 1 - (i + 0.65) / n
            ax.text(0.0, y, lbl,
                    ha="left", va="center", fontsize=8,
                    color=PLUM, fontweight="bold",
                    transform=ax.transAxes)
            ax.text(0.22, y, "  ·  ".join(foods),
                    ha="left", va="center", fontsize=8,
                    color=DEEP, transform=ax.transAxes)

    ax.set_title("what you ate", color=DEEP, fontsize=8.5,
                 fontweight="normal", pad=5, loc="left")


def make_weekly_card(data: dict) -> plt.Figure:
    """Portrait nutrition card: macro arc rings + day heatmap + food journal."""
    days_count = data["days"]
    now        = data["now"]
    total_nut  = data["total_nut"]
    has_nut    = bool(total_nut)

    day_list = [
        (now - timedelta(days=i)).strftime("%Y-%m-%d")
        for i in range(days_count - 1, -1, -1)
    ]
    if days_count <= 7:
        labels = [(now - timedelta(days=i)).strftime("%a")
                  for i in range(days_count - 1, -1, -1)]
    elif days_count <= 14:
        labels = [(now - timedelta(days=i)).strftime("%d/%m")
                  for i in range(days_count - 1, -1, -1)]
    else:
        labels = []
        for i in range(days_count - 1, -1, -1):
            d = now - timedelta(days=i)
            labels.append(d.strftime("%d") if (d.day % 5 == 0 or i in (0, days_count - 1)) else "")

    # food journal: last 14 days max
    food_days   = day_list[-14:]  if days_count > 14 else day_list
    food_labels = labels[-14:]    if days_count > 14 else labels
    n_food_rows = len([d for d in food_days if data["foods_by_day"].get(d)])
    food_h      = max(0.8, n_food_rows * 0.22 + 0.4)

    fig, (ax_arc, ax_days, ax_food) = plt.subplots(
        3, 1,
        figsize=(9, 11.5),
        facecolor=BG,
        gridspec_kw={"height_ratios": [2.5, 0.75, food_h], "hspace": 0.1},
    )

    # ── Zone 1: macro arc rings ───────────────────────────────────────────────
    # Four concentric arcs: Calories, Protein, Carbs, Fat.
    # Each sweeps 270° CCW from the bottom-right (315°) to bottom-left (225°),
    # filled to actual / weekly-target × 270°. Gap sits at the bottom.
    ax_arc.set_facecolor(BG)
    ax_arc.set_aspect("equal", adjustable="box")
    ax_arc.set_xlim(-1.25, 1.25)
    ax_arc.set_ylim(-1.25, 1.25)
    ax_arc.axis("off")

    RING_OUTER = 0.90
    RING_W     = 0.13
    RING_GAP   = 0.04
    _ABBREV    = ["cal", "prot", "carbs", "fat"]

    for i, (label, key, unit, color, daily_ref) in enumerate(ARC_RINGS):
        r      = RING_OUTER - i * (RING_W + RING_GAP)
        actual = total_nut.get(key, 0.0)
        target = daily_ref * days_count
        pct    = min(actual / target, 1.0) if target > 0 else 0.0

        # background track
        ax_arc.add_patch(mpatches.Wedge(
            (0, 0), r, 315, 225,
            width=RING_W, facecolor=GRID, edgecolor="none", zorder=2,
        ))
        # fill arc
        if pct > 0.005:
            ax_arc.add_patch(mpatches.Wedge(
                (0, 0), r, 315, 315 + pct * 270,
                width=RING_W, facecolor=color, edgecolor="none",
                alpha=0.88, zorder=3,
            ))

        # gap-bottom name label: angle=270° is in the unfilled gap, never occluded
        mid_r = r - RING_W / 2
        ax_arc.text(0, -mid_r, _ABBREV[i],
                   ha="center", va="center", fontsize=6,
                   color=color, fontweight="bold", zorder=6)

        # legend: pushed below gap labels, shows daily avg vs target
        col_x = -1.10 + (i % 2) * 1.20
        row_y = -0.96 - (i // 2) * 0.18
        if has_nut and target > 0:
            avg     = actual / days_count
            avg_str = f"{int(avg):,}" if unit == "kcal" else f"{avg:.0f}"
            tgt_str = f"{int(daily_ref):,}" if unit == "kcal" else f"{daily_ref:.0f}"
            ax_arc.text(col_x, row_y,
                       f"{label}  {avg_str}/{tgt_str} {unit}/day  ({pct * 100:.0f}%)",
                       ha="left", va="center", fontsize=7.5,
                       color=color, alpha=0.9, zorder=5)
        else:
            ax_arc.text(col_x, row_y, label,
                       ha="left", va="center", fontsize=7.5,
                       color=color, alpha=0.45, zorder=5)

    # center: calorie total (or placeholder)
    cal_actual = total_nut.get("calories_kcal", 0)
    if has_nut and cal_actual > 0:
        ax_arc.text(0, 0.09, f"{int(cal_actual):,}",
                   ha="center", va="center", fontsize=24,
                   fontweight="bold", color=DEEP, zorder=5)
        ax_arc.text(0, -0.13, "kcal this week",
                   ha="center", va="center", fontsize=8,
                   color=DEEP, alpha=0.5, zorder=5)
    else:
        ax_arc.text(0, 0, "awaiting\nenrichment",
                   ha="center", va="center", fontsize=9,
                   style="italic", color=DEEP, alpha=0.35, zorder=5)

    # week label at top
    period_str = data["since"].strftime("%-d %b") + " – " + now.strftime("%-d %b %Y")
    ax_arc.text(0, 1.17, f"weekly  ·  {period_str}",
               ha="center", va="center", fontsize=9,
               color=TITLE_CLR, fontweight="bold", zorder=5)

    # ── Zone 2: activity heatmap strip ───────────────────────────────────────
    ax_days.set_facecolor(BG)
    ax_days.set_xlim(-0.7, days_count)
    ax_days.set_ylim(0, 4.1)
    ax_days.axis("off")

    # row labels
    ax_days.text(-0.35, 2.95, "meals",  ha="right", va="center", fontsize=6.5, color=PLUM,     alpha=0.6)
    ax_days.text(-0.35, 1.95, "water",  ha="right", va="center", fontsize=6.5, color=ROSE,     alpha=0.6)
    ax_days.text(-0.35, 0.95, "supps",  ha="right", va="center", fontsize=6.5, color=LAVENDER, alpha=0.6)

    cell_w = min(0.80, 0.90 / max(days_count / 7, 1))

    for col, (day, lbl) in enumerate(zip(day_list, labels)):
        meals_v    = min(data["meals_by_day"].get(day, 0) / 3, 1.0)
        water_v    = min(data["water_by_day"].get(day, 0) / 6, 1.0)
        vitamins_v = 1.0 if data["vitamins_by_day"].get(day, 0) > 0 else 0.0
        x0 = col + (1 - cell_w) / 2

        for row_y, val, color in [
            (2.55, meals_v,    PLUM),
            (1.55, water_v,    ROSE),
            (0.55, vitamins_v, LAVENDER),
        ]:
            ax_days.add_patch(mpatches.FancyBboxPatch(
                (x0, row_y), cell_w, 0.70,
                boxstyle="round,pad=0.04",
                facecolor=color, alpha=max(val * 0.88, 0.07),
                edgecolor="none", zorder=2,
            ))

        if lbl:
            ax_days.text(col + 0.5, 3.75, lbl,
                        ha="center", va="center", fontsize=8,
                        color=PLUM if meals_v > 0.5 else DEEP,
                        fontweight="bold" if meals_v > 0.5 else "normal")

    # ── Zone 3: food journal ─────────────────────────────────────────────────
    add_food_journal_panel(ax_food, data["foods_by_day"], food_days, food_labels)

    return fig


def make_bar_chart(data: dict) -> plt.Figure:
    """Grouped bar chart (top) + nutrient % panel (bottom) for weekly or monthly."""
    period     = data["period"]
    days_count = data["days"]
    now        = data["now"]
    has_nut    = bool(data["total_nut"])

    day_list = [
        (now - timedelta(days=i)).strftime("%Y-%m-%d")
        for i in range(days_count - 1, -1, -1)
    ]

    if days_count <= 7:
        labels = [(now - timedelta(days=i)).strftime("%a") for i in range(days_count - 1, -1, -1)]
    elif days_count <= 14:
        labels = [(now - timedelta(days=i)).strftime("%d/%m") for i in range(days_count - 1, -1, -1)]
    else:
        labels = []
        for i in range(days_count - 1, -1, -1):
            d = now - timedelta(days=i)
            labels.append(d.strftime("%d") if (d.day % 5 == 0 or i in (0, days_count - 1)) else "")

    meals    = [data["meals_by_day"].get(d, 0)    for d in day_list]
    water    = [data["water_by_day"].get(d, 0)    for d in day_list]
    milk     = [data["milk_by_day"].get(d, 0)     for d in day_list]
    vitamins = [data["vitamins_by_day"].get(d, 0) for d in day_list]
    has_vit  = any(v > 0 for v in vitamins)

    # three panels: activity bars / food journal / nutrient %
    n_food_rows = len([d for d in day_list if data["foods_by_day"].get(d)])
    food_ratio = max(0.3, min(n_food_rows, 7) * 0.11 + 0.15)
    nut_ratio  = 1.0 if has_nut else 0.25
    fig_h = 5.5 + food_ratio * 3.5 + (2.5 if has_nut else 0.5)
    fig, (ax_top, ax_food, ax_nut) = plt.subplots(
        3, 1,
        figsize=(10, min(fig_h, 12.0)),
        facecolor=BG,
        gridspec_kw={"height_ratios": [1.3, food_ratio, nut_ratio], "hspace": 0.65},
    )

    # ── top: activity bars ────────────────────────────────────────────────────
    n_series = 4 if has_vit else 3
    x       = np.arange(days_count)
    width   = min(0.7 / n_series, 0.22)
    offsets = np.linspace(-(n_series - 1) * width / 2, (n_series - 1) * width / 2, n_series)

    bar_kw = dict(edgecolor="white", linewidth=0.6, zorder=3)
    ax_top.bar(x + offsets[0], meals,  width, color=PLUM,     label="meals",        **bar_kw)
    ax_top.bar(x + offsets[1], water,  width, color=ROSE,     label="water",        **bar_kw)
    ax_top.bar(x + offsets[2], milk,   width, color=LAVENDER, label="milk",         **bar_kw)
    if has_vit:
        ax_top.bar(x + offsets[3], vitamins, width, color=PINK, label="supplements", **bar_kw)

    # daily targets as faint dashed reference lines
    TARGETS = {"meals": 3, "water": 8, "milk": 2}
    for tgt_label, tgt_val in TARGETS.items():
        color = {"meals": PLUM, "water": ROSE, "milk": LAVENDER}[tgt_label]
        ax_top.axhline(tgt_val, color=color, linewidth=0.8, linestyle="--", alpha=0.35, zorder=1)

    # integer y-axis, sensible ceiling
    peak = max(max(meals, default=0), max(water, default=0),
               max(milk, default=0), max(vitamins, default=0), 1)
    ax_top.set_ylim(0, max(peak + 1, TARGETS["water"] + 1))
    ax_top.yaxis.set_major_locator(mticker.MaxNLocator(integer=True))

    ax_top.set_xticks(x)
    ax_top.set_xticklabels(labels, fontsize=9 if days_count <= 14 else 7)
    ax_top.set_ylabel("check-ins", color=DEEP, fontsize=9)

    period_str = data["since"].strftime("%-d %b") + " – " + now.strftime("%-d %b %Y")
    _style_ax(ax_top, title=f"{period}  ·  {period_str}")

    legend_handles = [
        mpatches.Patch(color=PLUM,     label="meals"),
        mpatches.Patch(color=ROSE,     label="water"),
        mpatches.Patch(color=LAVENDER, label="milk"),
    ]
    if has_vit:
        legend_handles.append(mpatches.Patch(color=PINK, label="supplements"))
    ax_top.legend(handles=legend_handles, loc="upper right",
                  framealpha=0.75, facecolor=BG, edgecolor=FAINT,
                  labelcolor=DEEP, fontsize=8)

    totals = (
        f"total:  {data['total_meals']} meals   "
        f"{data['total_water']} water   "
        f"{data['total_milk']} milk"
    )
    if has_vit:
        totals += f"   {data['total_vitamins']} supplement logs"
    ax_top.set_xlabel(totals, color=DEEP, fontsize=8.5, labelpad=6)

    # ── middle: food journal ──────────────────────────────────────────────────
    add_food_journal_panel(ax_food, data["foods_by_day"], day_list, labels)

    # ── bottom: nutrient % panel ──────────────────────────────────────────────
    add_nutrient_panel(ax_nut, data["total_nut"], days_count)

    return fig


def make_daily_card(data: dict) -> plt.Figure:
    """Portrait nutrition card for a single day: arc rings + activity pills + food journal."""
    total_nut  = data["total_nut"]
    has_nut    = bool(total_nut)
    now        = data["now"]
    today      = now.strftime("%Y-%m-%d")

    today_foods = data["foods_by_day"].get(today, [])
    n_food_rows = len([f for f in today_foods if str(f).strip()])
    food_h      = max(0.6, min(n_food_rows, 8) * 0.22 + 0.4)

    fig, (ax_arc, ax_act, ax_food) = plt.subplots(
        3, 1,
        figsize=(9, 10.5),
        facecolor=BG,
        gridspec_kw={"height_ratios": [2.5, 0.75, food_h], "hspace": 0.1},
    )

    # ── Zone 1: macro arc rings (today vs daily target) ───────────────────────
    ax_arc.set_facecolor(BG)
    ax_arc.set_aspect("equal", adjustable="box")
    ax_arc.set_xlim(-1.25, 1.25)
    ax_arc.set_ylim(-1.25, 1.25)
    ax_arc.axis("off")

    RING_OUTER = 0.90
    RING_W     = 0.13
    RING_GAP   = 0.04
    _ABBREV    = ["cal", "prot", "carbs", "fat"]

    for i, (label, key, unit, color, daily_ref) in enumerate(ARC_RINGS):
        r      = RING_OUTER - i * (RING_W + RING_GAP)
        actual = total_nut.get(key, 0.0)
        pct    = min(actual / daily_ref, 1.0) if daily_ref > 0 else 0.0

        ax_arc.add_patch(mpatches.Wedge(
            (0, 0), r, 315, 225,
            width=RING_W, facecolor=GRID, edgecolor="none", zorder=2,
        ))
        if pct > 0.005:
            ax_arc.add_patch(mpatches.Wedge(
                (0, 0), r, 315, 315 + pct * 270,
                width=RING_W, facecolor=color, edgecolor="none",
                alpha=0.88, zorder=3,
            ))

        # gap-bottom name label: angle=270° is in the unfilled gap, never occluded
        mid_r = r - RING_W / 2
        ax_arc.text(0, -mid_r, _ABBREV[i],
                   ha="center", va="center", fontsize=6,
                   color=color, fontweight="bold", zorder=6)

        # legend: pushed below gap labels, shows today vs target
        col_x = -1.10 + (i % 2) * 1.20
        row_y = -0.96 - (i // 2) * 0.18
        if has_nut and daily_ref > 0:
            val_str = f"{int(actual):,}" if unit == "kcal" else f"{actual:.0f}"
            tgt_str = f"{int(daily_ref):,}" if unit == "kcal" else f"{daily_ref:.0f}"
            ax_arc.text(col_x, row_y,
                       f"{label}  {val_str}/{tgt_str} {unit}  ({pct * 100:.0f}%)",
                       ha="left", va="center", fontsize=7.5,
                       color=color, alpha=0.9, zorder=5)
        else:
            ax_arc.text(col_x, row_y, label,
                       ha="left", va="center", fontsize=7.5,
                       color=color, alpha=0.45, zorder=5)

    cal_actual = total_nut.get("calories_kcal", 0)
    if has_nut and cal_actual > 0:
        ax_arc.text(0, 0.09, f"{int(cal_actual):,}",
                   ha="center", va="center", fontsize=24,
                   fontweight="bold", color=DEEP, zorder=5)
        ax_arc.text(0, -0.13, "kcal today",
                   ha="center", va="center", fontsize=8,
                   color=DEEP, alpha=0.5, zorder=5)
    else:
        ax_arc.text(0, 0, "awaiting\nenrichment",
                   ha="center", va="center", fontsize=9,
                   style="italic", color=DEEP, alpha=0.35, zorder=5)

    date_str = now.strftime("%-d %b %Y")
    ax_arc.text(0, 1.17, f"today  ·  {date_str}",
               ha="center", va="center", fontsize=9,
               color=TITLE_CLR, fontweight="bold", zorder=5)

    # ── Zone 2: activity pills (meals / water / supps) ────────────────────────
    ax_act.set_facecolor(BG)
    ax_act.set_xlim(-0.3, 10.3)
    ax_act.set_ylim(0, 4.2)
    ax_act.axis("off")

    ACT_ITEMS = [
        ("meals", data["total_meals"],            3, PLUM),
        ("water", data["total_water"],            8, ROSE),
        ("supps", min(data["total_vitamins"], 1), 1, LAVENDER),
    ]
    PILL_W  = 2.8
    PILL_H  = 0.70
    GAP_X   = 0.55
    START_X = 0.5

    for col, (label, val, target, color) in enumerate(ACT_ITEMS):
        x0  = START_X + col * (PILL_W + GAP_X)
        pct = min(val / target, 1.0) if target > 0 else 0.0
        cx  = x0 + PILL_W / 2

        ax_act.add_patch(mpatches.FancyBboxPatch(
            (x0, 1.75), PILL_W, PILL_H,
            boxstyle="round,pad=0.07",
            facecolor=GRID, edgecolor="none", zorder=2,
        ))
        if pct > 0.02:
            ax_act.add_patch(mpatches.FancyBboxPatch(
                (x0, 1.75), max(PILL_W * pct, PILL_H * 0.6), PILL_H,
                boxstyle="round,pad=0.07",
                facecolor=color, edgecolor="none", alpha=0.85, zorder=3,
            ))

        ax_act.text(cx, 1.05, label,
                   ha="center", va="center", fontsize=8.5,
                   color=color, fontweight="bold", alpha=0.75)
        ax_act.text(cx, 3.0, f"{val} / {target}",
                   ha="center", va="center", fontsize=8,
                   color=DEEP, alpha=0.6)

    # ── Zone 3: food journal (today) ──────────────────────────────────────────
    add_food_journal_panel(
        ax_food,
        data["foods_by_day"],
        [today],
        [now.strftime("%a %-d %b")],
    )

    return fig


# ── Discord helpers ───────────────────────────────────────────────────────────

def get_token() -> str:
    token = os.environ.get("DISCORD_BOT_TOKEN", "")
    if not token:
        try:
            secrets = Path.home() / ".openclaw" / "secrets.json"
            token = json.loads(secrets.read_text()).get("DISCORD_BOT_TOKEN", "")
        except Exception:
            pass
    return token


CHANNEL_CACHE = Path.home() / "memory" / "discord-dm-channel.txt"


def get_dm_channel(token: str) -> str | None:
    # 1. try cached channel ID (written on first successful lookup)
    if CHANNEL_CACHE.exists():
        cached = CHANNEL_CACHE.read_text().strip()
        if cached:
            return cached

    # 2. try Discord REST API
    data = json.dumps({"recipient_id": OWNER_ID}).encode()
    req  = urllib.request.Request(
        f"{DISCORD_API}/users/@me/channels",
        data=data,
        headers={
            "Authorization": f"Bot {token}",
            "Content-Type":  "application/json",
            "User-Agent":    "DiscordBot (https://github.com/enlorik/jelly, 1)",
        },
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=10) as r:
            channel_id = json.loads(r.read())["id"]
            try:
                CHANNEL_CACHE.write_text(channel_id)
            except Exception:
                pass
            return channel_id
    except urllib.error.HTTPError as e:
        if e.code == 403:
            print(
                "[report-send] 403 from Discord — bot can't create DM via REST.\n"
                "Fix: enable Developer Mode in Discord, right-click the Jellyfish DM,\n"
                "copy the Channel ID, then run:\n"
                f"  echo YOUR_CHANNEL_ID > {CHANNEL_CACHE}",
                file=sys.stderr,
            )
        else:
            print(f"[report-send] DM channel lookup failed: HTTP {e.code}", file=sys.stderr)
        return None
    except Exception as e:
        print(f"[report-send] DM channel lookup failed: {e}", file=sys.stderr)
        return None


def upload_image(token: str, channel_id: str, image_path: str) -> bool:
    boundary = "jellyfish137boundary"
    filename = Path(image_path).name

    with open(image_path, "rb") as f:
        img_bytes = f.read()

    body = (
        f"--{boundary}\r\n"
        f'Content-Disposition: form-data; name="files[0]"; filename="{filename}"\r\n'
        f"Content-Type: image/png\r\n\r\n"
    ).encode() + img_bytes + f"\r\n--{boundary}--\r\n".encode()

    req = urllib.request.Request(
        f"{DISCORD_API}/channels/{channel_id}/messages",
        data=body,
        headers={
            "Authorization": f"Bot {token}",
            "Content-Type":  f"multipart/form-data; boundary={boundary}",
            "User-Agent":    "DiscordBot (https://github.com/enlorik/jelly, 1)",
        },
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=20) as r:
            return r.status in (200, 201)
    except urllib.error.HTTPError as e:
        body_err = e.read()[:300]
        print(f"[report-send] Discord upload HTTP {e.code}: {body_err}", file=sys.stderr)
        return False
    except Exception as e:
        print(f"[report-send] Discord upload error: {e}", file=sys.stderr)
        return False


# ── main ──────────────────────────────────────────────────────────────────────

def main():
    period = (sys.argv[1] if len(sys.argv) > 1 else "daily").lower().strip()
    if period not in ("daily", "weekly", "monthly"):
        print(f"unknown period '{period}' — use daily, weekly, or monthly", file=sys.stderr)
        sys.exit(1)

    token = get_token()
    if not token:
        print("DISCORD_BOT_TOKEN not set", file=sys.stderr)
        sys.exit(1)

    data = prep_data(period)

    fig = make_daily_card(data) if period == "daily" else make_weekly_card(data)

    with tempfile.NamedTemporaryFile(suffix=".png", delete=False) as tmp:
        tmp_path = tmp.name

    try:
        fig.savefig(tmp_path, dpi=160, bbox_inches="tight", facecolor=BG)
        plt.close(fig)

        channel_id = get_dm_channel(token)
        if not channel_id:
            print("could not resolve DM channel", file=sys.stderr)
            sys.exit(1)

        if upload_image(token, channel_id, tmp_path):
            print(f"{period} report sent.")
        else:
            print(f"upload failed", file=sys.stderr)
            sys.exit(1)
    finally:
        try:
            Path(tmp_path).unlink()
        except Exception:
            pass


if __name__ == "__main__":
    main()
