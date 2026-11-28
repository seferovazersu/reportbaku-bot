"""
ReportBaku - həftəlik sual/seçim: Telegram kanalına növbəti mövzu ilə sorğu göndərir.
Hər həftə mövzu növbə ilə dəyişir (həftənin nömrəsinə görə).
"""
import json
import os
from datetime import datetime, timedelta, timezone

import requests

TG_TOKEN = os.environ.get("TELEGRAM_TOKEN", "")
CHANNEL = os.environ.get("TELEGRAM_CHANNEL_ID", "")

POLLS = [
    ("Bakıda hansı nəqliyyat problemi sizi ən çox narahat edir?",
     ["Tıxac", "Avtobus gözləmə", "Parklanma", "Yol keyfiyyəti"]),
    ("Sizcə hansı xəbər növü daha çox izlənməlidir?",
     ["Bakı xəbərləri", "İqtisadiyyat", "Hava və ekologiya", "İdman"]),
    ("Hansı saatda xəbər oxumağı sevirsiniz?",
     ["Səhər (08:00–10:00)", "Günorta (12:00–14:00)", "Axşam (18:00–20:00)", "Gecə (21:00 sonra)"]),
    ("Gündəlik həyatınızda ən çox hansı xidmət lazımdır?",
     ["Kommunal ödənişlər", "Səhiyyə", "Təhsil", "Dövlət xidmətləri"]),
]


def main():
    if not (TG_TOKEN and CHANNEL):
        print("TELEGRAM_TOKEN və ya TELEGRAM_CHANNEL_ID yoxdur.")
        return
    baku = datetime.now(timezone.utc) + timedelta(hours=4)
    question, options = POLLS[baku.isocalendar()[1] % len(POLLS)]
    r = requests.post("https://api.telegram.org/bot%s/sendPoll" % TG_TOKEN, data={
        "chat_id": CHANNEL,
        "question": question,
        "options": json.dumps(options, ensure_ascii=False),
        "is_anonymous": "true",
        "allows_multiple_answers": "false",
    }, timeout=60)
    print("Sorğu göndərildi" if r.ok else "Xəta: %s %s" % (r.status_code, r.text[:200]))


if __name__ == "__main__":
    main()
