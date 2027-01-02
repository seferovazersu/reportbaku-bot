"""
ReportBaku - 4-cü addım: Telegram düymələrinə baxır və təsdiqlənən postları Instagram-a paylaşır.

Hər işə düşəndə:
  1. Telegram-dan yeni düymə basılmalarını oxuyur (yalnız sizin hesabınızdan olanlar qəbul edilir).
  2. [Ləğv et]  -> post "cancelled" olur.
  3. [Paylaş]   -> şəkil Instagram-a yüklənir və paylaşılır, Telegram mesajı yenilənir.
Eyni postu ikinci dəfə paylaşmaq mümkün deyil (status pending.json-da saxlanılır).
"""

import json
import re
import os
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path

from state_sync import checkpoint, StateSyncError
from editorial_text import strip_news_credit, apply_citation, citation_line, source_label, store_source, clean_source_name
from media_text import manual_mode_rows, remember_card, matches_card
from news_bridge import (VIEWER_SOURCE, BridgeError, decode as decode_bridge,
                         from_expected_bot, transfer_media)

TG_TOKEN = os.environ.get("TELEGRAM_TOKEN", "")
TG_CHAT = os.environ.get("TELEGRAM_CHAT_ID", "")
ND_TOKEN = os.environ.get("NEWS_DESK_TOKEN", "")
ND_ENABLED = os.environ.get("NEWS_DESK_BRIDGE_ENABLED", "").lower() == "true"
IG_TOKEN = os.environ.get("INSTAGRAM_TOKEN", "")
IG_USER_ID = os.environ.get("INSTAGRAM_USER_ID", "")
IG_TOKEN_2 = os.environ.get("INSTAGRAM_TOKEN_2", "")          # BakuZoom hesabı
IG_USER_2 = os.environ.get("INSTAGRAM_USER_ID_2", "")
BAKUZOOM_CATS = {"ŞOU-BİZNES", "ƏYLƏNCƏ", "MƏDƏNİYYƏT", "HAVA", "YOL"}


def account_for(post):
    """Seçilmiş hesab (account) varsa o; yoxdursa kateqoriyaya görə: BakuZoom (əyləncə, hava, yol) və ya Reportbaku."""
    if post.get("account") == "bz" and IG_USER_2 and IG_TOKEN_2:
        return IG_TOKEN_2, IG_USER_2
    if post.get("account") == "rb":
        return IG_TOKEN, IG_USER_ID
    cat = str(post.get("category", "")).upper()
    if cat in BAKUZOOM_CATS and IG_USER_2 and IG_TOKEN_2:
        return IG_TOKEN_2, IG_USER_2
    return IG_TOKEN, IG_USER_ID
REPO = os.environ.get("GITHUB_REPOSITORY", "")
BRANCH = os.environ.get("BRANCH", "main")
MEDIA_BRANCH = os.environ.get("MEDIA_BRANCH", "media")
MAX_AGE_HOURS = int(os.environ.get("MAX_AGE_HOURS", "24"))   # bundan köhnə xəbər paylaşılmır
PENDING_FILE = Path("pending.json")


def safe_load_pending(path=None):
    """pending.json-u oxuyur; bozuqdursa ehtiyat nüsxəsindən (pending.json.bak) oxuyur. Heç vaxt çökmür."""
    import json as _j
    from pathlib import Path as _P
    p = _P(path or "pending.json")
    candidates = (p,) if os.environ.get("BOT_STATE_CHECKPOINT") == "1" and p.exists() else (p, _P(str(p) + ".bak"))
    for cand in candidates:
        if cand.exists():
            try:
                data = _j.loads(cand.read_text(encoding="utf-8"))
                if isinstance(data, list):
                    if cand != p:
                        print("  pending.json bozuq idi, ehtiyat nüsxədən oxundu.")
                    return data
            except Exception as ex:
                print("  Oxuma xətası (%s): %s" % (cand, str(ex)[:120]))
    if p.exists() and os.environ.get("BOT_STATE_CHECKPOINT") == "1":
        raise StateSyncError("pending.json oxunmadı. Köhnə qeydlər silinməyəcək.")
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
GRAPH = "https://graph.facebook.com/"
SLOTS = [s.strip() for s in os.environ.get("SLOTS", "09:00,12:30,16:00,19:30,21:30").split(",") if s.strip()]  # Bakı vaxtı
MIN_GAP_MIN = 60          # planlaşdırılmış paylaşımlar arası minimum fasilə (dəq.)
SLOT_LEAD_MIN = 15        # ən tez neçə dəqiqə sonraya planlanır


class ApiError(Exception):
    pass


def http(method, url, params=None, timeout=60, attempts=3):
    """Sadə HTTP sorğusu. Müvəqqəti bağlantı xətalarında 3 dəfəyə qədər yenidən cəhd edir."""
    import time as _t
    last = None
    for attempt in range(attempts):
        data = None
        u = url
        if params is not None:
            enc = urllib.parse.urlencode(params)
            if method == "POST":
                data = enc.encode()
            else:
                u = url + "?" + enc
        req = urllib.request.Request(u, data=data, method=method)
        try:
            with urllib.request.urlopen(req, timeout=timeout) as r:
                return json.loads(r.read())
        except urllib.error.HTTPError as e:
            body = e.read().decode(errors="replace")[:300]
            raise ApiError("HTTP %s: %s" % (e.code, body))
        except Exception as e:
            last = type(e).__name__
            if attempt + 1 < attempts:
                _t.sleep(3 * (attempt + 1))
    raise ApiError(last or "bağlantı xətası")


def tg(method, params):
    # Telegram send endpoints lack idempotency keys: no blind immediate resend after timeout.
    res = http("POST", "https://api.telegram.org/bot%s/%s" % (TG_TOKEN, method), params,
               attempts=1 if method.startswith("send") else 3)
    return res.get("result")


def answer(cq, text):
    try:
        tg("answerCallbackQuery", {"callback_query_id": cq["id"], "text": text[:180]})
    except ApiError:
        pass  # çox köhnə düymələr üçün cavab vermək mümkün olmaya bilər


def finish_message(cq, status_line, markup=None):
    """Şəklin altındakı mətnin başına vəziyyət yazır və düymələri silir."""
    msg = cq.get("message") or {}
    chat_id = (msg.get("chat") or {}).get("id")
    mid = msg.get("message_id")
    if not (chat_id and mid):
        return
    try:
        if msg.get("caption") is not None or msg.get("photo") or msg.get("video"):
            caption = (status_line + "\n\n" + (msg.get("caption") or ""))[:1020]
            tg("editMessageCaption", {
                "chat_id": chat_id, "message_id": mid, "caption": caption,
                "reply_markup": json.dumps(markup or {"inline_keyboard": []}),
            })
        else:
            text = (status_line + "\n\n" + (msg.get("text") or ""))[:4000]
            tg("editMessageText", {
                "chat_id": chat_id, "message_id": mid, "text": text,
                "disable_web_page_preview": "true",
                "reply_markup": json.dumps(markup or {"inline_keyboard": []}),
            })
    except ApiError as e:
        print("  Mesaj yenilənmədi:", str(e)[:120])


def notify(text):
    try:
        tg("sendMessage", {"chat_id": TG_CHAT, "text": text[:3500]})
    except ApiError as e:
        print("  Bildiriş göndərilmədi:", str(e)[:120])


def _check_link(url):
    for i in range(4):
        try:
            req = urllib.request.Request(url, headers={"Range": "bytes=0-99"})
            with urllib.request.urlopen(req, timeout=30) as r:
                r.read(16)
            return
        except Exception:
            if i == 3:
                raise ApiError("Media linki açılmır")
            time.sleep(10)


def _wait_finished(cid, rounds):
    for _ in range(rounds):
        st = http("GET", GRAPH + cid, {"fields": "status_code,status", "access_token": IG_TOKEN})
        code = st.get("status_code")
        if code == "FINISHED":
            return
        if code in ("ERROR", "EXPIRED"):
            raise ApiError("Instagram faylı qəbul etmədi (%s) %s" % (code, str(st.get("status", ""))[:150]))
        time.sleep(6)
    raise ApiError("Fayl vaxtında hazır olmadı")


def publish_carousel(post):
    """Karusel: şəkil(lər) + video (sağa sürüşdürməklə). {'ok':..., 'stage':..., 'error':...} qaytarır."""
    stage = "container"
    try:
        items = post.get("items") or (
            [{"type": "image", "path": i} for i in post.get("images", [])] +
            ([{"type": "video", "file": post["video"]}] if post.get("video") else []))
        children = []
        for it in items[:10]:
            if it["type"] == "image":
                url = "https://raw.githubusercontent.com/%s/%s/%s" % (REPO, BRANCH, it["path"])
                params = {"image_url": url}
            else:
                url = "https://raw.githubusercontent.com/%s/%s/%s" % (REPO, MEDIA_BRANCH, it["file"])
                params = {"media_type": "VIDEO", "video_url": url}
            _check_link(url)
            params.update({"is_carousel_item": "true", "access_token": IG_TOKEN})
            children.append(http("POST", GRAPH + IG_USER_ID + "/media", params)["id"])
        for cid in children:
            _wait_finished(cid, 60)
        res = http("POST", GRAPH + IG_USER_ID + "/media", {
            "media_type": "CAROUSEL", "children": ",".join(children),
            "caption": post["caption"], "access_token": IG_TOKEN})
        container = res["id"]
        _wait_finished(container, 30)
        stage = "publish"
        res = http("POST", GRAPH + IG_USER_ID + "/media_publish", {
            "creation_id": container, "access_token": IG_TOKEN})
        media_id = res["id"]
    except ApiError as e:
        return {"ok": False, "stage": stage, "error": str(e)}
    permalink = ""
    try:
        permalink = http("GET", GRAPH + media_id, {"fields": "permalink", "access_token": IG_TOKEN}).get("permalink", "")
    except ApiError:
        pass
    return {"ok": True, "media_id": media_id, "permalink": permalink}


def publish_story(post):
    """Story (24 saat): şəkil və ya video. Caption/link stikeri API ilə mümkün deyil."""
    stage = "container"
    try:
        if post.get("video"):
            url = "https://raw.githubusercontent.com/%s/%s/%s" % (REPO, MEDIA_BRANCH, post["video"])
            params = {"media_type": "STORIES", "video_url": url}
        else:
            url = "https://raw.githubusercontent.com/%s/%s/%s" % (REPO, BRANCH, post["image"])
            params = {"media_type": "STORIES", "image_url": url}
        _check_link(url)
        params["access_token"] = IG_TOKEN
        cid = http("POST", GRAPH + IG_USER_ID + "/media", params)["id"]
        _wait_finished(cid, 60)
        stage = "publish"
        media_id = http("POST", GRAPH + IG_USER_ID + "/media_publish", {
            "creation_id": cid, "access_token": IG_TOKEN})["id"]
    except ApiError as e:
        return {"ok": False, "stage": stage, "error": str(e)}
    return {"ok": True, "media_id": media_id, "permalink": ""}


def message_media(m):
    """Mesajdakı şəkil/videonu tapır: ('photo'|'video', file_id) və ya None."""
    if m.get("photo"):
        biggest = max(m["photo"], key=lambda x: (x.get("file_size") or 0, x.get("width", 0) * x.get("height", 0)))
        return "photo", biggest["file_id"]
    if m.get("video"):
        return "video", m["video"]["file_id"]
    d = m.get("document") or {}
    mime = d.get("mime_type", "")
    if mime.startswith("image/"):
        return "photo", d["file_id"]
    if mime.startswith("video/"):
        return "video", d["file_id"]
    return None


def tg_download(file_id, dest_dir, n):
    info = tg("getFile", {"file_id": file_id})
    path = info["file_path"]
    ext = os.path.splitext(path)[1] or ".bin"
    url = "https://api.telegram.org/file/bot%s/%s" % (TG_TOKEN, path)
    try:
        data = urllib.request.urlopen(url, timeout=180).read()
    except Exception as e:
        raise ApiError("yüklənmədi (%s)" % type(e).__name__)
    Path(dest_dir).mkdir(parents=True, exist_ok=True)
    dest = Path(dest_dir) / ("%d%s" % (n, ext))
    dest.write_bytes(data)
    return str(dest)


def cleanup_media(entry):
    for m in entry.get("media", []):
        if m.get("file"):
            try:
                Path(m["file"]).unlink()
            except OSError:
                pass


def split_target(text):
    """'bakuzoom:' prefiksi BakuZoom, 'reportbaku:' (və ya prefiks yoxdursa) Reportbaku üçündür."""
    m = re.match(r"^\s*(bakuzoom|bz|reportbaku|rb)\s*[:\-]\s*", text or "", re.IGNORECASE)
    if not m:
        return text, None
    tag = m.group(1).lower()
    return text[m.end():], ("ƏYLƏNCƏ" if tag in ("bakuzoom", "bz") else "CƏMİYYƏT")


def new_custom_entry(text):
    text, forced = split_target(text)
    now = datetime.now(timezone.utc)
    entry = _new_custom_entry_base(text)
    if forced:
        entry["force_category"] = forced
    return entry


def _new_custom_entry_base(text):
    now = datetime.now(timezone.utc)
    entry = {
        "id": (now + timedelta(hours=4)).strftime("%Y%m%d-%H%M%S") + "-u",
        "kind": "news", "created": now.isoformat(), "status": "awaiting_media", "custom": True,
        "raw_text": text[:4000], "media": [], "category": "CƏMİYYƏT", "headline": text[:90],
        "summary": "", "caption_text": "", "voiceover": "", "hashtags": [], "highlight": [],
        "source_note": "", "source_title": text[:120], "link": "", "sensitive": False,
    }
    store_source(entry, text)
    return entry


def manual_entry(text):
    # Unique across multiple albums/updates in one second, unlike old custom IDs.
    import uuid
    entry=new_custom_entry(text)
    entry["id"] += "-" + uuid.uuid4().hex[:8]
    entry["manual_text_flow"]=True
    return entry


def set_manual_text(e,text):
    text, forced=split_target(text)
    store_source(e, text)
    e["raw_text"]=text[:4000]
    e.pop("manual_edit_key",None)
    e.pop("manual_exact_fallback",None)
    e.pop("editorial_retry_reason",None)
    e.pop("preserve_text",None)
    e["headline"]=text[:90]
    for k in ("summary","caption_text","tg_caption","voiceover","hook"):
        e[k]=""
    e["text_mode"]="own"
    e["card_sent"] = False
    e.pop("manual_reel_choice",None)
    e.pop("ocr_done",None)
    e.pop("await_manual_text",None)
    if forced:e["force_category"]=forced


def handle_bridge_message(m, pending, by_id, touched):
    """Only authenticated private bot-to-bot envelopes; never a publish action."""
    if not ND_ENABLED or not TG_CHAT.isdigit() or not from_expected_bot(m, ND_TOKEN, TG_TOKEN):
        return False
    from control_state import PREFIX as CONTROL_PREFIX
    if str(m.get("text") or "").startswith(CONTROL_PREFIX):
        import sys
        from control_bridge import receive
        receive(sys.modules[__name__],m,pending,by_id,touched)
        return True
    from growth_payload import PREFIX as GROWTH_PREFIX, enabled as growth_enabled, decode as decode_growth, create_entry
    if str(m.get("text") or "").startswith(GROWTH_PREFIX):
        if not growth_enabled():
            return True
        try:
            entry = create_entry(decode_growth(ND_TOKEN,m["text"]),pending,_new_custom_entry_base)
        except BridgeError:
            return True
        if entry:
            pending.append(entry)
            by_id[entry["id"]]=entry
            save(pending)
            notify("📈 Growth qaralaması növbədədir. Hələ paylaşılmayıb.")
        else:
            notify("ℹ️ Bu Growth qaralaması artıq növbəyə alınmışdır.")
        return True
    from trend_cards import PREFIX as TREND_PREFIX, decode as decode_trend, create_entries
    if str(m.get("text") or "").startswith(TREND_PREFIX):
        try:
            payload = decode_trend(ND_TOKEN,m["text"])
            entries = create_entries(payload,pending,_new_custom_entry_base)
        except BridgeError:
            return True
        for entry in entries:
            pending.append(entry)
            by_id[entry["id"]]=entry
            touched.setdefault("entries",{})[entry["id"]]=entry
        if entries:
            save(pending)
        else:
            notify("ℹ️ Bu trend seçilən hesab(lar) üçün artıq növbədədir və ya emal edilib.")
        return True
    try:
        payload = decode_bridge(ND_TOKEN, m.get("text", ""))
    except BridgeError:
        return True  # ignore forged, expired or unrelated bot messages
    entry_id = "nd-" + payload["id"]
    # The existing pending.json lifecycle provides durable deduplication.
    existing = by_id.get(entry_id)
    if existing or any(x.get("id", "").startswith(entry_id + "-") for x in pending):
        if existing and existing.get("status") == "awaiting_media" and not existing.get("acc_asked"):
            touched.setdefault("entries", {})[entry_id] = existing
        return True
    entry = new_custom_entry(payload["text"])
    entry.update({"id": entry_id, "viewer_source": True, "source_note": VIEWER_SOURCE,
                  "custom_source": VIEWER_SOURCE, "show_source": True})
    if payload["media"]:
        try:
            entry["media"].append(transfer_media(ND_TOKEN, TG_TOKEN, TG_CHAT, payload["media"], entry_id))
        except BridgeError:
            # Don't create a broken draft or affect any other queued update.
            try:
                notify("⚠️ İzləyici xəbəri ötürülmədi (" + entry_id +
                       "). Media yüklənmədi və ya 20 MB limitini aşır. Yeni botda materiala /metn ilə cavab verib yenidən cəhd et.")
            except ApiError:
                pass
            return True
    pending.append(entry)
    by_id[entry_id] = entry
    save(pending)
    touched.setdefault("entries", {})[entry_id] = entry
    # Never set touched['current']: unrelated legacy messages must not
    # implicitly attach to an incoming viewer draft.
    print("Approved viewer draft queued:", entry_id)
    return True


def handle_message(m, pending, by_id, touched):
    """Sizin göndərdiyiniz şəkil/video: ya yeni (özünüzün) xəbər, ya da gözləyən xəbərə əlavə olunur."""
    if handle_bridge_message(m, pending, by_id, touched):
        return
    if str((m.get("from") or {}).get("id")) != str(TG_CHAT):
        return
    au = m.get("audio") or m.get("voice")
    if au:
        target = next((x for x in pending if x.get("kind") == "news" and x.get("await_user_audio")), None)
        if target is not None:
            target["user_audio_fid"] = au["file_id"]
            target["await_user_audio"] = False
            target["status"] = "building"
            target["want_post"], target["want_reel"] = False, True
            target["build_mode"] = None
            target["silent_video"] = False
            target["original_audio"] = False
            save(pending)
            notify("🎙 Səs alındı. Reels hazırlanır.")
            return
    media = message_media(m)
    text = (m.get("caption") or m.get("text") or "").strip()
    reply_id = (m.get("reply_to_message") or {}).get("message_id")
    if not media and reply_id:
        target = next((p for p in pending if p.get("source_request_id") == reply_id
                       and p.get("status") in ("pending", "scheduled")), None)
        if target:
            name = clean_source_name(re.sub(r"^\s*Mənbə\s*:\s*", "", text, flags=re.I))
            if not name or len(text) > 180 or "\n" in name:
                notify("Mənbənin yalnız adını və ya linkini həmin mesaja Reply ilə yazın.")
                return
            target.update(src_name=name, source_note="Mənbə: "+name, custom_source="Mənbə: "+name)
            target.pop("source_request_id", None)
            save(pending)
            notify("📎 Mənbə saxlanıldı: "+name+"\nİndi əvvəlki önizləmədə Mənbə ilə paylaş düyməsini yenidən seçin.")
            return
    if media and m.get("reply_to_message"):
        rid_card = (m.get("reply_to_message") or {}).get("message_id")
        busy = next((x for x in pending if x.get("kind") == "news" and matches_card(x,rid_card)
                     and x.get("status") in ("reading_media","building", "built")), None)
        if busy is not None:
            notify("⚠️ Bu xəbər artıq hazırlanır, bu media ona çatmadı. Mediani əvvəl göndərin, sonra düyməyə basın.")
            return
    if not media:
        if text and not text.startswith("/"):
            mid=(m.get("reply_to_message") or {}).get("message_id")
            matched=next((x for x in pending if x.get("manual_text_flow") and matches_card(x,mid)),None)
            if matched and matched.get("status")!="awaiting_media":
                notify("⚠️ Bu qaralama artıq emal olunur. Yeni xəbər göndərin.");return
            waits=[x for x in pending if x.get("manual_text_flow") and x.get("status")=="awaiting_media" and x.get("await_manual_text")]
            target=matched or (waits[0] if not mid and len(waits)==1 else None)
            if not mid and not target and len(waits)>1:
                notify("⚠️ Mətnin aid olduğu kartı Reply ilə seçin.");return
            if target:
                if len(text)<8:
                    notify("ℹ️ Xəbər mətnini aydın yazın (ən azı 8 simvol).");return
                if re.fullmatch(r"(?i)Mənbə\s*:[^\n]+", text) and target.get("raw_text"):
                    store_source(target, text)
                    target["card_sent"] = False
                else:
                    set_manual_text(target,text)
                touched.setdefault("entries",{})[target["id"]]=target
                touched["current"]=target
                return
        if text and not text.startswith("/") and len(text) >= 40:
            entry = manual_entry(text)
            pending.append(entry)
            by_id[entry["id"]] = entry
            touched.setdefault("entries", {})[entry["id"]] = entry
            touched["current"] = entry
        elif text and not text.startswith("/"):
            notify("ℹ️ Xəbər mətni ən azı 40 simvol olmalıdır. Və ya şəkil/video göndərin.")
        return
    kind, file_id = media
    try:
        info = tg("getFile", {"file_id": file_id})   # yalnız yoxlama (≤20 MB); yükləmə hazırlama zamanı olur
        if not info or not info.get("file_path"):
            raise ApiError("fayl tapılmadı")
    except ApiError as e:
        notify("⚠️ Fayl qəbul edilmədi: %s (Telegram botlar üçün fayl ölçüsü 20 MB-dan çox ola bilməz)" % str(e)[:150])
        return
    gid = m.get("media_group_id")
    reply_to = (m.get("reply_to_message") or {}).get("message_id")
    target = None
    if reply_to:                                              # kartın cavabı kimi göndərilib
        target = next((p for p in pending if p.get("kind") == "news" and matches_card(p,reply_to)), None)
    if target is None and gid:                                # eyni albomun əvvəlki şəkli
        target = next((p for p in pending if p.get("kind") == "news" and gid in p.get("groups", [])), None)
    if target is not None and target.get("status")!="awaiting_media":
        notify("⚠️ Bu albom/xəbər artıq emal olunur. Media əlavə edilmədi.")
        return
    if target is not None and target.get("status") == "awaiting_media":
        if gid and gid not in target.setdefault("groups", []):
            target["groups"].append(gid)
        touched["current"] = target
        entry = target
        if entry.get("manual_text_flow") and text and not entry.get("raw_text"):
            set_manual_text(entry,text)
            entry.pop("text_mode",None)  # ask explicitly when a caption arrives with an album
        text = ""
    elif text and (len(text) >= 40 or not target):
        entry = manual_entry(text)
        if gid:
            entry["groups"] = [gid]
        pending.append(entry)
        by_id[entry["id"]] = entry
        touched["current"] = entry
    else:
        waiting = [p for p in pending if p.get("kind") == "news" and p.get("status") == "awaiting_media" and not p.get("viewer_source") and not p.get("trend_source") and not p.get("control_entry")]
        entry = touched.get("current")
        if entry is not None and (entry.get("status")!="awaiting_media" or entry.get("trend_source") or not (entry.get("custom") or len(waiting) == 1)):
            entry = None                      # bir neçə xəbər gözləyirsə, yalnız Reply ilə əlaqələndirilir
        if entry is None:
            if len(waiting)==1 and waiting[0].get("custom") and waiting[0].get("raw_text") and not waiting[0].get("media"):
                entry=waiting[0]   # keep text-first manual workflow
            # Otherwise make a fresh media draft; use Reply to add to an existing collected card.
        if entry is None:
            entry=manual_entry("")
            if gid:entry["groups"]=[gid]
            pending.append(entry)
            by_id[entry["id"]]=entry
        touched["current"] = entry
    # Album members must stay together even when Telegram delivers them in separate polls.
    if gid and gid not in entry.setdefault("groups",[]):entry["groups"].append(gid)
    if entry.get("manual_text_flow") and entry.get("text_mode")=="ocr" and entry.get("ocr_done"):
        entry["raw_text"]=""
        entry["headline"]=""
        entry.pop("ocr_done",None)
        entry.pop("text_mode",None)
    entry.pop("manual_reel_choice", None)
    if entry.get("manual_text_flow"):
        entry["card_sent"] = False
    entry["media"].append({"file_id": file_id, "type": kind})
    touched.setdefault("entries", {})[entry["id"]] = entry


def kb_rows(id_, vids, photos=0):
    """Xəbər düymələri: foto post və ya Reels seçimi, (2+ şəkil varsa) birləşdirmə, ləğv."""
    rows = [[{"text": "🖼 Foto post", "callback_data": "photo:" + id_},
             {"text": "🎬 Reels", "callback_data": "reelq:" + id_}]]
    if photos >= 2:
        rows.append([{"text": "🧩 Birləşdirilmiş foto post", "callback_data": "combo:" + id_}])
    rows.append([{"text": "❌ Ləğv et", "callback_data": "del:" + id_}])
    return rows


def send_manual_card(e, phase, text, rows):
    """One active card per draft and phase; identical requests are idempotent."""
    import hashlib
    markup = json.dumps({"inline_keyboard": rows}, ensure_ascii=False, sort_keys=True)
    key = hashlib.sha256((phase + "\n" + text + "\n" + markup).encode()).hexdigest()
    old_id = e.get("card_id")
    if (e.get("card_sent") and old_id and e.get("manual_card_key") == key):
        return True
    data = {"chat_id": TG_CHAT, "text": text, "reply_markup": markup}
    # Same stage and a changed caption/album: update the existing message.
    if old_id and e.get("manual_card_phase") == phase:
        try:
            sent = tg("editMessageText", dict(data, message_id=old_id))
            if not sent:
                return False
            e.update(manual_card_key=key, card_sent=True)
            return True
        except ApiError as ex:
            err = str(ex).lower()
            if "message is not modified" in err:
                e.update(manual_card_key=key, card_sent=True)
                return True
            if not any(x in err for x in ("message to edit not found", "message can't be edited", "message_id_invalid")):
                return False
    sent = tg("sendMessage", data)
    if not remember_card(e, sent):
        return False
    e.update(manual_card_phase=phase, manual_card_key=key, card_sent=True)
    # Old cards remain readable/replyable, but only the latest one has buttons.
    if old_id and old_id != e.get("card_id"):
        try:
            tg("editMessageReplyMarkup", {"chat_id": TG_CHAT, "message_id": old_id,
                                          "reply_markup": json.dumps({"inline_keyboard": []})})
        except ApiError:
            pass
    return True


def manual_reel_card(e):
    src = source_label(e) or "aşkar edilmədi"
    rows = [[{"text": label, "callback_data": action + ":" + e["id"]}]
            for label, action in (("🗣 Diktor", "rmdiktor"), ("🔊 Orijinal səs", "rmorig"),
                                  ("🎬 Diktor girişi + orijinal", "rmintro"), ("🔉 Zəif orijinal + diktor", "rmmix"),
                                  ("↩️ Format seç", "backformat"), ("❌ Ləğv et", "del"))]
    text = "🎬 Reels necə paylaşılsın?\nXəbər: %s\nMənbə: %s\nMənbəli paylaşımı önizləmədə seçin." % (e["headline"][:120], src)
    return send_manual_card(e, "reel", text, rows)


def ask_account(e):
    """Öz xəbəri yaranan kimi: hansı səhifədə paylaşılsın?"""
    kb = {"inline_keyboard": [[{"text": "🎪 BakuZoom", "callback_data": "accbz:" + e["id"]},
                               {"text": "📰 Reportbaku", "callback_data": "accrb:" + e["id"]}]]}
    label = "🏷 Bu xəbər hansı səhifədə paylaşılsın?\n(seçməsəniz Reportbaku-ya gedəcək)"
    if e.get("manual_text_flow"):
        kb["inline_keyboard"].append([{"text":"✅ Hər iki səhifə","callback_data":"accboth:"+e["id"]}])
        kb["inline_keyboard"].append([{"text":"❌ Ləğv et","callback_data":"del:"+e["id"]}])
        label="🏷 Hansı səhifə üçün hazırlayaq?\n"+(e.get("raw_text") or "Foto/video xəbəri")[:350]
    if e.get("viewer_source"):
        label = ("📩 İZLƏYİCİDƏN GƏLƏN XƏBƏR | " + e["id"] + "\n\n" +
                 e["raw_text"][:1600] + "\n\n" + VIEWER_SOURCE +
                 "\n🏷 Hansı səhifə üçün hazırlayaq? Instagram-da hələ yayımlanmayıb.")
    if e.get("manual_text_flow"):
        e["acc_asked"] = send_manual_card(e, "account", label, kb["inline_keyboard"])
        return
    sent = tg("sendMessage", {"chat_id": TG_CHAT, "reply_markup": json.dumps(kb), "text": label})
    if (e.get("viewer_source") or e.get("control_entry")) and isinstance(sent, dict) and sent.get("message_id"):
        e["card_id"] = sent["message_id"]


def send_touch_messages(touched):
    """Media əlavə olunan hər xəbər üçün düymələrlə mesaj: ✅ Hazırla, 🔊 Orijinal səslə (videoda), ❌ Ləğv et."""
    for e in (touched.get("entries") or {}).values():
        if e.get("trend_source"):
            if e.get("status") != "awaiting_media":
                continue
            label = "ReportBaku" if e.get("account")=="rb" else "BakuZoom"
            n=len(e.get("media",[]))
            rows=kb_rows(e["id"],sum(m["type"]=="video" for m in e["media"]),
                         sum(m["type"]=="photo" for m in e["media"]))
            text=("🚀 TREND QARALAMASI | "+label+"\n"+
                  (e["headline"]+"\n\n" if e.get("trend_expanded") else "")+
                  e["raw_text"][:1200 if e.get("trend_expanded") else 1000]+
                  "\n\n"+e["source_note"]+"\n"+e["link"]+
                  f"\n\n{n} media. İcazəli foto/video varsa bu karta Reply ilə göndər. "
                  "Mediasız da hazırlamaq olar (illüstrativ fon). Faktları yoxla; son paylaşım ayrıca.")
            try:
                sent=tg("sendMessage",{"chat_id":TG_CHAT,"text":text,
                        "reply_markup":json.dumps({"inline_keyboard":rows}),"disable_web_page_preview":"true"})
                if isinstance(sent,dict) and sent.get("message_id"):
                    e["card_id"]=sent["message_id"]
                    e["card_sent"]=True
                else:
                    e["card_sent"]=False
            except ApiError:
                e["card_sent"]=False
            continue
        if e.get("manual_text_flow"):
            if e.get("status")!="awaiting_media":
                continue
            try:
                if not e.get("account"):
                    # Do not repost the same account question on every album member.
                    if not e.get("acc_asked"):
                        ask_account(e)
                    continue
                n=len(e.get("media",[]))
                if e.get("await_manual_text") or e.get("await_tts_choice") or e.get("await_user_audio"):
                    continue
                if e.get("manual_reel_choice") and e.get("raw_text") and e.get("text_mode"):
                    e["card_sent"] = manual_reel_card(e)
                    continue
                if not e.get("text_mode"):
                    rows=manual_mode_rows(e["id"])
                    label="📖 Xəbər mətni necə hazırlansın? (%d media)\n"%n
                elif e.get("raw_text"):
                    rows=kb_rows(e["id"],sum(m["type"]=="video" for m in e["media"]),sum(m["type"]=="photo" for m in e["media"]))
                    label=("📝 Mətn hazırdır. (%d media)\n"%n)+e["raw_text"][:3400]+ "\n\nFormatı seçin. Düzəliş üçün bu karta Reply ilə mətn göndərin."
                    if e.get("editorial_retry_reason"):
                        why = {"http_429": "AI sorğu limiti", "http_401": "AI giriş xətası", "http_403": "AI giriş xətası",
                               "untranslated": "Tərcümə alınmadı", "numbers": "Rəqəmlər uyğun gəlmədi", "quotes": "Sitat uyğun gəlmədi",
                               "unchanged": "AI mətni dəyişmədi", "shortened": "AI mətni qısaltdı"}.get(e["editorial_retry_reason"], "AI redaktəsi alınmadı")
                        label = "⚠️ " + why + ". Orijinal avtomatik paylaşılmayacaq. Yenidən format seçin və ya Reply ilə mətni düzəldin.\n\n" + label
                    if source_label(e):
                        label += "\n📎 Mənbə: " + source_label(e)
                else:
                    rows=manual_mode_rows(e["id"])
                    label="Əvvəl görüntü və ya mətn göndərin."
                brand_label="Hər iki səhifə" if e.get("dual_accounts") else ("BakuZoom" if e["account"]=="bz" else "ReportBaku")
                phase = "format" if e.get("text_mode") and e.get("raw_text") else "mode"
                e["card_sent"] = send_manual_card(e, phase, "🏷 "+brand_label+"\n"+label, rows)
            except ApiError:
                e["card_sent"]=False
            continue
        if e.get("custom") and not e.get("acc_asked"):
            e["acc_asked"] = True
            try:
                ask_account(e)
                if e.get("viewer_source") and not e.get("card_id"):
                    e["acc_asked"] = False
            except ApiError as ex:
                if e.get("viewer_source"):
                    e["acc_asked"] = False
                print("  Hesab sualı göndərilmədi:", str(ex)[:100])
            if not e.get("account"):
                continue                      # əvvəl hesab seçilsin, sonra format düymələri
        n = len(e["media"])
        vids = sum(1 for m in e["media"] if m["type"] == "video")
        nph = sum(1 for m in e["media"] if m["type"] == "photo")
        rows = kb_rows(e["id"], vids, nph)
        if e.get("control_reel"):
            rows=[[{"text":"🎬 Reels · səs seç","callback_data":"reelq:"+e["id"]}],
                  [{"text":"❌ Ləğv et","callback_data":"del:"+e["id"]}]]
        head = "📝 Sizin xəbəriniz qəbul edildi:\n\n%s\n\n" % e["raw_text"][:400] if (e.get("custom") and not e.get("card_sent")) else ""
        if e.get("viewer_source"):
            head = "📩 İzləyici xəbəri | " + e["id"] + "\n" + e.get("raw_text", "")[:400] + "\n" + VIEWER_SOURCE + "\n\n"
        e["card_sent"] = True
        try:
            sent = tg("sendMessage", {"chat_id": TG_CHAT, "reply_markup": json.dumps({"inline_keyboard": rows}),
                               "text": head + "📎 %d fayl (%d video) əlavə olundu. Seçin:" % (n, vids)})
            if (e.get("viewer_source") or e.get("control_entry")) and isinstance(sent, dict) and sent.get("message_id"):
                e["card_id"] = sent["message_id"]
            elif (e.get("viewer_source") or e.get("control_entry")):
                e["card_sent"] = False
        except ApiError as ex:
            if (e.get("viewer_source") or e.get("control_entry")):
                e["card_sent"] = False
            print("  Düymə mesajı göndərilmədi:", str(ex)[:100])


def handle_news_action(cq, action, e, pending):
    if e["status"] != "awaiting_media":
        answer(cq, "Bu xəbər artıq: " + e["status"])
        return
    if e.get("manual_text_flow"):
        if action in ("textown","textocr"):
            if not e.get("account"):
                answer(cq,"Əvvəl səhifəni seçin.");return
            if action=="textocr":
                if not e.get("media"):
                    answer(cq,"Əvvəl bu karta foto/video Reply ilə göndərin.");return
                e.pop("await_manual_text",None)
                e["status"]="reading_media"
                e.pop("manual_reel_choice", None)
                e["text_mode"]="ocr"
                e["card_sent"]=False
                save(pending)
                answer(cq,"Yazı oxunur...")
                finish_message(cq,"⏳ Görüntüdəki yazı oxunacaq. Nəticə yoxlama üçün göndəriləcək.")
            elif not e.get("raw_text") or e.get("ocr_done"):
                e["await_manual_text"]=True
                e.pop("manual_reel_choice",None)
                e.pop("text_mode",None)
                save(pending)
                answer(cq,"Mətni bu karta cavab olaraq göndərin.")
                notify("📝 Mövcud xəbər kartına Reply ilə xəbər mətnini göndərin.")
            else:
                set_manual_text(e,e["raw_text"])
                save(pending)
                answer(cq,"Mətniniz seçildi.")
                finish_message(cq,"📝 Göndərdiyiniz mətnlə hazırlanacaq.")
                send_touch_messages({"entries":{e["id"]:e}})
                save(pending)
            return
        # Old/stale format buttons must not bypass the chosen input mode.
        if action not in ("accbz","accrb","accboth","del","src") and (not e.get("account") or not e.get("text_mode") or not e.get("raw_text")):
            answer(cq,"Əvvəl səhifə və mətn üsulunu seçin.");return
    if action == "src":
        e["show_source"] = True
        save(pending)
        answer(cq, "Mənbə əlavə olunacaq.")
        finish_message(cq, "📎 MƏNBƏLİ: mənbə Instagram və Telegram mətnində yazılacaq. Media göndərib ✅ Hazırla basın.")
        return
    MODE_ACTIONS = {"buildsrc": (None, True), "buildosrc": ("orig", True),
                    "buildi": ("intro_orig", False), "buildisrc": ("intro_orig", True),
                    "buildm": ("mix", False), "buildmsrc": ("mix", True)}
    if action in ("achoice_orig", "achoice_silent", "achoice_user"):
        e.pop("await_tts_choice", None)
    if action == "achoice_orig":
        e["original_audio"] = True
        e["build_mode"] = None
        e["want_post"], e["want_reel"] = False, True
        action = "build"
    elif action == "achoice_silent":
        e["silent_video"] = True
        e["build_mode"] = None
        e["want_post"], e["want_reel"] = False, True
        action = "build"
    elif action == "achoice_user":
        e["await_user_audio"] = True
        save(pending)
        answer(cq, "Səs faylını göndərin.")
        notify("🎙 Səs faylını (mp3/ogg) və ya səsli mesajı göndərin. Musiqi və ya danışıq ola bilər.")
        return
    if action == "nomedia":
        e["nomedia_ok"] = True
        save(pending)
        answer(cq, "Mediasız seçildi. İndi Foto və ya Reels seçin.")
        return
    if action in ("build", "photo", "reelq") and not e.get("media") and not e.get("custom") \
            and not e.get("nomedia_ok") and action != "reelq":
        answer(cq, "Əvvəl şəkil/video göndərin (karta REPLY edərək), sonra düyməyə basın. Media istəmirsinizsə ⏭ Mediasız basın.")
        return
    if action in ("accbz", "accrb", "accboth"):
        if action=="accboth" and not e.get("manual_text_flow"):
            answer(cq,"Bu seçim yalnız yeni şəxsi xəbər üçündür.");return
        if e.get("trend_source"):
            answer(cq,"Trend üçün hesab əvvəlcədən seçilib.")
            return
        e["account"] = "bz" if action == "accbz" else "rb"
        if e.get("manual_text_flow"):
            e["dual_accounts"]=(action=="accboth")
            e["card_sent"] = False
        label = "✅ Hər iki səhifə" if e.get("dual_accounts") else ("🎪 BakuZoom" if e["account"] == "bz" else "📰 Reportbaku")
        answer(cq, "Seçildi: " + label)
        try:
            tg("editMessageText", {"chat_id": cq["message"]["chat"]["id"], "message_id": cq["message"]["message_id"],
                                   "text": "🏷 Hesab: " + label})
        except ApiError:
            pass
        save(pending)
        try:
            send_touch_messages({"entries": {e["id"]: e}})
            save(pending)
        except ApiError:
            pass
        return
    if action == "combo":
        e["combine"] = True
        e["want_post"], e["want_reel"] = True, False
        action = "build"
    if action == "photo":
        e["want_post"], e["want_reel"] = True, False
        action = "build"
    if action == "backformat" and e.get("manual_text_flow"):
        e.pop("manual_reel_choice", None)
        send_touch_messages({"entries": {e["id"]: e}})
        save(pending)
        answer(cq, "Formatı seçin.")
        return
    if action == "reelq" and e.get("manual_text_flow"):
        e["manual_reel_choice"] = True
        try:
            e["card_sent"] = manual_reel_card(e)
        except ApiError:
            e["card_sent"] = False
        save(pending)
        answer(cq, "Seçin.")
        return
    if action == "reelq":
        src = "ON" if e.get("show_source") else "OFF"
        kb = {"inline_keyboard": [
            [{"text": "🗣 Diktor", "callback_data": "rmdiktor:" + e["id"]}],
            [{"text": "🔊 Orijinal səs", "callback_data": "rmorig:" + e["id"]}],
            [{"text": "🎬 Diktor girişi + orijinal", "callback_data": "rmintro:" + e["id"]}],
            [{"text": "🔉 Zəif orijinal + diktor", "callback_data": "rmmix:" + e["id"]}],
            [{"text": "❌ Ləğv et", "callback_data": "del:" + e["id"]}],
        ]}
        tg("sendMessage", {"chat_id": TG_CHAT, "reply_markup": json.dumps(kb),
                           "text": "🎬 Reels necə paylaşılsın?\nXəbər: %s\nMənbə: %s (📎 düyməsi ilə dəyişin)" % (e["headline"][:120], src)})
        answer(cq, "Seçin.")
        return
    if action in ("rmdiktor", "rmorig", "rmintro", "rmmix"):
        e["want_post"], e["want_reel"] = False, True
        e["build_mode"] = {"rmdiktor": None, "rmorig": "orig", "rmintro": "intro_orig", "rmmix": "mix"}[action]
        if action == "rmorig":
            e["original_audio"] = True
        action = "build"
    if action in MODE_ACTIONS:
        mode, src = MODE_ACTIONS[action]
        e["show_source"] = src
        e["build_mode"] = mode
        if mode == "orig":
            e["original_audio"] = True
        action = "build"
    if action == "del":
        e["status"] = "cancelled"
        cleanup_media(e)
        e["raw_text"] = ""
        e["media"] = []
        save(pending)
        answer(cq, "Ləğv edildi.")
        finish_message(cq, "❌ LƏĞV EDİLDİ")
        return
    if action == "buildo":
        if not any(m["type"] == "video" for m in e["media"]):
            answer(cq, "Orijinal səs üçün əvvəl video göndərin (karta Reply ilə).")
            return
        e["original_audio"] = True
        action = "build"
    if False:   # media olmadan da (Bakı fonu ilə) hazırlamaq olur
        answer(cq, "Əvvəl şəkil/video göndərin, ya da ⏭ Mediasız hazırla basın.")
        return
    if action == "skip":
        cleanup_media(e)
        e["media"] = []
    if action in ("build", "skip"):
        e["status"] = "building"
        save(pending)
        answer(cq, "Hazırlanır...")
        finish_message(cq, "⏳ HAZIRLANIR (%d fayl). Nəticə bir neçə dəqiqəyə Telegram-a gələcək." % len(e["media"]))
        return
    answer(cq, "Naməlum əmr.")


def slim_msg(cq):
    m = cq.get("message") or {}
    return {"message_id": m.get("message_id"), "chat": {"id": (m.get("chat") or {}).get("id")},
            "caption": m.get("caption"), "text": m.get("text"),
            "photo": bool(m.get("photo")), "video": bool(m.get("video"))}


def next_slot(pending):
    """Növbəti boş paylaşım vaxtı (UTC). SCHEDULE=0 olarsa None (dərhal paylaşılır)."""
    if os.environ.get("SCHEDULE", "0") != "1" or not SLOTS:   # planlaşdırma standart olaraq söndürülüb
        return None
    now = datetime.now(timezone.utc)
    taken = [datetime.fromisoformat(x["publish_at"]) for x in pending
             if x.get("status") == "scheduled" and x.get("publish_at")]
    baku_today = (now + timedelta(hours=4)).date()
    for day in range(3):
        d = baku_today + timedelta(days=day)
        for t in sorted(SLOTS):
            try:
                h, m = [int(v) for v in t.split(":")]
            except ValueError:
                continue
            cand = (datetime(d.year, d.month, d.day, h, m) - timedelta(hours=4)).replace(tzinfo=timezone.utc)
            if cand < now + timedelta(minutes=SLOT_LEAD_MIN):
                continue
            if all(abs((cand - x).total_seconds()) >= MIN_GAP_MIN * 60 for x in taken):
                return cand
    return None


def scrub_sources(text):
    return strip_news_credit(text)


def _tg_send_file(method, field, path, data):
    """Faylı birbaşa Telegram-a multipart ilə göndərir (GitHub linkindən asılı deyil)."""
    import requests
    with open(path, "rb") as f:
        r = requests.post("https://api.telegram.org/bot%s/%s" % (TG_TOKEN, method),
                          data=data, files={field: f}, timeout=180)
    j = r.json()
    if not j.get("ok"):
        raise ApiError(str(j.get("description", "naməlum xəta"))[:200])
    return j.get("result") or {}


def split_long(text, limit):
    """Mətni limitə görə iki hissəyə bölür (cümlə sərhədində). (ilk, qalan) qaytarır."""
    text = text or ""
    if len(text) <= limit:
        return text, ""
    cut = max(text.rfind(". ", 0, limit), text.rfind("\n", 0, limit), text.rfind(" ", 0, limit))
    if cut < limit * 0.5:
        cut = limit
    return text[:cut + 1].rstrip(), text[cut + 1:].strip()


def publish_telegram_channel(post):
    """Eyni paylaşımı Telegram kanalına göndərir, mesajın linkini post["tg_link"]-ə yazır."""
    chan = os.environ.get("TELEGRAM_CHANNEL_ID", "")
    if not chan or post.get("kind") == "story":
        return ""
    base = post.get("tg_caption") or post.get("headline") or ""
    cap = base if post.get("preserve_text") else scrub_sources(base)
    if post.get("trend_source"):
        cap = base+"\n\n"+post.get("source_note","")
    elif post.get("viewer_source"):
        cap = cap + "\n\n" + VIEWER_SOURCE
    else:
        line = citation_line(post)
        cap = "\n\n".join(p for p in (cap, line) if p)
    line = citation_line(post) if not (post.get("viewer_source") or post.get("trend_source")) else ""
    if len(cap) > 1000 and line and cap.endswith("\n\n"+line):
        cap, rest = split_long(cap[:-len(line)-2], 970-len(line))
        cap += "\n\n" + line
    else:
        cap, rest = split_long(cap, 1000)
    if rest:
        cap = cap + "\n\n(davamı aşağıda 👇)"
    msg_id = None
    try:
        if post.get("kind") == "carousel":
            media = []
            for it in (post.get("items") or [])[:10]:
                if it["type"] == "image":
                    url = "https://raw.githubusercontent.com/%s/%s/%s" % (REPO, BRANCH, it["path"])
                    media.append({"type": "photo", "media": url})
                else:
                    url = "https://raw.githubusercontent.com/%s/%s/%s" % (REPO, MEDIA_BRANCH, it["file"])
                    media.append({"type": "video", "media": url})
            if media:
                media[0]["caption"] = cap
            r = tg("sendMediaGroup", {"chat_id": chan, "media": json.dumps(media)})
            msg_id = (r[0] if isinstance(r, list) and r else {}).get("message_id")
        elif post.get("kind") == "reel":
            local = os.path.join("videos_out", post["video"])
            if os.path.exists(local):
                r = _tg_send_file("sendVideo", "video", local,
                                  {"chat_id": chan, "caption": cap, "supports_streaming": "true"})
            else:
                url = "https://raw.githubusercontent.com/%s/%s/%s" % (REPO, MEDIA_BRANCH, post["video"])
                r = tg("sendVideo", {"chat_id": chan, "video": url, "caption": cap, "supports_streaming": "true"})
            msg_id = (r or {}).get("message_id")
        else:
            local = post.get("image", "")
            if local and os.path.exists(local):
                r = _tg_send_file("sendPhoto", "photo", local, {"chat_id": chan, "caption": cap})
            else:
                url = "https://raw.githubusercontent.com/%s/%s/%s" % (REPO, BRANCH, post["image"])
                r = tg("sendPhoto", {"chat_id": chan, "photo": url, "caption": cap})
            msg_id = (r or {}).get("message_id")
    except Exception as e:
        print("  Kanal xətası:", str(e)[:200])
        return "\n⚠️ Telegram kanalına göndərilmədi: %s" % str(e)[:150]
    if msg_id and rest:
        while rest:
            part, rest = split_long(rest, 4000)
            try:
                tg("sendMessage", {"chat_id": chan, "text": part, "reply_to_message_id": msg_id})
            except ApiError as ex:
                print("  Davam göndərilmədi:", str(ex)[:100])
                break
    if msg_id:
        post["tg_link"] = "https://t.me/%s/%s" % (chan.lstrip("@"), msg_id)
        return "\n📣 Telegram kanalına da göndərildi"
    return "\n⚠️ Kanal mesajı nömrəsi alınmadı"


def send_manual_pack(post):
    """Limit dolanda: media + mətn Telegram-a gedir, manual paylaşmaq üçün düymə ilə."""
    kb = {"inline_keyboard": [[{"text": "✋ Manual paylaşdım", "callback_data": "manual:" + post["id"]}],
                              [{"text": "❌ Ləğv et", "callback_data": "del:" + post["id"]}]]}
    head = "⛔ Instagram API limiti doldu. Bu postu MANUAL paylaşın, sonra aşağıdakı düyməyə basın:\n\n"
    cap = post.get("caption") or post.get("headline") or ""
    if post.get("kind") == "reel":
        path, meth, field = os.path.join("videos_out", post.get("video", "")), "sendVideo", "video"
    elif post.get("kind") == "carousel":
        path = next((i["path"] for i in (post.get("items") or []) if i.get("type") == "image"), None)
        meth, field = "sendPhoto", "photo"
    else:
        path, meth, field = post.get("image"), "sendPhoto", "photo"
    try:
        if path and os.path.exists(path):
            _tg_send_file(meth, field, path, {"chat_id": TG_CHAT, "caption": (head + cap)[:1000],
                                              "reply_markup": json.dumps(kb)})
            if post.get("trend_expanded") and len(head+cap)>1000:
                tg("sendMessage", {"chat_id": TG_CHAT, "text": "📝 Tam paylaşım mətni:\n\n"+cap})
            if post.get("kind") == "reel" and post.get("cover"):
                cov = os.path.join("videos_out", post["cover"])
                if os.path.exists(cov):
                    _tg_send_file("sendPhoto", "photo", cov, {"chat_id": TG_CHAT,
                                  "caption": "🖼 Reels ÖRTÜYÜ (profil grid-i üçün bunu seçin)"})
        else:
            tg("sendMessage", {"chat_id": TG_CHAT, "text": (head + cap)[:4000], "reply_markup": json.dumps(kb)})
    except Exception as e:
        print("  Manual paket göndərilmədi:", str(e)[:150])


MAX_IG_PER_DAY = int(os.environ.get("MAX_IG_PER_DAY", "100"))   # yalnız Instagram sorğusu alınmazsa istifadə olunur


def ig_quota():
    """Instagram-ın öz limit məlumatı: (istifadə, ümumi) və ya None."""
    try:
        res = http("GET", GRAPH + IG_USER_ID + "/content_publishing_limit",
                   {"fields": "config,quota_usage", "access_token": IG_TOKEN})
        data = (res.get("data") or [{}])[0]
        total = (data.get("config") or {}).get("quota_total")
        usage = data.get("quota_usage")
        if total is not None and usage is not None:
            return int(usage), int(total)
    except ApiError:
        pass
    return None


def ig_count_last_day(pending):
    now = datetime.now(timezone.utc)
    return sum(1 for x in pending if x.get("status") == "published" and x.get("instagram_id")
               and x.get("kind") != "story"
               and now - datetime.fromisoformat(x.get("published_at") or x["created"]) <= timedelta(hours=24))


def limit_line(pending):
    """Paylaşımdan sonra: qalıq limit və yeni yerin açılmasına qalan dəqiqə (təxmini)."""
    q = ig_quota()
    now = datetime.now(timezone.utc)
    recent = [x for x in pending if x.get("status") == "published" and x.get("instagram_id")
              and x.get("kind") != "story"
              and now - datetime.fromisoformat(x.get("published_at") or x["created"]) <= timedelta(hours=24)]
    if q:
        usage, total = q
        left = max(0, total - usage)
    else:
        usage, total, left = len(recent), MAX_IG_PER_DAY, max(0, MAX_IG_PER_DAY - len(recent))
    if left > 0 or not recent:
        return "📊 Limit: qalıq %d/%d · indi paylaşa bilərsiniz" % (left, total)
    oldest = min(datetime.fromisoformat(x.get("published_at") or x["created"]) for x in recent)
    mins = max(0, int((oldest + timedelta(hours=24) - now).total_seconds() // 60))
    return "📊 Limit: qalıq 0/%d · təxminən %d dəqiqə sonra yeni yer açılacaq" % (total, mins)


def maybe_send_quota(pending):
    """Hər 10 uğurlu Instagram paylaşımından sonra qalıq limiti Telegram-a göndərir."""
    meta = next((x for x in pending if x.get("kind") == "meta" and x.get("id") == "meta-quota"), None)
    if meta is None:
        meta = {"id": "meta-quota", "kind": "meta", "status": "ok", "count": 0,
                "created": datetime.now(timezone.utc).isoformat()}
        pending.append(meta)
    meta["count"] = int(meta.get("count", 0)) + 1
    save(pending)


def run_publish(post, kind, pending, msg, channel=True):
    """Instagram-a (və ya yalnız kanala) paylaşır, Telegram mesajını yeniləyir."""
    cq = {"message": msg}
    q = ig_quota()
    limit_hit = (q[0] >= q[1]) if q else (ig_count_last_day(pending) >= MAX_IG_PER_DAY)
    if channel is not None and kind != "story" and limit_hit:
        post["status"] = "pending"
        save(pending)
        notify("🛑 Instagram 24 saatlıq paylaşım limiti dolub (%s/%s). Post saxlanıldı, limit açılanda yenidən basın."
               % (q[0], q[1]) if q else "🛑 Instagram 24 saatlıq paylaşım limiti dolub. Post saxlanıldı.")
        return
    post["status"] = "publishing"
    save(pending)
    checkpoint()
    if post.get("caption"):
        post["caption"] = apply_citation(post["caption"], post)
        post["generated_source_line"] = citation_line(post)
    tg_note = publish_telegram_channel(post) if (channel and kind != "story" and not post.get("tg_link")) else ""
    if post.get("tg_link"):
        save(pending)  # persist Telegram success before the independent Instagram API call
    if channel and post.get("tg_link") and post.get("caption"):
        if "📲 Ətraflı və tam xəbər:" in post["caption"]:
            post["caption"] = re.sub(r"📲 Ətraflı və tam xəbər: \S+",
                                     "📲 Ətraflı və tam xəbər: " + post["tg_link"], post["caption"], count=1)
        else:
            line = post.get("generated_source_line", "")
            if line and post["caption"].endswith("\n\n" + line):
                post["caption"] = post["caption"][:-len(line)-2] + "\n\n📲 Ətraflı və tam xəbər: " + post["tg_link"] + "\n\n" + line
            else:
                post["caption"] += "\n\n📲 Ətraflı və tam xəbər: " + post["tg_link"]
    comment_rest = ""
    if len(post.get("caption") or "") > 2150:
        line = citation_line(post)
        full_caption = post["caption"]
        if line and full_caption.endswith("\n\n"+line):
            full_caption = full_caption[:-len(line)-2]
        head_txt, comment_rest = split_long(full_caption, 2000 - len(line) - 2)
        post["caption"] = head_txt + "\n\n(davamı şərhdə 👇)" + ("\n\n"+line if line else "")
    result = publish(post)
    if result.get("ok") and comment_rest:
        try:
            tok, _uid = account_for(post)
            http("POST", GRAPH + result["media_id"] + "/comments", {"message": comment_rest, "access_token": tok})
        except ApiError as ex:
            print("  Şərh göndərilmədi:", str(ex)[:120])
    err_text = str(result.get("error", ""))
    if not result["ok"] and ("2207042" in err_text or "too many actions" in err_text):
        post["status"] = "pending"          # limit: post saxlanılır, manual paylaşım təklif olunur
        post.pop("publish_at", None)
        save(pending)
        send_manual_pack(post)
        if not any(x.get("kind") == "meta" and x.get("id") == "meta-limit" for x in pending):
            pending.append({"id": "meta-limit", "kind": "meta", "status": "waiting",
                            "created": datetime.now(timezone.utc).isoformat()})
            save(pending)
        return
    if result["ok"]:
        post["status"] = "published"
        post["published_at"] = datetime.now(timezone.utc).isoformat()
        post["instagram_id"] = result["media_id"]
        post["permalink"] = result["permalink"]
        save(pending)
        line = {"reel": "✅ REELS PAYLAŞILDI", "carousel": "✅ KARUSEL PAYLAŞILDI",
                "story": "✅ STORY PAYLAŞILDI"}.get(kind, "✅ PAYLAŞILDI")
        if result["permalink"]:
            line += "\n" + result["permalink"]
        line += tg_note
        if kind != "story":
            maybe_send_quota(pending)
            line += "\n" + limit_line(pending)
        finish_message(cq, line)
        if result.get("thumb") and post.get("kind") == "reel":
            try:
                tg("sendPhoto", {"chat_id": TG_CHAT, "photo": result["thumb"], "caption": "🖼 Instagram-da bu Reels-in örtüyü"})
            except ApiError as ex:
                print("  Örtük göndərilmədi:", str(ex)[:100])
    elif result["stage"] == "container":
        post["status"] = "pending"   # hələ paylaşılmayıb, yenidən cəhd etmək olar
        post.pop("publish_at", None)
        save(pending)
        notify("⚠️ Paylaşım alınmadı: %s\nDüyməyə yenidən basa bilərsiniz.\n\n%s" % (result["error"], post["headline"]))
    else:
        post["status"] = "check"      # paylaşılıb-paylaşılmadığı bəlli deyil
        save(pending)
        finish_message(cq, "⚠️ NƏTİCƏ BƏLLİ DEYİL: Instagram-ı əl ilə yoxlayın")
        notify("⚠️ Paylaşım əmri xəta ilə bitdi: %s\nİkiqat paylaşımın qarşısını almaq üçün bu post bağlandı. "
               "Instagram profilinə baxıb yoxlayın.\n\n%s" % (result["error"], post["headline"]))


def run_share(post, kind, target, pending, msg):
    """Hədəfə görə paylaşır: both (IG + kanal), ig (yalnız Instagram), tg (yalnız Telegram kanalı)."""
    cq = {"message": msg}
    if target == "tg":
        if not post.get("tg_link"):
            post["status"] = "publishing"
            save(pending)
            checkpoint()
        note = publish_telegram_channel(post) if kind != "story" and not post.get("tg_link") else ""
        if post.get("tg_link"):
            post["status"] = "published"
            post["published_via"] = "telegram"
            post["published_at"] = datetime.now(timezone.utc).isoformat()
            save(pending)
            finish_message(cq, "📣 YALNIZ TELEGRAM-A PAYLAŞILDI\n" + post["tg_link"])
        else:
            post["status"] = "pending"
            save(pending)
            notify("⚠️ Kanala göndərilmədi: %s" % note.strip())
        return
    run_publish(post, kind, pending, msg, channel=(target == "both"))


def run_scheduled(pending):
    if os.environ.get("SCHEDULE", "0") != "1":
        return                       # avtomatik (planlaşdırılmış) paylaşım söndürülüb
    now = datetime.now(timezone.utc)
    for post in pending:
        if post.get("status") != "scheduled" or not post.get("publish_at"):
            continue
        if datetime.fromisoformat(post["publish_at"]) > now:
            continue
        if now - datetime.fromisoformat(post["created"]) > timedelta(hours=MAX_AGE_HOURS + 6):
            post["status"] = "expired"
            save(pending)
            finish_message({"message": post.get("msg") or {}}, "⏱ VAXTI KEÇİB")
            continue
        print("Planlaşdırılmış paylaşım: %s" % post["id"])
        run_publish(post, post.get("kind", "post"), pending, post.get("msg") or {})


def check_limit_notice(pending):
    """Instagram paylaşım limiti açılanda Telegram-a bildiriş göndərir."""
    meta = next((x for x in pending if x.get("kind") == "meta" and x.get("id") == "meta-limit"), None)
    if not meta or meta.get("status") != "waiting":
        return
    opened = False
    try:
        res = http("GET", GRAPH + IG_USER_ID + "/content_publishing_limit",
                   {"fields": "config,quota_usage", "access_token": IG_TOKEN})
        data = (res.get("data") or [{}])[0]
        total = (data.get("config") or {}).get("quota_total", 50)
        usage = data.get("quota_usage", total)
        opened = usage < total
    except ApiError:
        pass
    if not opened:
        since = datetime.fromisoformat(meta["created"])
        opened = datetime.now(timezone.utc) - since >= timedelta(hours=24)
    if opened:
        meta["status"] = "done"
        save(pending)
        notify("✅ Instagram paylaşım limiti açıldı. İndi paylaşa bilərsiniz.")


def publish_with_recovery(cid, caption):
    """media_publish: 500 xətasında yenidən cəhd edir; hələ də alınmasa profildə postu axtarır."""
    import time as _t
    last = None
    for attempt in range(4):
        try:
            return http("POST", GRAPH + IG_USER_ID + "/media_publish",
                        {"creation_id": cid, "access_token": IG_TOKEN})["id"]
        except ApiError as e:
            last = e
            txt = str(e)
            if "2207006" in txt or "does not exist" in txt or "bulunamıyor" in txt:
                _t.sleep(10 + 5 * attempt)     # konteyner hələ tam qeydə alınmayıb: gözləyib yenidən cəhd
                continue
            if "HTTP 500" not in txt and "HTTP 5" not in txt:
                raise
            _t.sleep(15)
    try:
        recent = http("GET", GRAPH + IG_USER_ID + "/media",
                      {"fields": "id,caption", "limit": 5, "access_token": IG_TOKEN}).get("data", [])
        key = (caption or "")[:60]
        for m in recent:
            if key and (m.get("caption") or "").startswith(key):
                return m["id"]
    except ApiError:
        pass
    raise last


def publish(post):
    """Hesabı kateqoriyaya görə seçib paylaşır."""
    global IG_TOKEN, IG_USER_ID
    if post.get("account") == "bz" and not (IG_USER_2 and IG_TOKEN_2):
        return {"ok": False, "stage": "container",
                "error": "BakuZoom sirrləri (INSTAGRAM_TOKEN_2 / INSTAGRAM_USER_ID_2) Duymeleri yoxla işində yoxdur. Reportbaku-ya getmədi."}
    tok, uid = account_for(post)
    saved = (IG_TOKEN, IG_USER_ID)
    IG_TOKEN, IG_USER_ID = tok, uid
    try:
        return _publish_impl(post)
    finally:
        IG_TOKEN, IG_USER_ID = saved


def _publish_impl(post):
    """Şəkli və ya Reels videosunu Instagram-a paylaşır.
    {'ok':..., 'stage':..., 'error':..., 'permalink':...} qaytarır."""
    if post.get("kind") == "carousel":
        return publish_carousel(post)
    if post.get("kind") == "story":
        return publish_story(post)
    is_reel = post.get("kind") == "reel"
    if is_reel:
        media_url = "https://raw.githubusercontent.com/%s/%s/%s" % (REPO, MEDIA_BRANCH, post["video"])
        params = {"media_type": "REELS", "video_url": media_url, "share_to_feed": "true"}
        params["thumb_offset"] = "3000"
        if post.get("cover"):       # örtük şəkli: əvvəl linkin açıldığını yoxlayırıq
            cov_url = "https://raw.githubusercontent.com/%s/%s/%s" % (REPO, MEDIA_BRANCH, post["cover"])
            try:
                with urllib.request.urlopen(urllib.request.Request(cov_url, headers={"Range": "bytes=0-99"}), timeout=30) as r:
                    r.read(16)
                params["cover_url"] = cov_url
                params.pop("thumb_offset", None)
            except Exception as ex:
                print("  Örtük linki açılmadı, 3-cü saniyə istifadə olunur:", str(ex)[:80])
        wait_rounds = 60        # videonu emal etmək üçün ~6 dəqiqəyə qədər gözləyirik
    else:
        media_url = "https://raw.githubusercontent.com/%s/%s/%s" % (REPO, BRANCH, post["image"])
        params = {"image_url": media_url}
        wait_rounds = 10
    stage = "container"
    try:
        for i in range(4):  # link açılırmı
            try:
                req = urllib.request.Request(media_url, headers={"Range": "bytes=0-99"})
                with urllib.request.urlopen(req, timeout=30) as r:
                    r.read(16)
                break
            except Exception:
                if i == 3:
                    raise ApiError("Media linki açılmır")
                time.sleep(10)

        params.update({"caption": post["caption"], "access_token": IG_TOKEN})
        res = http("POST", GRAPH + IG_USER_ID + "/media", params)
        cid = res["id"]

        for _ in range(wait_rounds):
            st = http("GET", GRAPH + cid, {"fields": "status_code,status", "access_token": IG_TOKEN})
            code = st.get("status_code")
            if code == "FINISHED":
                break
            if code in ("ERROR", "EXPIRED"):
                raise ApiError("Instagram faylı qəbul etmədi (%s) %s" % (code, str(st.get("status", ""))[:150]))
            time.sleep(6)
        else:
            raise ApiError("Fayl vaxtında hazır olmadı")

        stage = "publish"
        media_id = publish_with_recovery(cid, post.get("caption", ""))
    except ApiError as e:
        return {"ok": False, "stage": stage, "error": str(e)}

    permalink, thumb = "", ""
    try:
        info = http("GET", GRAPH + media_id, {"fields": "permalink,thumbnail_url", "access_token": IG_TOKEN})
        permalink = info.get("permalink", "")
        thumb = info.get("thumbnail_url", "") or ""
    except ApiError:
        pass
    return {"ok": True, "media_id": media_id, "permalink": permalink, "thumb": thumb}


def save(pending):
    safe_save_pending(pending, PENDING_FILE)


def _handle_update(u, pending, by_id, touched):
    if u.get("message"):
        handle_message(u["message"], pending, by_id, touched)
        return
    cq = u.get("callback_query")
    if not cq:
        return
    if str((cq.get("from") or {}).get("id")) != str(TG_CHAT):
        answer(cq, "İcazə yoxdur.")
        return

    action, _, post_id = (cq.get("data") or "").partition(":")
    post_id, _, extra = post_id.partition(":")
    with_src = False
    if action in ("bothsrc", "igsrc", "tgsrc"):
        with_src = True
        action = action[:-3]
    if action in ("reelall", "photoall"):
        batch = [x for x in pending if x.get("kind") == "news" and x.get("status") == "awaiting_media"
                 and x.get("id", "").startswith(post_id + "-")]
        for x in batch:
            if action == "reelall":
                x["want_post"], x["want_reel"] = False, True
                x["build_mode"] = None
            else:
                x["want_post"], x["want_reel"] = True, False
            x["status"] = "building"
        save(pending)
        answer(cq, "%d xəbər hazırlanacaq." % len(batch))
        if batch:
            notify("⏳ %d xəbər hazırlanır (%s). Nəticə bir neçə dəqiqəyə gələcək." % (
                len(batch), "Reels" if action == "reelall" else "foto post"))
        return
    post = by_id.get(post_id)
    print("Düymə: %s %s" % (action, post_id))
    if not post:
        answer(cq, "Qaralama tapılmadı. İlkin xəbəri yenidən göndərin.")
        # Do not overwrite the user's visible card or attempt to republish
        # based on incomplete text: the original media may be missing.
        notify("⚠️ Bu xəbər kartının qeydi GitHub-da tapılmadı. "
               "Əvvəlki xəbər mətnini və varsa foto/videonu yenidən göndərin. "
               "Bu kartdan heç nə paylaşılmadı.")
        try:
            msg=cq.get("message") or {}
            tg("editMessageReplyMarkup", {"chat_id":(msg.get("chat") or {}).get("id",TG_CHAT),
                "message_id":msg.get("message_id"), "reply_markup":json.dumps({"inline_keyboard":[]})})
        except ApiError:
            pass
        return
    if post.get("kind") == "news":
        if (post.get("manual_text_flow") and post.get("manual_card_phase") and post.get("card_id")
                and post["card_id"] != (cq.get("message") or {}).get("message_id")
                and not (post.get("await_tts_choice") and action in ("achoice_orig", "achoice_silent", "achoice_user", "del"))):
            answer(cq, "Bu köhnə kartdır. Son göndərilən kartı istifadə edin.")
            return
        handle_news_action(cq, action, post, pending)
        return
    if action == "storyretry":
        if post.get("kind") != "reel" or post.get("status") not in ("pending", "scheduled", "published"):
            answer(cq, "Bu Reels üçün Story hazırlamaq mümkün deyil.")
            return
        if datetime.now(timezone.utc) - datetime.fromisoformat(post["created"]) > timedelta(hours=MAX_AGE_HOURS):
            answer(cq, "Xəbərin vaxtı keçib.")
            return
        story = by_id.get(post_id+"-st")
        if story and (story.get("story_preview_sent") or story.get("status") != "pending"):
            answer(cq, "Story artıq hazırlanıb və ya emal olunub.")
            return
        if post.get("story_retry_requested"):
            answer(cq, "Story artıq növbədədir.")
            return
        post["story_retry_requested"] = True
        save(pending)
        answer(cq, "Story ayrıca hazırlanır.")
        return
    if post["status"] not in ("pending", "scheduled"):
        answer(cq, "Bu post artıq: " + post["status"])
        finish_message(cq, "ℹ️ Bu post artıq emal olunub (%s)" % post["status"])
        return

    if action == "ccstyle":
        from control_bridge import change_style
        import sys
        change_style(sys.modules[__name__],cq,post,pending,by_id)
        return
    if action == "del":
        post["status"] = "cancelled"
        save(pending)
        answer(cq, "Ləğv edildi.")
        finish_message(cq, "❌ LƏĞV EDİLDİ")
        return

    kind = post.get("kind", "post")
    if action == "src":
        if kind != "news" or post.get("status") != "awaiting_media":
            answer(cq, "Bu düymə yalnız yeni xəbər kartında işləyir.")
            return
        post["show_source"] = True
        save(pending)
        answer(cq, "Mənbə əlavə olunacaq.")
        finish_message(cq, "📎 MƏNBƏLİ: mənbə Instagram və Telegram mətnində yazılacaq. Media göndərib ✅ Hazırla basın.")
        return
    if action == "manual":
        post["status"] = "manual_done"
        save(pending)
        answer(cq, "Qeyd edildi.")
        finish_message(cq, "✋ MANUAL PAYLAŞILDI (sistem təkrar paylaşmayacaq)")
        return
    if action in ("reelm", "reeli"):
        if kind != "reel" or not post.get("src_video_file_id"):
            answer(cq, "Bu Reels üçün bu seçim yoxdur.")
            return
        post["rebuild_mode"] = "mix" if action == "reelm" else "intro_orig"
        post["status"] = "rebuild_mode"
        save(pending)
        answer(cq, "Hazırlanır...")
        finish_message(cq, "⏳ YENİ REJİM İLƏ HAZIRLANIR... (bir neçə dəqiqə)")
        return
    if action == "reelo":
        if kind != "reel" or not post.get("src_video_file_id"):
            answer(cq, "Bu Reels üçün orijinal səs seçimi yoxdur.")
            return
        post["status"] = "rebuild_orig"
        post["rebuild_target"] = extra if extra in ("both", "ig", "tg") else "both"
        save(pending)
        answer(cq, "Orijinal səslə hazırlanır...")
        finish_message(cq, "🔊 ORİJİNAL SƏSLƏ HAZIRLANIR... (bir neçə dəqiqə)")
        return
    if action == "voice":
        if kind != "reel" or post.get("original_audio"):
            answer(cq, "Bu Reels üçün səs dəyişdirmək mümkün deyil.")
            return
        post["status"] = "rebuild_voice"
        post["voice_idx"] = int(post.get("voice_idx", 1)) + 1
        save(pending)
        answer(cq, "Başqa səslə hazırlanır...")
        finish_message(cq, "🔁 BAŞQA SƏSLƏ HAZIRLANIR... (bir neçə dəqiqə)")
        return
    target_map = {"both": "both", "pub": "both", "reel": "both", "now": "both", "story": "both",
                  "ig": "ig", "tg": "tg"}
    if action not in target_map:
        answer(cq, "Naməlum əmr.")
        return
    target = target_map[action]
    if kind == "story" and target == "both":
        target = "ig"                    # Story yalnız Instagram-a
    if kind == "story" and target == "tg":
        answer(cq, "Story yalnız Instagram-a paylaşılır.")
        return
    age = datetime.now(timezone.utc) - datetime.fromisoformat(post["created"])
    if age > timedelta(hours=MAX_AGE_HOURS):
        post["status"] = "expired"
        save(pending)
        answer(cq, "Vaxtı keçib.")
        finish_message(cq, "⏱ VAXTI KEÇİB (%d saatdan çox)" % MAX_AGE_HOURS)
        return
    if with_src and not source_label(post) and not (post.get("viewer_source") or post.get("trend_source")):
        # Old previews may still contain source text; recover only explicit attribution.
        store_source(post, post.get("tg_caption", "") + "\n" + post.get("caption", ""))
        if not source_label(post):
            answer(cq, "Mənbə tapılmadı. Mənbəni yazın.")
            if post.get("source_request_id"):
                return
            try:
                result = tg("sendMessage", {"chat_id": TG_CHAT,
                    "text": "📎 Mənbə tapılmadı: " + post.get("headline", "")[:160] +
                    "\nBu mesaja Reply ilə yalnız mənbənin adını və ya linkini yazın. Hələ paylaşılmayıb.",
                    "reply_markup": json.dumps({"force_reply": True})})
                if isinstance(result, dict) and result.get("message_id"):
                    post["source_request_id"] = result["message_id"]
                    save(pending)
            except ApiError:
                pass
            return
    answer(cq, "Paylaşılır...")
    post["with_source"] = with_src
    save(pending)
    run_share(post, kind, target, pending, slim_msg(cq))



def has_render_work(pending):
    return any((p.get("kind") == "news" and p.get("status") in ("building", "reading_media"))
               or (p.get("kind") == "reel" and (p.get("status") in ("rebuild_orig", "rebuild_mode", "rebuild_voice") or p.get("story_retry_requested")))
               for p in pending)


def main():
    if not (TG_TOKEN and TG_CHAT):
        print("Telegram ayarları yoxdur.")
        raise SystemExit(1)

    try:
        updates = tg("getUpdates", {"allowed_updates": json.dumps(["callback_query", "message"]), "limit": 100}) or []
    except ApiError as e:
        print("Telegram bağlantısı alınmadı (növbəti dəfə yenidən cəhd olunacaq):", str(e)[:120])
        return
    if not updates:
        if PENDING_FILE.exists():
            pending = safe_load_pending(PENDING_FILE)
            missing = {x["id"]: x for x in pending if (x.get("manual_text_flow") or (ND_ENABLED and (x.get("viewer_source") or x.get("trend_source") or x.get("control_entry"))))
                       and x.get("kind") == "news" and x.get("status") == "awaiting_media"
                       and not x.get("await_manual_text") and not x.get("await_tts_choice") and not x.get("await_user_audio")
                       and (not x.get("acc_asked") or (x.get("account") and not x.get("card_sent")))}
            if has_render_work(pending):
                out=os.environ.get("GITHUB_OUTPUT")
                if out:
                    with open(out,"a") as f:f.write("has_work=true\n")
            if missing:
                save(pending)
                checkpoint()
                send_touch_messages({"entries": missing})
                save(pending)
                checkpoint()
        print("Yeni düymə basılması və ya mesaj yoxdur.")
        return

    pending = safe_load_pending(PENDING_FILE)
    by_id = {p["id"]: p for p in pending}
    max_update = 0
    touched = {}

    journal = next((x for x in pending if x.get("id") == "meta-approval-updates" and x.get("kind") == "meta"), None)
    if journal is None:
        journal = {"id": "meta-approval-updates", "kind": "meta", "status": "ok", "ids": [],
                   "created": datetime.now(timezone.utc).isoformat()}
        pending.append(journal)
    seen = set(journal.get("ids", []))
    for u in sorted(updates, key=lambda x: x["update_id"]):
        uid = u["update_id"]
        max_update = max(max_update, uid)
        if uid in seen:
            continue
        _handle_update(u, pending, by_id, touched)
        seen.add(uid)
        journal["ids"] = (journal.get("ids", []) + [uid])[-500:]
        journal["created"] = datetime.now(timezone.utc).isoformat()
        save(pending)

    for x in pending:
        if x.get("status") == "scheduled":
            x["status"] = "cancelled"        # köhnə planlaşdırmalar avtomatik işə düşməsin
    run_scheduled(pending)
    check_limit_notice(pending)
    # Recover unsent manual cards even when this batch consists of replayed updates.
    for x in pending:
        if (x.get("kind") == "news" and x.get("manual_text_flow") and x.get("status") == "awaiting_media"
                and not any(x.get(k) for k in ("await_manual_text", "await_tts_choice", "await_user_audio"))
                and (not x.get("acc_asked") or (x.get("account") and not x.get("card_sent")))):
            touched.setdefault("entries", {})[x["id"]] = x
    # New drafts must exist in the remote state before they become visible.
    save(pending)
    checkpoint()
    send_touch_messages(touched)
    save(pending)
    checkpoint()
    # Acknowledge after confirmed remote persistence, not merely local disk. A failed ack can be replayed safely.
    try:
        tg("getUpdates", {"offset": max_update + 1, "limit": 1,
                          "allowed_updates": json.dumps(["callback_query", "message"])})
    except ApiError:
        print("Telegram təsdiqi alınmadı; növbəti yoxlamada təkrar emal edilməyəcək.")
    if has_render_work(pending):
        out = os.environ.get("GITHUB_OUTPUT")
        if out:
            with open(out, "a") as f:
                f.write("has_work=true\n")
        print("Hazırlanacaq xəbər var (ikinci mərhələ işə düşəcək).")


if __name__ == "__main__":
    main()
