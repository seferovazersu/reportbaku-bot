"""Stateless, signed admin trend cards and a separate authenticated draft bridge.
Optional public article expansion is isolated in trend_expand; no media download or publishing.
"""
import hashlib
import hmac
import json
import os
import re
import time
from urllib.parse import urlsplit, urlunsplit
from news_bridge import BridgeError, visual_text, bot_id

PREFIX = "RBTREND1 "
HEADER = "🚀 TREND XƏBƏRİ"
SOURCES = {"AZƏRTAC":"azertag.az","Oxu.az":"oxu.az","APA":"apa.az",
           "Trend.az":"trend.az","Qafqazinfo":"qafqazinfo.az","Day.az":"day.az",
           "Publika":"publika.az","Baku TV":"baku.tv"}
MAX_AGE = 24*3600
ACTIONS = {"risk","edit","rb","bz","both","sources","skip","expandrb","expandbz"}
SEEN = set()
EXPANDED_SEEN = set()


def enabled():
    return os.getenv("SMART_NEWS_TREND_CARDS","").lower()=="true"


def sig(token, text):
    return hmac.new(token.encode(),text.encode(),hashlib.sha256).hexdigest()


def line(value, limit):
    return visual_text(str(value or ""), multiline=False)[:limit].strip()


def canonical_url(name,url):
    try:
        p=urlsplit(url)
        host=(p.hostname or "").lower()
        domain=SOURCES[name]
        if (p.scheme!="https" or p.username or p.password or p.port not in (None,443)
                or not (host==domain or host.endswith("."+domain))
                or len(url)>500 or re.search(r"\s|[\x00-\x1f]",url)):
            return ""
        return urlunsplit(("https",host,p.path or "/",p.query,""))
    except (ValueError,KeyError,TypeError):
        return ""


def normalized_title(title):
    return re.sub(r"[^\w]+"," ",title.replace("İ","i").replace("I","ı").casefold()).strip()


def topic_id(title):
    return hashlib.sha256(normalized_title(title).encode()).hexdigest()[:20]


def checked_sources(values, minimum=2):
    out=[]
    if not isinstance(values,list):
        raise BridgeError("Mənbə formatı uyğun deyil.")
    for pair in values:
        if not isinstance(pair,list) or len(pair)!=2 or not all(isinstance(x,str) for x in pair):
            raise BridgeError("Mənbə formatı uyğun deyil.")
        name,url=pair
        clean=canonical_url(name,url)
        if clean and not any(n==name for n,_ in out):
            out.append([name,clean])
    if len(out)<minimum:
        raise BridgeError("Kifayət qədər etibarlı mənbə keçidi yoxdur.")
    return out[:3]


def validate(data, now=None):
    base={"title","draft","sources","ts","suggested","count"}
    if not isinstance(data,dict) or set(data) not in (base,base|{"expanded","summary","voice"}):
        raise BridgeError("Kartın formatı uyğun deyil.")
    current=int(time.time() if now is None else now)
    if type(data["ts"]) is not int or not current-MAX_AGE<=data["ts"]<=current+300:
        raise BridgeError("Kartın vaxtı keçib. Trend radarını yenilə.")
    title,draft=data["title"],data["draft"]
    if (not isinstance(title,str) or not isinstance(draft,str) or not 8<=len(title)<=220
            or title!=line(title,220)):
        raise BridgeError("Xəbər mətni uyğun deyil.")
    if "expanded" in data:
        from trend_expand import paragraphs
        if (data["expanded"] not in ("ai","manual") or not 40<=len(draft)<=1200
                or draft!=paragraphs(draft) or any(not isinstance(data[k],str) or not data[k]
                    or data[k]!=line(data[k],lim) for k,lim in (("summary",200),("voice",360)))
                or any(row.startswith(("Qısa xülasə: ","Diktor: ","Mənbələr:","Kod: ")) for row in draft.splitlines())
                or (data["expanded"]=="ai" and data["suggested"]=="both")):
            raise BridgeError("Geniş kartın mətni uyğun deyil.")
    elif not 8<=len(draft)<=1000 or draft!=line(draft,1000):
        raise BridgeError("Xəbər mətni uyğun deyil.")
    if data["suggested"] not in ("rb","bz","both") or type(data["count"]) is not int or not 2<=data["count"]<=len(SOURCES):
        raise BridgeError("Kartın formatı uyğun deyil.")
    sources=checked_sources(data["sources"], minimum=1 if data.get("expanded") else 2)
    if sources!=data["sources"] or len(sources)>data["count"]:
        raise BridgeError("Mənbə formatı uyğun deyil.")
    return data


def make_data(group,suggested,now):
    from smart_news import clean
    pairs=[]
    for row in group:
        name,url=row["source"],row["link"]
        if canonical_url(name,url) and not any(n==name for n,_ in pairs):
            pairs.append([name,canonical_url(name,url)])
    sources=checked_sources(pairs)
    title=line(clean(group[0]["title"],220),220)
    return validate({"title":title,"draft":title,"sources":sources,"ts":int(now.timestamp()),
                     "suggested":suggested,"count":len(pairs)}, now.timestamp())


def card_text(data, token, admin):
    # Fixed lines, no markup; signature authenticates *all* visible content,
    # including draft and sources. Nothing private is stored on GitHub.
    label={"rb":"ReportBaku","bz":"BakuZoom","both":"ReportBaku və BakuZoom"}[data["suggested"]]
    if "expanded" in data:
        mode={"ai":"AI qaralaması","manual":"redaktor mətni"}[data["expanded"]]
        body="\n".join([HEADER+" | GENİŞ", f"Tövsiyə: {label}", f"RSS mənbə sayı: {data['count']}",
            "Rejim: "+mode, "Başlıq: "+data["title"], "Qaralama: "+data["draft"],
            "Qısa xülasə: "+data["summary"], "Diktor: "+data["voice"], "Mənbələr:",
            *[f"{n}: {u}" for n,u in data["sources"]],
            ("⚠️ Yalnız bir məqalədən istifadə olunub. Müstəqil təsdiq yoxdur; faktları və yayım hüququnu yoxla." if len(data["sources"])==1 else "Mənbələri və yayım hüququnu yoxla. Bu, fakt təsdiqi deyil."),
            "Hazırla → əsas botda önizləmə, son paylaşım ayrıca."])
    else:
        body="\n".join([HEADER, f"Tövsiyə: {label}", f"Mənbə sayı: {data['count']}",
                    "Başlıq: "+data["title"], "Qaralama: "+data["draft"],
                    *[f"{n}: {u}" for n,u in data["sources"]],
                    "Mənbələri və yayım hüququnu yoxla. Bu, fakt təsdiqi deyil.",
                    "Hazırla → əsas botda önizləmə, son paylaşım ayrıca."])
    stamp=str(data["ts"])
    mac=sig(token,"card:"+str(admin)+":"+stamp+":"+body)[:32]
    return body+"\nKod: "+stamp+"."+mac,mac


def keyboard(mac,data=None):
    def button(label,action):
        return {"text":label,"callback_data":f"tr1:{action}:{mac}"}
    from trend_expand import enabled as expand_enabled
    rows=[[button("🛡️ Riskləri yoxla","risk"),button("🧠 Redaktə et","edit")]]
    if expand_enabled() and not (data or {}).get("expanded"):
        rows += [[button("📝 ReportBaku genişləndir","expandrb")],
                 [button("📝 BakuZoom genişləndir","expandbz")]]
    target=(data or {}).get("suggested") if (data or {}).get("expanded") else "both"
    label="qısa hazırla" if expand_enabled() and not (data or {}).get("expanded") else "üçün hazırla"
    prep={"rb":button("📰 ReportBaku "+label,"rb"),"bz":button("🎬 BakuZoom "+label,"bz")}
    if target=="both":
        rows += [[prep["rb"],prep["bz"]],[button("✅ Hər iki səhifə "+label,"both")]]
    else:
        rows += [[prep[target]]]
    from growth_payload import enabled as growth_enabled
    from control_state import override
    if growth_enabled() and override("viral") is not False:
        rows += [[{"text":"📈 Viral köməkçi","callback_data":"gr1:trendviral"}]]
    rows += [[button("🔗 Mənbələri göstər","sources"),button("❌ Keç","skip")]]
    return {"inline_keyboard":rows}


def read_card(message,token,admin,now=None):
    if (message.get("chat",{}).get("type")!="private"
            or str(message.get("chat",{}).get("id"))!=str(admin)
            or str(message.get("from",{}).get("id"))!=bot_id(token)
            or not message.get("from",{}).get("is_bot")):
        raise BridgeError("Kart yalnız redaksiya üçündür.")
    text=message.get("text","")
    body,sep,code=text.rpartition("\nKod: ")
    stamp,dot,mac=code.partition(".")
    if (not sep or not dot or not stamp.isdigit() or len(stamp)>12
            or not hmac.compare_digest(mac,sig(token,"card:"+str(admin)+":"+stamp+":"+body)[:32])):
        raise BridgeError("Kart dəyişdirilib, bağlanıb və ya etibarsızdır.")
    rows=body.splitlines()
    expanded=bool(rows and rows[0]==HEADER+" | GENİŞ")
    if not expanded and (len(rows) not in (9,10) or rows[0]!=HEADER):
        raise BridgeError("Kartın formatı uyğun deyil.")
    try:
        label=rows[1].removeprefix("Tövsiyə: ")
        suggested={"ReportBaku":"rb","BakuZoom":"bz","ReportBaku və BakuZoom":"both"}[label]
        count=int(rows[2].removeprefix("RSS mənbə sayı: " if expanded else "Mənbə sayı: "))
        if expanded:
            mode={"AI qaralaması":"ai","redaktor mətni":"manual"}[rows[3].removeprefix("Rejim: ")]
            si=next(i for i,r in enumerate(rows) if r.startswith("Qısa xülasə: "))
            if not rows[si+1].startswith("Diktor: ") or rows[si+2]!="Mənbələr:":
                raise ValueError
            sources=[r.split(": ",1) for r in rows[si+3:-2]]
            data={"title":rows[4].removeprefix("Başlıq: "),
                  "draft":"\n".join(rows[5:si]).removeprefix("Qaralama: "),
                  "summary":rows[si].removeprefix("Qısa xülasə: "),
                  "voice":rows[si+1].removeprefix("Diktor: "),
                  "expanded":mode,"sources":sources,"ts":int(stamp),"suggested":suggested,"count":count}
        else:
            sources=[r.split(": ",1) for r in rows[5:-2]]
            data={"title":rows[3].removeprefix("Başlıq: "),"draft":rows[4].removeprefix("Qaralama: "),
                  "sources":sources,"ts":int(stamp),"suggested":suggested,"count":count}
        validate(data,now)
        if card_text(data,token,admin)[0]!=text:
            raise ValueError
    except (ValueError,KeyError,TypeError,IndexError,StopIteration):
        raise BridgeError("Kartın formatı uyğun deyil.") from None
    return data,mac


def send_card(api,admin,token,data):
    validate(data)
    text,mac=card_text(data,token,admin)
    if len(text.encode("utf-16-le"))//2>3850:
        raise BridgeError("Kart çox uzundur. Mətni qısalt.")
    if data.get("expanded"):
        encode(token,data,data["suggested"])
    return api("sendMessage",chat_id=admin,text=text,link_preview_options={"is_disabled":True},reply_markup=keyboard(mac,data))


def encode(token,data,target,now=None):
    validate(data,now)
    if target not in ("rb","bz","both") or (data.get("expanded") and data["suggested"]!="both" and target!=data["suggested"]):
        raise BridgeError("Hesab düzgün seçilməyib.")
    p={"v":1,"target":target,"data":data}
    body=json.dumps(p,ensure_ascii=False,sort_keys=True,separators=(",",":"))
    wire=PREFIX+sig(token,"bridge:"+body)+" "+body
    if len(wire.encode("utf-16-le"))//2>4096:
        raise BridgeError("Mətn ötürmə limitini aşır.")
    return wire


def decode(token,wire,now=None):
    if not isinstance(wire,str) or not wire.startswith(PREFIX) or len(wire)>4096:
        raise BridgeError("Invalid trend envelope")
    mac,sep,body=wire[len(PREFIX):].partition(" ")
    if not sep or not hmac.compare_digest(mac,sig(token,"bridge:"+body)):
        raise BridgeError("Invalid trend signature")
    try:
        p=json.loads(body)
        if not isinstance(p,dict) or set(p)!={"v","target","data"} or p["v"]!=1 or p["target"] not in ("rb","bz","both"):
            raise ValueError
        validate(p["data"],now)
        if p["data"].get("expanded") and p["data"]["suggested"]!="both" and p["target"]!=p["data"]["suggested"]:
            raise ValueError
        return p
    except (ValueError,TypeError,KeyError):
        raise BridgeError("Invalid trend payload") from None


def credit(entry):
    if entry.get("trend_source"):
        return entry.get("source_note","")
    from news_bridge import VIEWER_SOURCE
    return VIEWER_SOURCE if entry.get("viewer_source") else ""


def create_entries(payload,pending,factory,now=None):
    from smart_news import risk, normalize
    data=payload["data"]
    targets=("rb","bz") if payload["target"]=="both" else (payload["target"],)
    topic=topic_id(data["title"])
    urls={u for _,u in data["sources"]}
    note="Mənbə: "+", ".join(n for n,_ in data["sources"])
    entries=[]
    for target in targets:
        base="tr-"+topic+"-"+target
        if any((p.get("id")==base or str(p.get("id","")).startswith(base+"-") or
                (p.get("trend_source") and p.get("account")==target and
                 urls.intersection(p.get("trend_links") or []))) for p in pending):
            continue
        draft=data["draft"]
        e=factory(draft)
        # Do not ask AI to reconstruct a missing article from a headline.
        # Expanded drafts have explicit separate editorial body, summary and speech.
        headline=(data["title"] if data.get("expanded") else draft)[:140].rstrip(".,;:")
        summary=data.get("summary") or (draft if draft!=data["title"] else "Bu barədə "+", ".join(n for n,_ in data["sources"])+" məlumat yayıb.")
        e.update(id=base, account=target,acc_asked=True,trend_source=True,viewer_source=False,
                 trend_links=list(sorted(urls)),source_note=note,custom_source=note,show_source=True,
                 link=data["sources"][0][1],source_title=data["title"],headline=headline,
                 summary=summary[:1000],caption_text=draft,tg_caption=(headline+"\n\n"+draft if data.get("expanded") else draft),
                 voiceover=data.get("voice") or draft,
                 **({"trend_expanded": True} if data.get("expanded") else {}),
                 category="CƏMİYYƏT",sensitive=risk(draft)[0]>=3)
        # Never put source labels into the spoken text automatically.
        entries.append(e)
    return entries


def handle_callback(N,query):
    msg=query.get("message") or {}
    admin=int(N.ADMIN)
    if (not N.SMART_ENABLED or not enabled() or str(query.get("from",{}).get("id"))!=N.ADMIN
            or msg.get("chat",{}).get("type")!="private" or str(msg.get("chat",{}).get("id"))!=N.ADMIN):
        return
    try:
        data,mac=read_card(msg,N.TOKEN,admin)
        _,action,provided=query["data"].split(":")
        if action not in ACTIONS or not hmac.compare_digest(mac,provided):
            raise BridgeError("Düymə etibarsızdır.")
        key=(msg["message_id"],mac)
        if key in SEEN:
            return
        if action in ("expandrb","expandbz"):
            from trend_expand import expand
            if data.get("expanded"):
                raise BridgeError("Bu kart artıq genişləndirilib.")
            expansion_key=(key,action)
            if expansion_key in EXPANDED_SEEN:
                return
            new=expand(data,"rb" if action=="expandrb" else "bz")
            send_card(N.api,admin,N.TOKEN,new)
            EXPANDED_SEEN.add(expansion_key)
            N.send(admin,"✅ Geniş qaralama hazırdır. Yeni kartdakı mətni və diktor hissəsini yoxla, sonra Hazırla seç. Orijinal kartdan digər səhifəni də genişləndirə bilərsən.")
        elif action=="risk":
            from smart_news import risk_report
            N.send(admin,risk_report(data["draft"],data["suggested"] if data["suggested"]!="both" else "",forwarded=True))
        elif action=="sources":
            N.send(admin,"🔗 Mənbələr:\n"+"\n".join(n+": "+u for n,u in data["sources"]))
        elif action=="edit":
            from trend_expand import enabled as expand_enabled
            N.send(admin,"Bu trend kartının özünə Reply et və /trendmetn Dəqiqləşdirilmiş xəbər mətni yaz. Yeni kartda hesaba uyğun Hazırla düyməsini seç."
                   + (" Geniş mətn üçün 40–1200 simvol, abzasları boş sətirlə ayır. Xülasə və diktor mətni yenilənəcək." if expand_enabled() or data.get("expanded") else ""))
        elif action=="skip":
            SEEN.add(key)
            N.finish_prompt(admin,msg["message_id"],msg["text"]+"\n\n❌ Trend xəbəri keçildi. Paylaşılmayıb.")
        else:
            if not N.BRIDGE_ENABLED or not N.BRIDGE_TARGET_OK:
                raise BridgeError("Əsas botla ötürmə aktiv deyil və ya bot kimliyi təsdiqlənməyib.")
            wire=encode(N.TOKEN,data,action)
            N.api("sendMessage",chat_id=N.APPROVAL_USERNAME,text=wire,link_preview_options={"is_disabled":True})
            SEEN.add(key)
            N.finish_prompt(admin,msg["message_id"],msg["text"]+"\n\n✅ Trend qaralaması əsas bota göndərildi: "+{"rb":"ReportBaku","bz":"BakuZoom","both":"hər iki səhifə"}[action]+". Hələ paylaşılmayıb. Əsas workflow-u işə sal.")
    except BridgeError as exc:
        N.send(admin,"⚠️ "+str(exc))
    except N.TelegramError:
        N.send(admin,"⚠️ Trend sorğusu tam təsdiqlənmədi. Təkrar cəhddə eyni xəbər növbədə təkrarlanmır.")


def edit_card(N,message,body):
    admin=int(N.ADMIN)
    source=message.get("reply_to_message") or {}
    try:
        data,_=read_card(source,N.TOKEN,admin)
        from trend_expand import enabled as expand_enabled, manual
        if data.get("expanded") or (expand_enabled() and len(body)>=40):
            data=manual(data,body)
        else:
            revised=line(body,1000)
            if len(revised)<8 or len(body)>1000:
                raise BridgeError("8–1000 simvol aralığında dəqiqləşdirilmiş mətn yaz.")
            data=dict(data,draft=revised)
        send_card(N.api,admin,N.TOKEN,data)
        N.finish_prompt(admin,source["message_id"],source["text"]+"\n\n📝 Yeni redaktə edilmiş trend kartı göndərildi.")
    except BridgeError as exc:
        N.send(admin,"⚠️ "+str(exc))
