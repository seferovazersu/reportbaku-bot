"""
ReportBaku - kəşfet analizi (insights icazəsi TƏLƏB OLUNMUR).
Instagram-dakı son postların bəyənmə və şərh sayını oxuyur, format və saat üzrə nəticəni Telegram-a göndərir.
Ehtiyac: INSTAGRAM_TOKEN, INSTAGRAM_ID, (ixtiyari) TELEGRAM_TOKEN, TELEGRAM_CHAT_ID.
"""
import json
import os
import urllib.parse
import urllib.request
from collections import defaultdict
from datetime import datetime, timedelta, timezone

TOKEN = os.environ.get("INSTAGRAM_TOKEN", "")
IG_ID = os.environ.get("INSTAGRAM_ID", "")
TG_TOKEN = os.environ.get("TELEGRAM_TOKEN", "")
TG_CHAT = os.environ.get("TELEGRAM_CHAT_ID", "")
GRAPH = "https://graph.facebook.com/"
LABEL = {"VIDEO": "Reels", "IMAGE": "Foto", "CAROUSEL_ALBUM": "Karusel"}


def get(url, params):
    with urllib.request.urlopen(url + "?" + urllib.parse.urlencode(params), timeout=60) as r:
        return json.loads(r.read())


def fetch_media():
    res = get(GRAPH + IG_ID + "/media", {
        "fields": "media_type,timestamp,like_count,comments_count,caption",
        "limit": 60, "access_token": TOKEN})
    return res.get("data", [])


def analyse(items):
    by_fmt, by_hour = defaultdict(list), defaultdict(list)
    cutoff = datetime.now(timezone.utc) - timedelta(days=30)
    for m in items:
        ts = datetime.fromisoformat(m["timestamp"].replace("Z", "+00:00"))
        if ts < cutoff:
            continue
        score = (m.get("like_count") or 0) + 3 * (m.get("comments_count") or 0)
        by_fmt[LABEL.get(m.get("media_type"), m.get("media_type"))].append(score)
        by_hour[(ts + timedelta(hours=4)).hour].append(score)
    avg = lambda v: sum(v) / len(v) if v else 0
    lines = ["🔍 KƏŞFET ANALİZİ (son 30 gün, bəyənmə + 3×şərh)", ""]
    lines.append("📌 Format üzrə orta:")
    for k, v in sorted(by_fmt.items(), key=lambda x: -avg(x[1])):
        lines.append("• %s (%d post): %.1f" % (k, len(v), avg(v)))
    best = sorted(by_hour.items(), key=lambda x: -avg(x[1]))[:3]
    if best:
        lines += ["", "🕒 Ən yaxşı saatlar (Bakı): " + ", ".join("%02d:00" % h for h, _ in best)]
    if by_fmt:
        top = max(by_fmt.items(), key=lambda x: avg(x[1]))[0]
        lines += ["", "💡 Bu ay ən güclü format: %s" % top]
    return "\n".join(lines)


def send(text):
    if not (TG_TOKEN and TG_CHAT):
        print(text)
        return
    data = urllib.parse.urlencode({"chat_id": TG_CHAT, "text": text[:4000]}).encode()
    urllib.request.urlopen("https://api.telegram.org/bot%s/sendMessage" % TG_TOKEN, data=data, timeout=60)


if __name__ == "__main__":
    items = fetch_media()
    print("Post sayı:", len(items))
    send(analyse(items))
