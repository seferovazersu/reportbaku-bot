"""
ReportBaku - axşam xülasəsi (22:00 Bakı): günün paylaşılan xəbərlərinin qısa siyahısı + sabah hava.
"""
import json
import os
import re
from datetime import datetime, timedelta, timezone

import requests

import weather_daily as W

TG_TOKEN = os.environ.get("TELEGRAM_TOKEN", "")
CHAN = os.environ.get("TELEGRAM_CHANNEL_ID", "")
AGENCIES = ["AZƏRTAC", "AZERTAC", "APA", "Trend", "Report", "Day.az", "Oxu.az", "Publika", "Sia.az", "Qafqazinfo",
            "Xəzər Xəbər", "Haqqin.az", "Metbuat.az", "Minval.az", "Baku TV", "Modern.az", "Unikal.az", "Musavat"]
RX = re.compile(r"(?<![\w.])(" + "|".join(re.escape(a) for a in AGENCIES) + r")(?![\w.])", re.IGNORECASE)


def clean(t):
    parts = [s for s in re.split(r"(?<=[.!?])\s+", t) if not RX.search(s)]
    return RX.sub("", " ".join(parts)).strip(" ,.-:")


def main():
    if not (TG_TOKEN and CHAN):
        print("Telegram ayarları yoxdur.")
        return
    pending = json.load(open("pending.json", encoding="utf-8")) if os.path.exists("pending.json") else []
    now = datetime.now(timezone.utc)
    today = [p for p in pending if p.get("status") == "published" and p.get("kind") in ("post", "reel", "carousel")
             and now - datetime.fromisoformat(p.get("published_at") or p["created"]) <= timedelta(hours=14)]
    seen, items = set(), []
    for p in today:
        h = clean(p.get("headline", ""))
        if h and h not in seen:
            seen.add(h)
            items.append(h)
    baku = now + timedelta(hours=4)
    lines = ["🌙 Günün xülasəsi · %s" % baku.strftime("%d.%m.%Y"), ""]
    lines += ["• " + h for h in items[:8]] or ["Bu gün paylaşılan xəbər olmayıb."]
    tm = W.fetch()[1]
    lines += ["", "🌤 Sabah hava: " + W.text_for(tm, "Gündüz/gecə")]
    lines += ["", "📲 Ətraflı: t.me/" + CHAN.lstrip("@")]
    requests.post("https://api.telegram.org/bot%s/sendMessage" % TG_TOKEN,
                  data={"chat_id": CHAN, "text": "\n".join(lines)[:4000], "disable_web_page_preview": "true"},
                  timeout=60)
    print("Xülasə göndərildi:", len(items), "xəbər")


if __name__ == "__main__":
    main()
