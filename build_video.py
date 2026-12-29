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
                       font, wrap_words, fit_block, highlight_indices, draw_lines,
                       draw_tag, draw_topbar, draw_footer, background, gradient_mask, darken,
                       az_upper, baku_today, draw_logo, MUTED, clean_text)
from news_bridge import VIEWER_SOURCE, strip_viewer_label
from holiday_reels import HolidayOverlay, select_theme
from make_post import BRAND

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
    """Şəkli kəsmədən sığdırır; qalan yer onun bulanıq surəti ilə dolur."""
    w, h = size
    bgc = cover(img.convert("RGB"), size).filter(ImageFilter.GaussianBlur(26))
    bgc = Image.blend(bgc, Image.new("RGB", size, (4, 12, 30)), 0.35)
    fg = img.convert("RGB")
    fg.thumbnail(size, Image.LANCZOS)
    bgc.paste(fg, ((w - fg.width) // 2, (h - fg.height) // 2))
    return bgc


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


def make_cover_image(photo, category, headline, out, highlight=None, date=None, source_note=""):
    """Reels örtüyü (1080x1920). Profil grid-i 3:4 kəsdiyi üçün başlıq mərkəzdə (y≈500-1400), böyük yazılır,
    arxasında oxunaqlı tünd qat olur."""
    date = date or baku_today()
    headline, category = clean_text(headline) or "Xəbər", clean_text(category)
    highlight = [clean_text(x) for x in (highlight or []) if isinstance(x, str) and clean_text(x)]
    img = background(photo, (VW, VH), base_y=VH - 4).convert("RGBA")
    dark = Image.new("RGBA", (VW, VH), (4, 12, 30, 0))
    dark_a = Image.new("L", (VW, VH), 0)
    dd = ImageDraw.Draw(dark_a)
    dd.rectangle([0, 0, VW, VH], fill=110)                     # ümumi yüngül qaralma
    dd.rectangle([0, 430, VW, 1480], fill=190)                 # başlıq zonası daha tünd
    dark.putalpha(dark_a)
    img = Image.alpha_composite(img, dark).convert("RGB")
    top = Image.new("RGBA", (VW, 160), (0, 0, 0, 0))
    draw_topbar(top, date)
    img.paste(top, (0, 200), top)
    d = ImageDraw.Draw(img)
    words = headline.split()
    max_w = VW - 2 * MARGIN
    f, size, lines, _ = fit_block(d, words, "extrabold", max_w, 132, 64, 5, 1.08, max_h=640)
    hl = highlight_indices(words, highlight)
    h = len(lines) * int(size * 1.08)
    y = 940 - h // 2
    draw_tag(img, MARGIN, y - 48 - 40, az_upper(category))
    draw_lines(d, MARGIN, y, words, lines, f, size, 1.08,
               lambda i: ELECTRIC if i in hl else (255, 255, 255))
    foot = Image.new("RGBA", (VW, 96), (0, 0, 0, 0))
    draw_footer(foot, 0, clean_text(source_note))
    img.paste(foot, (0, 1570), foot)
    Path(out).parent.mkdir(parents=True, exist_ok=True)
    img.save(out, quality=93)
    return out


# ---------------- Brend: intro və şəffaf logo ----------------
def brand_watermark(size=210, alpha=0.5):
    """Yarımşəffaf RB loqosu (videonun içində)."""
    logo = draw_logo(size, "light").convert("RGBA")
    a = logo.getchannel("A").point(lambda v: int(v * alpha))
    logo.putalpha(a)
    return logo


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
               highlight=None, date=None, voiceover=None, inset=None, audio_from=None, voice=None, audio_mode=None, skip_brand=False, min_total=None, mood=None, silent=False, sensitive=False, holiday_text="", growth_digest=None):
    """Videonu yaradır (diktor səsi və ya audio_from videosunun öz səsi, altyazı yoxdur). {'duration':..., 'model':..., 'words':...} və ya None."""
    if source_note == VIEWER_SOURCE:
        headline = strip_viewer_label(headline)
        summary = strip_viewer_label(summary)
        voiceover = strip_viewer_label(voiceover)
    headline, summary = clean_text(headline) or "Xəbər", clean_text(summary)
    category, source_note = clean_text(category), clean_text(source_note)
    voiceover = clean_text(voiceover)
    highlight = [clean_text(x) for x in (highlight or []) if isinstance(x, str) and clean_text(x)]
    if audio_mode == "intro_orig" and inset and inset.get("kind") == "video" and not audio_from and not skip_brand:
        src = inset["path"]
        seg_a = str(Path(out).with_name("seg_a.mp4"))
        seg_b = str(Path(out).with_name("seg_b.mp4"))
        ra = make_video(category, headline, summary, source_note, seg_a, photo=photo, highlight=highlight, date=date,
                        voiceover=voiceover, inset=inset, voice=voice, skip_brand=True, min_total=6.0, mood=mood, audio_mode="intro_orig", sensitive=sensitive, holiday_text=holiday_text)
        rb = make_video(category, headline, summary, source_note, seg_b, photo=photo, highlight=highlight, date=date,
                        voiceover="", inset=inset, audio_from=src, skip_brand=True, mood=mood, sensitive=sensitive, holiday_text=holiday_text)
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
        add_intro(out, at_end=True)
        return {"duration": ra["duration"] + rb["duration"] + 1.0, "model": ra["model"], "words": ra["words"]}
    script = (voiceover or "").strip() or (headline.rstrip(".") + ". " + summary)
    script = fix_turkish(expand_abbreviations(script))
    lead, tail = LEAD, TAIL
    got = None
    if audio_from:                                   # videonun öz səsi (diktor səsi olmadan)
        pcm0 = extract_pcm(audio_from)
        if pcm0:
            got, lead, tail = (pcm0, 24000, "original səs"), 0.0, 0.4
        else:
            print("  Videoda səs yoxdur, diktor səsi işlədilir.")
    if silent and not got:
        est = max(6.0, len(script.split()) / 2.3)
        got = (b"\x00\x00" * int(24000 * est), 24000, "səssiz")
    if not got:
        got = tts_pcm(script, voice, mood)
    if not got and "429" in TTS_LAST_ERROR and audio_mode in ("mix", "intro_orig") and inset and inset.get("kind") == "video":
        return None          # diktor səsi olmadan bu rejim hazırlanmır (orijinal səs yanlış çıxmasın)
    if not got and "429" in TTS_LAST_ERROR:
        # Səs limiti bitib: səssiz (yalnız mətn və şəkil) Reels hazırlanır
        est = max(6.0, len(script.split()) / 2.3)
        got = (b"\x00\x00" * int(24000 * est), 24000, "səs limiti bitib (səssiz)")
    if not got:
        return None
    pcm, rate, model = got
    speech = len(pcm) / 2 / rate
    total = lead + speech + tail
    if min_total and total < min_total:
        total = min_total
        tail = total - lead - speech
    if inset and inset.get("kind") == "video" and not audio_from and not skip_brand:
        vd = probe_duration(inset["path"])
        if vd:
            total = max(total, min(vd, 180.0))          # video səs bitəndən sonra da öz müddəti qədər davam etsin
            tail = total - lead - speech
    n_frames = int(total * FPS)
    date = date or baku_today()
    holiday = None
    try:
        theme = select_theme()  # Calendar-only header, independent of the news content.
        if theme:
            wordmark = "BAKUZOOM" if BRAND["mode"] == "bz" else "REPORTBAKU"
            brand_end = MARGIN + 84 + 22 + ImageDraw.Draw(Image.new("RGB", (1, 1))).textlength(wordmark, font=font(36, "extrabold"))
            holiday = HolidayOverlay(theme, brand_end)
            print("  Bayram rejimi:", theme)
        else:
            print("  Bayram rejimi: standart (təqvim və ya parametr)")
    except Exception:
        print("  Bayram dekoru hazırlanmadı; standart Reels davam edir.")
    top_h = FULL_TOP if inset else TOP_H
    footer_y = FULL_FOOTER if inset else FOOTER_Y
    if inset and source_note:
        # Keep the viewer credit above the bottom Instagram overlay.
        footer_y = min(footer_y, VH - 340)
    print("  Səs: %.1f san. (%s), video: %.1f san., %d söz" % (speech, model, total, len(script.split())))

    # --- Yuxarı hissə ---
    reader, piece_img, last_inset = None, None, None
    if inset:
        try:
            if inset.get("kind") == "video":
                flt = ("[0:v]split[a][b];[a]scale=%d:%d:force_original_aspect_ratio=increase,crop=%d:%d,boxblur=25:3[bg];"
                       "[b]scale=%d:%d:force_original_aspect_ratio=decrease[fg];"
                       "[bg][fg]overlay=(W-w)/2:(H-h)/2,fps=%d,format=rgb24" % (VW, top_h, VW, top_h, VW, top_h, FPS))
                reader = subprocess.Popen(
                    ["ffmpeg", "-loglevel", "error", "-stream_loop", "-1", "-i", inset["path"],
                     "-filter_complex", flt, "-f", "rawvideo", "-pix_fmt", "rgb24", "-"],
                    stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
            else:
                piece_img = fit_blur(Image.open(inset["path"]), (VW, top_h))
        except Exception as e:
            print("  Media hazırlanmadı:", str(e)[:100])
            reader, piece_img = None, None
    use_media = reader is not None or piece_img is not None
    if not use_media:
        top_h, footer_y = TOP_H, FOOTER_Y
    bg = None
    if not use_media:
        bg = background(photo, (VW, top_h), base_y=top_h - 4)
        bg = darken(bg, gradient_mask((VW, top_h), 0, 260, 0.65, 0.0))

    base = Image.new("RGB", (VW, VH), NAVY)
    bd = ImageDraw.Draw(base)
    bd.rectangle([0, top_h, VW, top_h + 8], fill=ELECTRIC)
    bd.rectangle([0, top_h, 230, top_h + 8], fill=RED)
    topbar = Image.new("RGBA", (VW, 160), (0, 0, 0, 0))
    draw_topbar(topbar, date)
    footer = Image.new("RGBA", (VW, 96), (0, 0, 0, 0))
    draw_footer(footer, 0, source_note)
    base.paste(footer, (0, footer_y), footer)
    bot_y = footer_y - 430 - 60
    bot_h = VH - bot_y
    bot_shade = Image.new("RGB", (VW, bot_h), NAVY_DEEP)
    bot_mask = gradient_mask((VW, bot_h), 0, bot_h, 0.0, 0.95)
    shade = Image.new("RGB", (VW, 340), NAVY_DEEP)
    shade_mask = gradient_mask((VW, 340), 0, 340, 0.7, 0.0)

    # --- Başlıq (kateqoriya etiketi mediyanın alt kənarında) ---
    max_w = VW - 2 * MARGIN
    probe = ImageDraw.Draw(Image.new("RGB", (10, 10)))
    h_words = headline.split()
    tag_y = (footer_y - 430) if use_media else top_h + 52
    head_y = tag_y + 48 + 26
    hf, hsize, h_lines, _ = fit_block(probe, h_words, "extrabold", max_w, 76, 46, 5, 1.12,
                                      max_h=max(150, footer_y - 50 - head_y))
    hl = highlight_indices(h_words, highlight)
    layers = []
    tag_layer = Image.new("RGBA", (700, 52), (0, 0, 0, 0))
    draw_tag(tag_layer, 0, 0, az_upper(category))
    layers.append((tag_layer, MARGIN, tag_y, 0.15))
    for li, line in enumerate(h_lines):
        lay = line_layer(h_words, line, hf, hsize, 1.12,
                         lambda i: ELECTRIC if i in hl else (255, 255, 255), max_w)
        layers.append((lay, MARGIN, head_y + li * int(hsize * 1.12), (0.15 + 0.10 * li) if os.getenv("SMART_REELS_PRO","").lower()=="true" else (0.3 + 0.22 * li)))

    # Growth captions: pre-render once, not per frame; only known narration.
    pro = os.getenv("SMART_REELS_PRO","").lower()=="true"
    caption_layers = []
    if growth_digest or (pro and not audio_from and "səssiz" not in model.lower() and speech>0):
        from growth_reels import captions
        caption_layers = captions(script, growth_digest, highlight, lead, speech)
    cap_index=0

    # --- Kadrları yaz ---
    Path(out).parent.mkdir(parents=True, exist_ok=True)
    audio_path = str(Path(out).with_suffix(".pcm"))
    Path(audio_path).write_bytes(b"\x00\x00" * int(rate * lead) + pcm + b"\x00\x00" * int(rate * tail))
    cmd = ["ffmpeg", "-y", "-loglevel", "error",
           "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", "%dx%d" % (VW, VH), "-r", str(FPS), "-i", "-",
           "-f", "s16le", "-ar", str(rate), "-ac", "1", "-i", audio_path,
           "-c:v", "libx264", "-preset", "veryfast", "-crf", "22", "-pix_fmt", "yuv420p", "-r", str(FPS),
           "-c:a", "aac", "-b:a", "128k", "-ar", "44100",
           "-movflags", "+faststart", "-shortest", str(out)]
    proc = subprocess.Popen(cmd, stdin=subprocess.PIPE)
    WM = brand_watermark()
    bar_y = footer_y - 18
    bar_w = VW - 2 * MARGIN
    for i in range(n_frames):
        t = i / FPS
        frame = base.copy()
        if reader is not None:
            raw = read_exact(reader.stdout, VW * top_h * 3)
            if len(raw) == VW * top_h * 3:
                last_inset = Image.frombytes("RGB", (VW, top_h), raw)
            top = last_inset if last_inset is not None else Image.new("RGB", (VW, top_h), NAVY)
        else:
            src = piece_img if piece_img is not None else bg
            z = 1 + 0.05 * (t / total)                     # yavaş yaxınlaşma (zoom)
            cw_, ch_ = VW / z, top_h / z
            x0, y0 = (VW - cw_) / 2, (top_h - ch_) / 2
            top = src.crop((int(x0), int(y0), int(x0 + cw_), int(y0 + ch_))).resize((VW, top_h), Image.BILINEAR)
        frame.paste(top, (0, 0))
        if use_media:
            frame.paste(shade, (0, 0), shade_mask)
            frame.paste(bot_shade, (0, bot_y), bot_mask)         # üst loqonun oxunması üçün kölgə
        if holiday:
            try:
                holiday.background(frame, t)
            except Exception:
                holiday = None
        frame.paste(topbar, (0, 120), topbar)
        if holiday:
            try:
                holiday.foreground(frame, t)
            except Exception:
                holiday = None
        if use_media and source_note:
            # Full-screen media covers the base background, so draw the
            # footer again AFTER the media/shading, never under the image.
            frame.paste(footer, (0, footer_y), footer)
        for lay, x, y, ta in layers:
            paste_fade(frame, lay, x, y, clamp((t - ta) / 0.35))
        frame.paste(WM, (VW - 250, top_h - 250), WM)         # yarımşəffaf RB logosu
        if caption_layers and t>=lead:
            while cap_index<len(caption_layers) and t>=caption_layers[cap_index][1]:
                cap_index+=1
            if cap_index<len(caption_layers):
                start,end,layer=caption_layers[cap_index]
                if start<=t<end:
                    cy = (340 if growth_digest else tag_y - layer.height - 25)
                    paste_fade(frame,layer,(VW-layer.width)//2,cy,clamp((t-start)/0.12))
        d = ImageDraw.Draw(frame)                          # irəliləyiş xətti
        d.rectangle([MARGIN, bar_y, MARGIN + bar_w, bar_y + 5], fill=(30, 46, 80))
        d.rectangle([MARGIN, bar_y, MARGIN + int(bar_w * clamp(t / total)), bar_y + 5], fill=ELECTRIC)
        proc.stdin.write(frame.tobytes())
    proc.stdin.close()
    proc.wait()
    if reader is not None:
        reader.kill()
    try:
        os.remove(audio_path)
    except OSError:
        pass
    if proc.returncode != 0:
        print("  ffmpeg xətası")
        return None
    if not skip_brand:
        add_intro(out, at_end=True)
        if audio_mode == "mix" and inset and inset.get("kind") == "video":
            mix_original(out, inset["path"])
        # fon tonu söndürülüb (uğultu kimi səslənirdi); real musiqi faylı ilə yenidən qurula bilər
    return {"duration": total + 1.0, "model": model, "words": len(script.split())}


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
