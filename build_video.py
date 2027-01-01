"""
ReportBaku - Reels üçün video generatoru (1080x1920, 24 kadr/san).

Hər xəbər üçün:
  - Gemini TTS ilə Azərbaycanca diktor səsi (mətnin uzunluğu xəbərə görə dəyişir),
  - brend fonu (Bakı siluet), sabit başlıq,
  - danışılan sözlər qısa altyazı parçaları kimi səsin tempinə uyğun görünür.

İstifadə:
    from build_video import make_video
    make_video(category, headline, summary, source_note, out,
               photo=None, highlight=[...], voiceover="...")

Sınaq (Telegram-a göndərir):
    python build_video.py --demo
"""

import base64
import os
import re
import subprocess
import sys
import time
from pathlib import Path

import requests
from PIL import Image, ImageChops, ImageDraw, ImageFilter

from make_post import (MARGIN, NAVY, NAVY_DEEP, ELECTRIC, RED, cover,
                       font, wrap_words, fit_block, fit_headline, highlight_indices, draw_lines,
                       draw_tag, draw_topbar, draw_footer, background, gradient_mask, darken,
                       az_upper, baku_today, draw_logo, MUTED, clean_text)
from news_bridge import VIEWER_SOURCE, strip_viewer_label
from holiday_reels import HolidayOverlay, select_theme
from make_post import BRAND
from smart_design import (place_photo, load_photo, video_size, reel_area, contain_rect, contain_filter,
                          title_cap, handle, watermark_geometry, watermark_layers, paste_watermark, watermark,
                          blurred_photo, blurred_video_filter, media_rect as intact_media_rect, official_visual, president_visual,
                          LIGHT_BLUE, REEL_TAG, REEL_HEAD, REEL_RIGHT, REEL_FOOTER)

VW, VH = 1080, 1920
FPS = 24
TOP_H = 750                     # yuxarıdakı foto/fon hissəsi
FOOTER_Y = TOP_H + 722          # mənbə sətri (Instagram-ın alt yazılarından yuxarıda qalır)
LEAD, TAIL = 0.15, 1.2   # 1: video birbaşa xəbərlə başlayır (ilk saniyələrdə gecikmə yoxdur)           # səsdən əvvəl və sonra sakit anlar (san.)
MAX_CHUNK_WORDS = 6
FULL_TOP = VH                  # media tam ekran (yazı media üstündə)                 # media olduqda yuxarı pəncərənin hündürlüyü (tam eni)
FULL_FOOTER = VH - 120              # media olduqda alt zolağın yeri
IW, IH, IY = 920, 430, 290      # kiçik pəncərənin (stok görüntü) ölçüsü və yuxarıdan məsafəsi
IX = (VW - IW) // 2
TTS_MODELS = [m.strip() for m in os.getenv(
    "TTS_MODELS",
    "gemini-3.1-flash-tts-preview,gemini-3.8-flash-lite-tts,gemini-3.8-flash-tts").split(",") if m.strip()]
TTS_VOICE = os.getenv("TTS_VOICE", "Kore")
API_KEY = os.environ.get("GEMINI_API_KEY", "")
TTS_PROMPT = ("Read the following Azerbaijani text aloud in a calm, serious news-anchor voice, "
              "with clear and natural Azerbaijani pronunciation:\n")


# ---------------- Abreviaturalar ----------------
# Səsləndirmədən əvvəl tək qalan abreviaturalar tam adı ilə əvəz olunur (şəkilçili formaları
# AI özü tam yazır; bu lüğət ehtiyat üçündür). Yeni abreviatur əlavə etmək üçün bura sətir əlavə edin.
ABBREVIATIONS = {
    "FHN": "Fövqəladə Hallar Nazirliyi",
    "XİN": "Xarici İşlər Nazirliyi",
    "DİN": "Daxili İşlər Nazirliyi",
    "MN": "Müdafiə Nazirliyi",
    "ƏƏSMN": "Əmək və Əhalinin Sosial Müdafiəsi Nazirliyi",
    "DSX": "Dövlət Sərhəd Xidməti",
    "DTX": "Dövlət Təhlükəsizlik Xidməti",
    "DMX": "Dövlət Miqrasiya Xidməti",
    "DYP": "Dövlət Yol Polisi",
    "AYNA": "Azərbaycan Yerüstü Nəqliyyat Agentliyi",
    "BNA": "Bakı Nəqliyyat Agentliyi",
    "ADY": "Azərbaycan Dəmir Yolları",
    "DSMF": "Dövlət Sosial Müdafiə Fondu",
    "DİM": "Dövlət İmtahan Mərkəzi",
    "AMEA": "Azərbaycan Milli Elmlər Akademiyası",
    "ƏDV": "əlavə dəyər vergisi",
    "BMT": "Birləşmiş Millətlər Təşkilatı",
    "ATƏT": "Avropa Təhlükəsizlik və Əməkdaşlıq Təşkilatı",
    "MDB": "Müstəqil Dövlətlər Birliyi",
    "ABŞ": "Amerika Birləşmiş Ştatları",
    "BƏƏ": "Birləşmiş Ərəb Əmirlikləri",
    "Aİ": "Avropa İttifaqı",
}


def expand_abbreviations(text):
    """Tək qalan abreviaturaları (məs. 'FHN') tam adı ilə əvəz edir."""
    for abbr in sorted(ABBREVIATIONS, key=len, reverse=True):
        def repl(m, full=ABBREVIATIONS[abbr]):
            before = m.string[:m.start()].rstrip()
            if (not before or before[-1] in ".!?…") and full[:1].islower():
                return full[:1].upper() + full[1:]      # cümlə başında böyük hərf
            return full
        text = re.sub(r"(?<![\w-])" + re.escape(abbr) + r"(?![\w-])", repl, text)
    return text


# ---------------- Türk sözləri → Azərbaycan dili ----------------
TURK_FIX = {
    "ancak": "ancaq", "çünkü": "çünki", "ama": "amma", "fakat": "lakin", "şimdi": "indi", "bugün": "bu gün",
    "yarın": "sabah", "değil": "deyil", "hükümet": "hökumət", "belediye": "bələdiyyə", "vatandaş": "vətəndaş",
    "açıklama": "açıqlama", "açıkladı": "açıqladı", "hafta": "həftə", "rağmen": "baxmayaraq", "nasıl": "necə",
    "neden": "niyə", "dolayısıyla": "ona görə", "görüşme": "görüş", "sonuç": "nəticə", "kanun": "qanun",
    "haber": "xəbər", "bakanlık": "nazirlik", "bakan": "nazir", "yaşam": "həyat", "geçen": "keçən",
    "kadın": "qadın", "önemli": "əhəmiyyətli", "sağlık": "səhiyyə", "çok": "çox", "bile": "belə",
    "ilişkin": "bağlı", "yaptı": "etdi", "yapıldı": "edildi", "yapılacak": "ediləcək", "yaptı": "etdi", "yapıldı": "edildi", "yapılacak": "ediləcək", "tarafından": "tərəfindən", "kadar": "qədər", "gibi": "kimi", "ise": "isə",
}


def fix_turkish(text):
    """Türkcə-ə xas sözləri Azərbaycan dilində qarşılığı ilə əvəz edir (böyük hərf qorunur)."""
    def repl(m):
        w = m.group(0)
        rep = TURK_FIX.get(w.lower())
        if not rep:
            return w
        return rep[:1].upper() + rep[1:] if w[:1].isupper() else rep
    L = "A-Za-zƏəĞğİıÖöŞşÇçÜü"
    pattern = r"(?<![" + L + r"])(" + "|".join(re.escape(k) for k in sorted(TURK_FIX, key=len, reverse=True)) + r")(?![" + L + r"])"
    return re.sub(pattern, repl, text, flags=re.IGNORECASE)


# ---------------- Hiss üslubu (TTS) ----------------
MOOD_STYLE = {
    "neytral": "Speak calmly and clearly, in a professional news-anchor tone.",
    "təəccüblü": "Speak with a surprised, astonished tone, emphasising the unexpected facts.",
    "sevincli": "Speak in a warm, happy and positive tone.",
    "narahat": "Speak with a concerned, serious and worried tone.",
    "üzgün": "Speak with a sad, sorrowful and solemn tone.",
    "ehtiyatlı": "Speak carefully and cautiously, with measured pauses.",
    "həyəcanlı": "Speak with energy and excitement, at a lively pace.",
    "peşiman": "Speak with a regretful, apologetic tone.",
    "qorxulu": "Speak with a tense, alarmed tone.",
}


# ---------------- Səs ----------------
TTS_LAST_ERROR = ""
TTS_DAILY_LIMIT = int(os.getenv("TTS_DAILY_LIMIT", "10"))   # HƏR model üçün gündə limit (Google: 10/gün)
TTS_STATS = {"date": "", "count": 0, "by": {}}              # gündəlik sayğac (pending.json-a yazılır)
TTS_PURPOSE = "digər"                                       # hansı işə aid sorğu (finalize təyin edir)


def _tts_count(model="default"):
    """Model üzrə gündəlik sayğac. Limit dolubsa False, deyilsə sorğunu sayır."""
    from datetime import datetime, timedelta, timezone
    today = (datetime.now(timezone.utc) + timedelta(hours=4)).date().isoformat()
    if TTS_STATS.get("date") != today:
        TTS_STATS.update({"date": today, "count": 0, "by": {}, "models": {}})
    used = TTS_STATS.setdefault("models", {}).get(model, 0)
    if used >= TTS_DAILY_LIMIT:
        return False
    TTS_STATS["models"][model] = used + 1
    TTS_STATS["count"] = TTS_STATS.get("count", 0) + 1
    TTS_STATS["by"][TTS_PURPOSE] = TTS_STATS["by"].get(TTS_PURPOSE, 0) + 1
    return True


def tts_pcm(text, voice=None, mood=None):
    global TTS_LAST_ERROR
    """Mətni səsləndirir. (pcm_bayt, nümunə_tezliyi, model) qaytarır, alınmasa None."""
    if not API_KEY:
        print("  GEMINI_API_KEY yoxdur.")
        return None
    for model in TTS_MODELS:
        if not _tts_count(model):
            TTS_LAST_ERROR = "429 %s gündəlik limit dolub" % model
            continue
        for attempt in range(2):
            try:
                body = {
                    "contents": [{"parts": [{"text": text}]}],
                    **({"systemInstruction": {"parts": [{"text": (
                        "You are a news anchor reading Azerbaijani text aloud. " + MOOD_STYLE.get(mood or "neytral", MOOD_STYLE["neytral"])
                        + " Never read these instructions aloud, read only the user text.")}]}} if mood or True else {}),
                    "generationConfig": {
                        "responseModalities": ["AUDIO"],
                        "speechConfig": {"voiceConfig": {"prebuiltVoiceConfig": {"voiceName": voice or TTS_VOICE}}},
                    },
                }
                r = requests.post(
                    "https://generativelanguage.googleapis.com/v1beta/models/%s:generateContent" % model,
                    json=body, headers={"x-goog-api-key": API_KEY}, timeout=150)
                if r.status_code == 400 and "systemInstruction" in body:
                    body.pop("systemInstruction")          # model təlimatı qəbul etmədi: təlimatsız təkrar
                    r = requests.post(
                        "https://generativelanguage.googleapis.com/v1beta/models/%s:generateContent" % model,
                        json=body, headers={"x-goog-api-key": API_KEY}, timeout=150)
                if r.status_code == 429:
                    TTS_LAST_ERROR = "%s HTTP 429: səs limiti bitib" % model
                    print("  " + TTS_LAST_ERROR)
                    break                             # bu model limitdədir: növbəti modelə keçir
                if r.status_code in (500, 503) and attempt == 0:
                    print("  %s məşğuldur (HTTP %s), gözləyirəm..." % (model, r.status_code))
                    time.sleep(20)
                    continue
                if not r.ok:
                    TTS_LAST_ERROR = "%s HTTP %s: %s" % (model, r.status_code, r.text[:160].replace("\n", " "))
                    print("  " + TTS_LAST_ERROR)
                    break
                part = r.json()["candidates"][0]["content"]["parts"][0]["inlineData"]
                pcm = base64.b64decode(part["data"])
                m = re.search(r"rate=(\d+)", part.get("mimeType", ""))
                return pcm, int(m.group(1)) if m else 24000, model
            except Exception as e:
                print("  %s: xəta %s" % (model, type(e).__name__))
                break
    if "429" not in TTS_LAST_ERROR and not voice:
        pass
    if voice and voice != TTS_VOICE and "429" not in TTS_LAST_ERROR:   # seçilən səs işləmədi: defolt səslə təkrar
        return tts_pcm(text, TTS_VOICE, mood)
    return None


# ---------------- Altyazı parçaları ----------------
def split_chunks(text, max_words=MAX_CHUNK_WORDS):
    """Mətni qısa altyazı parçalarına bölür (cümlə və vergül sərhədlərinə uyğun)."""
    chunks = []
    for sentence in re.split(r"(?<=[.!?…])\s+", text.strip()):
        cur = []
        for w in sentence.split():
            cur.append(w)
            end_clause = w.endswith((",", ";", ":", "—", "–")) and len(cur) >= 3
            if len(cur) >= max_words or end_clause:
                chunks.append(cur)
                cur = []
        if cur:
            if chunks and len(cur) == 1 and not chunks[-1][-1].endswith((".", "!", "?", "…")):
                chunks[-1].extend(cur)       # tək qalan sözü əvvəlki parçaya qat
            else:
                chunks.append(cur)
    return [" ".join(c) for c in chunks if c]


def chunk_weight(chunk):
    """Parçanın səsləndirmə müddətinə təxmini nisbət (simvol sayı + durğu fasiləsi)."""
    w = len(chunk) + 1
    if chunk.endswith((".", "!", "?", "…")):
        w += 7
    elif chunk.endswith((",", ";", ":")):
        w += 3
    return w


# ---------------- Yardımçılar ----------------
def clamp(x, a=0.0, b=1.0):
    return max(a, min(b, x))


def line_layer(words, line, f, size, line_h, color_fn, width):
    """Bir sətir üçün şəffaf qat."""
    step = int(size * line_h)
    layer = Image.new("RGBA", (width, step + 6), (0, 0, 0, 0))
    draw_lines(ImageDraw.Draw(layer), 0, 0, words, [line], f, size, line_h, color_fn)
    return layer


def block_layer(words, lines, f, size, line_h, color, width):
    """Bir neçə sətirdən ibarət şəffaf qat."""
    step = int(size * line_h)
    layer = Image.new("RGBA", (width, step * len(lines) + 8), (0, 0, 0, 0))
    draw_lines(ImageDraw.Draw(layer), 0, 0, words, lines, f, size, line_h, lambda i: color)
    return layer


def paste_fade(frame, layer, x, y, alpha, rise=22):
    """Qatı alpha dərəcəsi ilə yapışdırır (yuxarı sürüşərək görünür)."""
    if alpha <= 0:
        return
    yy = y + int((1 - alpha) * rise)
    if alpha >= 0.999:
        frame.paste(layer, (x, yy), layer)
        return
    a = layer.getchannel("A")
    a = ImageChops.multiply(a, Image.new("L", a.size, int(255 * alpha)))
    frame.paste(layer, (x, yy), a)


def fit_blur(img, size):
    """Compatibility name: now fits using clean navy padding, without blur."""
    return place_photo(img, size)[0]


def probe_duration(path):
    """Media faylının müddəti (san.) və ya None."""
    try:
        out = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration",
                              "-of", "csv=p=0", str(path)], capture_output=True, text=True, timeout=60).stdout.strip()
        return float(out) if out else None
    except Exception:
        return None


def extract_pcm(video, rate=24000, max_secs=180):
    """Videonun öz səsini PCM kimi çıxarır; səs yoxdursa None."""
    try:
        r = subprocess.run(["ffmpeg", "-loglevel", "error", "-i", str(video), "-vn", "-t", str(max_secs),
                            "-ac", "1", "-ar", str(rate), "-f", "s16le", "pipe:1"],
                           capture_output=True, timeout=300)
        return r.stdout if r.returncode == 0 and len(r.stdout) > rate * 2 else None
    except Exception:
        return None


def read_exact(stream, n):
    buf = b""
    while len(buf) < n:
        chunk = stream.read(n - len(buf))
        if not chunk:
            break
        buf += chunk
    return buf


def pick_caption_size(probe, chunks, max_w, cap_h):
    """Bütün parçalar ≤3 sətirə və verilmiş hündürlüyə sığan ən böyük şrift ölçüsü."""
    for size in range(54, 33, -2):
        f = font(size, "semibold")
        most = max(len(wrap_words(probe, c.split(), f, max_w)) for c in chunks)
        if most <= 3 and most * int(size * 1.25) <= cap_h:
            return size
    return 34


def make_cover_image(photo, category, headline, out, highlight=None, date=None, source_note="", no_brand=False, no_watermark=False):
    """Reels örtüyü (1080x1920). Profil grid-i 3:4 kəsdiyi üçün başlıq mərkəzdə (y≈500-1400), böyük yazılır,
    arxasında oxunaqlı tünd qat olur."""
    date = date or baku_today()
    headline, category = clean_text(headline) or "Xəbər", clean_text(category)
    no_brand=bool(no_brand) or president_visual(headline)
    no_watermark=bool(no_watermark) or no_brand or official_visual(category,headline)
    highlight = [clean_text(x) for x in (highlight or []) if isinstance(x, str) and clean_text(x)]
    rect = None
    if photo and os.path.exists(photo):
        src = load_photo(photo)
        img, rect = blurred_photo(src, (VW,VH))
    else:
        img = background(None, (VW,VH), base_y=VH-4)
    # Keep media readable and text within the central grid-safe area.
    words = headline.split()
    max_w = REEL_RIGHT-MARGIN
    d = ImageDraw.Draw(img)
    f, size, lines, truncated = fit_headline(d, words, max_w,
                                         title_cap(headline,88), 42, 5, 1.12, max_h=310)
    y = 1320 - len(lines)*int(size*1.12)
    if rect and rect[3]<=1080:
        y=max(y,rect[3]+76)
        f,size,lines,truncated=fit_headline(d,words,max_w,
            title_cap(headline,88),42,5,1.12,max_h=REEL_FOOTER-30-y)
    if rect and not no_watermark:
        watermark(img,rect,BRAND["mode"],font,[(0,0,VW,345),(0,y-80,VW,VH)])
    shade = ImageChops.lighter(
        ImageChops.multiply(gradient_mask((VW,VH),max(320,y-190),y-35,0.0,0.65),
                            gradient_mask((VW,VH),1500,1919,1.0,0.44)),
        gradient_mask((VW,VH),130,350,0.53,0.0))
    if rect and rect[1]>=300 and rect[3]<=y-65:
        shade.paste(0,rect)
    img = darken(img,shade)
    top = Image.new("RGBA", (VW,160)); draw_topbar(top,date,show_brand=not no_brand)
    img.paste(top,(0,120),top)
    if category:draw_tag(img,MARGIN,y-65,az_upper(category))
    hl=highlight_indices(words,highlight)
    draw_lines(ImageDraw.Draw(img),MARGIN,y,words,lines,f,size,1.12,
               lambda i: LIGHT_BLUE if i in hl else (255,255,255),truncated)
    foot = reel_footer(source_note,show_brand=not no_brand)
    img.paste(foot,(0,REEL_FOOTER),foot)
    Path(out).parent.mkdir(parents=True, exist_ok=True)
    img.save(out, quality=93)
    return out


# ---------------- Brend: intro və şəffaf logo ----------------
def reel_footer(source_note, show_brand=True):
    """Compact footer clear of the Instagram right/bottom controls."""
    layer=Image.new("RGBA",(VW,58))
    d=ImageDraw.Draw(layer)
    if not show_brand and not clean_text(source_note):return layer
    txt=clean_text(source_note) or ("BAKUZOOM · BAKININ GÜNDƏLİK ÜZÜ." if BRAND["mode"]=="bz" else "HADİSƏLƏRİN DOĞRU ÜZÜ.")
    size=24
    while size>17 and d.textlength(txt,font=font(size,"semibold"))>REEL_RIGHT-MARGIN-16:
        size-=1
    f=font(size,"semibold")
    while txt and d.textlength(txt+"…",font=f)>REEL_RIGHT-MARGIN-16:
        txt=txt[:-1]
    if txt!=clean_text(source_note) and source_note:txt=txt.rstrip()+"…"
    d.rectangle((MARGIN,12,MARGIN+6,34),fill=RED)
    d.text((MARGIN+15,9),txt,font=f,fill=MUTED)
    return layer


def add_intro(main_path, seconds=1.0, at_end=True):
    """Videonun əvvəlinə 1 saniyəlik loqo animasiyası əlavə edir (örtük şəkli dəyişmir)."""
    intro = str(Path(main_path).with_name("intro_tmp.mp4"))
    joined = str(Path(main_path).with_name("joined_tmp.mp4"))
    n = int(FPS * seconds)
    base = Image.new("RGB", (VW, VH), NAVY)
    d0 = ImageDraw.Draw(base)
    cmd = ["ffmpeg", "-y", "-loglevel", "error", "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", "%dx%d" % (VW, VH),
           "-r", str(FPS), "-i", "-", "-f", "lavfi", "-i", "anullsrc=r=44100:cl=mono", "-shortest",
           "-c:v", "libx264", "-preset", "veryfast", "-crf", "22", "-pix_fmt", "yuv420p",
           "-c:a", "aac", "-b:a", "128k", intro]
    proc = subprocess.Popen(cmd, stdin=subprocess.PIPE)
    f_slogan = font(40, "semibold")
    for i in range(n):
        t = i / max(1, n - 1)
        frame = base.copy()
        size = int(220 + 90 * min(1.0, t * 1.6))
        logo = draw_logo(size, "light").convert("RGBA")
        logo.putalpha(logo.getchannel("A").point(lambda v: int(v * min(1.0, t * 3))))
        frame.paste(logo, ((VW - size) // 2, VH // 2 - size // 2 - 60), logo)
        if t > 0.5:
            sl = "HADİSƏLƏRİN DOĞRU ÜZÜ."
            if os.getenv("SMART_REELS_PRO","").lower()=="true":
                sl = "@bakuzoom · İzləyin" if BRAND["mode"]=="bz" else "@reportbaku · İzləyin"
            sw = ImageDraw.Draw(frame).textlength(sl, font=f_slogan)
            ImageDraw.Draw(frame).text(((VW - sw) / 2, VH // 2 + 170), sl, font=f_slogan, fill=MUTED)
        proc.stdin.write(frame.tobytes())
    proc.stdin.close()
    proc.wait()
    if proc.returncode != 0 or not Path(intro).exists():
        return False
    first, second = (str(main_path), intro) if at_end else (intro, str(main_path))
    ok = subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-i", first, "-i", second, "-filter_complex",
                         "[0:v][0:a][1:v][1:a]concat=n=2:v=1:a=1[v][a]", "-map", "[v]", "-map", "[a]",
                         "-c:v", "libx264", "-preset", "veryfast", "-crf", "22", "-pix_fmt", "yuv420p",
                         "-c:a", "aac", "-b:a", "128k", "-movflags", "+faststart", joined]).returncode == 0
    if ok:
        os.replace(joined, main_path)
    for tmp in (intro, joined):
        try:
            os.remove(tmp)
        except OSError:
            pass
    return ok


def add_music(path):
    """Səsin altına çox yumşaq, öz hazırladığımız ambient ton əlavə edir (diktor səsi üstün qalır)."""
    tmp = str(Path(path).with_name("music_tmp.mp4"))
    flt = ("[1:a]volume=0.10[m];[0:a][m]amix=inputs=2:duration=first:dropout_transition=0:normalize=0[a]")
    r = subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-i", str(path), "-f", "lavfi", "-i",
                        "aevalsrc=0.5*sin(2*PI*110*t)+0.3*sin(2*PI*165*t)+0.2*sin(2*PI*220*t):s=44100",
                        "-filter_complex", flt, "-map", "0:v", "-map", "[a]", "-c:v", "copy",
                        "-c:a", "aac", "-b:a", "128k", "-shortest", tmp])
    if r.returncode == 0 and Path(tmp).exists():
        os.replace(tmp, path)
        return True
    return False


def mix_original(out, src, vol=0.12):
    """Diktor səsinin altına videonun öz səsini çox zəif (vol) qarışdırır."""
    tmp = str(Path(out).with_name("mix_tmp.mp4"))
    flt = "[1:a]volume=%s[o];[0:a][o]amix=inputs=2:duration=first:dropout_transition=0:normalize=0[a]" % vol
    r = subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-i", str(out), "-i", str(src), "-filter_complex", flt,
                        "-map", "0:v", "-map", "[a]", "-c:v", "copy", "-c:a", "aac", "-b:a", "128k", tmp])
    if r.returncode == 0 and Path(tmp).exists():
        os.replace(tmp, out)
        return True
    return False


def make_video(category, headline, summary, source_note, out, photo=None,
               highlight=None, date=None, voiceover=None, inset=None, audio_from=None, voice=None, audio_mode=None, skip_brand=False, min_total=None, mood=None, silent=False, sensitive=False, holiday_text="", growth_digest=None, no_brand=False, no_watermark=False):
    """Videonu yaradır (diktor səsi və ya audio_from videosunun öz səsi; məlum diktor mətnindən altyazı). {'duration':..., 'model':..., 'words':...} və ya None."""
    if source_note == VIEWER_SOURCE:
        headline = strip_viewer_label(headline)
        summary = strip_viewer_label(summary)
        voiceover = strip_viewer_label(voiceover)
    headline, summary = clean_text(headline) or "Xəbər", clean_text(summary)
    category, source_note = clean_text(category), clean_text(source_note)
    voiceover = clean_text(voiceover)
    no_brand=bool(no_brand) or president_visual(headline,summary,voiceover,holiday_text,*(growth_digest or []))
    no_watermark=bool(no_watermark) or no_brand or official_visual(category,headline,summary,voiceover,holiday_text,*(growth_digest or []))
    if no_brand and source_note.casefold().strip("@") in ("reportbaku","bakuzoom"):
        source_note=""
    highlight = [clean_text(x) for x in (highlight or []) if isinstance(x, str) and clean_text(x)]
    if audio_mode == "intro_orig" and inset and inset.get("kind") == "video" and not audio_from and not skip_brand:
        src = inset["path"]
        seg_a = str(Path(out).with_name("seg_a.mp4"))
        seg_b = str(Path(out).with_name("seg_b.mp4"))
        ra = make_video(category, headline, summary, source_note, seg_a, photo=photo, highlight=highlight, date=date,
                        voiceover=voiceover, inset=inset, voice=voice, skip_brand=True, min_total=6.0, mood=mood, audio_mode="intro_orig", sensitive=sensitive, holiday_text=holiday_text, no_brand=no_brand, no_watermark=no_watermark)
        rb = make_video(category, headline, summary, source_note, seg_b, photo=photo, highlight=highlight, date=date,
                        voiceover="", inset=inset, audio_from=src, skip_brand=True, mood=mood, sensitive=sensitive, holiday_text=holiday_text, no_brand=no_brand, no_watermark=no_watermark)
        if not ra or not rb:
            return None
        lst = str(Path(out).with_name("seg_list.txt"))
        Path(lst).write_text("file '%s'\nfile '%s'\n" % (Path(seg_a).resolve(), Path(seg_b).resolve()), encoding="utf-8")
        ok = subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-f", "concat", "-safe", "0", "-i", lst,
                             "-c", "copy", str(out)]).returncode == 0
        for tmp in (seg_a, seg_b, lst):
            try:
                os.remove(tmp)
            except OSError:
                pass
        if not ok:
            return None
        if not no_brand:add_intro(out, at_end=True)
        return {"duration": ra["duration"] + rb["duration"] + (0.0 if no_brand else 1.0), "model": ra["model"], "words": ra["words"]}
    script = (voiceover or "").strip() or (headline.rstrip(".") + ". " + summary)
    script = fix_turkish(expand_abbreviations(script))
    lead, tail = LEAD, TAIL
    got = None
    direct_original=bool(audio_from and inset and inset.get("kind")=="video"
        and os.path.abspath(str(audio_from))==os.path.abspath(str(inset["path"])))
    original_duration=probe_duration(inset["path"]) if direct_original else None
    if direct_original and (not original_duration or original_duration<=0):
        print("  Orijinal video müddəti oxunmadı.")
        return None
    if audio_from and not direct_original:                                   # videonun öz səsi (diktor səsi olmadan)
        pcm0 = extract_pcm(audio_from)
        if pcm0:
            got, lead, tail = (pcm0, 24000, "original səs"), 0.0, 0.4
        else:
            print("  Videoda səs yoxdur, diktor səsi işlədilir.")
    if silent and not got and not direct_original:
        est = max(6.0, len(script.split()) / 2.3)
        got = (b"\x00\x00" * int(24000 * est), 24000, "səssiz")
    if not got and not direct_original:
        got = tts_pcm(script, voice, mood)
    if not direct_original and not got and "429" in TTS_LAST_ERROR and audio_mode in ("mix", "intro_orig") and inset and inset.get("kind") == "video":
        return None          # diktor səsi olmadan bu rejim hazırlanmır (orijinal səs yanlış çıxmasın)
    if not direct_original and not got and "429" in TTS_LAST_ERROR:
        # Səs limiti bitib: səssiz (yalnız mətn və şəkil) Reels hazırlanır
        est = max(6.0, len(script.split()) / 2.3)
        got = (b"\x00\x00" * int(24000 * est), 24000, "səs limiti bitib (səssiz)")
    if not got and not direct_original:
        return None
    if direct_original:
        pcm,rate,model=b"",24000,"original səs"
        speech=total=original_duration
        lead=tail=0.0
    else:
        pcm, rate, model = got
        speech = len(pcm) / 2 / rate
        total = lead + speech + tail
    if not direct_original and min_total and total < min_total:
        total = min_total
        tail = total - lead - speech
    if inset and inset.get("kind") == "video" and not audio_from and not skip_brand:
        vd = probe_duration(inset["path"])
        if vd:
            total = max(total, min(vd, 180.0))          # video səs bitəndən sonra da öz müddəti qədər davam etsin
            tail = total - lead - speech
    n_frames = max(1,round(total * FPS)) if direct_original else int(total * FPS)
    date = date or baku_today()
    holiday = None
    try:
        theme = None if no_brand else select_theme()  # Calendar-only header, independent of the news content.
        if theme:
            wordmark = "BAKUZOOM" if BRAND["mode"] == "bz" else "REPORTBAKU"
            brand_end = MARGIN + 84 + 22 + ImageDraw.Draw(Image.new("RGB", (1, 1))).textlength(wordmark, font=font(36, "extrabold"))
            holiday = HolidayOverlay(theme, brand_end)
            print("  Bayram rejimi:", theme)
        else:
            print("  Bayram rejimi: standart (təqvim və ya parametr)")
    except Exception:
        print("  Bayram dekoru hazırlanmadı; standart Reels davam edir.")
    print("  Səs: %.1f san. (%s), video: %.1f san., %d söz" % (speech, model, total, len(script.split())))
    reader, piece_img, last_inset, media_rect = None, None, None, None
    if inset and inset.get("kind") == "video":
        try:
            source_size=video_size(inset["path"])
            media_rect=intact_media_rect(source_size,(VW,VH)) if source_size else None
            reader=subprocess.Popen(
                ["ffmpeg","-loglevel","error","-filter_threads","1"]+
                ([] if direct_original else ["-stream_loop","-1"])+
                ["-i",inset["path"],"-vf",blurred_video_filter(VW,VH,FPS,"rgb24"),
                 "-f","rawvideo","-pix_fmt","rgb24","-"],
                stdout=subprocess.PIPE,stderr=subprocess.DEVNULL)
        except Exception as e:
            print("  Video hazırlanmadı:",str(e)[:100])
            reader=None
    elif inset and inset.get("path"):
        try:
            src=load_photo(inset["path"])
            piece_img,media_rect=blurred_photo(src,(VW,VH))
        except Exception as e:
            print("  Media hazırlanmadı:",str(e)[:100])
    if reader is None and piece_img is None:
        if photo and os.path.exists(photo):
            try:
                src=load_photo(photo)
                piece_img,media_rect=blurred_photo(src,(VW,VH))
            except Exception:
                piece_img=None
        if piece_img is None:
            piece_img=background(None,(VW,VH),base_y=VH-4)
    topbar=Image.new("RGBA",(VW,160)); draw_topbar(topbar,date,show_brand=not no_brand)
    footer=reel_footer(source_note,show_brand=not no_brand)
    footer_y=REEL_FOOTER
    tag_y,head_y=REEL_TAG,REEL_HEAD
    title_space=footer_y-40-head_y
    max_w=REEL_RIGHT-MARGIN
    probe=ImageDraw.Draw(Image.new("RGB",(10,10)))
    h_words=headline.split()
    hf,hsize,h_lines,h_trunc=fit_headline(probe,h_words,max_w,
                        title_cap(headline,76),38,5,1.10,max_h=title_space)
    if h_trunc:
        # Long headline only: slightly expand upward, not into the footer or UI.
        head_y=REEL_HEAD-100
        tag_y=REEL_TAG-100
        title_space=footer_y-40-head_y
        hf,hsize,h_lines,h_trunc=fit_headline(probe,h_words,max_w,
                            title_cap(headline,76),38,5,1.10,max_h=title_space)
    hl=highlight_indices(h_words,highlight)
    layers=[]
    if category:
        tag_layer=Image.new("RGBA",(max_w,52))
        draw_tag(tag_layer,0,0,az_upper(category))
        layers.append((tag_layer,MARGIN,tag_y))
    # Display the full caption if possible; use safe ellipsis if an extreme
    # headline cannot fit. Complete title remains in the Instagram caption.
    headline_layer=Image.new("RGBA",(max_w,len(h_lines)*int(hsize*1.10)+12))
    draw_lines(ImageDraw.Draw(headline_layer),0,0,h_words,h_lines,hf,hsize,1.10,
               lambda i: LIGHT_BLUE if i in hl else (255,255,255),h_trunc)
    layers.append((headline_layer,MARGIN,head_y))
    # Captions use the actual narration script; no fabricated transcript for original audio.
    caption_layers=[]
    if not direct_original and (growth_digest or (not audio_from and speech>0)):
        from growth_reels import captions
        caption_layers=captions(script,growth_digest,highlight,lead,speech)
    cap_index=0
    # Translucent shading over real image pixels, never a solid text panel.
    shade_mask=ImageChops.lighter(
        gradient_mask((VW,VH),95,310,0.53,0.0),
        ImageChops.multiply(gradient_mask((VW,VH),max(310,tag_y-80),head_y-20,0.0,0.66),
                             gradient_mask((VW,VH),1510,1890,1.0,0.44)))
    if media_rect and media_rect[1]>=300 and media_rect[3]<=tag_y:
        shade_mask.paste(0,media_rect)
    shade_img=Image.new("RGB",(VW,VH),NAVY_DEEP)
    wm_pos,wm_layers=None,None
    wm_font=font(31,"semibold")
    avoid=[(0,0,VW,300),(0,tag_y-20,VW,VH),(REEL_RIGHT,0,VW,VH)]
    bar_y=footer_y-15
    bar_w=REEL_RIGHT-MARGIN

    # --- Kadrları yaz ---
    Path(out).parent.mkdir(parents=True, exist_ok=True)
    audio_path = str(Path(out).with_suffix(".pcm"))
    if not direct_original:
        Path(audio_path).write_bytes(b"\x00\x00" * int(rate * lead) + pcm + b"\x00\x00" * int(rate * tail))
    cmd = ["ffmpeg", "-y", "-loglevel", "error",
           "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", "%dx%d" % (VW, VH), "-r", str(FPS), "-i", "-",
    ]
    if direct_original:
        cmd+=["-i",str(audio_from),"-map","0:v:0","-map","1:a:0?"]
    else:
        cmd+=["-f","s16le","-ar",str(rate),"-ac","1","-i",audio_path]
    cmd+=["-c:v", "libx264", "-threads", "2", "-preset", "veryfast", "-crf", "22", "-pix_fmt", "yuv420p", "-r", str(FPS),
           ]
    if direct_original:
        # Keep original sound, channel count and sample rate. AAC is compatible
        # with the existing publishing pipeline; no artificial intro or tail.
        try:
            codec=subprocess.run(["ffprobe","-v","error","-select_streams","a:0",
                "-show_entries","stream=codec_name","-of","csv=p=0",str(audio_from)],
                capture_output=True,text=True,timeout=20).stdout.strip()
        except Exception:
            codec=""
        cmd+=(["-c:a","copy"] if codec=="aac" else ["-c:a","aac","-b:a","192k"])
        cmd+=["-t",str(total)]
    else:
        cmd+=["-c:a","aac","-b:a","128k","-ar","44100","-shortest"]
    cmd+=["-movflags","+faststart",str(out)]
    proc = subprocess.Popen(cmd, stdin=subprocess.PIPE)
    for i in range(n_frames):
        t=i/FPS
        if reader is not None:
            raw=read_exact(reader.stdout,VW*VH*3)
            if len(raw)==VW*VH*3:
                last_inset=Image.frombytes("RGB",(VW,VH),raw)
            if last_inset is None:
                # Fail visibly instead of silently approving a blank video.
                reader.kill(); reader.wait(); reader.stdout.close()
                proc.stdin.close(); proc.wait()
                Path(audio_path).unlink(missing_ok=True)
                Path(out).unlink(missing_ok=True)
                print("  Mənbə video kadrı oxunmadı.")
                return None
            frame=last_inset.copy()
            current_rect=media_rect
        else:
            # The original editorial composition is always preserved.
            # No portrait ranking, automatic split or unrelated cutaway.
            current_rect=media_rect
            frame=piece_img.copy()
        if not no_watermark and current_rect and (i==0 or (reader is not None and i%max(1,2*FPS)==0)):
            # Evaluate the real media BEFORE the gradient darkens skin tones.
            wm_pos=watermark_geometry(frame,current_rect,wm_font,avoid)
            wm_layers=None
            if wm_pos:
                wm_layers=watermark_layers(handle(BRAND["mode"]),wm_font,
                                          (wm_pos[2]-wm_pos[0],wm_pos[3]-wm_pos[1]))
        frame.paste(shade_img,(0,0),shade_mask)
        if wm_layers:
            paste_watermark(frame,wm_pos,wm_layers)
        if holiday:
            try:holiday.background(frame,t)
            except Exception:holiday=None
        frame.paste(topbar,(0,120),topbar)
        if holiday:
            try:holiday.foreground(frame,t)
            except Exception:holiday=None
        frame.paste(footer,(0,footer_y),footer)
        # The very first encoded frame is an informative news cover.
        # Do not fade in the category or title.
        for lay,x,y in layers:
            frame.paste(lay,(x,y),lay)
        if caption_layers and t>=lead:
            while cap_index<len(caption_layers) and t>=caption_layers[cap_index][1]:
                cap_index+=1
            if cap_index<len(caption_layers):
                start,end,layer=caption_layers[cap_index]
                if start<=t<end:
                    # Compact timed subtitle below the headline; no separate media panel.
                    cy=1505 if current_rect else REEL_TAG-layer.height-12
                    paste_fade(frame,layer,MARGIN,cy,clamp((t-start)/0.08),rise=0)
        d=ImageDraw.Draw(frame)
        d.rectangle([MARGIN,bar_y,MARGIN+bar_w,bar_y+5],fill=(30,46,80))
        d.rectangle([MARGIN,bar_y,MARGIN+int(bar_w*clamp(t/total)),bar_y+5],fill=ELECTRIC)
        proc.stdin.write(frame.tobytes())
    proc.stdin.close()
    proc.wait()
    if reader is not None:
        reader.kill()
        reader.wait()
        reader.stdout.close()
    try:
        os.remove(audio_path)
    except OSError:
        pass
    if proc.returncode != 0:
        print("  ffmpeg xətası")
        return None
    if not skip_brand and not direct_original:
        if not no_brand:add_intro(out, at_end=True)
        if audio_mode == "mix" and inset and inset.get("kind") == "video":
            mix_original(out, inset["path"])
        # fon tonu söndürülüb (uğultu kimi səslənirdi); real musiqi faylı ilə yenidən qurula bilər
    return {"duration": total + (0.0 if skip_brand or direct_original or no_brand else 1.0), "model": model, "words": len(script.split())}


# ---------------- Sınaq ----------------
def send_video(path, caption):
    token, chat = os.environ.get("TELEGRAM_TOKEN", ""), os.environ.get("TELEGRAM_CHAT_ID", "")
    if not (token and chat):
        print("Telegram ayarları yoxdur.")
        return
    with open(path, "rb") as f:
        r = requests.post("https://api.telegram.org/bot%s/sendVideo" % token,
                          data={"chat_id": chat, "caption": caption[:900], "supports_streaming": "true",
                                "width": VW, "height": VH},
                          files={"video": f}, timeout=180)
    print("Telegram:", "göndərildi" if r.ok else r.text[:200])


def demo():
    sample = dict(
        category="SİYASƏT",
        headline="Almaniyanın xarici işlər naziri əlaqələrin yeni təməl üzərində qurulduğunu bildirib",
        summary="Nazir Cənubi Qafqazın dönüş nöqtəsində olduğunu qeyd edib.",
        voiceover="Almaniyanın xarici işlər naziri Azərbaycanla münasibətlərin yeni strateji təməl "
                  "üzərində qurulduğunu bildirib. Nazirin sözlərinə görə, Cənubi Qafqaz dönüş nöqtəsindədir, "
                  "bölgədə sülhə nail olmaq üçün tarixi şans yaranıb. O, ötən il sülh sazişinin "
                  "paraflanmasını əhəmiyyətli mərhələ adlandırıb.",
        highlight=["Almaniyanın"], source_note="Mənbə: AZƏRTAC")
    print("Sınaq videosu:", sample["headline"])
    sample["source_note"] = ""
    try:
        from stock_media import find_clip
        sample["inset"] = find_clip(["city traffic", "city street"], "demo", "stock_tmp", "demo")
        print("Pexels:", sample["inset"] if sample["inset"] else "açar yoxdur və ya nəticə tapılmadı")
    except Exception as e:
        print("Pexels xətası:", str(e)[:100])
    res = make_video(out="video_test.mp4", **sample)
    if not res:
        print("Video alınmadı.")
        sys.exit(1)
    send_video("video_test.mp4", "Sınaq videosu (%.0f san., %d söz, səs: %s)\n%s" % (
        res["duration"], res["words"], res["model"], sample["headline"]))


if __name__ == "__main__":
    if "--demo" in sys.argv:
        demo()
    else:
        print("İstifadə: python build_video.py --demo")
