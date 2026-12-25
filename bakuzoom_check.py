"""BakuZoom hesabının bağlantısını yoxlayır (heç nə paylaşmır). Telegram-a nəticə göndərir."""
import json
import os
import urllib.parse
import urllib.request

TOKEN = os.environ.get("INSTAGRAM_TOKEN_2", "")
UID = os.environ.get("INSTAGRAM_USER_ID_2", "")
TG = os.environ.get("TELEGRAM_TOKEN", "")
CHAT = os.environ.get("TELEGRAM_CHAT_ID", "")


def say(text):
    print(text)
    if TG and CHAT:
        data = urllib.parse.urlencode({"chat_id": CHAT, "text": text[:4000]}).encode()
        urllib.request.urlopen("https://api.telegram.org/bot%s/sendMessage" % TG, data=data, timeout=60)


def get(path, fields):
    q = urllib.parse.urlencode({"fields": fields, "access_token": TOKEN})
    try:
        with urllib.request.urlopen("https://graph.facebook.com/v21.0/%s?%s" % (path, q), timeout=60) as r:
            return json.loads(r.read())
    except urllib.error.HTTPError as e:
        return {"error": e.read().decode(errors="replace")[:300]}


if not (TOKEN and UID):
    say("⚠️ BakuZoom sirrləri (INSTAGRAM_TOKEN_2 / INSTAGRAM_USER_ID_2) tapılmadı.")
else:
    res = get(UID, "id,username,followers_count,media_count")
    if "error" in res:
        say("❌ BakuZoom bağlantısı alınmadı:\n" + res["error"])
    else:
        say("✅ BakuZoom bağlantısı işləyir\nHesab: @%s\nİzləyici: %s\nPost sayı: %s" % (
            res.get("username"), res.get("followers_count"), res.get("media_count")))
