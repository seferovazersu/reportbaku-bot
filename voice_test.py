"""
ReportBaku - bütün Gemini TTS səslərini yoxlayır. İşləyənləri voices_ok.json-a yazır, nəticəni Telegram-a göndərir.
"""
import json
import os
import time

import requests

KEY = os.environ.get("GEMINI_API_KEY", "")
TG = os.environ.get("TELEGRAM_TOKEN", "")
CHAT = os.environ.get("TELEGRAM_CHAT_ID", "")
MODEL = os.environ.get("TTS_TEST_MODEL", "gemini-3.1-flash-tts-preview")
VOICES = ["Kore", "Charon", "Puck", "Leda", "Zephyr", "Fenrir", "Orus", "Aoede", "Callirrhoe", "Autonoe",
          "Enceladus", "Iapetus", "Umbriel", "Algieba", "Despina", "Erinome", "Algenib", "Rasalgethi",
          "Laomedeia", "Achernar", "Alnilam", "Schedar", "Gacrux", "Pulcherrima", "Achird", "Zubenelgenubi",
          "Vindemiatrix", "Sadachbia", "Sadaltager", "Sulafat"]
TEXT = "Bakıda bu gün hava dəyişkən olacaq, səhər saatlarında yağış gözlənilir."


def test(voice):
    body = {"contents": [{"parts": [{"text": TEXT}]}],
            "generationConfig": {"responseModalities": ["AUDIO"],
                                 "speechConfig": {"voiceConfig": {"prebuiltVoiceConfig": {"voiceName": voice}}}}}
    try:
        r = requests.post("https://generativelanguage.googleapis.com/v1beta/models/%s:generateContent" % MODEL,
                          json=body, headers={"x-goog-api-key": KEY}, timeout=120)
        if r.ok and r.json().get("candidates"):
            return True, ""
        return False, "HTTP %s %s" % (r.status_code, r.text[:80].replace("\n", " "))
    except Exception as e:
        return False, type(e).__name__


def load(name, default):
    try:
        return json.load(open(name, encoding="utf-8"))
    except Exception:
        return default


def main():
    ok = load("voices_ok.json", [])
    tested = load("voices_tested.json", [])
    todo = [x for x in VOICES if x not in tested][:10]        # gündə ən çox 10 yeni səs (limit)
    bad = []
    if not todo:
        print("Bütün səslər artıq yoxlanılıb.")
        return
    for v in todo:
        good, why = test(v)
        tested.append(v)
        if good:
            ok.append(v)
        else:
            bad.append("%s (%s)" % (v, why))
        time.sleep(22)                                        # dəqiqədə 3 sorğu limiti üçün
    json.dump(ok, open("voices_ok.json", "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    json.dump(tested, open("voices_tested.json", "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    msg = "🎙 SƏS YOXLANIŞI (%d/%d yoxlanıb)\n\n✅ İşləyənlər (%d):\n%s\n\n❌ İşləməyənlər (%d):\n%s" % (
        len(tested), len(VOICES), 
        len(ok), ", ".join(ok) or "yoxdur", len(bad), "\n".join(bad) or "yoxdur")
    if TG and CHAT:
        requests.post("https://api.telegram.org/bot%s/sendMessage" % TG,
                      data={"chat_id": CHAT, "text": msg[:4000]}, timeout=60)
    print(msg)


if __name__ == "__main__":
    main()
