#!/usr/bin/env python3
"""
Run once a day (noon) via systemd shopping-check.timer.
Checks ~/memory/shopping.json for pending items and schedules LITERAL Discord
reminders (via jelly-notify.py, no AI agent) so Ellis has time to get ready
before a shop closes.

Delivery uses systemd-run transient one-shot timers (--on-active=<seconds>,
timezone-independent, self-cleaning). Shops/times are configured in SHOPS.
"""

import random
import subprocess
import sys
import json
from datetime import date, datetime, time
from pathlib import Path
from zoneinfo import ZoneInfo

TZ       = ZoneInfo("Europe/Zagreb")
SHOPPING = Path.home() / "memory" / "shopping.json"
SUMMARY  = Path.home() / "memory" / "shopping-summary.txt"
NOTIFY   = str(Path.home() / "jelly" / "scripts" / "jelly-notify.py")

# ── shop config ───────────────────────────────────────────────────────────────
# remind_at: when to ping her to start getting ready
# closes:    just for the message text
SHOPS = {
    "dm":   {"name": "DM",        "closes": "20:00", "remind_at": time(18, 0)},
    "food": {"name": "food shop", "closes": "21:30", "remind_at": time(20, 0)},
}

# ── item categorisation ───────────────────────────────────────────────────────
DM_KEYWORDS = {
    "shampoo", "conditioner", "soap", "body wash", "shower gel",
    "toothpaste", "toothbrush", "floss", "mouthwash",
    "deodorant", "antiperspirant", "razor", "blades", "shaving",
    "makeup", "lipstick", "mascara", "foundation", "blush",
    "eyeshadow", "eyeliner", "concealer", "powder",
    "lotion", "cream", "moisturiser", "moisturizer", "sunscreen", "spf",
    "nail polish", "nail", "cotton", "perfume", "cologne",
    "vitamin", "vitamins", "supplement", "supplements",
    "medicine", "bandage", "plaster", "tissue", "toilet paper",
    "detergent", "dish soap", "cleaning",
}


def guess_shop(item_text: str) -> str:
    words = set(item_text.lower().split())
    if words & DM_KEYWORDS or any(kw in item_text.lower() for kw in DM_KEYWORDS):
        return "dm"
    return "food"


# ── data helpers ──────────────────────────────────────────────────────────────

def load() -> dict:
    try:
        return json.loads(SHOPPING.read_text())
    except Exception:
        return {"items": []}


def pending_by_shop() -> "dict[str, list[str]]":
    data = load()
    result: "dict[str, list[str]]" = {}
    for item in data.get("items", []):
        if item.get("done"):
            continue
        shop = item.get("shop", "food")
        result.setdefault(shop, []).append(item["text"])
    return result


def write_summary():
    grouped = pending_by_shop()
    if not grouped:
        SUMMARY.write_text("SHOPPING: nothing pending\n")
        return
    parts = []
    for shop_id, items in grouped.items():
        shop_name = SHOPS.get(shop_id, {}).get("name", shop_id)
        parts.append(f"{shop_name}: {', '.join(items)}")
    SUMMARY.write_text("SHOPPING — " + " | ".join(parts) + "\n")


# ── transient-timer scheduling ─────────────────────────────────────────────────

def timer_scheduled(unit: str) -> bool:
    r = subprocess.run(
        ["systemctl", "--user", "list-timers", "--all", "--no-legend"],
        capture_output=True, text=True,
    )
    return f"{unit}.timer" in r.stdout


def schedule_send(unit: str, delay_s: int, message: str) -> bool:
    cmd = [
        "systemd-run", "--user",
        f"--on-active={delay_s}s",
        f"--unit={unit}",
        "--timer-property=AccuracySec=1s",
        "--timer-property=RemainAfterElapse=no",
        "/usr/bin/python3", NOTIFY, message,
    ]
    r = subprocess.run(cmd, capture_output=True, text=True)
    if r.returncode != 0:
        print(f"  failed to schedule {unit}: {r.stderr.strip()}", file=sys.stderr)
        return False
    print(f"  scheduled {unit} in {delay_s}s: {message!r}")
    return True


# ── reminder messages (literal, emoji-free) ────────────────────────────────────

FOOD_MSGS = [
    "food shop closes at {closes}. you still need: {items}",
    "heads up — food shop shuts at {closes}. grab: {items}",
    "time to get ready for the food shop (closes {closes}). need: {items}",
    "food run: {items}. shop closes {closes}, get moving soon",
]
DM_MSGS = [
    "DM closes at {closes}. on the list: {items}",
    "heads up — DM shuts at {closes}. need: {items}",
    "DM run — closes {closes}, head out soon. need: {items}",
    "don't forget DM (closes {closes}). still need: {items}",
]
SHOP_MSGS = {"food": FOOD_MSGS, "dm": DM_MSGS}


def main():
    today = date.today()
    now   = datetime.now(tz=TZ)
    write_summary()

    grouped = pending_by_shop()
    if not grouped:
        print("No pending shopping items — nothing to schedule.")
        return

    for shop_id, items in grouped.items():
        cfg = SHOPS.get(shop_id)
        if not cfg:
            print(f"Unknown shop '{shop_id}', skipping.")
            continue

        unit = f"jelly-shopping-{shop_id}-{today.strftime('%Y%m%d')}"
        if timer_scheduled(unit):
            print(f"Already scheduled: {unit}")
            continue

        fire_at = datetime.combine(today, cfg["remind_at"], tzinfo=TZ)
        delay_s = int((fire_at - now).total_seconds())
        if delay_s <= 0:
            print(f"Skipping {unit} — reminder time already passed ({cfg['remind_at']})")
            continue

        items_str = ", ".join(items)
        templates = SHOP_MSGS.get(shop_id, FOOD_MSGS)
        msg = random.choice(templates).format(closes=cfg["closes"], items=items_str)
        schedule_send(unit, delay_s, msg)

    print("Done.")


if __name__ == "__main__":
    main()
