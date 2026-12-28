"""
ReportBaku - yeni axın, 1-ci addım: tapılan xəbəri Telegram-a "xəbər kartı" kimi göndərir.

post_drafts.json-dakı İLK xəbər götürülür (hər işləmədə yalnız 1 xəbər). Siz:
  1) linki açıb xəbərə uyğun şəkil/video tapırsınız,
  2) onu bu söhbətə göndərirsiniz (şəkil, video, və ya hər ikisi),
  3) "✅ Hazırla" düyməsinə basırsınız (şəkil/videosuz üçün "⏭ Mediasız hazırla", lazım deyilsə "❌ Ləğv et").
Şəkil postu, karusel və Reels-i sonra avtomatik hazırlayıb təsdiqinizə göndəririk.
"""

import json
import re
import os
from datetime import datetime, timedelta, timezone
from pathlib import Path

import requests

IN_FILE = Path("post_drafts.json")
PENDING_FILE = Path("pending.json")


def safe_load_pending(path=None):
    """pending.json-u oxuyur; bozuqdursa ehtiyat nüsxəsindən (pending.json.bak) oxuyur. Heç vaxt çökmür."""
    import json as _j
    from pathlib import Path as _P
    p = _P(path or "pending.json")
    for cand in (p, _P(str(p) + ".bak")):
        if cand.exists():
            try:
                data = _j.loads(cand.read_text(encoding="utf-8"))
                if isinstance(data, list):
                    if cand != p:
                        print("  pending.json bozuq idi, ehtiyat nüsxədən oxundu.")
                    return data
            except Exception as ex:
                print("  Oxuma xətası (%s): %s" % (cand, str(ex)[:120]))
    return []


def safe_save_pending(data, path=None):
    """Əvvəl ehtiyat nüsxə, sonra müvəqqəti fayl, sonda atomik dəyişdirmə ilə yazır."""
    import json as _j, os as _o, shutil as _sh
    from pathlib import Path as _P
    p = _P(path or "pending.json")
    if p.exists():
        try:
            _sh.copyfile(p, _P(str(p) + ".bak"))
        except Exception:
            pass
    tmp = _P(str(p) + ".tmp")
    tmp.write_text(_j.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
    _o.replace(tmp, p)
TG_TOKEN = os.environ.get("TELEGRAM_TOKEN", "")
TG_CHAT = os.environ.get("TELEGRAM_CHAT_ID", "")
ANNOUNCE_COUNT = int(os.environ.get("ANNOUNCE_COUNT", "3"))   # hər işləmədə neçə xəbər kartı


BZ_CATS = {"ŞOU-BİZNES", "ƏYLƏNCƏ", "MƏDƏNİYYƏT", "HAVA", "YOL"}
BZ_RX = re.compile(r"yol|tıxac|parklan|avtobus|metro|nəqliyyat|hava|yağış|qar\b|temperatur|şou|müğənni|aktyor|"
                   r"klip|konsert|film|serial|əyləncə|festival|mahnı|toy\b|ulduz|bloger", re.IGNORECASE)



# --- Kateqoriya yoxlanışı (tam sözlə, siyasət qoruması ilə) ---
POLITIC_RX = re.compile(r"\b(nazir\w*|prezident\w*|hökumət\w*|parlament\w*|deputat\w*|siyasi\w*|partiya\w*|səfir\w*|"
                        r"məhkəm\w*|prokuror\w*|dövlət\w*|rəsmi\w*|lider\w*|yolverilməz\w*|ittiham\w*|hüquq\w*|"
                        r"seçki\w*|nazirlik\w*|xarici işlər)\b", re.IGNORECASE)
YOL_RX = re.compile(r"\b(yol(?!verilməz)\w*|magistral\w*|tıxac\w*|parklan\w*|avtobus\w*|metro\w*|nəqliyyat\w*|avtomobil\w*)\b", re.IGNORECASE)
HAVA_RX = re.compile(r"\b(hava|yağış\w*|qar|temperatur\w*|dumanlı\w*|küləy\w*|şaxta\w*|istilik\w*)\b", re.IGNORECASE)
EYL_RX = re.compile(r"\b(müğənni\w*|klip\w*|konsert\w*|film\w*|serial\w*|əyləncə\w*|festival\w*|mahnı\w*|aktyor\w*|"
                    r"şou\w*|ulduz\w*|bloger\w*)\b", re.IGNORECASE)


def bz_category(cat, text):
    """Mətn BakuZoom mövzusudursa ('ŞOU-BİZNES' və s. kateqoriya), əks halda None. Siyasət heç vaxt BZ deyil."""
    if POLITIC_RX.search(text):
        return None
    if cat in BZ_CATS:
        if cat == "YOL" and not YOL_RX.search(text):
            pass
        return cat
    if YOL_RX.search(text):
        return "YOL"
    if HAVA_RX.search(text):
        return "HAVA"
    if EYL_RX.search(text):
        return "ƏYLƏNCƏ"
    return None


def route(d):
    """Hesab və kateqoriya: yalnız real BakuZoom mövzusu (yol, hava, əyləncə) BakuZoom-a; qalan və siyasət Reportbaku-ya."""
    cat = str(d.get("category", "")).upper()
    text = " ".join([d.get("headline", ""), d.get("summary", "")])
    bz = bz_category(cat, text)
    if bz:
        return "bz", bz
    return "rb", cat


def card_text(e, n=1, total=1):
    warn = "⚠️ HƏSSAS MÖVZU: şəkil/video seçəndə və paylaşmazdan əvvəl diqqətli olun\n\n" if e["sensitive"] else ""
    acc = "🎪 BakuZoom" if e.get("account") == "bz" else "📰 Reportbaku"
    warn = warn + "🏷 Hesab: " + acc + "\n\n"
    return (
        "📰 XƏBƏR %d/%d (media gözləyir)\n\n%s%s\n\n%s\n\n%s\n%s\n\n"
        "1) Linki açın, xəbərə uyğun şəkil/video tapın (müəllif hüququna diqqət edin).\n"
        "2) Onları BU KARTA REPLY (cavab) edərək göndərin (bir neçə şəkil/video ola bilər).\n"
        "3) ✅ Hazırla basın. Media istəmirsinizsə ⏭ Mediasız hazırla, xəbər lazım deyilsə ❌ Ləğv et."
    ) % (n, total, warn, e["headline"], e["summary"], e.get("source_note", ""), e.get("link", ""))


def send_card(e, n=1, total=1):
    if not (TG_TOKEN and TG_CHAT):
        print("Telegram ayarları yoxdur.")
        return
    markup = {"inline_keyboard": [
        [{"text": "🖼 Foto post", "callback_data": "photo:" + e["id"]},
         {"text": "🎬 Reels", "callback_data": "reelq:" + e["id"]}],
        [{"text": "⏭ Mediasız", "callback_data": "nomedia:" + e["id"]},
         {"text": "❌ Ləğv et", "callback_data": "del:" + e["id"]}],
    ]}
    r = requests.post("https://api.telegram.org/bot%s/sendMessage" % TG_TOKEN,
                      data={"chat_id": TG_CHAT, "text": card_text(e, n, total)[:4000],
                            "disable_web_page_preview": "true", "reply_markup": json.dumps(markup)},
                      timeout=60)
    if not r.ok:
        print("Telegram xətası:", r.status_code, r.text[:200])
        return None
    return r.json()["result"]["message_id"]


def main():
    if not IN_FILE.exists():
        print("post_drafts.json yoxdur.")
        raise SystemExit(1)
    drafts = json.loads(IN_FILE.read_text(encoding="utf-8"))
    if not drafts:
        print("Bu dəfə uyğun xəbər tapılmadı (təkrar, reklam və ya məlumat azlığı).")
        if TG_TOKEN and TG_CHAT:
            requests.post("https://api.telegram.org/bot%s/sendMessage" % TG_TOKEN,
                          data={"chat_id": TG_CHAT, "text": "ℹ️ Bu dəfə yeni uyğun xəbər tapılmadı. Bir az sonra yenidən 'Xeber topla' işə salın."},
                          timeout=60)
        return
    now = datetime.now(timezone.utc)
    stamp = (now + timedelta(hours=4)).strftime("%Y%m%d-%H%M%S")
    pending = safe_load_pending(PENDING_FILE)
    chosen = drafts[:ANNOUNCE_COUNT]
    for i, d in enumerate(chosen, 1):
        entry = {
            "id": "%s-%02d" % (stamp, i),
            "kind": "news",
            "created": now.isoformat(),
            "status": "awaiting_media",
            "custom": False,
            "media": [],
            "category": route(d)[1],
            "account": route(d)[0],
            "headline": d["headline"],
            "summary": d["summary"],
            "caption_text": d.get("caption_text", ""),
            "tg_caption": d.get("tg_caption", ""),
            "mood": d.get("mood", "neytral"),
            "hook": d.get("hook", ""),
            "voiceover": d.get("voiceover", ""),
            "hashtags": d.get("hashtags", []),
            "highlight": d.get("highlight", []),
            "source_note": d.get("source_note", ""),
            "source_title": d.get("source_title", ""),
            "link": d.get("link", ""),
            "sensitive": bool(d.get("sensitive")),
        }
        entry["card_id"] = send_card(entry, i, len(chosen))
        pending.append(entry)
        print("Xəbər kartı göndərildi:", entry["headline"])
    safe_save_pending(pending, PENDING_FILE)
    if chosen and TG_TOKEN and TG_CHAT:
        kb = {"inline_keyboard": [
            [{"text": "🎬 Hamısını Reels et (diktor)", "callback_data": "reelall:" + stamp}],
            [{"text": "🖼 Hamısını foto post", "callback_data": "photoall:" + stamp}],
        ]}
        requests.post("https://api.telegram.org/bot%s/sendMessage" % TG_TOKEN,
                      data={"chat_id": TG_CHAT, "text": "📦 %d xəbər hazırdır. Hamısına eyni formada bir düymə ilə:" % len(chosen),
                            "reply_markup": json.dumps(kb)}, timeout=60)


if __name__ == "__main__":
    main()
