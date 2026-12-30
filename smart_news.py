"""SMART NEWS PRO. Read-only editorial aid; no publishing or polling.
All user-facing reports go through News Desk's existing private admin API.
"""
import hashlib
import html
import json
import os
import re
import sys
import urllib.request
import urllib.parse
import xml.etree.ElementTree as ET
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from difflib import SequenceMatcher
from email.utils import parsedate_to_datetime
from pathlib import Path
from zoneinfo import ZoneInfo

BAKU = ZoneInfo("Asia/Baku")
BRANDS = {"rb": "ReportBaku", "bz": "BakuZoom"}
# Existing collector's public RSS sources; no scraping of Instagram or private chats.
FEEDS = (
    ("AZƏRTAC", "https://azertag.az/rss"),
    ("Oxu.az", "https://oxu.az/feed"),
    ("APA", "https://apa.az/rss"),
    ("Trend.az", "https://az.trend.az/rss"),
    ("Qafqazinfo", "https://qafqazinfo.az/rss"),
    ("Day.az", "https://news.day.az/rss/"),
    ("Publika", "https://publika.az/rss/"),
    ("Baku TV", "https://baku.tv/rss"),
)
RULES = (
    (3, r"\b(?:intihar|özünə xəsarət|özünü öldür|işgəncə|meyit|parçalanmış cəsəd|qanlı görüntü)\w*", "Ölüm, özünə zərər və ya qrafik görüntü", "Həssas kadrları göstərmə; zərərli təfərrüatları çıxar, konteksti yoxla."),
    (2, r"\b(?:qətl|öldür|ölüm|yaralı|zorakılıq|atəş|partlayış|qəza|yanğın|uçqun|döyüş|terror)\w*", "Hadisə və zorakılıq", "Yaralıları, cəsədləri, qanlı kadrları və həssas səsi əl ilə yoxla."),
    (3, r"\b(?:porno|çılpaq|cinsi zorakılıq|cinsi istismar)\w*", "Cinsi/həssas məzmun", "Yayımdan əvvəl görüntünü və mətnin kontekstini ciddi yoxla."),
    (3, r"\b(?:fin kod|şəxsiyyət vəsiqəsi|ev ünvanı|telefon nömrəsi|bank kartı|pasport nömrəsi)\w*|(?<!\d)(?:\+994[\s-]*\d{2}|0\d{2})[\s-]*\d{3}[\s-]*\d{2}[\s-]*\d{2}(?!\d)", "Şəxsi məlumat", "Razılıq və ictimai marağı yoxla; həssas detalların üstünü ört."),
    (2, r"\b(?:uşaq|azyaşlı|məktəbli|yeniyetmə)\w*", "Azyaşlılar", "Uşağın tanınmasına imkan verən məlumatı və görüntünü yoxla."),
    (2, r"\b(?:təhqir|alçalt|nifrət|ayrı-seçkilik|hədələ|şantaj)\w*", "Təhqir, hədəfləmə və ya təhdid", "Hədəf göstərmə; sitatın kontekstini, ittihamı və ifadələri yoxla."),
    (2, r"\b(?:qumar|kazino|mərc|narkotik|siqaret|veyp|silah satışı|spirtli içki)\w*", "Tənzimlənən məhsul və xidmət", "Satışa yönləndirmə, reklam və təşviq kontekstini yoxla."),
    (2, r"\b(?:şok|dəhşət|inanılmaz|hamı şokda|mütləq bax|təcili paylaş)\b|[!?]{2,}", "Sensasiya və clickbait", "Neytral, fakt əsaslı başlıq seç."),
    (2, r"\b(?:təsdiqlənməyib|iddia|şayiə|deyilənə görə|guya)\w*", "Təsdiqlənməmiş məlumat", "İlkin mənbəni və müstəqil təsdiqi yoxla; iddianı fakt kimi yazma."),
    (2, r"\b(?:sponsor|reklam|ödənişli əməkdaşlıq)\w*", "Reklam və əməkdaşlıq", "Reklamın açıqlanması və uyğunluğunu yoxla."),
)
POLICY = "https://www.meta.com/safety/topics/safety-basics/policies/"
RECOMMENDATIONS = "https://help.instagram.com/313829416281232/"
COPYRIGHT = "https://help.instagram.com/650723219466129/"
STOP = set("və ilə üçün bir bu olub olan yeni daha görə barədə haqqında açıqladı bildirib edib edildi xəbər bakı azərbaycan gün son".split())
CITY = r"bakı|metro|nəqliyyat|yol|sakin|şəhər|konsert|festival|müğənni|aktyor|şou|film|mədəniyyət|idman|park|hava|tədbir|turizm|teatr"
GENERAL = r"qanun|hökumət|prezident|iqtisad|qiymət|təhsil|səhiyyə|rəsmi|nazir|dünya|məhkəmə|hadisə|qəza|nəqliyyat|hava"

def enabled():
    return os.getenv("SMART_NEWS_ENABLED", "").lower() == "true"

def normalize(s):
    return str(s or "").replace("İ", "i").replace("I", "ı").casefold()

def clean(s, n=220):
    return " ".join(html.unescape(re.sub(r"<[^>]*>", " ", str(s or ""))).split())[:n]

def risk(text, media=False, forwarded=False, sensitive=False):
    t = normalize(text)
    hits = [(level, label, advice) for level, pat, label, advice in RULES if re.search(pat, t)]
    if sensitive:
        hits.append((2, "Mövcud redaksiya həssaslıq qeydi", "Əvvəlki xəbər işarəsini və materialı yoxla."))
    if forwarded:
        hits.append((2, "Üçüncü tərəf materialı", "Mənbə göstərmək icazə demək deyil; foto/video/səs hüquqlarını yoxla."))
    if media:
        hits.append((2, "Media avtomatik analiz edilməyib", "Üzləri, loqoları, kadrları və musiqinin hüquqlarını əl ilə yoxla."))
    if not t.strip():
        hits.append((2, "Mətn yoxdur", "Hadisənin mətnini və mənbəyini əlavə et."))
    elif not re.search(r"https?://|mənbə|məlumatına görə|istinad|bildirib|açıqlayıb|rəsmi", t):
        hits.append((2, "Mənbə açıq göstərilməyib", "Mənbəni və tarixi dəqiqləşdir."))
    return max([1]+[h[0] for h in hits]), hits

def risk_label(level):
    return {1:"🟢 Mətn üzrə az siqnal", 2:"🟡 Əl ilə yoxlanılmalıdır", 3:"🔴 Yüksək diqqət tələb edir"}[level]

def risk_report(text, brand, media=False, forwarded=False, sensitive=False, compact=False):
    level, hits = risk(text, media, forwarded, sensitive)
    if compact:
        return risk_label(level) + (" • " + "; ".join(h[1] for h in hits[:5]) if hits else "") + ". İlkin siqnaldır."
    out = [f"🛡️ SMART NEWS | {BRANDS.get(brand, 'Hər iki səhifə')}", risk_label(level), ""]
    out += [f"• {label}: {advice}" for _, label, advice in hits] or ["Açar sözlər üzrə risk siqnalı tapılmadı."]
    out += ["", "Foto/video/səs, faktların doğruluğu, müəllif hüququ və Meta qərarı avtomatik təsdiqlənmir.",
            "Tövsiyələrdə görünmə qaydaları paylaşım qaydalarından daha sərt ola bilər.",
            "ReportBaku: neytral dil və təsdiqlənmiş mənbə." if brand == "rb" else "BakuZoom: əyləncə başlıqlarında təhqir və məxfiliyə diqqət." if brand == "bz" else "Hər iki səhifə: neytral dil, mənbə, məxfilik.",
            POLICY, RECOMMENDATIONS, COPYRIGHT]
    return "\n".join(out)

def load_json(name, typ):
    try:
        p = Path(name)
        if p.stat().st_size > 20_000_000:
            return None
        obj = json.loads(p.read_text(encoding="utf-8"))
        return obj if isinstance(obj, typ) else None
    except (OSError, ValueError):
        return None

def parse_date(s):
    try:
        d = datetime.fromisoformat(str(s).replace("Z","+00:00"))
    except (ValueError, TypeError):
        try:
            d = parsedate_to_datetime(str(s))
        except (ValueError, TypeError, OverflowError):
            return None
    return d.astimezone(timezone.utc) if d and d.tzinfo else None

def records():
    rows = load_json("pending.json", list)
    return None if rows is None else [r for r in rows if isinstance(r, dict)]

def row_brand(r):
    # Do not infer an account for legacy entries missing the account field.
    b = r.get("account")
    return b if b in BRANDS else "unknown"

def daily(now=None):
    now = now or datetime.now(timezone.utc)
    rows = records()
    if rows is None:
        return "📅 Günlük hesabat: pending.json oxunmadı; məlumat yoxdur."
    out = [f"📅 SMART NEWS | {now.astimezone(BAKU):%d.%m.%Y} Bakı", "Yalnız repozitoriyadakı qeydlər (Instagram canlı hesabatı deyil)."]
    for b, label in [*BRANDS.items(), ("unknown","Hesabı qeyd edilməyib")]:
        today = [r for r in rows if row_brand(r)==b and (d:=parse_date(r.get("published_at"))) and d.astimezone(BAKU).date()==now.astimezone(BAKU).date()]
        done = [r for r in today if r.get("status")=="published"]
        formats = Counter(str(r.get("kind") or "digər") for r in done)
        out += [f"\n{label}: {len(done)} yayımlanmış qeyd", " • ".join(f"{k}: {v}" for k,v in sorted(formats.items())) or "Format qeydi yoxdur."]
    return "\n".join(out)

def inbox_summary():
    rows = records()
    if rows is None:
        return "İzləyici xəbər növbəsi oxunmadı."
    v = [r for r in rows if r.get("viewer_source")]
    out = ["📩 İzləyici xəbərləri", "Yalnız əsas bota ötürülmüş və repoda qeydə alınmış materiallar. Yeni botun şəxsi çatındakı gözləyən kartlar daxil deyil."]
    for b,label in [*BRANDS.items(),("unknown","Hesab seçilməyib")]:
        c = Counter(str(r.get("status","naməlum")) for r in v if row_brand(r)==b)
        out.append(label+": "+(", ".join(f"{k}: {n}" for k,n in sorted(c.items())) or "qeyd yoxdur"))
    return "\n".join(out)

def queue_risk(brand):
    rows = records()
    if rows is None:
        return "Xəbər növbəsi oxunmadı."
    active = [r for r in rows if row_brand(r) in (brand,"unknown") and r.get("status") in ("pending","awaiting_media","built","publishing","ok","check")]
    active.sort(key=lambda r: str(r.get("created") or ""), reverse=True)
    out = [f"🛡️ {BRANDS[brand]} | Növbədə son 10 qeyd", "Hesabı seçilməmiş qeydlər də daxildir. Heç bir status dəyişdirilmir."]
    for r in active[:10]:
        t = " ".join(str(r.get(k) or "") for k in ("headline","summary","caption_text","raw_text"))
        level,hits = risk(t, bool(r.get("media") or r.get("image") or r.get("video")), bool(r.get("viewer_source") or r.get("link")), r.get("sensitive") is True)
        # Avoid exposing private content; titles only in the private admin report.
        out.append(f"• {risk_label(level)} | {clean(r.get('headline'),85) or 'Başlıqsız'}\n  "+("; ".join(x[1] for x in hits[:3]) or "Açar söz siqnalı yoxdur."))
    out.append("Media, faktlar və hüquqlar ayrıca yoxlanmalıdır.")
    return "\n".join(out)

def status():
    rows = records()
    source = load_json("sources_status.json",dict)
    out = ["⚙️ SMART NEWS | Sistem vəziyyəti", "Bu məlumat fayl yoxlamasıdır, workflow-ların canlı sağlamlıq testi deyil.",
           "News Desk: aktiv panel", "Avtomatik xəbər ötürmə: "+("aktiv ayarlanıb" if os.getenv("NEWS_DESK_BRIDGE_ENABLED")=="true" else "söndürülüb"),
           "Radar cədvəli: "+("aktiv ayarlanıb" if os.getenv("SMART_NEWS_RADAR_AUTO")=="true" else "əl ilə"),
           f"pending.json: {len(rows)} qeyd" if rows is not None else "pending.json: oxunmadı",
           f"Son toplamada mənbə qeydi: {len(source)}" if source is not None else "Mənbə qeydi yoxdur.",
           "Paylaşım, Meta icazələri və istifadəçi tokenləri panel tərəfindən dəyişdirilmir."]
    return "\n".join(out)

def smm(brand):
    # Existing SMM module, only profile and one bounded media GET; no Insights,
    # no token changes or posting. Credentials are never logged.
    import smm_pro as S
    suffix = "" if brand=="rb" else "_2"
    label = BRANDS[brand]
    try:
        graph = S.Graph(os.getenv("INSTAGRAM_TOKEN"+suffix,""), os.getenv("INSTAGRAM_USER_ID"+suffix,""),
                        os.getenv("SMM_GRAPH_HOST"+suffix) or "graph.facebook.com", os.getenv("SMM_GRAPH_VERSION") or "v26.0")
        profile = graph.profile()
        if normalize(profile.get("username")) != normalize(label):
            return f"⚠️ {label}: hesab uyğun gəlmədi; mövcud ayarlar dəyişdirilmədi."
    except (S.ApiError, ValueError):
        return f"⚠️ {label}: profil API-dən alınmadı. Mövcud SMM PRO workflow-nu yoxla."
    out = [f"📊 {label} | Əsas SMM", "İzləyici: "+S.fmt(S.number(profile.get("followers_count"))),
           "Ümumi media sayı: "+S.fmt(S.number(profile.get("media_count")))]
    try:
        result = graph.get(graph.uid+"/media", {"fields":"id,timestamp,like_count,comments_count","limit":20})
        cutoff = datetime.now(timezone.utc)-timedelta(days=7)
        rows = [r for r in result.get("data",[]) if isinstance(r,dict) and (d:=parse_date(r.get("timestamp"))) and d>=cutoff]
        out.append(f"Son 7 gündə, ən son 20 media içində: {len(rows)} qeyd")
        for key, title in [("like_count","Bəyənmə"),("comments_count","Şərh")]:
            vals = [S.number(r.get(key)) for r in rows]
            vals = [v for v in vals if v is not None]
            out.append(f"{title}: {S.fmt(sum(vals))} ({len(vals)}/{len(rows)} qeyd)" if vals else title+": məlumat yoxdur")
    except (S.ApiError, ValueError, TypeError):
        out.append("Media nümunəsi alınmadı.")
    return "\n".join(out+["Göstəricilər nümunə üzrə cari cəmdir; baxış/əhatə/Insights soruşulmur.", "Tam hesabat üçün SMM PRO workflow-nu aç."])

def safe_url(url):
    try:
        p = urllib.parse.urlsplit(url)
        return p.scheme=="https" and bool(p.hostname) and not p.username and not p.password
    except (ValueError, TypeError):
        return False

class FeedRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        old = urllib.parse.urlsplit(req.full_url).hostname or ""
        new = urllib.parse.urlsplit(newurl).hostname or ""
        if not safe_url(newurl) or old.removeprefix("www.") != new.removeprefix("www."):
            raise ValueError("redirect refused")
        return super().redirect_request(req, fp, code, msg, headers, newurl)

def parse_feed(raw, name, now):
    if b"<!DOCTYPE" in raw.upper() or b"<!ENTITY" in raw.upper():
        return []
    root = ET.fromstring(raw)
    def tag(e):
        return e.tag.rsplit("}",1)[-1]
    rows = []
    for item in (e for e in root.iter() if tag(e) in ("item","entry")):
        vals = {}
        for child in item:
            key = tag(child)
            if key=="link" and child.get("rel","alternate")!="alternate":
                continue
            vals.setdefault(key,child.get("href") if key=="link" and child.get("href") else "".join(child.itertext()))
        title = clean(vals.get("title"))
        link = str(vals.get("link") or "").strip()
        date = parse_date(vals.get("pubDate") or vals.get("published") or vals.get("updated") or vals.get("date"))
        if title and safe_url(link) and len(link)<=500 and date and now-timedelta(hours=12)<=date<=now+timedelta(minutes=10) and not normalize(title).startswith(("reklam","sponsor","®","pr:")):
            rows.append({"title":title,"link":link,"source":name,"date":date})
        if len(rows)>=40:
            break
    return rows

def fetch_feed(entry, now):
    name,url = entry
    try:
        opener = urllib.request.build_opener(FeedRedirect())
        req = urllib.request.Request(url,headers={"User-Agent":"ReportBakuSmartNews/1.0 (RSS reader)","Accept":"application/rss+xml, application/atom+xml, application/xml, text/xml"})
        with opener.open(req,timeout=8) as response:
            raw = response.read(2_000_001)
        if len(raw)>2_000_000:
            return None
        return parse_feed(raw,name,now)
    except (OSError, ValueError, ET.ParseError, TimeoutError):
        return None

def words(title):
    return {w[:5] for w in re.findall(r"[^\W\d_]+",normalize(title)) if len(w)>=4 and w not in STOP}

def similar(a,b):
    a,b = normalize(a),normalize(b)
    sa,sb = words(a),words(b)
    common = sa&sb
    return SequenceMatcher(None,a,b).ratio()>=.83 or (len(common)>=3 and len(common)/max(len(sa|sb),1)>=.50)

def clusters(rows):
    groups = []
    for r in sorted(rows,key=lambda x:x["date"],reverse=True):
        for group in groups:
            if similar(r["title"],group[0]["title"]):
                if not any(x["link"]==r["link"] for x in group):
                    group.append(r)
                break
        else:
            groups.append([r])
    return groups

def digest_key(value):
    return hashlib.sha256(value.encode()).hexdigest()

def group_keys(group):
    return {digest_key("url:"+x["link"].split("#")[0]) for x in group}|{digest_key("title:"+normalize(x["title"])) for x in group}

def scan_radar(now, previous=None):
    previous = previous or {}
    with ThreadPoolExecutor(max_workers=8) as pool:
        results = list(pool.map(lambda e:fetch_feed(e,now),FEEDS))
    good = sum(r is not None for r in results)
    rows = [r for result in results if result for r in result]
    groups = [g for g in clusters(rows) if len({r["source"] for r in g})>=2 and not group_keys(g)&previous.keys()]
    return groups, good, len(rows)


def radar(now=None, previous=None, limit=2):
    now = now or datetime.now(timezone.utc)
    groups, good, total = scan_radar(now, previous)
    out = [f"🚀 TREND RADARI | {now.astimezone(BAKU):%d.%m %H:%M} Bakı",
           f"RSS: {good}/{len(FEEDS)} mənbə oxundu • {total} son 12 saatlıq başlıq",
           "Mövzu tezliyi üzrə təxmini siqnal; real Instagram baxış/trend ölçüsü və fakt təsdiqi deyil."]
    seen = set()
    for b, pattern in [("rb",GENERAL),("bz",CITY)]:
        ranked = [g for g in groups if b=="rb" or any(re.search(pattern,normalize(r["title"])) for r in g)]
        ranked.sort(key=lambda g:(len({r["source"] for r in g}),any(re.search(pattern,normalize(r["title"])) for r in g),g[0]["date"]),reverse=True)
        out.append("\n"+BRANDS[b])
        for g in ranked[:limit]:
            unique = {}
            for r in g:
                unique.setdefault(r["source"],r)
            out.append(f"• {clean(g[0]['title'],125)} ({len(unique)} mənbə)")
            for r in list(unique.values())[:2]:
                out.append(f"  {r['source']}: {r['link'][:250]}")
            seen.update(group_keys(g))
        if not ranked:
            out.append("Yeni, bir neçə mənbədə görünən uyğun mövzu tapılmadı.")
    return "\n".join(out)[:3900], seen, good

def interactive_radar(api, admin, token, now=None, previous=None, limit=2, notify_empty=True):
    """One signed card per selected topic. A shared topic has a single card."""
    from trend_cards import make_data, send_card, canonical_url
    from news_bridge import BridgeError
    now=now or datetime.now(timezone.utc)
    groups,good,total=scan_radar(now,previous)
    # Only known source domains, not arbitrary URLs embedded in feeds.
    groups=[g for g in groups if len({r["source"] for r in g if canonical_url(r["source"],r["link"])})>=2]
    general=r"qanun|hökumət|prezident|iqtisad|qiymət|təhsil|səhiyyə|rəsmi|nazir|dünya|məhkəmə|hadisə|qəza"
    entertainment=r"konsert|festival|müğənni|aktyor|şou|serial|film|mədəniyyət|idman|park|teatr|turizm|sərgi|metro|nəqliyyat|yol|hava|sakin"
    politics=r"prezident|parlament|nazir|dövlət başçısı|siyasi|müharibə|diplomat"
    def title(g):
        return " ".join(normalize(r["title"]) for r in g)
    def count(g):
        return len({r["source"] for r in g})
    rb=sorted(groups,key=lambda g:(count(g),bool(re.search(general,title(g))),g[0]["date"]),reverse=True)[:limit]
    bz=sorted([g for g in groups if re.search(entertainment,title(g)) and not re.search(politics,title(g))],
              key=lambda g:(bool(re.search(r"konsert|festival|müğənni|aktyor|şou|film|teatr|sərgi",title(g))),count(g),g[0]["date"]),reverse=True)[:limit]
    selection=[]
    for g in rb+bz:
        if g not in selection:
            selection.append(g)
    cards=[]
    for g in selection:
        tag="both" if g in rb and g in bz else "rb" if g in rb else "bz"
        try:
            cards.append((make_data(g,tag,now),g))
        except BridgeError:
            continue
    msg=(f"🚀 TREND RADARI | {now.astimezone(BAKU):%d.%m %H:%M} Bakı\n"
         f"RSS: {good}/{len(FEEDS)} mənbə • {total} başlıq • {len(cards)} trend kartı\n"
         "Mənbələrdə yayılma üzrə ilkin siqnal (Instagram trendləri deyil).")
    if not bz:
        msg+="\nBakuZoom üçün uyğun çoxmənbəli mövzu tapılmadı."
    if not cards:
        msg+="\nYeni uyğun trend tapılmadı."
    if cards or notify_empty:
        api("sendMessage",chat_id=admin,text=msg,reply_markup={"inline_keyboard":[[{"text":"↩ SMART NEWS menyu","callback_data":"sn1:menu"}]]})
    seen=set()
    for data,g in cards:
        send_card(api,admin,token,data)
        seen.update(group_keys(g))
    return seen,good


def keyboard():
    from growth_payload import enabled as growth_enabled
    rows = [
        [{"text":"🛡️ ReportBaku riski","callback_data":"sn1:risk_rb"},{"text":"🛡️ BakuZoom riski","callback_data":"sn1:risk_bz"}],
        [{"text":"🚀 Trend radarı","callback_data":"sn1:trend"},{"text":"🧠 Xəbər redaktoru","callback_data":"sn1:editor"}],
        [{"text":"📊 ReportBaku SMM","callback_data":"sn1:smm_rb"},{"text":"📊 BakuZoom SMM","callback_data":"sn1:smm_bz"}],
        [{"text":"📩 İzləyici xəbərləri","callback_data":"sn1:inbox"},{"text":"📅 Günlük hesabat","callback_data":"sn1:daily"}],
        [{"text":"⚙️ Sistem","callback_data":"sn1:status"},{"text":"🔄 Menyu","callback_data":"sn1:menu"}],
        [{"text":"Əsas paylaşım botu","url":"https://t.me/Report_baku_approve_bot"},
         {"text":"Tam SMM workflow","url":"https://github.com/seferovazersu/reportbaku-bot/actions/workflows/smm_pro.yml"}]
    ]
    if growth_enabled():
        rows.insert(-1,[{"text":"📈 SMART GROWTH PRO","callback_data":"gr1:menu"}])
    return {"inline_keyboard":rows}

def menu(api, admin):
    api("sendMessage",chat_id=admin,text="SMART NEWS PRO | ReportBaku & BakuZoom\nYalnız redaksiya. Düymələr növbəti News Desk yoxlamasında işlənir.\n/risk reportbaku Mətn • /risk bakuzoom Mətn (Reply də olar).",reply_markup=keyboard())

def action(api, admin, name):
    if name=="menu":
        menu(api,admin)
        return
    if name=="trend":
        from control_state import override
        if override("trend") is False:
            api("sendMessage",chat_id=admin,text="Trend radarı söndürülüb. Ayarlardan aktiv et.");return
        from trend_cards import enabled
        if enabled():
            import news_desk as N
            interactive_radar(api,admin,N.TOKEN)
            return
        msg=radar()[0]
    elif name=="editor":
        msg="🧠 Redaktor\nXəbərə Reply edib /yoxla reportbaku və ya /yoxla bakuzoom yaz.\nRisk üçün /risk reportbaku və ya /risk bakuzoom yaz; ayrıca mətn də göndərə bilərsən."
    elif name in ("risk_rb","risk_bz"):
        msg=queue_risk(name[-2:])+"\nİstənilən mətn üçün /risk "+normalize(BRANDS[name[-2:]])+" Xəbər mətni"
    elif name in ("smm_rb","smm_bz"):
        msg=smm(name[-2:])
    elif name=="inbox":
        msg=inbox_summary()
    elif name=="daily":
        msg=daily()
    elif name=="status":
        msg=status()
    else:
        return
    api("sendMessage",chat_id=admin,text=msg[:3900],link_preview_options={"is_disabled":True},
        reply_markup={"inline_keyboard":[[{"text":"↩ SMART NEWS menyu","callback_data":"sn1:menu"}]]})

def scheduled():
    # Isolated sending only. Never call getUpdates or change bot settings.
    import news_desk as N
    if not enabled():
        return
    from control_state import enabled as cc_enabled, preference, override
    if override("trend") is False or (cc_enabled() and os.getenv("GITHUB_EVENT_NAME")=="schedule" and not preference("trend")):
        return
    if not re.fullmatch(r"[1-9]\d*",N.ADMIN) or not N.USERNAME:
        raise ValueError("Admin/bot configuration missing")
    me = N.api("getMe")
    if normalize(me.get("username"))!=N.USERNAME or N.USERNAME=="report_baku_approve_bot":
        raise ValueError("News Desk identity mismatch")
    chat=N.api("getChat",chat_id=int(N.ADMIN))
    if chat.get("type")!="private" or str(chat.get("id"))!=N.ADMIN:
        raise ValueError("Private admin required")
    path=Path(os.environ["SMART_RADAR_STATE"])
    now=datetime.now(timezone.utc)
    prev=load_json(path,dict) or {}
    prev={k:v for k,v in prev.items() if re.fullmatch(r"[0-9a-f]{64}",k) and isinstance(v,(int,float)) and now.timestamp()-86400*2<=v<=now.timestamp()}
    from trend_cards import enabled as cards_enabled
    if cards_enabled():
        keys,good=interactive_radar(N.api,int(N.ADMIN),N.TOKEN,now,prev,limit=2,notify_empty=False)
        msg=None
    else:
        msg,keys,good=radar(now,prev,limit=2)
    if not good:
        raise ValueError("All RSS sources unavailable")
    if keys:
        if msg is not None:
            N.send(int(N.ADMIN),msg)
        prev.update({k:now.timestamp() for k in keys})
        print("Radar: new digest delivered.")
    else:
        print("Radar: no new multi-source candidate.")
    path.parent.mkdir(parents=True,exist_ok=True)
    path.write_text(json.dumps(dict(sorted(prev.items(),key=lambda kv:kv[1],reverse=True)[:1500])),encoding="utf-8")

if __name__=="__main__":
    try:
        scheduled()
    except Exception:
        print("SMART NEWS radar: operation failed; no message content or credentials logged.",file=sys.stderr)
        sys.exit(1)
