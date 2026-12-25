"""
ReportBaku - səhər hava proqnozu (07:00 Bakı): Telegram kanalı + Instagram Story.
Mənbə: Open-Meteo (açarsız). Rejimlər: build | tg | story
"""
import json
import os
import sys
import time
from datetime import datetime, timedelta, timezone

import requests

from make_post import font, draw_logo, vertical_gradient, ELECTRIC, RED, MUTED, MARGIN


def bz_logo(size):
    """BakuZoom loqosu: ağ rounded kvadrat, tünd göy BZ, qırmızı xətt."""
    from PIL import Image, ImageDraw
    img = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    d.rounded_rectangle([0, 0, size - 1, size - 1], radius=int(size * 0.2), fill=(255, 255, 255, 255))
    f = font(int(size * 0.5), "extrabold")
    bb = f.getbbox("BZ")
    tw = d.textlength("BZ", font=f)
    d.text(((size - tw) / 2, size * 0.5 - (bb[3] - bb[1]) / 2 - bb[1] - size * 0.08), "BZ", font=f, fill=(9, 24, 56, 255))
    d.rounded_rectangle([size * 0.32, size * 0.72, size * 0.68, size * 0.77], radius=int(size * 0.02), fill=RED)
    return img

SW, SH = 1080, 1920      # Instagram Story ölçüsü

TG_TOKEN = os.environ.get("TELEGRAM_TOKEN", "")
CHAN = os.environ.get("TELEGRAM_CHANNEL_ID", "")
IG_TOKEN = os.environ.get("INSTAGRAM_TOKEN", "")
IG_USER = os.environ.get("INSTAGRAM_USER_ID", "")
REPO = os.environ.get("GITHUB_REPOSITORY", "")
GRAPH = "https://graph.facebook.com/"
LATEST = "weather_latest.json"

CODES = {0: "açıq", 1: "az buludlu", 2: "qismən buludlu", 3: "buludlu", 45: "dumanlı", 48: "dumanlı",
         51: "çiskin", 53: "çiskin", 55: "çiskin", 61: "yağışlı", 63: "yağışlı", 65: "güclü yağışlı",
         71: "qarlı", 73: "qarlı", 75: "qarlı", 80: "leysan xarakterli yağış", 81: "leysan xarakterli yağış",
         82: "leysan xarakterli yağış", 95: "göy gurultulu", 96: "göy gurultulu", 99: "göy gurultulu"}


def fetch():
    r = requests.get("https://api.open-meteo.com/v1/forecast", timeout=30, params={
        "latitude": 40.41, "longitude": 49.87, "timezone": "Asia/Baku", "forecast_days": 2,
        "daily": "weather_code,temperature_2m_max,temperature_2m_min,precipitation_probability_max"})
    d = r.json()["daily"]
    out = []
    for i in range(2):
        out.append({"date": d["time"][i], "desc": CODES.get(d["weather_code"][i], "dəyişkən"),
                    "max": round(d["temperature_2m_max"][i]), "min": round(d["temperature_2m_min"][i]),
                    "rain": d["precipitation_probability_max"][i] or 0})
    return out


def text_for(day, label):
    return ("%s: %s. Gündüz %d°C, gecə %d°C. Yağıntı ehtimalı %d%%."
            % (label, day["desc"], day["max"], day["min"], day["rain"]))


def build():
    today, tomorrow = fetch()
    baku = datetime.now(timezone.utc) + timedelta(hours=4)
    caption = "🌤 Bakı · bu gün hava\n\n" + text_for(today, "Bu gün") + "\n" + text_for(tomorrow, "Sabah")
    img = vertical_gradient((SW, SH), (12, 34, 82), (4, 12, 30)).convert("RGB")
    from PIL import ImageDraw
    d = ImageDraw.Draw(img)
    logo = bz_logo(160) if os.environ.get("BAKUZOOM_LOGO") == "1" else draw_logo(160, "light")
    img.paste(logo, (MARGIN, 160), logo)
    d.text((MARGIN, 420), "BU GÜN HAVA", font=font(96, "extrabold"), fill=(255, 255, 255))
    d.text((MARGIN, 540), baku.strftime("%d.%m.%Y"), font=font(40, "semibold"), fill=MUTED)
    d.rectangle([MARGIN, 620, MARGIN + 160, 632], fill=RED)
    d.text((MARGIN, 680), "%d°" % today["max"], font=font(260, "extrabold"), fill=(255, 255, 255))
    d.text((MARGIN, 960), "gecə %d°C · %s" % (today["min"], today["desc"]), font=font(50, "semibold"), fill=ELECTRIC)
    d.text((MARGIN, 1060), "Yağıntı ehtimalı: %d%%" % today["rain"], font=font(48, "semibold"), fill=MUTED)
    d.rectangle([MARGIN, 1200, SW - MARGIN, 1204], fill=(58, 76, 112))
    d.text((MARGIN, 1240), "SABAH", font=font(48, "bold"), fill=RED)
    d.text((MARGIN, 1310), "%d° / %d°" % (tomorrow["max"], tomorrow["min"]), font=font(92, "extrabold"), fill=(255, 255, 255))
    d.text((MARGIN, 1430), "%s · yağıntı %d%%" % (tomorrow["desc"], tomorrow["rain"]), font=font(46, "semibold"), fill=MUTED)
    d.text((MARGIN, 1700), "HADİSƏLƏRİN DOĞRU ÜZÜ.", font=font(30, "bold"), fill=MUTED)
    os.makedirs("posts", exist_ok=True)
    tag = "bz" if os.environ.get("BAKUZOOM_LOGO") == "1" else ""
    name = "posts/weather_%s%s.jpg" % (baku.strftime("%Y%m%d"), tag)
    img.save(name, quality=93)
    json.dump({"caption": caption, "image": name}, open(LATEST, "w", encoding="utf-8"), ensure_ascii=False)
    print("Hazırdır:", name)


def tg_channel():
    st = json.load(open(LATEST, encoding="utf-8"))
    with open(st["image"], "rb") as f:
        requests.post("https://api.telegram.org/bot%s/sendPhoto" % TG_TOKEN,
                      data={"chat_id": CHAN, "caption": st["caption"][:1000]}, files={"photo": f}, timeout=120)
    print("Kanala göndərildi")


def story():
    st = json.load(open(LATEST, encoding="utf-8"))
    url = "https://raw.githubusercontent.com/%s/main/%s" % (REPO, st["image"])
    for _ in range(10):
        try:
            if requests.get(url, timeout=20).ok:
                break
        except Exception:
            pass
        time.sleep(10)
    r = requests.post(GRAPH + IG_USER + "/media", data={"media_type": "STORIES", "image_url": url,
                                                        "access_token": IG_TOKEN}, timeout=60).json()
    cid = r.get("id")
    if not cid:
        print("Story konteyner xətası:", str(r)[:200]); return
    for _ in range(20):
        code = requests.get(GRAPH + cid, params={"fields": "status_code", "access_token": IG_TOKEN}, timeout=30).json().get("status_code")
        if code == "FINISHED":
            break
        if code in ("ERROR", "EXPIRED"):
            print("Story qəbul olunmadı:", code); return
        time.sleep(6)
    res = requests.post(GRAPH + IG_USER + "/media_publish", data={"creation_id": cid, "access_token": IG_TOKEN}, timeout=60).json()
    print("Story paylaşıldı" if "id" in res else "Story xətası: %s" % str(res)[:200])


if __name__ == "__main__":
    mode = sys.argv[1] if len(sys.argv) > 1 else "build"
    {"build": build, "tg": tg_channel, "story": story}[mode]()
