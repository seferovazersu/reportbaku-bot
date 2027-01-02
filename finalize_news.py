"""
ReportBaku - yeni axın, 3-cü addım: "✅ Hazırla" basılan xəbər üçün çıxışları hazırlayır.

Sizin göndərdiyiniz şəkil/video əsasında (və ya mediasız):
  - şəkil postu (və ya şəkil + video olduqda KARUSEL: sağa sürüşdürməklə),
  - Reels (səsli video; pəncərədə sizin şəkil/videonuz; örtük = şəkil + başlıq),
və hamısını Telegram-a təsdiq üçün göndərir (düymələrlə). Öz xəbəriniz (mediaya mətn yazmısınızsa)
üçün mətnləri Gemini sizin yazdığınız mətndən hazırlayır.
"""

import json
import re
import os
import subprocess
import sys
import time
import tempfile
import copy
import hashlib
from datetime import datetime, timezone
from pathlib import Path

import requests

from make_post import make_post, make_collage, set_brand, BRAND, font
from smart_design import (place_photo, load_photo, video_size, reel_area, contain_rect, contain_filter, blurred_photo, blurred_video_filter, media_rect as intact_media_rect, official_entry, president_entry, watermark,
                          watermark_geometry, watermark_layers, handle)
from build_video import make_video, make_cover_image, VW, VH
from story_news import make_story_image
from build_posts import build_caption, cleanup
from editorial_text import source_name, strip_news_credit, remove_heading, citation_line, store_source, source_label
from trend_cards import credit as trend_credit
from news_bridge import VIEWER_SOURCE, strip_viewer_label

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
POSTS_DIR = Path("posts")
VIDEOS_DIR = Path("videos_out")
INCOMING = Path("incoming")
TG_TOKEN = os.environ.get("TELEGRAM_TOKEN", "")
TG_CHAT = os.environ.get("TELEGRAM_CHAT_ID", "")
VARIANTS = ["overlay", "panel"]


def _load_voices():
    """Yoxlanılmış işləyən səslər (voices_ok.json); fayl yoxdursa defolt siyahı."""
    try:
        v = json.load(open("voices_ok.json", encoding="utf-8"))
        if v:
            return v
    except Exception:
        pass
    return ["Kore", "Charon"]


# ---------------- Telegram ----------------
TG_LAST_ERR = ""


def tg_post(method, data, files=None):
    global TG_LAST_ERR
    TG_LAST_ERR = ""
    if not (TG_TOKEN and TG_CHAT):
        TG_LAST_ERR = "Telegram ayarları yoxdur"
        print("  Telegram ayarları yoxdur.")
        return False
    try:
        r = requests.post("https://api.telegram.org/bot%s/%s" % (TG_TOKEN, method),
                          data=dict(data, chat_id=TG_CHAT), files=files, timeout=180)
        if not r.ok:
            TG_LAST_ERR = "%s: %s" % (r.status_code, r.text[:200])
            print("  Telegram xətası:", r.status_code, r.text[:200])
        return r.ok
    except Exception as e:
        TG_LAST_ERR = "unknown: " + type(e).__name__
        print("  Telegram xətası:", TG_LAST_ERR)
        return False


def share_src_rows(id_):
    """Paylaşım: hər ikisində / Instagram / Telegram, hər biri mənbəli və mənbəsiz."""
    return [[{"text": "✅ Hər ikisində", "callback_data": "both:" + id_},
             {"text": "📎 Mənbə ilə hər ikisində", "callback_data": "bothsrc:" + id_}],
            [{"text": "📷 Yalnız Instagram", "callback_data": "ig:" + id_},
             {"text": "📷📎 Instagram mənbə ilə", "callback_data": "igsrc:" + id_}],
            [{"text": "📣 Yalnız Telegram", "callback_data": "tg:" + id_},
             {"text": "📣📎 Telegram mənbə ilə", "callback_data": "tgsrc:" + id_}],
            [{"text": "❌ Ləğv et", "callback_data": "del:" + id_}]]


def share_rows(id_, kind="post"):
    """Paylaşım düymələri: hər ikisində / yalnız Instagram / yalnız Telegram / ləğv et."""
    if kind == "story":
        return [[{"text": "📷 Instagram-da paylaş", "callback_data": "ig:" + id_}],
                [{"text": "❌ Ləğv et", "callback_data": "del:" + id_}]]
    if kind == "post":
        return share_src_rows(id_)
    return [[{"text": "✅ Hər ikisində", "callback_data": "both:" + id_}],
            [{"text": "📷 Yalnız Instagram", "callback_data": "ig:" + id_},
             {"text": "📣 Yalnız Telegram", "callback_data": "tg:" + id_}],
            [{"text": "❌ Ləğv et", "callback_data": "del:" + id_}]]


def buttons(ok_text, ok_data, id_):
    kind = "story" if ok_data == "story" else "post"
    return json.dumps({"inline_keyboard": share_rows(id_, kind)})


def notify(text):
    tg_post("sendMessage", {"text": text[:4000], "disable_web_page_preview": "true"})


# ---------------- Köməkçilər ----------------
def run_ffmpeg(args):
    r = subprocess.run(["ffmpeg", "-y", "-loglevel", "error"] + args, capture_output=True, text=True, timeout=600)
    return r.returncode == 0


def extract_frame(video, out, second=1):
    return run_ffmpeg(["-ss", str(second), "-i", str(video), "-frames:v", "1", "-q:v", "2", str(out)]) \
        and Path(out).exists()


def viewer_credit_strip(source_note):
    from PIL import Image, ImageDraw
    from make_post import font, clean_text
    layer = Image.new("RGBA", (1080, 96), (4, 12, 30, 225))
    d = ImageDraw.Draw(layer)
    d.text((64, 29), clean_text(source_note), font=font(29, "semibold"), fill=(255, 255, 255, 255))
    return layer


def transcode_carousel(src, out, start=0.0, source_note="", no_brand=False):
    """4:5, keep every source edge; retain optional audio and source note."""
    from PIL import Image, ImageStat
    import io
    base = blurred_video_filter(1080, 1350)
    rect = intact_media_rect(video_size(src) or (16,9), (1080,1350))
    with tempfile.TemporaryDirectory(prefix="design-carousel-") as tmp:
        overlay = Path(tmp) / "overlay.png"
        layer = Image.new("RGBA",(1080,1350))
        sample = subprocess.run(["ffmpeg","-loglevel","error","-ss",str(start),"-i",str(src),
                                 "-vf",base,"-frames:v","1","-f","image2pipe","-vcodec","png","-"],
                                capture_output=True,timeout=60)
        if not no_brand and sample.returncode==0 and sample.stdout:
            with Image.open(io.BytesIO(sample.stdout)) as im:
                frame=im.convert("RGB")
            f=font(31,"semibold")
            pos=watermark_geometry(frame,rect,f,[(0,1220,1080,1350)] if source_note else [])
            if pos:
                layers=watermark_layers(handle(BRAND["mode"]),f,(pos[2]-pos[0],pos[3]-pos[1]))
                bright=ImageStat.Stat(frame.crop(pos).convert("L")).mean[0]>155
                layer.alpha_composite(layers[int(bright)],pos[:2])
        if source_note:
            credit=viewer_credit_strip(source_note)
            layer.alpha_composite(credit,(0,1350-credit.height-30))
        layer.save(overlay)
        flt="[0:v]"+base+"[v];[v][1:v]overlay=0:0:format=auto,format=yuv420p[o]"
        return run_ffmpeg(["-ss",str(start),"-i",str(src),"-i",str(overlay),"-t","58",
                           "-filter_complex_threads","1","-filter_complex",flt,"-map","[o]","-map","0:a?",
                           "-r","30","-c:v","libx264","-preset","veryfast","-crf","23",
                           "-c:a","aac","-b:a","128k","-movflags","+faststart",str(out)])


def photo_45(src, out, source_note="", no_brand=False):
    """Karusel: 4:5, no crop or blurred copy."""
    image,rect=blurred_photo(load_photo(src),(1080,1350))
    if not no_brand:watermark(image,rect,BRAND["mode"],font,[(0,1220,1080,1350)] if source_note else [])
    if source_note:
        layer=viewer_credit_strip(source_note)
        image.paste(layer,(0,1350-layer.height-30),layer)
    image.save(out,quality=92)
    return True


def montage(items, out, photo_secs=4, video_secs=None):
    """Keep every source edge in montages; only background is blurred."""
    W,H=1080,1920
    folder=Path(out).parent
    segs=[]
    for i,(path,typ) in enumerate(items):
        seg=folder/("seg%d.mp4"%i)
        if typ=="photo":
            # Apply EXIF orientation exactly once before FFmpeg.
            photo=load_photo(path)
            photo,_=blurred_photo(photo,(W,H))
            normalized=folder/("design_segment%d.png"%i)
            photo.save(normalized)
            pre=["-loop","1","-t",str(photo_secs),"-i",str(normalized)]
        else:
            size=video_size(path)
            normalized=None
            pre=(["-t",str(video_secs)] if video_secs else [])+["-i",str(path)]
        flt=blurred_video_filter(W,H,24)
        try:
            if run_ffmpeg(pre+["-filter_threads","1","-vf",flt,"-an","-c:v","libx264","-preset","veryfast",
                                "-crf","23","-r","24",str(seg)]):
                segs.append(seg)
        finally:
            if normalized:normalized.unlink(missing_ok=True)
    if not segs:return False
    lst=folder/"list.txt"
    lst.write_text("".join("file '%s'\n"%s.resolve() for s in segs),encoding="utf-8")
    return run_ffmpeg(["-f","concat","-safe","0","-i",str(lst),"-c","copy",str(out)])


BZ_CATS = {"ŞOU-BİZNES", "ƏYLƏNCƏ", "MƏDƏNİYYƏT", "HAVA", "YOL"}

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


def complete_input_headline(raw):
    """Use the supplied first headline/sentence intact; no character or word slicing."""
    first = next((line.strip() for line in (raw or "").splitlines() if line.strip()), "")
    first = re.sub(r"^[\W_]+", "", first).strip() or first
    # A period inside an initial (I. Əliyev) or common abbreviation is not a
    # sentence boundary. Preserve the rest of that sentence.
    for m in re.finditer(r"[.!?]+(?=\s+|$)", first):
        prefix = first[:m.start()]
        last = prefix.rsplit(" ", 1)[-1]
        if m.group() == "." and (len(last) == 1 or last.casefold() in ("prof", "dr", "akad", "məs", "və s", "s")):
            continue
        return first[:m.end()].rstrip(".!?").strip()
    return first.rstrip(".!?").strip()


def fill_from_text(e):
    """Özünüzün göndərdiyi mətndən başlıq, xülasə, caption, səsləndirmə mətni hazırlayır.
    AI cavab verməsə və ya xəbər kimi qəbul etməsə, mətnin özündən istifadə olunur."""
    from process_news import ask_gemini, is_official_news
    raw = e["raw_text"]
    item = {"source": "ReportBaku (öz məlumatımız)", "title": raw.split("\n")[0][:120], "link": ""}
    if e.get("manual_text_flow"):
        item["editorial_brand"]="BakuZoom" if e.get("account")=="bz" else "ReportBaku"
        if e.get("text_mode") in ("own", "ocr") and not e.get("viewer_source") and not e.get("trend_source"):
            item["manual_review"] = True
            raw = strip_news_credit(raw)
            if source_label(e):
                item["source"] = source_label(e)
    try:
        res = ask_gemini(item, raw, [])
    except Exception:
        res = None
    if item.get("manual_review"):
        # Reuse only a fresh result from this exact input, never a stale draft.
        e["_manual_ai_result"] = "ok" if res and not res.get("skip") else "unavailable"
        e["_manual_ai_error"] = item.get("manual_error", "initial_unavailable")
    if not res or res.get("skip"):
        if not item.get("manual_review") and re.search(r"[\u0400-\u04FF]|\b(the|and|is|are|was|were|that|with|from|have|has)\b", raw, re.IGNORECASE):
            raise RuntimeError("Mətn xarici dildədir və tərcümə alınmadı. Azərbaycanca yazın və ya yenidən göndərin.")
        e["headline"] = complete_input_headline(raw) or "Xəbər"
        e["summary"] = raw.strip()[:280]
        e["caption_text"] = raw.strip()[:6000]
        e["tg_caption"] = raw.strip()[:6000]
        e["voiceover"] = raw.strip()[:500]
        e["category"] = "CƏMİYYƏT"
        e["hashtags"] = []
        e["highlight"] = []
        e["sensitive"] = False
        return True
    e["headline"] = str(res.get("headline", "")).strip().rstrip(".") or complete_input_headline(raw) or "Xəbər"
    e["summary"] = str(res.get("summary", "")).strip()
    e["caption_text"] = str(res.get("caption", "")).strip()[:6000] or e["summary"]
    e["tg_caption"] = str(res.get("tg_caption", "")).strip()[:6000]
    e["voiceover"] = str(res.get("voiceover", "")).strip()[:1100]
    e["category"] = str(res.get("category", "CƏMİYYƏT")).strip().upper() or "CƏMİYYƏT"
    e["hashtags"] = [h for h in (res.get("hashtags") or []) if isinstance(h, str) and h.startswith("#")][:5]
    e["highlight"] = [w for w in (res.get("highlight") or []) if isinstance(w, str) and w in e["headline"]][:3]
    e["sensitive"] = bool(res.get("sensitive"))
    if item.get("manual_review"):
        from process_news import preserve_official_statement, obvious_foreign_text
        e["preserve_text"] = preserve_official_statement(raw) and not obvious_foreign_text(raw)
    else:
        e["preserve_text"] = is_official_news(res, raw)
    return bool(e["headline"] and e["summary"])


def download_media(e):
    """Telegram-dakı faylları (file_id ilə) bu işləmənin qovluğuna yükləyir."""
    folder = INCOMING / e["id"]
    folder.mkdir(parents=True, exist_ok=True)
    for n, m in enumerate(e.get("media", []), 1):
        if m.get("file") and Path(m["file"]).exists():
            continue
        r = requests.post("https://api.telegram.org/bot%s/getFile" % TG_TOKEN, data={"file_id": m["file_id"]}, timeout=60)
        info = r.json().get("result") if r.ok else None
        if not info:
            raise RuntimeError("Telegram faylı tapılmadı (fayl ölçüsü 20 MB-dan çox ola bilər)")
        data = requests.get("https://api.telegram.org/file/bot%s/%s" % (TG_TOKEN, info["file_path"]), timeout=180).content
        ext = os.path.splitext(info["file_path"])[1] or (".jpg" if m["type"] == "photo" else ".mp4")
        path = folder / ("%d%s" % (n, ext))
        path.write_bytes(data)
        m["file"] = str(path)



def render_media_path(m, src, warn=True):
    """Rendering copy only: keep Telegram source IDs/files intact for rebuilds."""
    from media_text import clean_video_edges, valid_crop
    if m.get("type") != "video" or not valid_crop(m.get("overlay_crop")):
        return str(src)
    try:
        return clean_video_edges(src, m["overlay_crop"])
    except Exception:
        if warn:
            notify("⚠️ Videonun kənar yazıları təmizlənmədi. Orijinal görüntü saxlanıldı; önizləməni yoxlayın.")
        return str(src)


def rendering_media(e):
    rendered=[]
    for m in e.get("media", []):
        item=dict(m)
        if item.get("file") and Path(item["file"]).is_file():
            item["file"]=render_media_path(item,item["file"])
        rendered.append(item)
    return rendered

def _pick_voice(seed):
    """Hər Reels üçün işləyən səslərdən biri (ID-yə görə sabit, müxtəlif səslər)."""
    import hashlib
    voices = _load_voices()
    return voices[int(hashlib.md5(seed.encode("utf-8")).hexdigest(), 16) % len(voices)]


def _manual_exact_fields(e, raw, fallback=True):
    """Rejected AI text must not leak into the preview; use only reviewed input.
    Keep the complete caption. The visual and narration use verbatim excerpts.
    No generated facts and no auto-publishing. Treat this draft conservatively.
    """
    raw = raw.strip()
    if not raw:
        raise RuntimeError("Xəbər mətni boşdur. Öz mətninizi göndərin.")
    headline = complete_input_headline(raw) or "Xəbər"
    def excerpt(text, limit):
        text = " ".join(text.split())
        if len(text) <= limit:
            return text
        cut = text[:limit]
        ends = list(re.finditer(r"[.!?](?=\s|$)", cut))
        if ends and ends[-1].end() >= 30:
            return cut[:ends[-1].end()]
        return cut.rsplit(" ", 1)[0].rstrip(".,;:") + "…"
    # Use the original paragraph text, never the rejected AI summary/voiceover.
    body = raw.partition("\n")[2].strip() or raw
    e.update(headline=headline, summary=excerpt(body, 280),
             voiceover=excerpt(raw, 500), hook=headline,
             highlight=[], hashtags=[], mood="neytral", sensitive=(True if fallback else bool(e.get("sensitive") or re.search(r"\b(?:ölüm|ölüb|həlak|qəza|yaralan\w*|cinayət|ittiham|şübhəli|məhkəmə|zorakılıq|yanğın)\b", raw, re.I))),
             manual_exact_fallback=fallback)
    return raw


def reel_story_preview(reel, pending, photo=None, video=None, credit="", highlight=None):
    """Prepare/deliver the independent, manual-approval Story before the large Reel upload."""
    rid = reel["id"]
    sid = rid + "-st"
    story = next((p for p in pending if p.get("id") == sid), None)
    if story and (story.get("status") != "pending" or story.get("story_preview_sent")):
        return True
    story_img = POSTS_DIR / (sid + ".jpg")
    if not story:
        # Copy only publication metadata; never make the Story a video post.
        story = {k:v for k,v in reel.items() if k not in (
            "video", "cover", "media_fids", "src_video_file_id", "voiceover",
            "mood", "original_audio", "rebuild_mode", "rebuild_target",
            "story_retry_requested", "story_preview_sent", "story_preview_error",
            "tg_link", "instagram_id", "permalink", "published_at", "published_via",
            "with_source", "msg", "status", "kind", "id")}
        story.update(id=sid, kind="story", status="pending",
                     image=str(story_img).replace("\\", "/"),
                     story_preview_sent=False)
    try:
        if not story_img.is_file() or story_img.stat().st_size == 0:
            POSTS_DIR.mkdir(parents=True, exist_ok=True)
            set_brand(reel.get("account", ""))
            try:
                make_story_image(photo, reel["category"], reel["headline"], str(story_img),
                                 highlight=highlight or [], source_note=credit,
                                 summary=reel["summary"], no_brand=bool(reel.get("president_brandless")),
                                 no_watermark=bool(reel.get("no_watermark")))
                if not story_img.is_file() or not story_img.stat().st_size:
                    raise RuntimeError("Story faylı yaranmadı")
            except Exception as ex:
                print("  Story renderer:", type(ex).__name__, str(ex)[:120])
                story_img.unlink(missing_ok=True)
                # A rendered Reel frame already has the approved visual and branding.
                if not video or not Path(video).is_file():
                    raise
                if not run_ffmpeg(["-ss", "0", "-i", str(video), "-frames:v", "1",
                                    "-vf", contain_filter(1080,1920),
                                    "-q:v", "2", str(story_img)]):
                    raise RuntimeError("Story üçün video kadrı alınmadı")
                if not story_img.is_file() or not story_img.stat().st_size:
                    raise RuntimeError("Story üçün video kadrı boşdur")
        if not any(p.get("id") == sid for p in pending):
            pending.append(story)
        brand = "BakuZoom" if reel.get("account") == "bz" else "ReportBaku"
        data = {"caption": "🏷 "+brand+"\n📲 STORY (reels-in foto versiyası)\n\n"+reel["headline"][:200],
                "reply_markup": buttons("📲 Story paylaş", "story", sid)}
        with story_img.open("rb") as sf:
            sent = tg_post("sendPhoto", data, files={"photo":sf})
        # Only retry via document after an explicit media rejection. An ambiguous
        # network failure might already have delivered the photo: do not duplicate.
        if not sent and TG_LAST_ERR.startswith(("400:", "413:", "415:", "422:")):
            with story_img.open("rb") as sf:
                sent = tg_post("sendDocument", data, files={"document":sf})
        story["story_preview_sent"] = bool(sent)
        if sent:
            story.pop("story_preview_error", None)
            print("  Reels Story önizləməsi göndərildi:", sid)
            return True
        story["story_preview_error"] = TG_LAST_ERR[:200] or "Telegram göndərişi alınmadı"
        print("  Reels Story göndərilmədi:", story["story_preview_error"])
    except Exception as ex:
        print("  Reels Story hazırlanmadı:", type(ex).__name__, str(ex)[:120])
        if any(p.get("id") == sid for p in pending):
            story["story_preview_error"] = type(ex).__name__
    # The Reel must still be delivered. Explicit recovery via its button.
    return False


def build_for(e, pending):
    set_brand(e.get("account", ""))
    if e.get("growth"):
        from growth_payload import enabled
        if not enabled():
            e["status"] = "cancelled"
            return
        from growth_render import build
        import sys
        build(e,pending,sys.modules[__name__])
        return
    _bzc = bz_category(str(e.get("category", "")).upper(), e.get("headline", "") + " " + e.get("summary", ""))
    if _bzc:
        e["category"] = _bzc
    if e.get("custom"):
        store_source(e, e.get("raw_text", ""))
    e.pop("_manual_ai_result", None)
    e.pop("_manual_ai_error", None)
    download_media(e)
    standard_manual = bool(e.get("custom") and e.get("manual_text_flow")
                           and e.get("text_mode") in ("own", "ocr")
                           and not (e.get("viewer_source") or e.get("trend_source")))
    if e.get("custom") and not e.get("summary"):
        if not fill_from_text(e):
            if standard_manual:
                # The full-body editor can recover a partial JSON response.
                e["_manual_ai_result"] = "partial"
            else:
                raise RuntimeError("Mətndən xəbər hazırlanmadı (AI xülasə yaza bilmədi)")
        if e.get("force_category"):
            e["category"] = e["force_category"]

    render_media = rendering_media(e)
    photos = [m["file"] for m in render_media if m["type"] == "photo" and Path(m["file"]).exists()]
    videos = [m["file"] for m in render_media if m["type"] == "video" and Path(m["file"]).exists()]
    if e.get("media") and not (photos or videos):
        raise RuntimeError("Göndərdiyiniz media yüklənmədi, yenidən göndərin")
    photo = photos[0] if photos else None
    if e.get("combine") and len(photos) >= 2:
        try:
            photo = make_collage(photos[:5], str(POSTS_DIR / (e["id"] + "-combo.jpg")))
        except Exception as ex:
            print("  Birləşdirmə alınmadı:", str(ex)[:100])
    video = videos[0] if videos else None
    if video and not photo:
        frame = INCOMING / e["id"] / "frame.jpg"
        photo = str(frame) if extract_frame(video, frame) else None

    base = e["id"]
    POSTS_DIR.mkdir(exist_ok=True)
    VIDEOS_DIR.mkdir(exist_ok=True)
    if e.get("custom") and not e.get("trend_source") and not e.get("viewer_source"):
        store_source(e, e.get("raw_text", ""))
        e["custom_source"] = e.get("source_note", "")
    from trend_cards import credit
    viewer_credit = credit(e)
    if e.get("viewer_source") and viewer_credit:
        e["source_note"] = e["custom_source"] = viewer_credit
        # Credit is stored only in the metadata/visual footer, not in TTS.
        for field in ("headline", "summary", "hook", "voiceover", "caption_text", "tg_caption"):
            if e.get(field):
                e[field] = strip_viewer_label(e[field])
    if standard_manual:
        from process_news import (rewrite_full, RewriteError, rewrite_rejection,
                                  preserve_official_statement, obvious_foreign_text)
        raw = strip_news_credit(e.get("raw_text", ""))
        if not raw.strip():
            raise RewriteError("Xəbər mətni boşdur.", "empty")
        # Versioned cache: old unedited fallback and old preserve flags are not trusted.
        key = hashlib.sha256(("editorial-37\n" + str(e.get("account")) + "\n" + raw).encode()).hexdigest()
        protected = preserve_official_statement(raw) and not obvious_foreign_text(raw)
        e["preserve_text"] = protected
        if protected:
            full = _manual_exact_fields(e, raw, fallback=False)
        elif e.get("manual_edit_key") == key and e.get("caption_text") and not e.get("manual_exact_fallback"):
            full = e["caption_text"]
        else:
            fresh = e.get("_manual_ai_result")
            first = strip_news_credit(e.get("caption_text", ""))
            reason = rewrite_rejection(raw, first)
            if fresh == "ok" and not reason:
                full = first
                # Never publish an untranslated heading, summary or narration.
                if any(obvious_foreign_text(e.get(k, "")) for k in ("headline", "summary", "voiceover")):
                    _manual_exact_fields(e, full, fallback=False)
            elif fresh == "unavailable":
                raise RewriteError("AI redaktəsi alınmadı.", e.get("_manual_ai_error", "initial_unavailable"))
            else:
                # Rejected first output: regenerate body once, with the existing factual gates.
                full = rewrite_full(raw, strict=True, style="bakuzoom") if e.get("account") == "bz" else rewrite_full(raw, strict=True)
                full = strip_news_credit(full)
                # Do not reuse possibly inaccurate metadata from the rejected AI response.
                _manual_exact_fields(e, full, fallback=False)
            for field in ("headline", "summary", "hook", "voiceover"):
                if e.get(field):
                    e[field] = strip_news_credit(e[field])
            if not e.get("headline") or not e.get("summary"):
                _manual_exact_fields(e, full, fallback=False)
        e["caption_text"] = e["tg_caption"] = full
        e["manual_edit_key"] = key
        e.pop("manual_exact_fallback", None)
        e.pop("manual_ai_reason", None)
        e.pop("editorial_retry_reason", None)
    elif e.get("custom") and not e.get("trend_source"):
        from process_news import rewrite_full, is_official_news, RewriteError, rewrite_rejection
        raw = e.get("raw_text", "").strip()
        e["preserve_text"] = bool(e.get("preserve_text") or is_official_news(e, raw))
        if e.get("viewer_source"):
            raw = strip_viewer_label(raw)
        if e["preserve_text"]:
            full = raw
            e["caption_text"] = e["tg_caption"] = full
        else:
            # Keep all input facts in the rewrite, then remove a repeated standalone title.
            first, sep, tail = raw.partition("\n")
            raw = strip_news_credit(raw)
            # A single short, confirmed headline has no extra facts to rewrite.
            short_manual = (e.get("manual_text_flow") and e.get("text_mode") in ("own", "ocr")
                            and 8 <= len(raw) <= 140 and len(raw.splitlines()) == 1
                            and len(re.split(r"(?<=[.!?])\s+", raw)) == 1)
            manual = e.get("manual_text_flow") and e.get("text_mode") in ("own", "ocr") and not e.get("viewer_source")
            edit_key = hashlib.sha256((str(e.get("account")) + "\n" + raw).encode()).hexdigest() if manual else ""
            cached = bool(edit_key and e.get("manual_edit_key") == edit_key and e.get("caption_text"))
            try:
                if cached:
                    full = e["caption_text"]
                    print("  Manual AI: reuse previous text for same draft/audio choice.")
                elif short_manual:
                    full = _manual_exact_fields(e, raw, fallback=False)
                else:
                    candidate = strip_news_credit(e.get("caption_text", ""))
                    fresh = e.get("_manual_ai_result")
                    reason = rewrite_rejection(raw, candidate) if fresh == "ok" else ""
                    if fresh == "ok" and not reason:
                        full = candidate
                        print("  Manual AI: first validated caption reused.")
                    elif fresh == "unavailable":
                        raise RewriteError("Initial AI unavailable", e.get("_manual_ai_error", "initial_unavailable"))
                    else:
                        if fresh == "ok":
                            print("  Manual AI: first caption rejected:", reason)
                        full = rewrite_full(raw, strict=True, style="bakuzoom") if e.get("manual_text_flow") and e.get("account")=="bz" else rewrite_full(raw, strict=True)
                full = strip_news_credit(full)
                if not short_manual:
                    full = remove_heading(full, e.get("headline"), first if sep and tail.startswith("\n") else "") or full
                if not cached:
                    e.pop("manual_exact_fallback", None)
                    e.pop("manual_ai_reason", None)
            except RewriteError as ex:
                # Explicitly reviewed manual text only. No generated facts are used.
                if not (e.get("manual_text_flow") and e.get("text_mode") in ("own", "ocr") and raw):
                    raise
                reason = getattr(ex, "reason", "unknown")
                full = _manual_exact_fields(e, raw)
                e["manual_ai_reason"] = reason
                print("  Manual AI fallback:", reason)
                # One status on the preview, not a second interrupting Telegram message.
            finally:
                e.pop("_manual_ai_result", None)
            if not full:
                raise RuntimeError("Redaktə olunmuş mətn boşdur. Xəbəri yenidən göndərin.")
            e["caption_text"] = e["tg_caption"] = full
            if edit_key:
                e["manual_edit_key"] = edit_key
            for field in ("headline", "summary", "hook", "voiceover"):
                if e.get(field): e[field] = strip_news_credit(e[field])
    e.pop("_manual_ai_result", None)
    e.pop("_manual_ai_error", None)
    e["generated_source_line"] = citation_line(e)
    no_brand=president_entry(e)
    no_watermark=official_entry(e)
    caption = build_caption(e)
    variant = VARIANTS[len(pending) % 2]
    entry_common = {"created": datetime.now(timezone.utc).isoformat(), "status": "pending",
                        "category": e["category"], "headline": e["headline"], "summary": e["summary"], "president_brandless": no_brand, "no_watermark": no_watermark,
                        "source_note": e.get("source_note", ""), "link": e.get("link", ""),
                        "sensitive": e["sensitive"], "caption": caption, "tg_caption": e.get("tg_caption", ""), "custom_source": e.get("custom_source", ""), "show_source": bool(e.get("show_source")), "preserve_text": bool(e.get("preserve_text")), "generated_source_line": e.get("generated_source_line", ""), "account": e.get("account", ""),  "viewer_source": bool(e.get("viewer_source")), **({"trend_source": True, "trend_links": e.get("trend_links", []), **({"trend_expanded": True} if e.get("trend_expanded") else {})} if e.get("trend_source") else {}), "src_name": (e.get("source_note") or e.get("custom_source") or "").replace("Mənbə:", "").strip()}
    warn = "⚠️ HƏSSAS MÖVZU: paylaşmazdan əvvəl yoxlayın\n\n" if e["sensitive"] else ""
    if e.get("manual_exact_fallback"):
        reason = e.get("manual_ai_reason", "")
        details = {"http_429": "AI sorğu limiti", "http_401": "AI giriş xətası", "http_403": "AI giriş xətası",
                   "connection": "AI bağlantısı", "initial_unavailable": "İlk AI cavabı alınmadı",
                   "unchanged": "AI mətni dəyişmədi", "shortened": "AI mətni qısaltdı",
                   "numbers": "AI rəqəmləri dəyişdi", "quotes": "AI sitatı dəyişdi"}
        why = details.get(reason, "AI redaktəsi yoxlamadan keçmədi")
        warn += "⚠️ " + why + ". Təsdiqlədiyiniz mətn istifadə olundu. Yayımdan əvvəl yoxlayın.\n\n"
    if e.get("manual_text_flow"):
        warn += ("📎 Mənbə aşkarlandı: " + source_label(e) if source_label(e) else "📎 Mənbə aşkar edilmədi") + "\n\n"
        warn=("🏷 BakuZoom\n" if e.get("account")=="bz" else "🏷 ReportBaku\n")+warn
    if e.get("want_post", True):
        # --- 1) şəkil postu (və ya karusel: birinci slayd + sizin bütün şəkil/videolarınız) ---
        img_path = POSTS_DIR / (base + "-p.jpg")
        make_post(photo, e["category"], e["headline"], e["summary"], str(img_path), variant=variant,
                  highlight=e.get("highlight", []), source_note=viewer_credit, no_brand=no_brand, no_watermark=no_watermark)
        extra_photos = [] if e.get("combine") else (photos[1:] if photos else [])
        items = [{"type": "image", "path": str(img_path).replace("\\", "/")}]
        for n, ph in enumerate(extra_photos, 2):
            pth = POSTS_DIR / ("%s-c%d.jpg" % (base, n))
            if photo_45(ph, pth, source_note=viewer_credit, no_brand=no_watermark):
                items.append({"type": "image", "path": str(pth).replace("\\", "/")})
        import math
        from build_video import probe_duration
        for n, vd in enumerate([] if e.get("combine") else videos, 1):
            dur = probe_duration(vd) or 58.0
            for k in range(max(1, math.ceil(dur / 58.0))):
                name = "%s-k%d_%d.mp4" % (base, n, k + 1)
                if transcode_carousel(vd, VIDEOS_DIR / name, start=k * 58.0, source_note=viewer_credit, no_brand=no_watermark):
                    items.append({"type": "video", "file": name})
        items = items[:10]
        if len(items) > 1:
            kid = base + "-k"
            pending.append(dict(entry_common, id=kid, kind="carousel", items=items))
            with open(img_path, "rb") as f:
                tg_post("sendPhoto", {"caption": (warn + "📚 KARUSEL (%d slayd: 1-ci slayd bu, qalanları sizin media)\n\n%s" % (len(items), e["headline"]))[:900],
                                      "reply_markup": buttons("✅ Karusel paylaş", "pub", kid)}, files={"photo": f})
        else:
            pid = base + "-p"
            pending.append(dict(entry_common, id=pid, kind="post", image=str(img_path).replace("\\", "/")))
            with open(img_path, "rb") as f:
                tg_post("sendPhoto", {"caption": (warn + "🖼 FOTO POST\n\n" + e["headline"])[:900],
                                      "reply_markup": buttons("✅ Paylaş", "pub", pid)}, files={"photo": f})
        notify(("🏷 BakuZoom\n" if e.get("account")=="bz" else "🏷 ReportBaku\n") + "📝 Instagram-da görünəcək mətn:\n\n" + caption if e.get("manual_text_flow") else "📝 Instagram-da görünəcək mətn:\n\n" + caption)

    if e.get("want_reel", True):
        # --- 2) Reels ---
        if e["sensitive"] and not (photos or video):
            notify("ℹ️ Həssas mövzu və media yoxdur: bu xəbər üçün Reels hazırlanmadı.")
        else:
            rid = base + "-r"
            out = VIDEOS_DIR / (rid + ".mp4")
            inset = None
            ordered = [(m["file"], m["type"]) for m in render_media if m.get("file") and Path(m["file"]).exists()]
            mont = INCOMING / e["id"] / "montage.mp4"
            if e.get("original_audio") and video:
                inset = {"path": video, "kind": "video", "credit": "", "keyword": "xəbərin videosu"}
            elif len(ordered) >= 2 and montage(ordered, mont):
                inset = {"path": str(mont), "kind": "video", "credit": "", "keyword": "xəbərin mediası (ardıcıl)"}
            elif video:
                inset = {"path": video, "kind": "video", "credit": "", "keyword": "xəbərin videosu"}
            elif photos:
                inset = {"path": photos[0], "kind": "photo", "credit": "", "keyword": "xəbərin şəkli"}
            ua_path = None
            if e.get("user_audio_fid"):
                try:
                    uinfo = requests.post("https://api.telegram.org/bot%s/getFile" % TG_TOKEN,
                                          data={"file_id": e["user_audio_fid"]}, timeout=60).json().get("result")
                    ua_path = str(INCOMING / e["id"] / "user_audio.ogg")
                    (INCOMING / e["id"]).mkdir(parents=True, exist_ok=True)
                    open(ua_path, "wb").write(requests.get("https://api.telegram.org/file/bot%s/%s" % (TG_TOKEN, uinfo["file_path"]), timeout=180).content)
                except Exception as ex:
                    print("  Səs faylı yüklənmədi:", str(ex)[:100])
                    ua_path = None
            bm = e.get("build_mode")
            vo_use = e.get("voiceover", "")
            amode = None
            if video and bm in ("intro_orig", "mix") and not e.get("original_audio"):
                amode = bm
                if bm == "intro_orig":
                    sents = re.split(r"(?<=[.!?])\s+", vo_use.strip())
                    vo_use = " ".join(sents[:2])
            import build_video as _BV
            _BV.TTS_PURPOSE = "reel"
            res = make_video(e["category"], e["headline"] if os.getenv("SMART_REELS_PRO","").lower()=="true" else (e.get("hook") or e["headline"]), e["summary"], viewer_credit, str(out), mood=e.get("mood", "neytral"), voice=_pick_voice(e["id"]),
                             highlight=e.get("highlight", []), voiceover=vo_use, inset=inset,
                             audio_from=(ua_path or (video if (e.get("original_audio") and video) else None)), audio_mode=(None if e.get("silent_video") else amode), silent=bool(e.get("silent_video")), sensitive=bool(e.get("sensitive")),
                             holiday_text=e.get("caption_text", ""), no_brand=no_brand, no_watermark=no_watermark)
            if not res:
                import build_video as _BV2
                if "429" in (_BV2.TTS_LAST_ERROR or "") and not e.get("silent_video") and not ua_path and not e.get("original_audio"):
                    e["status"] = "awaiting_media"
                    if e.get("manual_text_flow"):
                        e["await_tts_choice"] = True
                    kb = {"inline_keyboard": [
                        [{"text": "🔊 Orijinal səslə paylaş", "callback_data": "achoice_orig:" + e["id"]}],
                        [{"text": "🔇 Səssiz paylaş", "callback_data": "achoice_silent:" + e["id"]}],
                        [{"text": "🎙 Öz səsimi əlavə edim", "callback_data": "achoice_user:" + e["id"]}],
                        [{"text": "❌ Ləğv et", "callback_data": "del:" + e["id"]}]]}
                    tg_post("sendMessage", {"text": "⚠️ Səs limiti bitib, diktor səsi yoxdur.\nNecə paylaşaq?\n\n%s" % e["headline"][:200],
                                            "reply_markup": json.dumps(kb)})
                else:
                    notify("⚠️ Reels hazırlanmadı: %s" % ((_BV2.TTS_LAST_ERROR or "səs xətası")[:200]))
            else:
                reel = dict(entry_common, id=rid, kind="reel", video=out.name, voiceover=e.get("voiceover", ""), mood=e.get("mood", "neytral"))
                reel["media_fids"] = [{"file_id": m["file_id"], "type": m["type"], **({"overlay_crop": m["overlay_crop"]} if m.get("overlay_crop") else {})} for m in e.get("media", []) if m.get("file_id")]
                cover = VIDEOS_DIR / (rid + ".jpg")
                if photo:
                    try:
                        make_cover_image(photo, e["category"], e["headline"], str(cover), highlight=e.get("highlight", []), source_note=viewer_credit, no_brand=no_brand, no_watermark=no_watermark)
                        reel["cover"] = cover.name
                    except Exception as ex:
                        print("  Örtük şəkli hazırlanmadı:", str(ex)[:100])
                if not reel.get("cover") and extract_frame(out, cover, 0):
                    reel["cover"] = cover.name
                vid_fid = next((m.get("file_id") for m in e.get("media", []) if m.get("type") == "video" and m.get("file_id")), None)
                if vid_fid and not e.get("original_audio"):
                    reel["src_video_file_id"] = vid_fid
                pending.append(reel)
                story_ok = reel_story_preview(reel, pending, photo=photo, video=out,
                                               credit=viewer_credit, highlight=e.get("highlight", []))
                rows = [[{"text": "🔁 Başqa səslə", "callback_data": "voice:" + rid}]] + share_rows(rid, "post")
                if reel.get("src_video_file_id"):
                    rows = [[{"text": "🔉 Zəif orijinal + diktor", "callback_data": "reelm:%s" % rid}],
                            [{"text": "🎬 Diktor girişi + orijinal", "callback_data": "reeli:%s" % rid}],
                            [{"text": "🔊 Orijinal səs · hər ikisində", "callback_data": "reelo:%s:both" % rid}],
                            [{"text": "🔊 Orijinal · Instagram", "callback_data": "reelo:%s:ig" % rid},
                             {"text": "🔊 Orijinal · Telegram", "callback_data": "reelo:%s:tg" % rid}]] + rows
                _cap = (warn + "🎬 REELS ÖNİZLƏMƏ (%d san., səs: %s)\n\n%s" % (round(res["duration"]), res["model"], e["headline"]))[:900]
                preview_rows = share_src_rows(rid)
                if not story_ok:
                    preview_rows.insert(0, [{"text": "📲 Story-ni yenidən hazırla", "callback_data": "storyretry:" + rid}])
                    _cap = ("⚠️ Story önizləməsi alınmadı. Aşağıdakı Story düyməsi ilə ayrıca yenidən yoxlayın.\n\n" + _cap)[:900]
                _kb = json.dumps({"inline_keyboard": preview_rows})
                with open(out, "rb") as f:
                    _ok = tg_post("sendVideo", {"caption": _cap, "supports_streaming": "true", "width": VW, "height": VH,
                                                "reply_markup": _kb}, files={"video": f})
                if not _ok:
                    with open(out, "rb") as f:
                        _ok = tg_post("sendDocument", {"caption": _cap, "reply_markup": _kb}, files={"document": f})
                if not _ok:
                    notify("⚠️ Reels önizləməsi göndərilmədi (video Telegram-a yüklənmədi). Səbəb: %s" % TG_LAST_ERR[:200])
                if (e.get("trend_expanded") or e.get("manual_text_flow")) and not e.get("want_post", True):
                    notify(("🏷 "+("BakuZoom" if e.get("account")=="bz" else "ReportBaku")+"\n" if e.get("manual_text_flow") else "")+"📝 Instagram-da görünəcək geniş mətn (Reels):\n\n" + caption)
    if e.get("want_post", True):
        # --- 3) Story (9:16 şəkil: media tam ekran + başlıq) ---
        sid = base + "-s"
        story_img = POSTS_DIR / (sid + ".jpg")
        try:
            make_story_image(photo, e["category"], e["headline"], str(story_img), highlight=e.get("highlight", []), source_note=viewer_credit, summary=e.get("summary", ""), no_brand=no_brand, no_watermark=no_watermark)
            pending.append(dict(entry_common, id=sid, kind="story", image=str(story_img).replace("\\", "/")))
            with open(story_img, "rb") as f:
                tg_post("sendPhoto", {"caption": (warn + "📲 STORY (24 saat)\n\n" + e["headline"])[:900],
                                      "reply_markup": buttons("📲 Story paylaş", "story", sid)}, files={"photo": f})
        except Exception as ex:
            print("  Story hazırlanmadı:", str(ex)[:100])
    if e.get("manual_text_flow") and e.get("status")=="awaiting_media":
        return
    e["status"] = "built"
    e.pop("manual_edit_key", None)
    e["raw_text"] = ""          # repo açıqdır: göndərdiyiniz xam mətn və fayl yolları saxlanılmır
    e["media"] = []


def rebuild_original(r, pending):
    """Reels-i videonun öz səsi ilə yenidən hazırlayır (media Telegram-dan yenidən yüklənir)."""
    set_brand(r.get("account", ""))
    folder = INCOMING / r["id"]
    folder.mkdir(parents=True, exist_ok=True)
    info = requests.post("https://api.telegram.org/bot%s/getFile" % TG_TOKEN,
                         data={"file_id": r["src_video_file_id"]}, timeout=60).json().get("result")
    if not info:
        raise RuntimeError("Video Telegram-dan alınmadı (20 MB-dan böyük ola bilər)")
    src = folder / "src.mp4"
    src.write_bytes(requests.get("https://api.telegram.org/file/bot%s/%s" % (TG_TOKEN, info["file_path"]), timeout=180).content)
    info_m = next((m for m in r.get("media_fids", []) if m.get("file_id")==r.get("src_video_file_id")), {})
    src = Path(render_media_path(info_m,src))
    out = VIDEOS_DIR / r["video"]
    res = make_video(r["category"], r["headline"], r["summary"], trend_credit(r), str(out), mood=r.get("mood", "neytral"), highlight=r.get("highlight", []),
                     voiceover="", inset={"path": str(src), "kind": "video", "credit": "", "keyword": "xəbərin videosu"},
                     audio_from=str(src), sensitive=bool(r.get("sensitive")), holiday_text=r.get("caption", ""), no_brand=president_entry(r), no_watermark=official_entry(r))
    if not res:
        raise RuntimeError("Orijinal səslə video hazırlanmadı")
    cover=VIDEOS_DIR/(r["id"]+".jpg")
    if extract_frame(out,cover,0):
        r["cover"]=cover.name
    r["status"] = "pending"
    r["original_audio"] = True
    r.pop("src_video_file_id", None)
    with open(out, "rb") as f:
        tg_post("sendVideo", {"caption": ("🔊 REELS (ORİJİNAL SƏS, %d san.)\n\n%s" % (round(res["duration"]), r["headline"]))[:900],
                              "supports_streaming": "true", "width": VW, "height": VH,
                              "reply_markup": buttons("🎬 Reels paylaş", "reel", r["id"])}, files={"video": f})


VOICES = _load_voices()


def rebuild_voice(r, pending):
    """Reels-i başqa diktor səsi ilə yenidən hazırlayır, yüklənmiş media eyni pəncərədə qalır."""
    set_brand(r.get("account", ""))
    import build_video as _BV
    _BV.TTS_PURPOSE = "başqa səs"
    voice = VOICES[int(r.get("voice_idx", 1)) % len(VOICES)]
    folder = INCOMING / r["id"]
    folder.mkdir(parents=True, exist_ok=True)
    ordered = []
    for n, m in enumerate(r.get("media_fids", []), 1):
        info = requests.post("https://api.telegram.org/bot%s/getFile" % TG_TOKEN,
                             data={"file_id": m["file_id"]}, timeout=60).json().get("result")
        if not info:
            continue
        data = requests.get("https://api.telegram.org/file/bot%s/%s" % (TG_TOKEN, info["file_path"]), timeout=180).content
        ext = os.path.splitext(info["file_path"])[1] or (".jpg" if m["type"] == "photo" else ".mp4")
        path = folder / ("%d%s" % (n, ext))
        path.write_bytes(data)
        ordered.append((render_media_path(m,path), m["type"]))
    inset = None
    if len(ordered) >= 2:
        mont = folder / "montage.mp4"
        if montage(ordered, mont):
            inset = {"path": str(mont), "kind": "video", "credit": "", "keyword": "xəbərin mediası (ardıcıl)"}
    if inset is None and ordered:
        path, typ = ordered[0]
        inset = {"path": path, "kind": "video" if typ == "video" else "photo", "credit": "", "keyword": "xəbərin mediası"}
    out = VIDEOS_DIR / r["video"]
    res = make_video(r["category"], r["headline"], r["summary"], trend_credit(r), str(out), mood=r.get("mood", "neytral"), highlight=r.get("highlight", []),
                     voiceover=r.get("voiceover", ""), inset=inset, voice=voice, sensitive=bool(r.get("sensitive")), holiday_text=r.get("caption", ""), no_brand=president_entry(r), no_watermark=official_entry(r))
    if not res:
        import build_video as BV
        raise RuntimeError("Başqa səslə video hazırlanmadı. Səbəb: " + (BV.TTS_LAST_ERROR or "məlum deyil")[:300])
    if official_entry(r):
        cover=VIDEOS_DIR/(r["id"]+".jpg")
        if extract_frame(out,cover,0):r["cover"]=cover.name
    r["status"] = "pending"
    with open(out, "rb") as f:
        tg_post("sendVideo", {"caption": ("🔁 REELS (SƏS: %s, %d san.)\n\n%s" % (voice, round(res["duration"]), r["headline"]))[:900],
                              "supports_streaming": "true", "width": VW, "height": VH,
                              "reply_markup": json.dumps({"inline_keyboard": [[{"text": "🔁 Başqa səslə", "callback_data": "voice:" + r["id"]}]] + share_rows(r["id"], "post")})},
                files={"video": f})


def rebuild_mode(r, pending):
    """Reels-i 'zəif orijinal + diktor' və ya 'diktor girişi + orijinal' rejimi ilə yenidən hazırlayır."""
    set_brand(r.get("account", ""))
    import build_video as _BV
    _BV.TTS_PURPOSE = "rejim"
    folder = INCOMING / r["id"]
    folder.mkdir(parents=True, exist_ok=True)
    fids = r.get("media_fids") or [{"file_id": r["src_video_file_id"], "type": "video"}]
    ordered = []
    for n, m in enumerate(fids, 1):
        info = requests.post("https://api.telegram.org/bot%s/getFile" % TG_TOKEN,
                             data={"file_id": m["file_id"]}, timeout=60).json().get("result")
        if not info:
            continue
        ext = os.path.splitext(info["file_path"])[1] or (".jpg" if m["type"] == "photo" else ".mp4")
        path = folder / ("%d%s" % (n, ext))
        path.write_bytes(requests.get("https://api.telegram.org/file/bot%s/%s" % (TG_TOKEN, info["file_path"]), timeout=180).content)
        ordered.append((render_media_path(m,path), m["type"]))
    if not ordered:
        raise RuntimeError("Video Telegram-dan alınmadı (20 MB-dan böyük ola bilər)")
    src = folder / "src.mp4"
    if len(ordered) >= 2:
        if not montage(ordered, src):
            raise RuntimeError("Videolar birləşdirilmədi")
    else:
        src = Path(ordered[0][0])
    out = VIDEOS_DIR / r["video"]
    vo = r.get("voiceover", "") or r.get("headline", "")
    mode = r.get("rebuild_mode")
    if mode == "intro_orig":
        sents = re.split(r"(?<=[.!?])\s+", vo.strip())
        vo = " ".join(sents[:2])          # diktor yalnız qısa giriş deyir
        audio_mode = "intro_orig"
        label = "🎬 DİKTOR GİRİŞİ + ORİJİNAL"
    else:
        audio_mode = "mix"
        label = "🔉 ZƏİF ORİJİNAL + DİKTOR"
    res = make_video(r["category"], r["headline"], r["summary"], trend_credit(r), str(out), mood=r.get("mood", "neytral"), highlight=r.get("highlight", []),
                     voiceover=vo, inset={"path": str(src), "kind": "video", "credit": "", "keyword": "xəbərin videosu"},
                     audio_mode=audio_mode, sensitive=bool(r.get("sensitive")), holiday_text=r.get("caption", ""), no_brand=president_entry(r), no_watermark=official_entry(r))
    if not res:
        raise RuntimeError("Rejim üzrə video hazırlanmadı")
    if official_entry(r):
        cover=VIDEOS_DIR/(r["id"]+".jpg")
        if extract_frame(out,cover,0):r["cover"]=cover.name
    r["status"] = "pending"
    with open(out, "rb") as fh:
        tg_post("sendVideo", {"caption": ("%s (%d san.)\n\n%s" % (label, round(res["duration"]), r["headline"]))[:900],
                              "supports_streaming": "true", "width": VW, "height": VH,
                              "reply_markup": json.dumps({"inline_keyboard": share_rows(r["id"], "post")})},
                files={"video": fh})


def sync_tts(pending):
    """Səs sorğu sayğacını pending.json-dakı meta-tts qeydinə yazır və 80%/100%-də Telegram-a xəbərdarlıq göndərir."""
    import build_video as BV
    meta = next((x for x in pending if x.get("kind") == "meta" and x.get("id") == "meta-tts"), None)
    if meta is None:
        meta = {"id": "meta-tts", "kind": "meta", "status": "ok", "created": datetime.now(timezone.utc).isoformat()}
        pending.append(meta)
    if BV.TTS_STATS.get("date") and meta.get("date") != BV.TTS_STATS["date"]:
        meta.update({"date": BV.TTS_STATS["date"], "warn80": False, "warn100": False})
    meta["count"] = BV.TTS_STATS.get("count", 0)
    meta["by"] = dict(BV.TTS_STATS.get("by", {}))
    meta["limit"] = BV.TTS_DAILY_LIMIT * len(BV.TTS_MODELS)
    pct = meta["count"] / max(1, BV.TTS_DAILY_LIMIT)
    by_txt = ", ".join("%s %d" % (k, v) for k, v in meta["by"].items()) or "yoxdur"
    if pct >= 0.8 and not meta.get("warn80") and pct < 1:
        meta["warn80"] = True
        notify("⚠️ Səs sorğu limitinin 80%%-i işlədilib (%d/%d). İstifadə: %s" % (meta["count"], meta["limit"], by_txt))
    if pct >= 1 and not meta.get("warn100"):
        meta["warn100"] = True
        notify("🛑 Gündəlik səs limiti doldu (%d/%d). Bundan sonra Reels səssiz hazırlanacaq. İstifadə: %s"
               % (meta["count"], meta["limit"], by_txt))


def read_media_draft(e):
    """OCR is explicitly chosen, then reviewed on the usual confirmation card."""
    from media_text import recognize, MediaTextError
    from poll_approvals import send_touch_messages
    problem=None
    try:
        download_media(e)
        for m in e.get("media", []):
            m.pop("overlay_crop",None)
            m.pop("overlay_status",None)
        raw=recognize(e.get("media",[]))
        e["raw_text"]=raw
        e.pop("manual_edit_key", None)
        store_source(e, raw)
        e["headline"]=complete_input_headline(raw) or "Xəbər"
        for field in ("summary","caption_text","tg_caption","voiceover","hook"):
            e[field]=""
        e["ocr_done"]=True
        e["text_mode"]="ocr"
        e.pop("await_manual_text",None)
        # OCR is untrusted text, not a factual verification.
        notify("📖 Yalnız paylaşımın orijinal yazısı oxundu; izləyici şərhləri xəbər mətni deyil. Seçilmiş kadrlar əsasında nəticəni yoxlayın.")
        statuses=[m.get("overlay_status","unknown") for m in e.get("media",[]) if m.get("type")=="video"]
        if "edge" in statuses:
            notify("✂️ Təhlükəsiz görünən kənar yazı zolaqları önizləmədə kəsiləcək. Yazıların tamam silindiyini və kadrın qorunduğunu yoxlayın.")
        if any(x in ("unsafe","unknown") for x in statuses):
            notify("⚠️ Bəzi videolarda yazılar kadrın ortasında, vacib görüntünün üstündə və ya qeyri-müəyyəndir. Onları silərkən orijinal görüntü itə bilər. Həmin video dəyişdirilməyəcək; yazısız orijinalı varsa göndərin.")
    except Exception as ex:
        e.pop("text_mode",None)
        e.pop("ocr_done",None)
        problem=str(ex)[:200] if isinstance(ex,MediaTextError) else "Media oxunmadı. Yenidən göndərin."
    e["status"]="awaiting_media"
    e["card_sent"]=False
    if problem:
        notify("⚠️ OCR alınmadı: "+problem+"\nÖz mətninizi seçə və ya başqa media göndərə bilərsiniz.")
    send_touch_messages({"entries":{e["id"]:e}})


def expand_dual(pending):
    """Two independent brand drafts; shared OCR text/fids, unique publication IDs."""
    changed=False
    for e in list(pending):
        if not (e.get("manual_text_flow") and e.get("dual_accounts") and e.get("kind")=="news" and e.get("status")=="building"):
            continue
        other=e["id"]+"-bz"
        if not any(x.get("id")==other for x in pending):
            clone=copy.deepcopy(e)
            clone.update(id=other,account="bz",dual_accounts=False)
            clone.pop("card_id",None)
            clone.pop("manual_card_ids",None)
            clone.pop("manual_card_key",None)
            clone.pop("manual_card_phase",None)
            clone.pop("manual_reel_choice",None)
            clone.pop("groups",None)
            # A separately rendered record gets its own temporary file paths.
            for m in clone.get("media",[]):m.pop("file",None)
            pending.append(clone)
        e["account"]="rb"
        e["dual_accounts"]=False
        changed=True
    return changed


def main():
    if not PENDING_FILE.exists():
        print("pending.json yoxdur.")
        return
    pending = cleanup(safe_load_pending(PENDING_FILE))
    from control_state import apply_render
    apply_render(pending)
    for e in [p for p in pending if p.get("manual_text_flow") and p.get("status")=="reading_media"]:
        read_media_draft(e)
        safe_save_pending(pending,PENDING_FILE)
    if expand_dual(pending):
        # Persist the split before processing either account (prevents repeat cloning).
        safe_save_pending(pending,PENDING_FILE)
    todo = [p for p in pending if p.get("kind") == "news" and p.get("status") == "building"]
    for r in [p for p in pending if p.get("kind") == "reel" and p.get("status") == "rebuild_mode"]:
        try:
            rebuild_mode(r, pending)
        except Exception as ex:
            r["status"] = "pending"
            notify("⚠️ Rejim üzrə hazırlanmadı: %s" % str(ex)[:200])
        safe_save_pending(pending, PENDING_FILE)
    for r in [p for p in pending if p.get("kind") == "reel" and p.get("status") == "rebuild_voice"]:
        print("Başqa səslə yenidən hazırlanır:", r["headline"])
        try:
            rebuild_voice(r, pending)
        except Exception as ex:
            r["status"] = "pending"
            print("  XƏTA:", str(ex)[:200])
            notify("⚠️ Başqa səslə hazırlanmadı: %s" % str(ex)[:200])
        safe_save_pending(pending, PENDING_FILE)
    for r in [p for p in pending if p.get("kind") == "reel" and p.get("status") == "rebuild_orig"]:
        print("Orijinal səslə yenidən hazırlanır:", r["headline"])
        try:
            rebuild_original(r, pending)
        except Exception as ex:
            r["status"] = "pending"
            print("  XƏTA:", str(ex)[:200])
            notify("⚠️ Orijinal səslə hazırlanmadı: %s" % str(ex)[:200])
        safe_save_pending(pending, PENDING_FILE)
    for r in [p for p in pending if p.get("kind") == "reel" and p.get("story_retry_requested")]:
        r.pop("story_retry_requested", None)
        try:
            set_brand(r.get("account", ""))
            sid = r["id"]+"-st"
            path = POSTS_DIR / (sid+".jpg")
            photo = None
            # If generation failed, recover the image from original Telegram media
            # where possible; otherwise use the normal branded text-only template.
            if not path.is_file() and r.get("media_fids"):
                source = {"id": r["id"]+"-story", "media": copy.deepcopy(r["media_fids"])}
                try:
                    download_media(source)
                    for m in rendering_media(source):
                        if m.get("type") == "photo" and Path(m.get("file","")).is_file():
                            photo = m["file"]
                            break
                        if m.get("type") == "video" and Path(m.get("file","")).is_file():
                            frame = INCOMING / source["id"] / "story-frame.jpg"
                            if extract_frame(m["file"], frame, 0):
                                photo = str(frame)
                                break
                except Exception as ex:
                    print("  Story mənbə mediası alınmadı:", type(ex).__name__)
            ok = reel_story_preview(r, pending, photo=photo,
                                    video=VIDEOS_DIR / r.get("video",""),
                                    credit=trend_credit(r))
            if not ok:
                notify("⚠️ Story hələ hazırlanmadı. Reels saxlanılıb; Story düyməsi ilə yenidən yoxlaya bilərsiniz.")
        except Exception as ex:
            print("  Story təkrar xətası:", type(ex).__name__, str(ex)[:120])
            notify("⚠️ Story təkrar hazırlana bilmədi. Reels dəyişdirilmədi.")
        safe_save_pending(pending, PENDING_FILE)
    if not todo:
        print("Hazırlanacaq xəbər yoxdur.")
        return
    for e in todo:
        print("Hazırlanır:", e["headline"])
        try:
            build_for(e, pending)
        except Exception as ex:
            from process_news import RewriteError
            if isinstance(ex, RewriteError) and e.get("manual_text_flow") and e.get("text_mode") in ("own", "ocr") and not (e.get("viewer_source") or e.get("trend_source")):
                # Preserve media/source/brand and make the same draft selectable again.
                e.update(status="awaiting_media", card_sent=False, headline=complete_input_headline(e.get("raw_text", "")) or "Xəbər")
                for field in ("summary", "caption_text", "tg_caption", "voiceover", "hook"):
                    e[field] = ""
                for field in ("manual_edit_key", "manual_exact_fallback", "manual_reel_choice", "_manual_ai_result", "_manual_ai_error", "preserve_text"):
                    e.pop(field, None)
                e["editorial_retry_reason"] = getattr(ex, "reason", "unknown")
                safe_save_pending(pending, PENDING_FILE)
                print("  Editorial retry:", e["editorial_retry_reason"])
                from poll_approvals import send_touch_messages
                send_touch_messages({"entries": {e["id"]: e}})
            else:
                e["status"] = "failed"
                print("  XƏTA:", str(ex)[:200])
                notify("⚠️ Xəbər hazırlanmadı: %s\n%s" % (e["headline"][:80], str(ex)[:200]))
        sync_tts(pending)
        safe_save_pending(pending, PENDING_FILE)
        time.sleep(2)


if __name__ == "__main__":
    main()
