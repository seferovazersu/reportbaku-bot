"""Stateless, signed admin trend cards and a separate authenticated draft bridge.
No scraping of article bodies, downloading third-party media, or publishing.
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
ACTIONS = {"risk","edit","rb","bz","both","sources","skip"}
SEEN = set()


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


def checked_sources(values):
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
    if len(out)<2:
        raise BridgeError("Ən azı iki etibarlı RSS mənbə keçidi olmalıdır.")
    return out[:3]


def validate(data, now=None):
    if not isinstance(data,dict) or set(data)!={"title","draft","sources","ts","suggested","count"}:
        raise BridgeError("Kartın formatı uyğun deyil.")
    current=int(time.time() if now is None else now)
    if type(data["ts"]) is not int or not current-MAX_AGE<=data["ts"]<=current+300:
        raise BridgeError("Kartın vaxtı keçib. Trend radarını yenilə.")
    title,draft=data["title"],data["draft"]
    if (not isinstance(title,str) or not isinstance(draft,str) or not 8<=len(title)<=220
            or not 8<=len(draft)<=1000 or title!=line(title,220) or draft!=line(draft,1000)):
        raise BridgeError("Xəbər mətni uyğun deyil.")
    if data["suggested"] not in ("rb","bz","both") or type(data["count"]) is not int or not 2<=data["count"]<=len(SOURCES):
        raise BridgeError("Kartın formatı uyğun deyil.")
    sources=checked_sources(data["sources"])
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
    body="\n".join([HEADER, f"Tövsiyə: {label}", f"Mənbə sayı: {data['count']}",
                    "Başlıq: "+data["title"], "Qaralama: "+data["draft"],
                    *[f"{n}: {u}" for n,u in data["sources"]],
                    "Mənbələri və yayım hüququnu yoxla. Bu, fakt təsdiqi deyil.",
                    "Hazırla → əsas botda önizləmə, son paylaşım ayrıca."])
    stamp=str(data["ts"])
    mac=sig(token,"card:"+str(admin)+":"+stamp+":"+body)[:32]
    return body+"\nKod: "+stamp+"."+mac,mac


def keyboard(mac):
    def button(label,action):
        return {"text":label,"callback_data":f"tr1:{action}:{mac}"}
    return {"inline_keyboard":[
        [button("🛡️ Riskləri yoxla","risk"),button("🧠 Redaktə et","edit")],
        [button("📰 ReportBaku üçün hazırla","rb"),button("🎬 BakuZoom üçün hazırla","bz")],
        [button("✅ Hər iki səhifə üçün hazırla","both")],
        [button("🔗 Mənbələri göstər","sources"),button("❌ Keç","skip")],
    ]}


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
    if len(rows) not in (9,10) or rows[0]!=HEADER:
        raise BridgeError("Kartın formatı uyğun deyil.")
    try:
        label=rows[1].removeprefix("Tövsiyə: ")
        suggested={"ReportBaku":"rb","BakuZoom":"bz","ReportBaku və BakuZoom":"both"}[label]
        count=int(rows[2].removeprefix("Mənbə sayı: "))
        sources=[r.split(": ",1) for r in rows[5:-2]]
        data={"title":rows[3].removeprefix("Başlıq: "),"draft":rows[4].removeprefix("Qaralama: "),
              "sources":sources,"ts":int(stamp),"suggested":suggested,"count":count}
        validate(data,now)
        if card_text(data,token,admin)[0]!=text:
            raise ValueError
    except (ValueError,KeyError,TypeError):
        raise BridgeError("Kartın formatı uyğun deyil.") from None
    return data,mac


def send_card(api,admin,token,data):
    text,mac=card_text(data,token,admin)
    return api("sendMessage",chat_id=admin,text=text,link_preview_options={"is_disabled":True},reply_markup=keyboard(mac))


def encode(token,data,target,now=None):
    validate(data,now)
    if target not in ("rb","bz","both"):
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
        # The draft uses only the RSS heading or the editor's explicit revision.
        headline=draft[:140].rstrip(".,;:")
        summary=draft if draft!=data["title"] else "Bu barədə "+", ".join(n for n,_ in data["sources"])+" məlumat yayıb."
        e.update(id=base, account=target,acc_asked=True,trend_source=True,viewer_source=False,
                 trend_links=list(sorted(urls)),source_note=note,custom_source=note,show_source=True,
                 link=data["sources"][0][1],source_title=data["title"],headline=headline,
                 summary=summary[:1000],caption_text=draft,tg_caption=draft,voiceover=draft,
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
        if action=="risk":
            from smart_news import risk_report
            N.send(admin,risk_report(data["draft"],"",forwarded=True))
        elif action=="sources":
            N.send(admin,"🔗 Mənbələr:\n"+"\n".join(n+": "+u for n,u in data["sources"]))
        elif action=="edit":
            N.send(admin,"Bu trend kartının özünə Reply et və /trendmetn Dəqiqləşdirilmiş xəbər mətni yaz. Yeni kartda hesaba uyğun Hazırla düyməsini seç.")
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
        revised=line(body,1000)
        if len(revised)<8 or len(body)>1000:
            raise BridgeError("8–1000 simvol aralığında dəqiqləşdirilmiş mətn yaz.")
        data=dict(data,draft=revised)
        send_card(N.api,admin,N.TOKEN,data)
        N.finish_prompt(admin,source["message_id"],source["text"]+"\n\n📝 Yeni redaktə edilmiş trend kartı göndərildi.")
    except BridgeError as exc:
        N.send(admin,"⚠️ "+str(exc))
