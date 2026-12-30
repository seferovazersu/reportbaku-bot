"""Private editor menu. Creates drafts only; publishing remains with approval bot."""
import json, os, re
from datetime import datetime, timezone
from pathlib import Path
from zoneinfo import ZoneInfo
from growth_payload import *
from smart_news import normalize, risk, CITY, GENERAL
from trend_cards import read_card as read_trend

BAKU=ZoneInfo("Asia/Baku")
COMMANDS={"growth","gunun5","growthstory","karusel","bakirubrika"}
SEEN=set()
RUBRICS={
 "rb":[("Şəhərin gündəmi","Bu həftə hansı ictimai məsələni araşdırmağımızı istəyirsiniz?","Nəqliyyat","Kommunal xidmətlər","Təhsil"),
       ("İzləyici gündəliyi","Şəhərdə hansı mövzuya daha çox diqqət ayrılmalıdır?","Yollar","Parklar","İctimai xidmətlər")],
 "bz":[("Bakı dünən və bu gün","Bakının hansı məkanının köhnə görüntülərini görmək istərdiniz?","İçərişəhər","Bulvar","Digər məkan"),
       ("Bakı həftəsonu","Həftəsonu Bakıda haraya getməyi sevirsiniz?","Park","Muzey","Dənizkənarı"),
       ("İzləyicinin kamerasından","Bakıda ən sevdiyiniz məkan hansıdır?","Köhnə Bakı","Müasir Bakı","Təbiət")]}
def brand_key(s):
    return {"reportbaku":"rb","bakuzoom":"bz","rb":"rb","bz":"bz"}.get(s.lower())

def load_published():
    try:
        data=json.loads(Path("pending.json").read_text(encoding="utf-8"))
        return data if isinstance(data,list) else []
    except (OSError,ValueError):
        return []

def digest_data(brand, rows=None, now=None):
    now=now or datetime.now(timezone.utc)
    day=now.astimezone(BAKU).date()
    choices=[]
    for r in (load_published() if rows is None else rows):
        if (r.get("status")!="published" or r.get("kind") not in ("post","reel","carousel")
            or (r.get("account") or "rb")!=brand or str(r.get("id","")).startswith("gr-")):
            continue
        try:
            at=datetime.fromisoformat(r["published_at"])
            if at.tzinfo is None or at.astimezone(BAKU).date()!=day:
                continue
        except (KeyError,ValueError,TypeError):
            continue
        headline=visual_text(r.get("headline",""))
        if not 8<=len(headline)<=140: continue
        choices.append((at,headline,line(r.get("source_note") or r.get("custom_source") or "",65)))
    choices.sort(reverse=True)
    seen=set(); items=[]; credits=[]
    for at,title,source in choices:
        key=re.sub(r"\W+","",normalize(title))
        if key in seen: continue
        seen.add(key); items.append(title)
        if source and source not in credits: credits.append(source)
        if len(items)==5: break
    if not items: return None
    title=(f"Günün {len(items)} xəbəri" if brand=="rb" else f"Bu günün {len(items)} xəbəri")+" | "+day.strftime("%d.%m.%Y")
    source=BRANDS[brand]+" — bu gün yayımlanmış xəbərlər"
    for credit in credits:
        if len(source)+len(credit)+2<=300:source+="; "+credit
    return make(brand,"digest",title,items,source,now.timestamp())

def send_card(N,p):
    from control_state import override
    if p["kind"]=="story" and override("story") is False:
        N.send(int(N.ADMIN),"Story köməkçisi söndürülüb.");return
    text,mac=card_text(p,N.TOKEN,N.ADMIN)
    return N.api("sendMessage",chat_id=int(N.ADMIN),text=text,link_preview_options={"is_disabled":True},
                 reply_markup={"inline_keyboard":[[{"text":"✅ Əsas botda hazırla","callback_data":"gr1:prepare:"+mac}],
                                                [{"text":"❌ Keç","callback_data":"gr1:skip:"+mac}]]})

def menu(N):
    rows=[]
    for action,label in (("digest","Günün xəbərləri"),("story","Story"),("carousel","Karusel"),("city","Bakı rubrikası")):
        rows.append([{"text":label+" · RB","callback_data":f"gr1:{action}_rb"},{"text":label+" · BZ","callback_data":f"gr1:{action}_bz"}])
    rows += [[{"text":"Viral xəbər köməkçisi","callback_data":"gr1:viral"}],
             [{"text":"Smart Reels PRO","callback_data":"gr1:reels"}],
             [{"text":"↩ SMART NEWS","callback_data":"sn1:menu"}]]
    N.api("sendMessage",chat_id=int(N.ADMIN),text="SMART GROWTH PRO | ReportBaku & BakuZoom\nYalnız redaksiya. Qaralamalar təsdiqdən sonra əsas bota gedir.",
          reply_markup={"inline_keyboard":rows})

def story_data(brand):
    heading,question,*options=RUBRICS[brand][0]
    return make(brand,"story",question,options,"Redaksiya sorğusu · "+heading)

def instructions(N,brand,kind):
    name=BRANDS[brand].lower()
    if kind=="carousel":
        N.send(int(N.ADMIN),f"İzahlı karusel: aşağıdakı formatı olduğu kimi doldur. 3–5 faktı öz sözlərinlə yaz, mənbəni göstər. Yalnız yayıma uyğun, məxfi olmayan mətn göndər.\n\n/karusel {name}\nBaşlıq\nMənbə adı və ya keçid\nNə baş verdi? — Təsdiqlənmiş məlumat\nKimlərə aiddir? — Təsdiqlənmiş məlumat\nNə vaxt? — Təsdiqlənmiş məlumat\n\nTrend kartında Viral köməkçi düyməsi geniş mətn varsa avtomatik fakt slaydları da hazırlayır.")
    else:
        N.send(int(N.ADMIN),f"Yalnız yayıma uyğun sual və cavab variantları yaz. Öz sualın üçün:\n/growthstory {name}\nSual\nCavab 1\nCavab 2\n\nHəqiqi səsvermə stikerini Instagram tətbiqindən əl ilə əlavə et.")

def command(N,cmd,body):
    if not enabled():
        N.send(int(N.ADMIN),"SMART GROWTH aktiv deyil.")
        return
    if cmd=="growth": menu(N);return
    args=body.split(maxsplit=1);brand=brand_key(args[0]) if args else None
    if not brand:
        N.send(int(N.ADMIN),f"/{cmd} reportbaku və ya /{cmd} bakuzoom")
        return
    try:
        if cmd=="gunun5":
            p=digest_data(brand)
            if p: send_card(N,p)
            else: N.send(int(N.ADMIN),"Bu gün həmin səhifə üçün yayımlanmış xəbər tapılmadı.")
        elif cmd=="bakirubrika":
            city(N,brand)
        else:
            rows=[x.strip() for x in (args[1] if len(args)>1 else "").splitlines() if x.strip()]
            if rows and (len(visual_text(rows[0]))>140 or any(len(visual_text(x))>260 for x in rows[1:])):
                raise BridgeError("Başlıq maksimum 140, hər maddə maksimum 260 simvol olmalıdır.")
            if cmd=="growthstory" and 3<=len(rows)<=5:
                p=make(brand,"story",rows[0],rows[1:],"Redaksiya sorğusu")
            elif cmd=="karusel" and 5<=len(rows)<=7:
                p=make(brand,"carousel",rows[0],rows[2:],rows[1])
            else:
                instructions(N,brand,"carousel" if cmd=="karusel" else "story");return
            send_card(N,p)
    except BridgeError as e:
        N.send(int(N.ADMIN),"⚠️ "+str(e))

def city(N,brand):
    for heading,question,*options in RUBRICS[brand]:
        send_card(N,make(brand,"story",question,options,"Redaksiya rubrikası · "+heading))
    N.send(int(N.ADMIN),"Rubrika ideyaları: icazəli və öz çəkdiyiniz görüntülərlə həqiqi məkanları təqdim edin. Tarixi faktları mənbə ilə yoxlayın.")

def viral_report(data,brand):
    title=data["title"]; text=normalize(title+" "+data["draft"])
    count=min(8,data["count"])
    local=bool(re.search(CITY,text))
    fit=local if brand=="bz" else bool(re.search(GENERAL,text))
    # Deterministic editorial suitability, never reach or probability.
    score=25+min(30,(count-1)*10)+(20 if fit else 0)+(10 if 20<=len(title)<=120 else 0)+(10 if data.get("expanded") else 0)
    severity,hits=risk(data["draft"])
    if severity>=3: score=min(score,45)
    return f"VİRAL KÖMƏKÇİ | {BRANDS[brand]}\nRedaksiya uyğunluğu: {score}/100\nMənbələrdə görünmə: {count}\nSəhifə mövzusuna uyğunluq: "+("yüksək" if fit else "əl ilə seç")+"\n"+("Həssas mövzu — sensasiya və izləmə çağırışından çəkin." if severity>=3 else "Tövsiyə: neytral başlıq, icazəli görüntü və aydın altyazı.")+"\nBu, Instagram baxışı və ya viral olma ehtimalı deyil; fakt təsdiqi deyil."

def trend_viral(N,msg,query):
    data,_=read_trend(msg,N.TOKEN,N.ADMIN)
    brand=data["suggested"] if data["suggested"]!="both" else "rb"
    for b in ((brand,) if data.get("expanded") else ("rb","bz")):
        N.send(int(N.ADMIN),viral_report(data,b))
        if data.get("expanded"):
            # Preserve existing complete sentences and source labels; never invent details.
            parts=[line(x,260) for x in re.split(r"(?<=[.!?])\s+|\n+",data["draft"]) if len(x.strip())>=20 and len(x.strip())<=260]
            if len(parts)>=3:
                source=", ".join(n for n,_ in data["sources"])
                send_card(N,make(b,"carousel",data["title"],parts[:5],source))

def callback(N,q):
    if not enabled() or str(q.get("from",{}).get("id"))!=N.ADMIN: return
    m=q.get("message") or {}; chat=m.get("chat") or {}
    if chat.get("type")!="private" or str(chat.get("id"))!=N.ADMIN:return
    action=str(q.get("data","")).removeprefix("gr1:")
    from control_state import override
    if action in ("viral","trendviral") and override("viral") is False:return
    admin=int(N.ADMIN)
    try:
        if action=="menu": menu(N);return
        if action=="viral": N.send(admin,"Trend radarını aç və hər xəbər kartında Viral köməkçi düyməsini seç.");return
        if action=="reels": N.send(admin,"SMART_REELS_PRO=true olduqda yeni Reels-lərdə diktor mətni üzrə təxmini vaxtlı altyazı və bitişdə səhifə adı görünür. Orijinal səsdə altyazı uydurulmur.");return
        if action=="trendviral": trend_viral(N,m,q);return
        if ":" in action:
            verb,mac=action.split(":",1)
            p,expected=read_card(m,N.TOKEN,N.ADMIN)
            if p["kind"]=="story" and override("story") is False:raise BridgeError("Story köməkçisi söndürülüb.")
            if not hmac.compare_digest(mac,expected) or verb not in ("prepare","skip"):
                raise BridgeError("Düymə etibarsızdır.")
            key=m["message_id"]
            if key in SEEN:return
            if verb=="prepare":
                if not N.BRIDGE_ENABLED or not N.BRIDGE_TARGET_OK:
                    raise BridgeError("Əsas botla ötürmə aktiv deyil.")
                N.api("sendMessage",chat_id=N.APPROVAL_USERNAME,text=encode(N.TOKEN,p),link_preview_options={"is_disabled":True})
                note="✅ Hazırlama sorğusu göndərildi. Əsas TEST workflow-u işə sal. Hələ paylaşılmayıb."
            else: note="❌ Qaralama keçildi."
            SEEN.add(key)
            N.finish_prompt(admin,m["message_id"],m["text"]+"\n\n"+note)
            return
        kind,_,brand=action.partition("_")
        if brand not in BRANDS:return
        if kind=="digest": command(N,"gunun5",brand)
        elif kind=="story": send_card(N,story_data(brand));instructions(N,brand,"story")
        elif kind=="carousel": instructions(N,brand,"carousel")
        elif kind=="city": city(N,brand)
    except BridgeError as e:
        N.send(admin,"⚠️ "+str(e))

def daily():
    # Only send daily draft cards; no update polling, no state changes/publication.
    import news_desk as N
    if not enabled():return
    from control_state import enabled as cc_enabled, preference
    if cc_enabled() and os.getenv("GITHUB_EVENT_NAME")=="schedule" and not preference("daily"):return
    if not N.ADMIN.isdigit() or not N.USERNAME or N.USERNAME=="report_baku_approve_bot":raise ValueError("Admin/bot configuration missing")
    me=N.api("getMe");chat=N.api("getChat",chat_id=int(N.ADMIN))
    if str(me.get("username","")).lower()!=N.USERNAME or chat.get("type")!="private" or str(chat.get("id"))!=N.ADMIN:raise ValueError("Bot or admin mismatch")
    for brand in BRANDS:
        p=digest_data(brand)
        if p:send_card(N,p)
if __name__=="__main__":daily()
