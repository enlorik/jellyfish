#!/usr/bin/env python3
"""Refresh the single #today card: daily rings chart inside a Components V2 card, edited in place."""
import importlib.util, json, os, sys, tempfile, subprocess
from datetime import datetime, timezone, timedelta
from pathlib import Path
import requests

TODAY_CHANNEL = "1583148056348459099"
STATE = Path.home() / "memory" / "today-card.json"
ENRICH = "/app/scripts/nutrition/enrich.py"
REPORT = "/app/scripts/report-send.py"
TZ = timezone(timedelta(hours=1))
ACCENT = 0xCDA6C9
BUNNY = "<:bunny:1576935028997492766>"
HEART = "<:heart:1576989456655716433>"

def load_report():
    sys.argv = ["report-send.py", "daily"]
    spec = importlib.util.spec_from_file_location("report_send", REPORT)
    m = importlib.util.module_from_spec(spec); spec.loader.exec_module(m)
    return m

def enrich():
    try:
        subprocess.run(["python3", ENRICH], timeout=240, check=False,
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    except Exception:
        pass

def build_card(day_label, meals, water, nut, targets=None):
    kcal = nut.get("calories_kcal", 0) or 0
    protein = nut.get("protein_g", 0) or 0
    carbs = nut.get("carbs_g", 0) or 0
    fat = nut.get("fat_g", 0) or 0
    tgt = targets or {}
    def pct_eaten(val, key):
        t = tgt.get(key) or 0
        return round(100 * val / t) if t else 0
    text = (f"**✦ today · {day_label}** {BUNNY}\n"
            f"**{pct_eaten(kcal, 'calories_kcal')}% kcal eaten** • P {pct_eaten(protein, 'protein_g')}% • C {pct_eaten(carbs, 'carbs_g')}% • F {pct_eaten(fat, 'fat_g')}%\n"
            f"-# {meals}/3 meals ✧ {water} glass{'' if water == 1 else 'es'} of water")
    return {
        "flags": 32768,
        "components": [{
            "type": 17, "accent_color": ACCENT,
            "components": [
                {"type": 10, "content": text},
                {"type": 12, "items": [{"media": {"url": "attachment://today.png"}}]},
            ],
        }],
        "attachments": [{"id": 0, "filename": "today.png"}],
    }

def main():
    token = None
    try: token = json.loads((Path.home()/".openclaw"/"secrets.json").read_text()).get("DISCORD_BOT_TOKEN")
    except Exception: pass
    token = token or os.environ.get("DISCORD_BOT_TOKEN")
    if not token: raise SystemExit("no discord token")

    enrich()
    rs = load_report()
    data = rs.prep_data("daily")
    # keep the chart on today's calendar day only (the daily window is rolling 24h)
    _day = datetime.now(TZ).strftime("%Y-%m-%d")
    data["total_nut"] = (data.get("nut_by_day") or {}).get(_day, {})
    data["total_meals"] = data["meals_by_day"].get(_day, 0)
    data["total_water"] = data["water_by_day"].get(_day, 0)
    data["total_vitamins"] = data["vitamins_by_day"].get(_day, 0)
    fig = rs.make_daily_card(data)
    tmp = tempfile.NamedTemporaryFile(suffix=".png", delete=False).name
    fig.savefig(tmp, dpi=160, bbox_inches="tight", facecolor=rs.BG)
    try:
        day = datetime.now(TZ).strftime("%Y-%m-%d")
        day_label = datetime.now(TZ).strftime("%a %d %b")
        meals = data["meals_by_day"].get(day, 0)
        water = data["water_by_day"].get(day, 0)
        nut = (data.get("nut_by_day") or {}).get(day, {})
        payload = build_card(day_label, meals, water, nut, getattr(rs, "ANA_DAILY_TARGETS", None))
        state = {}
        try: state = json.loads(STATE.read_text())
        except Exception: pass
        H = {"Authorization": "Bot " + token}
        with open(tmp, "rb") as fh:
            ok_edit = state.get("date") == day and state.get("message")
            if ok_edit:
                r = requests.patch(
                    f"https://discord.com/api/v10/channels/{TODAY_CHANNEL}/messages/{state['message']}",
                    headers=H, data={"payload_json": json.dumps(payload)},
                    files={"files[0]": ("today.png", fh, "image/png")}, timeout=30)
                if r.status_code == 400 and "IS_COMPONENTS_V2" in r.text:
                    # legacy plain message cannot become a V2 card; drop it and post a fresh card
                    requests.delete(f"https://discord.com/api/v10/channels/{TODAY_CHANNEL}/messages/{state['message']}", headers=H, timeout=30)
                    fh.seek(0); ok_edit = False
                elif r.status_code == 404:
                    fh.seek(0); ok_edit = False
            if not ok_edit:
                r = requests.post(f"https://discord.com/api/v10/channels/{TODAY_CHANNEL}/messages",
                    headers=H, data={"payload_json": json.dumps(payload)},
                    files={"files[0]": ("today.png", fh, "image/png")}, timeout=30)
        if r.status_code not in (200, 201):
            print("discord error", r.status_code, r.text[:300]); return 1
        msg = r.json()
        STATE.write_text(json.dumps({"date": day, "message": msg["id"], "channel": TODAY_CHANNEL}))
        print("today card updated", day, msg["id"], "v2" if msg.get("flags",0)&32768 else "plain")
        return 0
    finally:
        try: os.unlink(tmp)
        except Exception: pass

if __name__ == "__main__":
    sys.exit(main())
