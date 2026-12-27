"""Independent Telegram tip inbox and Azerbaijani rule-based editor.
No Instagram access, repository writes, external AI, or local message storage.
"""
import http.client
import json
import os
import re
import sys
import time
import urllib.error
import urllib.request

TOKEN = os.getenv("NEWS_DESK_TOKEN", "").strip()
ADMIN = os.getenv("NEWS_DESK_ADMIN_ID", "").strip()
USERNAME = os.getenv("NEWS_DESK_BOT_USERNAME", "").strip().lstrip("@").lower()
MAX_MESSAGES = 40


class TelegramError(Exception):
    def __init__(self, method, code):
        super().__init__(f"Telegram {method}: HTTP/API {code}")
        self.code = code


def _api_once(method, **data):
    # Never include the request URL, response body, or message content in logs.
    req = urllib.request.Request(
        f"https://api.telegram.org/bot{TOKEN}/{method}",
        data=json.dumps(data, ensure_ascii=False).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=25) as response:
            result = json.load(response)
    except urllib.error.HTTPError as exc:
        raise TelegramError(method, exc.code) from None
    except (urllib.error.URLError, TimeoutError, ValueError, OSError, http.client.HTTPException):
        raise TelegramError(method, "network") from None
    if not result.get("ok"):
        raise TelegramError(method, result.get("error_code", "unknown"))
    return result.get("result")


def api(method, **data):
    # Read-only calls (including the same acknowledgement offset) can be
    # retried safely. Never automatically retry sendMessage/copyMessage:
    # a timeout may occur after delivery, causing duplicate submissions.
    retryable = method in {"getMe", "getWebhookInfo", "getChat", "getUpdates"}
    delays = (2, 4, 8) if retryable else ()
    for attempt in range(len(delays) + 1):
        try:
            return _api_once(method, **data)
        except TelegramError as exc:
            if attempt == len(delays) or exc.code not in ("network", 500, 502, 503, 504):
                raise
            print(f"Telegram {method}: temporary connection issue; retry {attempt + 1}/{len(delays)}.", flush=True)
            time.sleep(delays[attempt])


def send(chat, text):
    return api("sendMessage", chat_id=chat, text=text,
               link_preview_options={"is_disabled": True})


def reply_user(chat, text):
    try:
        send(chat, text)
    except TelegramError as exc:
        if str(chat) == ADMIN or exc.code not in (400, 403):
            raise


PUBLIC_HELP = """📩 ReportBaku / BakuZoom – Xəbər göndər

Hadisənin qısa təsvirini, vaxtını və ümumi yerini yaz.
Məsələn: /xeber Bu gün Yasamalda yol bağlanıb.

Foto və ya videonu göndərərkən açıqlamasını /xeber ilə başlat.
Hər foto/video ayrıca, albom olmadan göndərilsin.

Yalnız öz materialını və ya paylaşmağa icazən olan materialı göndər.
Şəxsi ünvan, telefon, sənəd, uşaqların tanıdıcı görüntüləri və başqa həssas məlumatları göndərmə.
Təcili təhlükə zamanı bu botdan yox, aidiyyəti təcili yardım xidmətindən istifadə et.

/xeber ilə göndərməklə materialın redaksiya tərəfindən yoxlanılmasına razılıq verirsən.
Material avtomatik yayımlanmır; redaksiya ayrıca qərar verir.
Bot pulsuz periodik işləyir, cavab gecikə bilər."""

ADMIN_HELP = """🛠 Xəbər masası – redaktor (yalnız admin)

/yoxla reportbaku Xəbər mətni...
/yoxla bakuzoom Xəbər mətni...

Gələn xəbərə cavab (Reply) verib /yoxla reportbaku və ya /yoxla bakuzoom da yaza bilərsən.
Qayda əsaslı yoxlama: orfoqrafiya nümunələri, oxunaqlılıq, mənbə və mümkün məzmun riskləri.
Nəticə ilkin rəydir, fakt yoxlaması və Meta qərarı deyil.
Hazır paylaşım botuna təsir etmir."""

# Conservative corrections rather than guessing unknown words or names.
SPELLING = {
    "heçkim": "heç kim",
    "heçnə": "heç nə",
    "hərşey": "hər şey",
    "birçox": "bir çox",
    "bugün": "bu gün",
    "hələdə": "hələ də",
    "hərbir": "hər bir",
    "birşey": "bir şey",
    "hal hazırda": "hazırda",
}
RISK = [
    (r"\b(?:qətl|öldür|intihar|qanlı|zorakılıq|işgəncə|partlayış)\w*",
     "Həssas hadisə: qrafik kadrları, zərərli təfərrüatı və konteksti əl ilə yoxla."),
    (r"\b(?:uşaq|azyaşlı|yetkinlik yaşına çatmayan)\w*",
     "Azyaşlı: şəxsiyyət və görüntü məxfiliyini yoxla."),
    (r"\b(?:ünvanı|telefon nömrəsi|şəxsiyyət vəsiqəsi|fin kod)\b",
     "Şəxsi məlumat: dərcdən əvvəl məxfilik və razılığı yoxla."),
    (r"\b(?:nifrət|təhqir|ayrı-seçkilik)\w*",
     "Həssas ifadə: kontekst, hədəfləmə və təhqir riskini yoxla."),
    (r"\b(?:çılpaq|porno|cinsi zorakılıq)\w*",
     "Cinsi və həssas məzmun: mətn və görüntünün uyğunluğunu ayrıca yoxla."),
    (r"\b(?:reklam|sponsor|mərc|qumar|kazino)\w*",
     "Reklam və ya tənzimlənən mövzu: müvafiq qaydaları və açıqlamanı yoxla."),
]


def preserve_case(match, replacement):
    value = match.group()
    if value.isupper():
        return replacement.upper()
    if value[:1].isupper():
        return replacement[:1].upper() + replacement[1:]
    return replacement


def edit(text, brand):
    text = text.strip()[:3000]
    # Never silently alter names, links, handles, or direct quotations.
    # Protected spans are restored unchanged after conservative edits.
    protected = re.compile(r'https?://\S+|@[\w.]+|#[\w]+|«[^»]*»|“[^”]*”|"[^"]*"')
    parts = []
    cursor = 0
    changes = []

    def fix(segment):
        for old, new in SPELLING.items():
            pattern = r"(?<!\w)" + re.escape(old) + r"(?!\w)"
            segment, count = re.subn(
                pattern, lambda m: preserve_case(m, new), segment, flags=re.I
            )
            if count:
                changes.append(f"{old} → {new}")
        return segment

    for m in protected.finditer(text):
        parts.append(fix(text[cursor:m.start()]))
        parts.append(m.group())
        cursor = m.end()
    parts.append(fix(text[cursor:]))
    revised = "".join(parts)
    notes = []
    first = revised.splitlines()[0] if revised else ""
    if len(first) > 100:
        notes.append("İlk sətri daha qısa, konkret və fakt əsaslı başlığa böl.")
    if re.search(r"\b(?:ŞOK|DƏHŞƏT|İnanılmaz|hamı şokda|görün nə oldu|mütləq bax)\b", text, re.I):
        notes.append("Sensasiya yaradan sözləri fakt əsaslı ifadə ilə əvəz etməyi düşün.")
    if re.search(r"[!?]{2,}", text):
        notes.append("Təkrarlanan nida və sual işarələrini azalt.")
    letters = [c for c in text if c.isalpha()]
    if len(letters) > 15 and sum(c.isupper() for c in letters) / len(letters) > .55:
        notes.append("Böyük hərflərin çox istifadəsini azalt.")
    if not re.search(r"https?://|mənbə|məlumatına görə|bildirib|açıqlayıb|istinadən|rəsmi", text, re.I):
        notes.append("Mənbəni, hadisənin vaxtını və doğruluğunu əl ilə dəqiqləşdir.")
    if brand == "bakuzoom":
        notes.append("BakuZoom: əyləncə və şəhər həyatına aid başlığın şəxsləri alçaltmamasını yoxla.")
    else:
        notes.append("ReportBaku: neytral başlıq, dəqiq mənbə və yenilənmə vaxtına üstünlük ver.")
    warnings = [note for pattern, note in RISK if re.search(pattern, text, re.I)]
    if re.search(r"(?:\+994|0\d{2})[\s-]*\d{3}[\s-]*\d{2}[\s-]*\d{2}", text):
        warnings.append("Telefon nömrəsinə bənzər məlumat var; dərcdən əvvəl yoxla.")
    return revised, changes, notes, warnings


def command(text):
    m = re.match(r"^/([A-Za-z_]+)(?:@([A-Za-z0-9_]+))?(?:\s+|$)", text)
    if not m or (m.group(2) and m.group(2).lower() != USERNAME):
        return "", text
    return m.group(1).lower(), text[m.end():].strip()


def handle(message):
    chat = message.get("chat", {})
    if chat.get("type") != "private":
        return
    chat_id = chat.get("id")
    is_admin = str(chat_id) == ADMIN and str(message.get("from", {}).get("id")) == ADMIN
    text = str(message.get("text") or message.get("caption") or "").strip()
    cmd, body = command(text)
    if cmd in ("start", "help"):
        reply_user(chat_id, PUBLIC_HELP + ("\n\n" + ADMIN_HELP if is_admin else ""))
        return
    if cmd == "yoxla":
        if not is_admin:
            reply_user(chat_id, "Yalnız redaksiya üçün nəzərdə tutulmuş funksiyadır.")
            return
        args = body.split(maxsplit=1)
        brand = args[0].strip("@\u200b\u200c\u200d\ufeff").casefold() if args else ""
        if brand not in ("reportbaku", "bakuzoom"):
            reply_user(chat_id, "Səhifə adını reportbaku və ya bakuzoom kimi yaz.\n\n" + ADMIN_HELP)
            return
        source = args[1] if len(args) > 1 else ""
        if not source:
            reply = message.get("reply_to_message", {})
            source = reply.get("text") or reply.get("caption") or ""
            source = re.sub(r"^📩 YENİ TƏQDİMAT[^\n]*\n+", "", source, count=1)
            source = re.sub(r"^/xeber(?:@\w+)?\s+", "", source, count=1, flags=re.I)
        if not source.strip():
            reply_user(chat_id, "Yoxlanılacaq mətn yoxdur. " + ADMIN_HELP)
            return
        if len(source) > 3000:
            reply_user(chat_id, "Mətn 3000 simvoldan uzundur. Hissələrə bölüb göndər.")
            return
        revised, changes, notes, warnings = edit(source, brand)
        report = (
            f"🧠 XƏBƏR REDAKTORU | {brand}\n\n"
            + "✍️ Yazılış: " + ("; ".join(changes) if changes else "Lüğətdəki nümunələr üzrə səhv tapılmadı.")
            + "\n\n💡 Tövsiyələr:\n• " + "\n• ".join(notes)
            + "\n\n⚠️ Risk siqnalları:\n"
            + ("• " + "\n• ".join(warnings) if warnings else "Tanımlanmış açar sözlər üzrə siqnal tapılmadı; bu, təhlükəsizlik zəmanəti deyil.")
            + "\n\nMətn və görüntünü əl ilə yoxla. Avtomatik paylaşım yoxdur."
        ).replace("Tanımlanmış", "Müəyyən edilmiş")
        reply_user(chat_id, report)
        reply_user(chat_id, "📝 Düzəliş təklifi (faktlar təsdiqlənməyib):\n\n" + revised)
        return
    if cmd != "xeber":
        # Avoid spamming replies to arbitrary media/messages.
        if text or message.get("photo") or message.get("video"):
            reply_user(chat_id, "Xəbər göndərmək üçün mətni və ya foto/video açıqlamasını /xeber ilə başlat. /help")
        return
    if not body or len(body) > 3000:
        reply_user(chat_id, "Qısa təsvir yaz (1–3000 simvol), məsələn: /xeber Hadisə harada və nə vaxt baş verib?")
        return
    if message.get("media_group_id"):
        reply_user(chat_id, "Albom qəbul edilmir. Foto və videoları ayrıca, hər birini /xeber açıqlaması ilə göndər.")
        return
    tag = "📩 YENİ TƏQDİMAT (təsdiqlənməyib)\n\n"
    if message.get("photo") or message.get("video"):
        if len(tag + body) > 900:
            reply_user(chat_id, "Foto/video üçün daha qısa açıqlama yaz (850 simvola qədər).")
            return
        try:
            api("copyMessage", chat_id=int(ADMIN), from_chat_id=chat_id,
                message_id=message["message_id"], caption=tag + body)
        except TelegramError as exc:
            if exc.code != 400:
                raise
            reply_user(chat_id, "Media çatdırılmadı. Əlçatan foto/video kimi yenidən göndər.")
            return
    elif message.get("text"):
        send(int(ADMIN), tag + body)
    else:
        reply_user(chat_id, "Yalnız mətn, foto və video qəbul edilir; sənəd və digər faylları göndərmə.")
        return
    # Delivery has succeeded. A blocked sender must not cause repeat delivery.
    try:
        reply_user(chat_id, "✅ Material redaksiyaya çatdırıldı. Avtomatik yayımlanmır.")
    except TelegramError as exc:
        if exc.code not in (400, 403):
            print("Confirmation could not be sent; the material was delivered.")


def main():
    if not re.fullmatch(r"\d+:[A-Za-z0-9_-]+", TOKEN):
        raise ValueError("NEWS_DESK_TOKEN missing or invalid")
    if not re.fullmatch(r"[1-9]\d*", ADMIN):
        raise ValueError("NEWS_DESK_ADMIN_ID must be a private Telegram user ID")
    if not re.fullmatch(r"[a-z0-9_]{2,29}bot", USERNAME):
        raise ValueError("NEWS_DESK_BOT_USERNAME missing or invalid")
    me = api("getMe")
    if str(me.get("username", "")).lower() != USERNAME:
        raise ValueError("Bot username does not match; no messages were read.")
    if api("getWebhookInfo").get("url"):
        raise ValueError("Webhook already configured; no changes made.")
    admin_chat = api("getChat", chat_id=int(ADMIN))
    if admin_chat.get("type") != "private" or str(admin_chat.get("id")) != ADMIN:
        raise ValueError("Admin must use a private chat with the new bot.")
    batch = api("getUpdates", limit=MAX_MESSAGES, timeout=0, allowed_updates=["message"])
    count = 0
    last = None
    try:
        for update in batch:
            if "message" in update:
                try:
                    handle(update["message"])
                except TelegramError as exc:
                    # Blocked/unreachable sender: skip only if this is not a tip
                    # requiring delivery. On delivery trouble, stop without ack.
                    msg = update["message"]
                    cmd, _ = command(str(msg.get("text") or msg.get("caption") or "").strip())
                    if cmd == "xeber" or str(msg.get("chat", {}).get("id")) == ADMIN or exc.code not in (400, 403):
                        raise
            last = update["update_id"]
            count += 1
    finally:
        if last is not None:
            # Telegram confirms earlier updates when receiving this offset.
            # Any newly returned updates remain unconfirmed for next run.
            api("getUpdates", offset=last + 1, limit=1, timeout=0, allowed_updates=["message"])
    print(f"News Desk: processed {count} update(s). No content logged.")


if __name__ == "__main__":
    try:
        main()
    except (TelegramError, ValueError) as exc:
        print(str(exc), file=sys.stderr)
        sys.exit(1)
    except Exception:
        print("News Desk: unexpected error (details hidden to protect private data).", file=sys.stderr)
        sys.exit(1)
