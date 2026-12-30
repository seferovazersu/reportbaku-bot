"""Independent Telegram tip inbox and Azerbaijani rule-based editor.
No publishing, repository writes, external AI, or local message storage.
Optional Smart News SMM reads basic account statistics only on admin request.
"""
import hashlib
import hmac
import http.client
import json
import os
import re
import sys
import time
import unicodedata
from datetime import datetime, timedelta, timezone
import urllib.error
import urllib.request

from news_bridge import (APPROVAL_USERNAME, BridgeError, encode, payload_for, visual_text, strip_viewer_label)

TOKEN = os.getenv("NEWS_DESK_TOKEN", "").strip()
ADMIN = os.getenv("NEWS_DESK_ADMIN_ID", "").strip()
USERNAME = os.getenv("NEWS_DESK_BOT_USERNAME", "").strip().lstrip("@").lower()
MAX_MESSAGES = 40
UPDATE_TYPES = ["message", "callback_query"]
SEEN_APPROVALS = set()
SEEN_CONTENT = set()
SEEN_REVIEWS = set()
REVIEW_TITLE = "📥 İZLƏYİCİ XƏBƏRİ"
APPROVAL_BOT = "https://t.me/Report_baku_approve_bot"
BRIDGE_ENABLED = os.getenv("NEWS_DESK_BRIDGE_ENABLED", "").lower() == "true"
BRIDGE_TARGET_OK = os.getenv("NEWS_DESK_BRIDGE_TARGET_OK", "").lower() == "true"
CONSENT_TITLE = "📩 Materialı redaksiyaya göndərək?"
SMART_ENABLED = os.getenv("SMART_NEWS_ENABLED", "").lower() == "true"
SMART_REQUESTS = 0


def smart_call(chat_id, action):
    # Bound expensive requests per poll; keep existing intake and bridge responsive.
    global SMART_REQUESTS
    import smart_news
    if action in ("trend", "smm_rb", "smm_bz"):
        if SMART_REQUESTS >= 2:
            reply_user(chat_id, "SMART NEWS: cari yoxlamada sorğu limiti doldu. Növbəti yoxlamada yenidən düyməni bas.")
            return
        SMART_REQUESTS += 1
    try:
        smart_news.action(api, chat_id, action)
    except TelegramError:
        # Do not hide Telegram transport errors from the existing retry logic.
        raise
    except Exception:
        reply_user(chat_id, "SMART NEWS: sorğu tamamlanmadı. Mövcud xəbər sistemi dəyişdirilməyib.")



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

Mətn, foto və videonu birbaşa bu şəxsi çata göndər. /xeber və əlavə təsdiq tələb olunmur.
Hadisənin vaxtını, ümumi yerini və qısa təsvirini mümkün olduqda foto/video açıqlamasına yaz.
Başqa kanaldan yönləndirilmiş material da qəbul olunur; yönləndirmə yayım icazəsi demək deyil.

Göndərməklə materialın, Telegram adının və istifadəçi ID-nin redaksiya tərəfindən nəzərdən keçirilməsinə razılıq verirsən. Bunlar digər izləyicilərə göstərilmir və sistem tərəfindən avtomatik dərc edilmir.
Yalnız redaksiyaya göndərməyə icazən olan materialı paylaş. Şəxsi ünvan, telefon, sənədlər, azyaşlıların tanıdıcı görüntüləri və digər həssas məlumatları göndərmə.
Təcili təhlükə zamanı aidiyyəti təcili xidmətə müraciət et.
Material avtomatik yayımlanmır. Bot periodik işləyir; qəbul mesajı gecikə bilər.
/help – kömək."""

ADMIN_HELP = """🛠 Xəbər masası – redaktor (yalnız admin)

/yoxla reportbaku Xəbər mətni...
/yoxla bakuzoom Xəbər mətni...

Gələn xəbərə cavab (Reply) verib /yoxla reportbaku və ya /yoxla bakuzoom da yaza bilərsən.
Qayda əsaslı yoxlama: orfoqrafiya nümunələri, oxunaqlılıq, mənbə və mümkün məzmun riskləri.
Nəticə ilkin rəydir, fakt yoxlaması və Meta qərarı deyil.
Avtomatik keçid aktivdirsə, yalnız təsdiqlənmiş material əsas botun xəbər növbəsinə göndərilir; paylaşım yenə sənin qərarındır.\n/mətn əvəzinə /metn Xəbər mətni (açıqlaması olmayan mediaya Reply)."""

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
    m = re.match(r"^/([A-Za-z_][A-Za-z_0-9]*)(?:@([A-Za-z0-9_]+))?(?:\s+|$)", text)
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


def inbox_id(chat_id, message_id):
    raw = f"tip:{chat_id}:{message_id}".encode()
    return "ND-" + hmac.new(TOKEN.encode(), raw, hashlib.sha256).hexdigest()[:12].upper()


def clean_overlay_text(text):
    return visual_text(strip_viewer_label(text), multiline=True)


def review_data(action, copied_id):
    payload = f"nd3:{action}:{ADMIN}:{copied_id}"
    sig = hmac.new(TOKEN.encode(), payload.encode(), hashlib.sha256).hexdigest()[:20]
    return f"nd3:{action}:{copied_id}:{sig}"


def sender_label(message):
    person = message.get("from") or {}
    name = " ".join(str(person.get(x) or "") for x in ("first_name", "last_name")).strip()
    name = " ".join(name.split())[:100] or "Ad göstərilməyib"
    username = str(person.get("username") or "")
    label = f"İzləyici: {name}"
    if re.fullmatch(r"[A-Za-z0-9_]{1,32}", username):
        label += f" (@{username})"
    return label + f"\nTelegram ID: {person.get('id', '?')}"


def public_source_label(source):
    origin = source.get("forward_origin") or {}
    if not origin and not source.get("forward_date"):
        return "İzləyicinin göndərdiyi material"
    origin_chat = origin.get("chat") or source.get("forward_from_chat") or {}
    username = str(origin_chat.get("username") or "")
    if origin_chat.get("type") == "channel" and re.fullmatch(r"[A-Za-z0-9_]{5,32}", username):
        return f"Yönləndirilmiş kanal: @{username} (yayım icazəsini yoxla)"
    return "Yönləndirilmiş material (mənbəni və yayım icazəsini yoxla)"


def acceptance_message(chat_id, tip_id, duplicate=False):
    text = (
        "🔁 Bu material cari yoxlamada artıq qəbul edilib."
        if duplicate else
        f"✅ Materialınız qəbul olundu. Qeyd: {tip_id}\n"
        "Redaksiya tərəfindən yoxlanılacaq. Təşəkkür edirik!"
    )
    try:
        reply_user(chat_id, text)
    except TelegramError:
        print("Receipt could not be sent after admin delivery.")


def intake(message):
    chat_id = message["chat"]["id"]
    if message.get("has_protected_content"):
        reply_user(chat_id, "Qorunan material qəbul edilmir. Yalnız icazəli material göndər.")
        return
    if not is_supported(message):
        reply_user(chat_id, "Mətn, foto və ya video göndərə bilərsən.")
        return
    tip_id = inbox_id(chat_id, message["message_id"])
    digest = fingerprint(message)
    key = (chat_id, digest)
    if digest and key in SEEN_CONTENT:
        acceptance_message(chat_id, tip_id, duplicate=True)
        return
    try:
        deliver_source(chat_id, message)
    except TelegramError as exc:
        if exc.code == 400:
            reply_user(chat_id, "⚠️ Material qəbul edilmədi. Əlçatan və icazəli foto, video və ya mətn kimi yenidən göndər.")
            return
        raise
    if digest:
        SEEN_CONTENT.add(key)
    acceptance_message(chat_id, tip_id)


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


def deliver_source(chat_id, source):
    # Always copy the source to the PRIVATE admin chat, then attach a reply
    # card identifying the sender and linking to this exact copy.
    copied = api("copyMessage", chat_id=int(ADMIN), from_chat_id=chat_id,
                 message_id=source["message_id"])
    if not isinstance(copied, dict) or not copied.get("message_id"):
        raise TelegramError("copyMessage", "invalid-response")
    copied_id = int(copied["message_id"])
    tip_id = inbox_id(chat_id, source["message_id"])
    kind = "Foto" if source.get("photo") else ("Video" if source.get("video") else "Mətn")
    when = datetime.fromtimestamp(
        source.get("date") or time.time(), timezone(timedelta(hours=4))
    ).strftime("%d.%m.%Y %H:%M")
    card = (
        f"{REVIEW_TITLE} | {tip_id}\n\n"
        f"{sender_label(source)}\n"
        f"Vaxt: {when} Bakı\nNöv: {kind}\n"
        f"Mənbə: {public_source_label(source)}\n"
    )
    if source.get("media_group_id"):
        # Same album can be recognized without mixing users.
        group = str(source.get("media_group_id"))
        card += f"Albom: {inbox_id(chat_id, group)}\n"
    ref = source.get("reply_to_message") or {}
    if ref.get("message_id") and ref.get("from", {}).get("id") == chat_id:
        card += f"Əlaqəli mesaj: {inbox_id(chat_id, ref['message_id'])}\n"
    if SMART_ENABLED:
        try:
            from smart_news import risk_report
            card += "\n🛡️ " + risk_report(source.get("text") or source.get("caption") or "", "",
                media=bool(source.get("photo") or source.get("video")),
                forwarded=bool(source.get("forward_origin") or source.get("forward_date")), compact=True) + "\n"
        except Exception:
            # Advisory checks must never prevent an original tip from arriving.
            card += "\nSMART NEWS: ilkin risk yoxlaması alınmadı; əl ilə yoxla.\n"
    card += "\nBu kart yalnız redaksiya üçündür. Məlumatı, yayım hüququnu və məxfiliyi yoxla. Təsdiqlənmiş xəbər əsas sistemin açıq repozitoriyasında emal edilə bilər; göndərən şəxsin identifikatorları ötürülmür."
    api("sendMessage", chat_id=int(ADMIN), text=card,
        reply_parameters={"message_id": copied_id, "allow_sending_without_reply": False},
        reply_markup={"inline_keyboard": [[
            {"text": "✅ Yoxladım, qəbul etdim", "callback_data": review_data("yes", copied_id)},
            {"text": "❌ Rədd et", "callback_data": review_data("no", copied_id)}
        ]]})
    return copied_id


def finish_review(prompt, status):
    # Keep the original sender and case ID visible after the review.
    original = str(prompt.get("text") or "")
    finish_prompt(prompt["chat"]["id"], prompt["message_id"], original + "\n\nStatus: " + status)


def submit_bridge(copied, text):
    """Admin-confirmed handoff. Delivery to Telegram is not publication."""
    if not BRIDGE_TARGET_OK:
        raise BridgeError("Əsas botun istifadəçi adı mövcud Telegram tokeni ilə təsdiqlənmədi. GitHub ayarını yoxla.")
    payload = payload_for(TOKEN, ADMIN, copied, text)
    wire = encode(TOKEN, payload)
    api("sendMessage", chat_id=APPROVAL_USERNAME, text=wire,
        link_preview_options={"is_disabled": True})
    return "nd-" + payload["id"]


def bridge_feedback(chat_id, source, text):
    try:
        ref = submit_bridge(source, text)
    except BridgeError as exc:
        reply_user(chat_id, "⚠️ " + str(exc) + "\nMətni/faylı düzəlt. Mediada açıqlama yoxdursa, botun sənə kopyaladığı foto/videoya Reply edib /metn və ən azı 40 simvolluq təsdiqlənmiş xəbər mətni yaz.")
        return None
    except TelegramError:
        reply_user(chat_id, "⚠️ Əsas bota ötürmə alınmadı. Bot-to-Bot ayarını və workflow-u yoxla; sonra həmin materialı yenidən təsdiqlə. Heç bir avtomatik paylaşım edilməyib.")
        return None
    return ref


def handle_review(query):
    prompt = query.get("message") or {}
    chat = prompt.get("chat") or {}
    chat_id = chat.get("id")
    prompt_id = prompt.get("message_id")
    data = str(query.get("data") or "")
    if (chat.get("type") != "private" or str(chat_id) != ADMIN
            or str(query.get("from", {}).get("id")) != ADMIN or not prompt_id):
        return
    match = re.fullmatch(r"nd3:(yes|no):([1-9]\d*):([0-9a-f]{20})", data)
    if not match:
        return
    action, copied_id = match.group(1), int(match.group(2))
    if not hmac.compare_digest(data, review_data(action, copied_id)):
        return
    if not str(prompt.get("text") or "").startswith(REVIEW_TITLE) or "\n\nStatus: " in str(prompt.get("text") or ""):
        return
    if prompt_id in SEEN_REVIEWS:
        return
    if action == "no":
        SEEN_REVIEWS.add(prompt_id)
        finish_review(prompt, "❌ Redaksiya materialı rədd etdi. Paylaşılmadı.")
        return
    copied = prompt.get("reply_to_message") or {}
    if (copied.get("message_id") != copied_id or copied.get("chat", {}).get("id") != chat_id
            or not is_supported(copied)):
        finish_review(prompt, "⚠️ Material əlçatan deyil. İlkin xəbəri yenidən yoxla.")
        return
    text = str(copied.get("text") or copied.get("caption") or "").strip()
    cmd, body = command(text)
    if cmd == "xeber":
        text = body
    clean = clean_overlay_text(text)
    if not clean and not (copied.get("photo") or copied.get("video")):
        reply_user(chat_id, "⚠️ Təmizləmədən sonra mətn qalmadı. Xəbəri əl ilə redaktə et.")
        return
    if BRIDGE_ENABLED:
        ref = bridge_feedback(chat_id, copied, clean)
        if ref is None:
            return  # leave review button available for retry
        SEEN_REVIEWS.add(prompt_id)
        finish_review(prompt, f"✅ Əsas bota ötürmə sorğusu göndərildi ({ref}). Hesab və format seçimi əsas botda olacaq; hələ yayımlanmayıb.")
        return
    # Off switch: retain the existing safe manual handoff unchanged.
    # A separate approved copy WITHOUT sender identity or source label.
    if copied.get("photo") or copied.get("video"):
        if len(clean.encode("utf-16-le")) // 2 <= 1024:
            api("copyMessage", chat_id=chat_id, from_chat_id=chat_id,
                message_id=copied_id, caption=clean)
        else:
            api("copyMessage", chat_id=chat_id, from_chat_id=chat_id,
                message_id=copied_id, caption="")
            send(chat_id, clean)
    else:
        send(chat_id, clean)
    SEEN_REVIEWS.add(prompt_id)
    finish_review(prompt, "✅ Redaksiya qəbul etdi. Təmiz nüsxə ayrıca hazırlanıb; Instagram-da yayımlanmayıb.")
    tip = (
        "📤 Hazır nüsxəni paylaşım botuna öz Telegram hesabından yönləndir. "
        "Mənbə statusu: izləyicidən gələn (yalnız redaksiya qeydi). "
        "Avtomatik ötürmə hələ aktiv deyil."
    )
    if len(clean) < 40:
        tip += "\nƏsas bot üçün foto/video açıqlamasını və ya mətni ən azı 40 simvola tamamla."
    try:
        api("sendMessage", chat_id=chat_id, text=tip,
            reply_markup={"inline_keyboard": [[{"text": "Paylaşım botunu aç", "url": APPROVAL_BOT}]]})
    except TelegramError:
        print("Prepared copy delivered; instructions could not be sent.")


def handle_callback(query):
    # A private admin-only bridge card is distinct from old user-consent cards.
    ack_callback(query)
    data = str(query.get("data") or "")
    if data.startswith("cc2:"):
        from control_center import callback
        callback(sys.modules[__name__],query)
        return
    if data.startswith("gr1:"):
        from growth_news import callback
        callback(sys.modules[__name__], query)
        return
    if data.startswith("tr1:"):
        from trend_cards import handle_callback as trend_callback
        trend_callback(sys.modules[__name__],query)
        return
    if data.startswith("sn1:"):
        chat = (query.get("message") or {}).get("chat") or {}
        if (SMART_ENABLED and chat.get("type") == "private" and str(chat.get("id")) == ADMIN
                and str(query.get("from", {}).get("id")) == ADMIN):
            smart_call(chat["id"], data[4:])
        return
    if str(query.get("data") or "").startswith("nd3:"):
        handle_review(query)
        return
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
    if chat.get("type") != "private" or message.get("from", {}).get("is_bot"):
        return
    chat_id = chat.get("id")
    is_admin = str(chat_id) == ADMIN and str(message.get("from", {}).get("id")) == ADMIN
    text = str(message.get("text") or message.get("caption") or "").strip()
    if is_admin:
        from control_center import handle as control_handle
        if control_handle(sys.modules[__name__],message):
            return
    cmd, body = command(text)
    if cmd in ("start", "help"):
        reply_user(chat_id, PUBLIC_HELP + ("\n\n" + ADMIN_HELP if is_admin else "")
                   + ("\n\nSMART NEWS PRO: /panel" if SMART_ENABLED and is_admin else ""))
        return
    if cmd in ("growth", "gunun5", "growthstory", "karusel", "bakirubrika"):
        if is_admin:
            from growth_news import command as growth_command
            growth_command(sys.modules[__name__], cmd, body)
        else:
            reply_user(chat_id, "Bu funksiya yalnız redaksiya üçündür.")
        return
    if SMART_ENABLED and cmd in ("panel", "risk", "trend"):
        if not is_admin:
            reply_user(chat_id, "Bu funksiya yalnız redaksiya üçündür.")
            return
        if cmd in ("panel", "trend"):
            smart_call(chat_id, "menu" if cmd == "panel" else "trend")
            return
        args = body.split(maxsplit=1)
        brand = {"reportbaku": "rb", "bakuzoom": "bz"}.get(args[0].lower()) if args else None
        if not brand:
            reply_user(chat_id, "/risk reportbaku Xəbər mətni və ya /risk bakuzoom Xəbər mətni. Reply də olar.")
            return
        source = message.get("reply_to_message") or {}
        value = args[1] if len(args) > 1 else source.get("text") or source.get("caption") or ""
        from smart_news import risk_report
        reply_user(chat_id, risk_report(value[:4000], brand,
            media=bool(source.get("photo") or source.get("video")),
            forwarded=bool(source.get("forward_origin") or source.get("forward_date"))))
        return
    if cmd == "trendmetn":
        from trend_cards import enabled, edit_card
        if is_admin and SMART_ENABLED and enabled():
            edit_card(sys.modules[__name__],message,body)
        else:
            reply_user(chat_id,"Bu funksiya yalnız redaksiya üçündür və aktiv olmalıdır.")
        return
    if cmd == "metn":
        if not is_admin:
            reply_user(chat_id, "Bu yalnız redaksiya üçündür.")
            return
        if not BRIDGE_ENABLED:
            reply_user(chat_id, "Avtomatik ötürmə aktiv deyil.")
            return
        source = message.get("reply_to_message") or {}
        if (source.get("chat", {}).get("id") != chat_id
                or str(source.get("from", {}).get("id")) != TOKEN.split(":", 1)[0]
                or not (source.get("photo") or source.get("video") or source.get("text"))):
            reply_user(chat_id, "Botun sənə kopyaladığı materialın özünə Reply et və /metn Xəbər mətni yaz.")
            return
        if str(source.get("text") or "").startswith("🚀 TREND XƏBƏRİ"):
            reply_user(chat_id,"Trend kartı üçün /trendmetn istifadə et.")
            return
        ref = bridge_feedback(chat_id, source, body)
        if ref:
            reply_user(chat_id, f"✅ Əsas bota ötürmə sorğusu göndərildi ({ref}). Hələ yayımlanmayıb.")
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
    intake(message)


def main():
    global SMART_REQUESTS
    SMART_REQUESTS = 0
    from trend_cards import SEEN as TREND_SEEN, EXPANDED_SEEN
    TREND_SEEN.clear()
    EXPANDED_SEEN.clear()
    import trend_expand
    trend_expand.REQUESTS = 0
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
    SEEN_REVIEWS.clear()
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
