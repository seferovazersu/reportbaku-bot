"""Independent Telegram tip inbox and Azerbaijani rule-based editor.
No Instagram access, repository writes, external AI, or local message storage.
"""
import hashlib
import hmac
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
UPDATE_TYPES = ["message", "callback_query"]
SEEN_APPROVALS = set()
SEEN_CONTENT = set()
CONSENT_TITLE = "📩 Materialı redaksiyaya göndərək?"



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

Mətn, foto və videonu adi mesaj kimi göndər. Başqa kanaldan yönləndirilmiş xəbər də qəbul olunur. /xeber yazmaq lazım deyil.
Foto və videoya istəsən hadisənin vaxtını, ümumi yerini və qısa təsvirini əlavə et.
Hər material üçün “Redaksiyaya göndər” düyməsi çıxacaq; yalnız təsdiq etdikdə material redaksiyaya ötürüləcək.

Yalnız öz materialını və ya redaksiyaya təqdim etməyə icazən olan materialı göndər. Yönləndirmə yayım icazəsi demək deyil.
Şəxsi ünvan, telefon, sənəd, uşaqların tanıdıcı görüntüləri və başqa həssas məlumatları göndərmə.
Təcili təhlükə zamanı aidiyyəti təcili xidmətə müraciət et.
Material avtomatik yayımlanmır; redaksiya mənbəni və yayım icazəsini ayrıca yoxlayır.
Bot periodik işləyir; mesaj və düymə cavabı gecikə bilər.
/help – kömək."""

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


def consent_data(action, chat_id, message_id):
    # Telegram callback data is untrusted. Bind consent to the chat and
    # exact source message with a short keyed authentication tag.
    payload = f"nd2:{action}:{chat_id}:{message_id}"
    sig = hmac.new(TOKEN.encode(), payload.encode(), hashlib.sha256).hexdigest()[:20]
    return f"nd2:{action}:{message_id}:{sig}"


def is_supported(message):
    return bool(message.get("text") or message.get("photo") or message.get("video"))


def request_consent(message):
    chat_id = message["chat"]["id"]
    if message.get("has_protected_content"):
        reply_user(chat_id, "Qorunan material qəbul edilmir. Yalnız icazəli material göndər.")
        return
    if not is_supported(message):
        reply_user(chat_id, "Mətn, foto və ya video göndərə bilərsən. Sənəd və digər fayllar qəbul edilmir.")
        return
    note = CONSENT_TITLE + (
        "\nBu materialı redaksiyaya təqdim etməyə icazən olduğunu və redaksiya yoxlamasına razı olduğunu təsdiqlə."
        "\nYönləndirilmiş xəbər yayım icazəsi demək deyil. Şəxsi və həssas məlumat göndərmə."
        "\nMaterial avtomatik yayımlanmayacaq. Cavab periodik gəldiyi üçün gecikə bilər."
    )
    if message.get("media_group_id"):
        note += "\nAlbomun hər foto/video hissəsi ayrıca təsdiqlənir."
    api("sendMessage", chat_id=chat_id, text=note,
        reply_parameters={"message_id": message["message_id"], "allow_sending_without_reply": False},
        reply_markup={"inline_keyboard": [[
            {"text": "✅ Redaksiyaya göndər", "callback_data": consent_data("yes", chat_id, message["message_id"])},
            {"text": "❌ İmtina", "callback_data": consent_data("no", chat_id, message["message_id"])}
        ]]})


def finish_prompt(chat_id, prompt_id, text):
    # Removing the buttons reduces duplicate submissions; a network loss
    # after delivery is still ambiguous, so there is no exactly-once claim.
    try:
        api("editMessageText", chat_id=chat_id, message_id=prompt_id,
            text=text, reply_markup={"inline_keyboard": []})
        return
    except TelegramError:
        try:
            api("editMessageReplyMarkup", chat_id=chat_id, message_id=prompt_id,
                reply_markup={"inline_keyboard": []})
        except TelegramError:
            pass
    try:
        reply_user(chat_id, text)
    except TelegramError:
        print("Consent status could not be updated.")


def ack_callback(query):
    # A callback may have expired by the time a scheduled job runs.
    # This UI acknowledgement is best-effort, independent of delivery.
    try:
        api("answerCallbackQuery", callback_query_id=query["id"])
    except TelegramError:
        pass


def fingerprint(source):
    text = str(source.get("text") or source.get("caption") or "")
    cmd, body = command(text.strip())
    if cmd == "xeber":
        text = body
    normalized = re.sub(r"\s+", " ", text).strip().casefold()
    media = source.get("video") or (source.get("photo") or [{}])[-1]
    identity = media.get("file_unique_id", "") if isinstance(media, dict) else ""
    if not normalized and not identity:
        return None
    return hashlib.sha256((identity + "\0" + normalized).encode()).hexdigest()


def source_header(source):
    origin = source.get("forward_origin") or {}
    if origin or source.get("forward_date"):
        # Include only a public channel username, never hidden/private identities.
        origin_chat = origin.get("chat") or source.get("forward_from_chat") or {}
        username = str(origin_chat.get("username") or "")
        if origin_chat.get("type") == "channel" and re.fullmatch(r"[A-Za-z0-9_]{5,32}", username):
            return f"📩 YENİ TƏQDİMAT (təsdiqlənməyib) | Yönləndirilib: @{username}\n\n"
        return "📩 YENİ TƏQDİMAT (təsdiqlənməyib) | Yönləndirilib, mənbə yoxlanmalıdır\n\n"
    return "📩 YENİ TƏQDİMAT (təsdiqlənməyib)\n\n"


def deliver_source(chat_id, source):
    # Telegram chat only: never write submitted material to disk or GitHub.
    header = source_header(source)
    content = str(source.get("text") or source.get("caption") or "")
    cmd, body = command(content.strip())
    if cmd == "xeber":
        content = body
    if source.get("text") and len(header + content) <= 3500:
        send(int(ADMIN), header + content)
        return
    kwargs = {"chat_id": int(ADMIN), "from_chat_id": chat_id, "message_id": source["message_id"]}
    # Preserve the original caption if a prefixed caption would exceed the limit.
    media = bool(source.get("photo") or source.get("video"))
    # Conservative UTF-16 limit, including emoji.
    short_caption = len((header + content).encode("utf-16-le")) // 2 <= 1000
    if media and short_caption:
        kwargs["caption"] = header + content
    copied = api("copyMessage", **kwargs)
    if not media or not short_caption:
        # The original message is delivered already. A note failure must
        # not cause us to copy the original a second time.
        try:
            api("sendMessage", chat_id=int(ADMIN), text=header.strip(),
                reply_parameters={"message_id": copied["message_id"]})
        except (TelegramError, KeyError, TypeError):
            print("Submission delivered; accompanying notice could not be sent.")


def handle_callback(query):
    ack_callback(query)
    prompt = query.get("message") or {}
    chat = prompt.get("chat") or {}
    chat_id = chat.get("id")
    prompt_id = prompt.get("message_id")
    if chat.get("type") != "private" or query.get("from", {}).get("id") != chat_id or not prompt_id:
        return
    data = str(query.get("data") or "")
    match = re.fullmatch(r"nd2:(yes|no):([1-9]\d*):([0-9a-f]{20})", data)
    if not match:
        return
    action, original_id = match.group(1), int(match.group(2))
    expected = consent_data(action, chat_id, original_id)
    if not hmac.compare_digest(data, expected):
        return
    if not str(prompt.get("text") or "").startswith(CONSENT_TITLE):
        return
    key = (chat_id, original_id)
    if key in SEEN_APPROVALS:
        return
    if action == "no":
        SEEN_APPROVALS.add(key)
        finish_prompt(chat_id, prompt_id, "❌ İmtina edildi. Material redaksiyaya ötürülmədi.")
        return
    source = prompt.get("reply_to_message") or {}
    if (source.get("message_id") != original_id or source.get("chat", {}).get("id") != chat_id
            or source.get("from", {}).get("id") != chat_id or not is_supported(source)):
        SEEN_APPROVALS.add(key)
        finish_prompt(chat_id, prompt_id, "⚠️ İlkin material əlçatan deyil. Zəhmət olmasa yenidən göndər.")
        return
    if source.get("has_protected_content"):
        SEEN_APPROVALS.add(key)
        finish_prompt(chat_id, prompt_id, "⚠️ Qorunan material redaksiyaya ötürülmədi.")
        return
    digest = fingerprint(source)
    content_key = (chat_id, digest)
    if digest and content_key in SEEN_CONTENT:
        SEEN_APPROVALS.add(key)
        finish_prompt(chat_id, prompt_id, "🔁 Bu material cari yoxlamada artıq qəbul edilib.")
        return
    try:
        deliver_source(chat_id, source)
    except TelegramError as exc:
        if exc.code == 400:
            SEEN_APPROVALS.add(key)
            finish_prompt(chat_id, prompt_id, "⚠️ Material ötürülmədi. Əlçatan və icazəli materialı yenidən göndər.")
            return
        # For temporary errors do not acknowledge this update yet.
        raise
    SEEN_APPROVALS.add(key)
    if digest:
        SEEN_CONTENT.add(content_key)
    finish_prompt(chat_id, prompt_id, "✅ Material redaksiyaya çatdırıldı. Avtomatik yayımlanmır.")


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
    if cmd == "xeber" and not body and not (message.get("photo") or message.get("video")):
        reply_user(chat_id, "Mətn, foto və ya videonu birbaşa göndər. /xeber yazmağa ehtiyac yoxdur.")
        return
    if cmd and cmd != "xeber":
        reply_user(chat_id, PUBLIC_HELP)
        return
    request_consent(message)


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
    batch = api("getUpdates", limit=MAX_MESSAGES, timeout=0, allowed_updates=UPDATE_TYPES)
    SEEN_APPROVALS.clear()
    SEEN_CONTENT.clear()
    count = 0
    last = None
    try:
        for update in batch:
            if "callback_query" in update:
                handle_callback(update["callback_query"])
            elif "message" in update:
                try:
                    handle(update["message"])
                except TelegramError as exc:
                    # A user who deleted a message or blocked the bot must not
                    # prevent other submissions. Admin and network errors surface.
                    if str(update["message"].get("chat", {}).get("id")) == ADMIN or exc.code not in (400, 403):
                        raise
            last = update["update_id"]
            count += 1
    finally:
        if last is not None:
            # Telegram confirms earlier updates when receiving this offset.
            # Any newly returned updates remain unconfirmed for next run.
            api("getUpdates", offset=last + 1, limit=1, timeout=0, allowed_updates=UPDATE_TYPES)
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
