#!/usr/bin/env python3
"""Refresh the single #today card: daily rings chart, edited in place."""
import importlib.util, json, os, sys, time, tempfile, subprocess
from datetime import datetime, timezone, timedelta
from pathlib import Path
import requests

TODAY_CHANNEL = "1583148056348459099"
STATE = Path.home() / "memory" / "today-card.json"
ENRICH = "/app/scripts/nutrition/enrich.py"
REPORT = "/app/scripts/report-send.py"
TZ = timezone(timedelta(hours=1))  # Europe/Zagreb (CET)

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

def main():
    token = None
    try: token = json.loads((Path.home()/".openclaw"/"secrets.json").read_text()).get("DISCORD_BOT_TOKEN")
    except Exception: pass
    token = token or os.environ.get("DISCORD_BOT_TOKEN")
    if not token: raise SystemExit("no discord token")

    enrich()
    rs = load_report()
    data = rs.prep_data("daily")
    fig = rs.make_daily_card(data)
    tmp = tempfile.NamedTemporaryFile(suffix=".png", delete=False).name
    fig.savefig(tmp, dpi=160, bbox_inches="tight", facecolor=rs.BG)
    try:
        day = datetime.now(TZ).strftime("%Y-%m-%d")
        day_label = datetime.now(TZ).strftime("%a %d %b")
        meals = data["meals_by_day"].get(day, 0)
        water = data["water_by_day"].get(day, 0)
        cap = f"**✦ today · {day_label}** — {meals}/3 meals · {water} glasses"
        state = {}
        try: state = json.loads(STATE.read_text())
        except Exception: pass
        H = {"Authorization": "Bot " + token}
        with open(tmp, "rb") as fh:
            if state.get("date") == day and state.get("message"):
                payload = {"content": cap, "attachments": [{"id": 0, "filename": "today.png"}]}
                r = requests.patch(
                    f"https://discord.com/api/v10/channels/{TODAY_CHANNEL}/messages/{state['message']}",
                    headers=H, data={"payload_json": json.dumps(payload)},
                    files={"files[0]": ("today.png", fh, "image/png")}, timeout=30)
                if r.status_code == 404:  # message vanished; post anew
                    r = requests.post(f"https://discord.com/api/v10/channels/{TODAY_CHANNEL}/messages",
                        headers=H, data={"payload_json": json.dumps({"content": cap})},
                        files={"files[0]": ("today.png", fh, "image/png")}, timeout=30)
            else:
                r = requests.post(f"https://discord.com/api/v10/channels/{TODAY_CHANNEL}/messages",
                    headers=H, data={"payload_json": json.dumps({"content": cap})},
                    files={"files[0]": ("today.png", fh, "image/png")}, timeout=30)
        if r.status_code not in (200, 201):
            print("discord error", r.status_code, r.text[:200]); return 1
        msg = r.json()
        STATE.write_text(json.dumps({"date": day, "message": msg["id"], "channel": TODAY_CHANNEL}))
        print("today card updated", day, msg["id"])
        return 0
    finally:
        try: os.unlink(tmp)
        except Exception: pass

if __name__ == "__main__":
    sys.exit(main())
