"""
ReportBaku - 2-ci addım: seçilmiş xəbərləri AI ilə post mətninə çevirmək.

selected_news.json  ->  post_drafts.json
Hər xəbər üçün: kateqoriya, qısa başlıq, 2-3 cümləlik xülasə, vurğulanacaq sözlər, mənbə.
Hazır mətnlər baxış üçün Telegram-a da göndərilir (hələlik yalnız mətn, düymə yoxdur).
"""

import json
import os
import re
import time
from datetime import datetime, timedelta, timezone
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

from editorial_text import normalized

# ---------------- Ayarlar ----------------
MODEL = os.getenv("GEMINI_MODEL", "gemini-flash-lite-latest")
API_KEY = os.environ.get("GEMINI_API_KEY", "")
TG_TOKEN = os.environ.get("TELEGRAM_TOKEN", "")
TG_CHAT = os.environ.get("TELEGRAM_CHAT_ID", "")

IN_FILE = Path("selected_news.json")
OUT_FILE = Path("post_drafts.json")
USER_AGENT = "Mozilla/5.0 (compatible; ReportBakuBot/1.0)"
PAUSE_SECONDS = 6          # Gemini-nin pulsuz limitinə düşməmək üçün sorğular arası fasilə
MIN_TEXT = 100             # bundan qısa mətndən xülasə yazmırıq

CATEGORIES = [
    "SİYASƏT", "İQTİSADİYYAT", "CƏMİYYƏT", "HADİSƏ",
    "DÜNYA", "İDMAN", "MƏDƏNİYYƏT", "TEXNOLOGİYA", "SAĞLAMLIQ",
    "ŞOU-BİZNES", "ƏYLƏNCƏ", "YOL", "HAVA",
]

PROMPT = (
    "Sən ReportBaku adlı Azərbaycan xəbər səhifəsinin redaktorusan. "
    "Aşağıdakı mənbə mətninə əsasən Instagram postu və Telegram mətni üçün material hazırla.\n\n"
    "Qaydalar:\n"
    "1. Yalnız mənbə mətnində olan faktlardan istifadə et. Heç nə əlavə etmə, təxmin etmə, "
    "rəqəmləri, adları və tarixləri dəyişmə.\n"
    "2. Mənbənin cümlələrini köçürmə. Hər şeyi öz sözlərinlə, yeni cümlə quruluşu ilə yaz.\n"
    "3. Üslub: ciddi, aydın, neytral, qısa. Emosional, şişirdilmiş və klikbeyt ifadələr olmasın.\n"
    "4. Mənbədəki 'Bakı, 17 noyabr, AZƏRTAC' kimi başlanğıc qeydlərini və agentlik adlarını yazma.\n"
    "5. headline: ən çox 14 söz, 100 simvoldan çox olmasın, məlumat verən tam fikir olsun, sonda nöqtə qoyma.\n"
    "6. summary: 2-3 qısa cümlə, cəmi 300 simvoldan çox olmasın.\n"
    "7. category: bu siyahıdan yalnız birini seç: " + ", ".join(CATEGORIES) + ". "
    "Hava proqnozu CƏMİYYƏT sayılır.\n"
    "8. highlight: headline-dakı 1-3 əsas sözü (ad, rəqəm, açar söz) headline-da necə yazılıbsa, eyni cür yaz.\n"
    "9. Mətn xəbər deyilsə (reklam, elan, kifayət qədər məlumat yoxdur), skip: true qaytar.\n"
    "10. Azərbaycan ədəbi dilinin qrammatikasına diqqət et: felləri, hal şəkilçilərini və cümlə "
    "quruluşunu düzgün işlət. Yazdıqdan sonra mətni bir daha oxuyub səhvləri düzəlt.\n"
    "11. İDDİA VƏ İTTİHAMLAR: mənbədə bir tərəfin iddiası, ittihamı, ittiham aktı, şübhəsi və ya "
    "ifadəsi varsa, onu sübut olunmuş fakt kimi yazma. Aid etməni mütləq saxla "
    "('ittihama görə', 'iddiaya görə', 'bildirilib'). Heç kimi təqsirli adlandırma.\n"
    "12. Cinayət, qəza, məhkəmə, müharibə və toqquşma xəbərlərində adi şəxslərin (şübhəli, "
    "zərərçəkmiş, şahid, uşaq) adlarını yazma. Yalnız vəzifəli rəsmi şəxslərin və tanınmış "
    "ictimai şəxslərin adlarını yaz.\n"
    "13. KİM DEDİ: rəsmi şəxsin, qurumun və ya təşkilatın fikri, qiymətləndirməsi, proqnozu və ya vədi "
    "varsa, onu fakt kimi yazma, kimin dediyini göstər və başlıqda da saxla.\n"
    "14. sensitive: cinayət, qəza, ölüm, məhkəmə, silahlı toqquşma, ordu, sağlamlıq iddiaları və ya "
    "səhv məlumatın kiməsə zərər verə biləcəyi mövzularda true, qalan hallarda false yaz.\n"
    "15. caption: Instagram yazısı üçün TAM mətn: mənbədəki bütün əsas məlumatı saxla, QISALTMA. Cümlələri öz sözlərinlə yenidən yaz (kopya etmə). "
    "Mənbədə məlumat azdırsa, daha qısa yaz (ən azı 250 simvol), uydurma. Mənbə adı, link və heştaq yazma.\n"
    "16. voiceover: Reels videosunun diktor mətni, danışıq üçün aydın və çox qısa cümlələrlə, 30-55 söz (təxminən 15-25 saniyə, xəbərin əsas fikri ilk cümlədə). "
    "(xəbərin əhəmiyyətinə görə). Rəqəmləri sözlə yox, rəqəmlə yaz. Yalnız mənbədəki faktlar. "
    "Mənbədə xəbərə birbaşa aid bir neçə şəxs və onların rolu və ya əlaqəsi açıq göstərilibsə, "
    "əsas faktla yanaşı həmin mühüm əlaqəni də qısa və aydın bildir. Şəkildən şəxsin kimliyini və "
    "əlaqəsini təxmin etmə. Mənbədə məlumat yoxdursa, əlavə fakt uydurma və mətni süni uzatma.\n"
    "17. visual_keywords: video fonu üçün 2-3 qısa ingiliscə ifadə, yalnız ümumi səhnələr. "
    "Konkret hadisə və ya şəxs olarsa boş siyahı [] qaytar.\n"
    "17b. SİYASƏT/RƏSMİ: mətndə dövlət rəsmisi, nazir, prezident, deputat, lider, hökumət, nazirlik, parlament, partiya və ya siyasi şəxs/qurum varsa (kateqoriyadan asılı olmayaraq), caption və tg_caption cəmi 2-3 qısa cümlə olsun (ən çox 300 simvol). Rəsmi şəxsi şişirtmə, tərifləmə, sifət əlavə etmə. Əlavə kontekst, şərh, təhlil və genişləndirmə yazma, yalnız mənbədəki faktlar. Sitatlar dəyişməsin. cəmi 2-3 qısa cümlə olsun (ən çox 300 simvol). Yalnız mənbədə olan faktları yaz, əlavə kontekst, şərh və genişləndirmə yazma. Sitatlar dəyişməsin.\n"
    "17c. HOOK: videonun örtüyü və ilk başlığı üçün (hook) ən çox 9 söz, cəlbedici, amma mənbədəki faktlara uyğun. Fakt uydurma, klikbeyt yalnız həqiqi faktla. Siyasət, dövlət rəsmisi, lider, nazir, hüquqi və ya siyasi xəbərlərdə hook = qısa başlıq, əlavə cəlbedici söz yoxdur.\n"
        "18. hashtags: xəbərə birbaşa aid 3-5 heştaq (Azərbaycanca, lazım olsa 1 ingiliscə), # ilə başlasın, "
    "boşluqsuz olsun. Ümumi spam heştaqlar (#like4like və s.) yazma.\n"
    "19. SİTAT: dövlət başçısının, hökumət rəsmisinin, liderin və ya toxunulmaz şəxsin sözləri mənbədə "
    "birbaşa sitat kimi verilibsə, o sitatı SÖZBƏSÖZ, dəyişdirmədən, dırnaq içində yaz. Sitatı heç vaxt "
    "öz sözünlə əvəz etmə. Sitatın dəqiq sözləri bəlli deyilsə, dırnaq işlətmə, yalnız 'bildirib' kimi nəql et. "
    "Bu qayda caption, tg_caption, headline və voiceover-də də eyni qüvvədədir.\n"
    "20. tg_caption: Telegram kanalı üçün ətraflı, peşəkar mətn: 5-7 cümlə, təxminən 600-950 simvol. "
    "Əvvəl əsas xəbər, sonra mənbədəki bütün təfərrüatlar, kontekst və nə gözlənilir. Sakit, aydın üslub, "
    "klikbeyt və şişirdilmiş ifadə olmasın. Mövzuya uyğun 1-3 emoji (🏛 siyasət, 🚗 nəqliyyat, 🌦 hava, "
    "⚽️ idman, 💰 iqtisadiyyat, 🏥 sağlamlıq, 🚨 təcili). Mənbə adı, agentlik adı, link və "
    "'məlumatına görə', 'xəbər verir' kimi ifadələr yazma. Sitat varsa, sözbəsöz saxla.\n\n"
    "21. mood: xəbərin mövzusuna uyğun səsləndirmə hissi, yalnız bunlardan biri: neytral, təəccüblü, sevincli, "
    "narahat, üzgün, ehtiyatlı, həyəcanlı, peşiman, qorxulu. Bədbəxt hadisədə üzgün və ya narahat, uğurda sevincli, "
    "gözlənilməz faktda təəccüblü seçin. Adi məlumatda neytral.\n"
    "22. DİL: mənbə mətni hansı dildə olursa olsun (rus, ingilis, türk və s.), çıxış YALNIZ Azərbaycan ədəbi dilində olmalıdır: xarici dildəki mətni tərcümə et, adları və rəqəmləri olduğu kimi saxla, sitatları dəqiq tərcümə et. Türkiyə türkcəsinə xas sözləri işlətmə (ancak, çünkü, ama, şimdi, "
    "değil, hükümet, belediye, vatandaş, açıklama və s.). Azərbaycan qarşılığını yaz (ancaq, çünki, amma, indi, deyil, "
    "hökumət, bələdiyyə, vətəndaş, açıqlama).\n"
    'Cavabı yalnız JSON formatında ver: {"skip": false, "category": "...", '
    '"headline": "...", "summary": "...", "caption": "...", "tg_caption": "...", "voiceover": "...", "mood": "neytral", "hook": "...", '
    '"visual_keywords": ["..."], "hashtags": ["#..."], "highlight": ["..."], "sensitive": false}'
)
# -----------------------------------------


def recent_headlines(hours=72):
    """Son 72 saatda hazırlanmış başlıqlar (təkrarları günlər arası da tutmaq üçün)."""
    f = Path("pending.json")
    if not f.exists():
        return []
    try:
        items = json.loads(f.read_text(encoding="utf-8"))
    except Exception:
        return []
    now = datetime.now(timezone.utc)
    out = []
    for p in items:
        try:
            if now - datetime.fromisoformat(p["created"]) <= timedelta(hours=hours):
                out.append(p["headline"])
                if p.get("source_title"):
                    out.append(p["source_title"])
        except Exception:
            continue
    return out[-60:]


def fetch_article_text(url):
    """Xəbər səhifəsini açıb əsas mətni çıxarır (yalnız AI-yə anlamaq üçün veriləcək)."""
    try:
        from bs4 import BeautifulSoup
        req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
        with urllib.request.urlopen(req, timeout=25) as r:
            raw = r.read()
            charset = r.headers.get_content_charset() or "utf-8"
        soup = BeautifulSoup(raw.decode(charset, errors="replace"), "html.parser")
        for tag in soup(["script", "style", "nav", "header", "footer", "aside", "form"]):
            tag.decompose()
        root = soup.find("article") or soup
        paragraphs = [p.get_text(" ", strip=True) for p in root.find_all("p")]
        paragraphs = [p for p in paragraphs if len(p) > 40]
        return " ".join(paragraphs)[:4000]
    except Exception as e:
        print("  Səhifə oxunmadı:", str(e)[:100])
        return ""


def parse_json(raw):
    raw = raw.strip()
    raw = re.sub(r"^```(?:json)?", "", raw).strip()
    raw = re.sub(r"```$", "", raw).strip()
    return json.loads(raw)


OFFICIAL_RX = re.compile(r"\b(?:prezident\w*|baş nazir\w*|nazir\w*|hökumət\w*|dövlət başç\w*|deputat\w*|parlament\w*|milli məclis\w*|səfir\w*|XİN|DİN|vitse[- ]?prezident\w*|qubernator\w*|icra hakimiyyət\w*|siyasi\w*|partiya\w*|komitə sədri\w*|xarici işlər|ilham\s+əliyev\w*|dövlət xadim\w*|siyasi lider\w*|dövlət rəhbər\w*|ölkə rəhbər\w*|rəhbər şəxs\w*)\b", re.IGNORECASE)


def is_official_news(res, text=""):
    if str(res.get("category", "")).upper() == "SİYASƏT":
        return True
    blob = " ".join(str(res.get(k, "")) for k in ("headline", "summary", "caption", "tg_caption")) + " " + text
    return bool(OFFICIAL_RX.search(blob))


# This is separate from the broad political category / visual branding policy.
# Preserve an actual official statement, not an ordinary article mentioning a ministry.
_OFFICIAL_PERSON = re.compile(
    r"\b(?:prezident\w*|baş nazir\w*|nazir(?!lik)\w*|dövlət başç\w*|deputat\w*|"
    r"səfir\w*|vitse[- ]?prezident\w*|qubernator\w*|ilham\s+əliyev\w*|"
    r"dövlət xadim\w*|siyasi lider\w*|dövlət rəhbər\w*|ölkə rəhbər\w*|"
    r"polis rəis\w*|general\w*|prokuror\w*|komandan\w*|komitə sədr\w*|"
    r"xidmət rəis\w*|icra başç\w*|rəhbər şəxs\w*)\b", re.I)
_SPEECH = re.compile(r"\b(?:deyib|dedi|bildirib|bildirdi|açıqlayıb|açıqladı|vurğulayıb|"
                     r"qeyd edib|qeyd etdi|çıxış edib|çıxış etdi|bəyan edib|bəyan etdi|söyləyib|"
                     r"müsahibə verib|müraciət edib|sözlərinə görə)\b", re.I)

def preserve_official_statement(text):
    """Keep official utterances, not every political/agency news item."""
    return bool(_OFFICIAL_PERSON.search(text or "") and
                (_SPEECH.search(text or "") or re.search(r':\s*[«"“]', text or "")))

def obvious_foreign_text(text):
    """Reject clearly untranslated prose; proper names and verbatim quotes are allowed."""
    outside = re.sub(r'[«"“„].+?[»"”“]', ' ', text or '', flags=re.S)
    if re.search(r'[\u0400-\u052f\u0600-\u06ff\u4e00-\u9fff\u3040-\u30ff\u0900-\u097f]', outside):
        return True
    foreign = re.findall(r"\b(?:the|and|is|are|was|were|has|have|will|with|from|"
                         r"birçok|tarafından|yapılan|açıklama|olduğunu|olacak|ettiği|"
                         r"için|değil|olarak|dünya'nın|göre|yapıldı|gerçekleşti)\b", outside, re.I)
    # AZ 'is' may occur in a typo for 'iş'; require multiple signals.
    return len(foreign) >= 2

PROOF_FIELDS = ["headline", "summary", "caption", "tg_caption", "voiceover"]
QUOTE_RX = re.compile(r"[«\"“„](.+?)[»\"”“]", re.DOTALL)


class RewriteError(RuntimeError):
    """AI rewrite unavailable or rejected by content guards."""
    def __init__(self, message, reason="unknown"):
        super().__init__(message)
        self.reason = reason

def rewrite_rejection(text, new):
    """Keep the existing numeric/quotation and length safety gates."""
    if not isinstance(new, str) or not new.strip():
        return "empty"
    if normalized(new) == normalized(text):
        return "unchanged"
    if obvious_foreign_text(new):
        return "untranslated"
    if len(new) < len(text) * 0.75:
        return "shortened"
    quotes = [m.group(0) for m in re.finditer(r'[«"“„].+?[»"”“]', text, re.DOTALL)]
    nums = r"\d+(?:[.,]\d+)*%?"
    if not all(q in new for q in quotes):
        return "quotes"
    if set(re.findall(nums, text)) != set(re.findall(nums, new)):
        return "numbers"
    return ""

def ai_error_reason(exc):
    if isinstance(exc, urllib.error.HTTPError):
        return "http_" + str(exc.code)
    if isinstance(exc, (TimeoutError, urllib.error.URLError, OSError)):
        return "connection"
    return "response_format"



def rewrite_full(text, political=False, strict=False, style=""):
    """Mətni QISALTMADAN, məzmunu eyni saxlayaraq cümlə-cümlə öz sözlərimizlə yenidən yazır.
    Siyasi/rəsmi mətnlərdə dəyişdirmir (olduğu kimi qaytarır). Rəqəm və sitat qorunmazsa, strict rejimində xəta verilir; əks halda orijinal qaytarılır."""
    text = (text or "").strip()
    if not text or political:
        return text
    prompt = ("Aşağıdakı mətni Azərbaycan dilində yenidən yaz: BÜTÜN məzmunu, bütün faktları, rəqəmləri və adları saxla, "
              "heç nəyi qısaltma və əlavə etmə. Giriş hansı dildə olsa da, Azərbaycan ədəbi dilinə tərcümə et. Orfoqrafiya, sintaksis, qrammatika, durğu və i/ı, I/İ, e/ə səhvlərini düzəlt. Cümlələri öz sözlərinlə, fərqli quruluşla yaz ki, kopya kimi görünməsin. "
              "Dırnaq içi sitatlara toxunma; xarici dildədirsə orijinalı saxla və Azərbaycan dilində dəqiq tərcüməsini ayrıca göstər. Başlığı ayrıca təkrarlama, yalnız başlıqda olan faktları da əsas mətndə saxla. Heştaq və ayrıca mənbə sətri əlavə etmə; xəbər agentliyinin giriş ifadəsini təkrarlama, amma iddianın kimə aid olduğunu və qeyri-müəyyənliyi saxla. Yalnız JSON qaytar: {\"text\": \"...\"}.\n\n")
    if style=="bakuzoom":
        prompt += "Üslub: BakuZoom üçün sadə, axıcı və cəlbedici, lakin neytral. İddianı fakt kimi təqdim etmə.\n"
    body = {"contents": [{"parts": [{"text": prompt + text}]}],
            "generationConfig": {"responseMimeType": "application/json", "temperature": 0.3}}
    url = "https://generativelanguage.googleapis.com/v1beta/models/" + MODEL + ":generateContent"
    reason = ""
    for attempt in range(2):
        try:
            req = urllib.request.Request(url, data=json.dumps(body).encode(),
                                         headers={"x-goog-api-key": API_KEY, "Content-Type": "application/json"})
            with urllib.request.urlopen(req, timeout=90) as r:
                data = json.loads(r.read())
            candidates = data.get("candidates") or []
            if not candidates:
                reason = "no_candidate"
                break
            cand = candidates[0]
            if cand.get("finishReason") not in (None, "STOP"):
                reason = "finish_" + str(cand.get("finishReason"))[:32]
                break
            content = "".join(p.get("text", "") for p in cand.get("content", {}).get("parts", []) if not p.get("thought"))
            new = parse_json(content).get("text", "")
            reason = rewrite_rejection(text, new)
            if not reason:
                return new.strip()
            break
        except Exception as ex:
            reason = ai_error_reason(ex)
            # A single short retry only for transient service problems.
            # Quota/credentials errors are not retried here.
            if attempt == 0 and reason in ("http_500", "http_502", "http_503", "http_504"):
                time.sleep(3)
                continue
            break
    print("  AI rewrite rejected:", reason)
    if strict:
        raise RewriteError("AI mətn redaktəsi alınmadı.", reason)
    return text


def proofread_fields(res):
    """Mətnləri hazırlayır: adi xəbərlər öz sözlərimizlə yenidən yazılır (mənası eyni), siyasət xəbərləri
    yalnız korrektə olunur. Dırnaq içi sitatlar və rəqəmlər dəyişmir."""
    if not isinstance(res, dict) or res.get("skip"):
        return res
    fields = {k: str(res.get(k, "")) for k in PROOF_FIELDS if res.get(k)}
    if not fields:
        return res
    political = is_official_news(res, "")
    if political:
        task = ("Yalnız korrektə et: orfoqrafiya, durğu işarəsi, qrammatika, söz seçimi. Mətnin cümlə quruluşunu "
                "və sözlərini mümkün qədər saxla. ")
    else:
        task = ("Hər sahəni öz sözlərinlə yenidən yaz: cümlə quruluşunu və sözləri dəyiş ki, mənbə mətnin "
                "kopyası kimi görünməsin. Eyni mənanı, eyni faktları, eyni mövzunu saxla. Orfoqrafiya, qrammatika və "
                "Azərbaycan dilinə uyğun söz seçimi et. ")
    prompt = (
        "Sən Azərbaycan dili redaktorusan. " + task +
        "Qaydalar: 1) Yeni fakt, rəqəm, ad, tarix əlavə etmə və heç birini dəyişmə. 2) Dırnaq içindəki (« », \" \", “ ”) "
        "sitatlara TOXUNMA: hər simvolu eyni qalmalıdır. 3) Türkiyə türkcəsinə xas sözləri Azərbaycan qarşılığı ilə "
        "əvəz et. 4) JSON açarlarını dəyişmə. 5) Yalnız JSON qaytar, eyni açarlarla.\n\n"
    )
    try:
        body = {"contents": [{"parts": [{"text": prompt + json.dumps(fields, ensure_ascii=False)}]}],
                "generationConfig": {"responseMimeType": "application/json", "temperature": 0.4}}
        url = "https://generativelanguage.googleapis.com/v1beta/models/" + MODEL + ":generateContent"
        req = urllib.request.Request(url, data=json.dumps(body).encode(),
                                     headers={"x-goog-api-key": API_KEY, "Content-Type": "application/json"})
        with urllib.request.urlopen(req, timeout=90) as r:
            data = json.loads(r.read())
        fixed = parse_json(data["candidates"][0]["content"]["parts"][0]["text"])
    except Exception as e:
        print("  Korrektə alınmadı, orijinal qalır:", str(e)[:100])
        return res
    for k, orig in fields.items():
        new_v = fixed.get(k) if isinstance(fixed, dict) else None
        if not isinstance(new_v, str) or not new_v.strip():
            continue
        quotes = [m.group(0) for m in re.finditer(r"[«\"“„].+?[»\"”“]", orig, re.DOTALL)]
        nums = re.findall(r"\d[\d.,%]*", orig)
        if not all(q in new_v for q in quotes):
            print("  Sitat dəyişibmiş, bu sahə orijinal qalır: " + k)
            continue
        if not all(n in new_v for n in nums):
            print("  Rəqəm dəyişibmiş, bu sahə orijinal qalır: " + k)
            continue
        res[k] = new_v.strip()
    return res


def ask_gemini(item, text, previous):
    prompt = PROMPT
    if item.get("manual_review"):
        prompt += ("\nManual xəbər üçün əvvəlki minimum 250 simvol, 17b qısa siyasi mətn və tg_caption uzunluq məhdudiyyətləri tətbiq edilmir. "                   "İstənilən dildən Azərbaycan ədəbi dilinə tərcümə et. Orfoqrafiya, sintaksis, qrammatika, i/ı, I/İ, e/ə səhvlərini düzəlt. Hətta bir cümlədirsə fərqli quruluşda düzgün yaz. "                   "Xarici sitatın orijinalını qoruyub Azərbaycan tərcüməsini ayrıca ver. "                   "Mənbə saytının reklam/giriş ifadəsini yazma, faktı kim açıqlayıbsa onu saxla. "                   "Bu redaktorun təsdiqlədiyi manual mətndir. Caption bütün faktları və sitatları saxlayan "
                   "tam, təbii yenidən yazılmış mətn olsun. Başlıqdakı faktları da saxla. "
                   "Mətn qısadırsa onu süni genişləndirmə; heç bir yeni detal əlavə etmə. "
                   "Bütün rəqəmləri eyni yazılışla saxla. Xəbər agentliyi girişini ayrıca təkrarlama.")
    if item.get("editorial_brand")=="BakuZoom":
        prompt += "\nBakuZoom üçün maqazin və gündəlik mövzuları sadə, axıcı və cəlbedici ifadə et; siyasi/rəsmi, həssas və ittiham mövzularında ciddi və neytral üslubu saxla. Klikbeyt və əlavə məlumat yoxdur."
    if previous:
        prompt += (
            "\n\nARTIQ HAZIRLANMIŞ XƏBƏRLƏRİN BAŞLIQLARI:\n- "
            + "\n- ".join(previous)
            + "\nƏgər bu xəbər yuxarıdakılardan biri ilə eyni hadisədən və ya eyni mövzudan "
            "bəhs edirsə, skip: true qaytar."
        )
    prompt += (
        "\n\nMƏNBƏ: " + item["source"]
        + "\nBAŞLIQ: " + item["title"]
        + "\nMƏTN:\n" + text
    )
    body = {
        "contents": [{"parts": [{"text": prompt}]}],
        "generationConfig": {"responseMimeType": "application/json", "temperature": 0.4},
    }
    url = "https://generativelanguage.googleapis.com/v1beta/models/" + MODEL + ":generateContent"
    for attempt in range(3):
        try:
            req = urllib.request.Request(
                url,
                data=json.dumps(body).encode(),
                headers={"x-goog-api-key": API_KEY, "Content-Type": "application/json"},
            )
            with urllib.request.urlopen(req, timeout=90) as r:
                data = json.loads(r.read())
            cand = data["candidates"][0]
            if cand.get("finishReason") not in (None, "STOP"):
                if item.get("manual_review"):
                    item["manual_error"] = "finish_" + str(cand.get("finishReason"))
                    return None
                raise ValueError("Incomplete AI response")
            raw = "".join(part.get("text", "") for part in cand["content"]["parts"] if not part.get("thought"))
            res = parse_json(raw)
            return res if item.get("manual_review") or is_official_news(res, text) else proofread_fields(res)
        except urllib.error.HTTPError as e:
            if item.get("manual_review"):
                item["manual_error"] = ai_error_reason(e)
            msg = e.read().decode()[:200] if e.fp else ""
            if e.code in (429, 500, 503) and attempt < 2 and not (item.get("manual_review") and e.code == 429):
                print("  Gemini məşğuldur (HTTP %s), gözləyirəm..." % e.code)
                time.sleep(20 * (attempt + 1))
                continue
            print("  Gemini xətası HTTP", e.code, msg)
            return None
        except Exception as e:
            if item.get("manual_review"):
                item["manual_error"] = ai_error_reason(e)
            print("  Xəta:", str(e)[:150])
            if attempt < 2:
                time.sleep(10)
                continue
            return None
    return None


def send_telegram(text):
    if not (TG_TOKEN and TG_CHAT):
        return
    try:
        data = urllib.parse.urlencode(
            {"chat_id": TG_CHAT, "text": text[:4000], "disable_web_page_preview": "true"}
        ).encode()
        req = urllib.request.Request(
            "https://api.telegram.org/bot" + TG_TOKEN + "/sendMessage", data=data
        )
        urllib.request.urlopen(req, timeout=30).read()
    except Exception as e:
        print("  Telegram xətası:", str(e)[:100])


def main():
    if not API_KEY:
        print("GEMINI_API_KEY tapılmadı. GitHub Secrets-i yoxlayın.")
        raise SystemExit(1)
    if not IN_FILE.exists():
        print("selected_news.json yoxdur.")
        raise SystemExit(1)

    items = json.loads(IN_FILE.read_text(encoding="utf-8"))
    drafts = []
    previous = recent_headlines()  # artıq hazırlanmış başlıqlar (təkrarları tutmaq üçün)

    for i, item in enumerate(items, 1):
        print("%d/%d [%s] %s" % (i, len(items), item["source"], item["title"]))

        text = item.get("snippet", "")
        full = fetch_article_text(item["link"])   # ətraflı yazı üçün tam mətn lazımdır
        if len(full) > len(text):
            text = full
        if len(text) < MIN_TEXT:
            print("  Mətn çox qısadır, buraxılır.")
            continue

        res = ask_gemini(item, text, previous)
        time.sleep(PAUSE_SECONDS)
        if not res or res.get("skip"):
            print("  AI bu xəbəri buraxdı (reklam, məlumat azlığı və ya təkrar).")
            continue

        headline = str(res.get("headline", "")).strip().rstrip(".")
        summary = str(res.get("summary", "")).strip()
        category = str(res.get("category", "")).strip().upper()
        if category not in CATEGORIES:
            category = "CƏMİYYƏT"
        highlight = [
            w for w in (res.get("highlight") or [])
            if isinstance(w, str) and w and w in headline
        ][:3]
        if not headline or not summary:
            print("  Boş cavab, buraxılır.")
            continue

        sensitive = bool(res.get("sensitive"))
        caption_text = str(res.get("caption", "")).strip()[:1500]
        draft = {
            "category": category,
            "headline": headline,
            "summary": summary,
            "caption_text": caption_text or summary,
            "voiceover": str(res.get("voiceover", "")).strip()[:1100],
            "tg_caption": str(res.get("tg_caption", "")).strip()[:950],
            "mood": str(res.get("mood", "neytral")).strip().lower(),
            "hook": str(res.get("hook", "")).strip()[:120],
            "hashtags": [h.strip() for h in (res.get("hashtags") or []) if isinstance(h, str) and h.strip().startswith("#")][:5],
            "image_url": item.get("image_url"),
            "source_title": item.get("title", ""),
            "visual_keywords": [str(k).strip() for k in (res.get("visual_keywords") or [])
                                if isinstance(k, str) and k.strip()][:3],
            "highlight": highlight,
            "source_note": "Mənbə: " + item["source"],
            "link": item["link"],
            "sensitive": sensitive,
        }
        drafts.append(draft)
        previous.append(headline)

        warning = "⚠️ HƏSSAS MÖVZU: paylaşmazdan əvvəl mənbə ilə diqqətlə yoxla\n\n" if sensitive else ""
        send_telegram(
            "%s[%s]\n%s\n\n%s\n\n%s\n%s"
            % (warning, category, headline, summary, draft["source_note"], item["link"])
        )

    OUT_FILE.write_text(json.dumps(drafts, ensure_ascii=False, indent=2), encoding="utf-8")
    print("\nHazır mətnlər: %d / %d" % (len(drafts), len(items)))


if __name__ == "__main__":
    main()
