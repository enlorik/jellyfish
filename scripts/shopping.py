"""
Shopping list manager.
python3 shopping.py list
python3 shopping.py add "milk" food
python3 shopping.py add "shampoo"          # auto-detects DM
python3 shopping.py done <id>
python3 shopping.py shops                  # show shop configs
"""

import json
import sys
import uuid
from datetime import datetime, timezone
from pathlib import Path

SHOPPING = Path.home() / "memory" / "shopping.json"
SUMMARY  = Path.home() / "memory" / "shopping-summary.txt"

SHOPS = {
    "dm":   {"name": "DM",         "closes": "20:00", "remind_at": "18:00"},
    "food": {"name": "food shop",  "closes": "21:30", "remind_at": "20:00"},
}

DM_KEYWORDS = {
    "shampoo", "conditioner", "soap", "body wash", "shower gel",
    "toothpaste", "toothbrush", "floss", "mouthwash",
    "deodorant", "antiperspirant", "razor", "blades",
    "makeup", "lipstick", "mascara", "foundation", "blush",
    "eyeshadow", "eyeliner", "concealer", "lotion", "cream",
    "moisturiser", "moisturizer", "sunscreen", "nail polish", "nail",
    "cotton", "perfume", "cologne", "vitamin", "vitamins",
    "supplement", "medicine", "bandage", "plaster", "tissue",
    "toilet paper", "detergent", "dish soap",
}


def guess_shop(text: str) -> str:
    words = set(text.lower().split())
    if words & DM_KEYWORDS or any(kw in text.lower() for kw in DM_KEYWORDS):
        return "dm"
    return "food"


def load() -> dict:
    if not SHOPPING.exists():
        return {"items": []}
    return json.loads(SHOPPING.read_text())


def write_summary(data: dict):
    from collections import defaultdict
    grouped: dict = defaultdict(list)
    for item in data["items"]:
        if not item.get("done"):
            grouped[item.get("shop", "food")].append(item["text"])
    if not grouped:
        SUMMARY.write_text("SHOPPING: nothing pending\n")
        return
    parts = []
    for shop_id, items in grouped.items():
        name = SHOPS.get(shop_id, {}).get("name", shop_id)
        parts.append(f"{name}: {', '.join(items)}")
    SUMMARY.write_text("SHOPPING — " + " | ".join(parts) + "\n")


def save(data: dict):
    SHOPPING.write_text(json.dumps(data, indent=2))
    write_summary(data)


def add_item(text: str, shop: str = None) -> dict:
    data = load()
    shop = (shop or "").lower().strip()
    if shop not in SHOPS:
        shop = guess_shop(text)
    item = {
        "id":    uuid.uuid4().hex[:6],
        "text":  text.strip(),
        "shop":  shop,
        "done":  False,
        "added": datetime.now(timezone.utc).strftime("%Y-%m-%d"),
    }
    data["items"].append(item)
    save(data)
    return item


def mark_done(item_id: str) -> bool:
    data = load()
    for item in data["items"]:
        if item["id"] == item_id or item["text"].lower().startswith(item_id.lower()):
            item["done"] = True
            item["completed"] = datetime.now(timezone.utc).strftime("%Y-%m-%d")
            save(data)
            return True
    return False


def list_items(shop: str = None) -> list:
    data = load()
    items = [i for i in data["items"] if not i.get("done")]
    if shop:
        items = [i for i in items if i.get("shop") == shop.lower()]
    return sorted(items, key=lambda i: i.get("shop", ""))


def fmt_item(item: dict) -> str:
    shop_name = SHOPS.get(item.get("shop", "food"), {}).get("name", item.get("shop", "?"))
    return f"  [{item['id']}] ({shop_name}) {item['text']}"


def main():
    args = sys.argv[1:]
    if not args or args[0] == "list":
        shop = args[1] if len(args) > 1 else None
        items = list_items(shop)
        if not items:
            print("Nothing on the shopping list.")
        else:
            from collections import defaultdict
            grouped: dict = defaultdict(list)
            for i in items:
                grouped[i.get("shop", "food")].append(i)
            for shop_id, shop_items in grouped.items():
                cfg = SHOPS.get(shop_id, {})
                print(f"{cfg.get('name', shop_id)} (closes {cfg.get('closes', '?')}, remind at {cfg.get('remind_at', '?')}):")
                for i in shop_items:
                    print(f"  [{i['id']}] {i['text']}")

    elif args[0] == "add":
        if len(args) < 2:
            print("Usage: shopping.py add \"item\" [food|dm]")
            sys.exit(1)
        shop = args[2] if len(args) > 2 else None
        item = add_item(args[1], shop)
        shop_name = SHOPS.get(item["shop"], {}).get("name", item["shop"])
        print(f"Added [{item['id']}] {item['text']} → {shop_name}")

    elif args[0] == "done":
        if len(args) < 2:
            print("Usage: shopping.py done <id>")
            sys.exit(1)
        if mark_done(args[1]):
            print(f"Marked done: {args[1]}")
        else:
            print(f"Not found: {args[1]}")

    elif args[0] == "shops":
        for shop_id, cfg in SHOPS.items():
            print(f"  {shop_id}: {cfg['name']} — closes {cfg['closes']}, remind at {cfg['remind_at']}")

    else:
        print(__doc__)


if __name__ == "__main__":
    main()
