"""Signed, stateless Growth cards and draft envelopes; no publishing or API calls."""
import hashlib, hmac, json, os, re, time
from datetime import datetime, timezone
from news_bridge import BridgeError, visual_text, bot_id

PREFIX = "RBGROWTH1 "
HEADER = "SMART GROWTH | QARALAMA"
BRANDS = {"rb": "ReportBaku", "bz": "BakuZoom"}
TYPES = {"digest": "Günün xəbərləri", "story": "Story", "carousel": "İzahlı karusel"}
MAX_AGE = 86400

def enabled():
    return os.getenv("SMART_GROWTH_ENABLED","").lower()=="true"

def sig(token, s):
    return hmac.new(token.encode(),s.encode(),hashlib.sha256).hexdigest()

def line(s, limit):
    return visual_text(s)[:limit].strip()

def validate(p, now=None):
    if not isinstance(p,dict) or set(p)!={"v","brand","kind","title","items","source","ts"}:
        raise BridgeError("Growth kartı uyğun deyil.")
    if p["v"]!=1 or p["brand"] not in BRANDS or p["kind"] not in TYPES or type(p["ts"]) is not int:
        raise BridgeError("Growth kartı uyğun deyil.")
    current=int(time.time() if now is None else now)
    if not current-MAX_AGE<=p["ts"]<=current+300:
        raise BridgeError("Qaralamanın vaxtı keçib.")
    title,source,items=p["title"],p["source"],p["items"]
    if not isinstance(title,str) or not 5<=len(title)<=140 or title!=line(title,140):
        raise BridgeError("Başlıq 5–140 simvol olmalıdır.")
    if not isinstance(source,str) or not 1<=len(source)<=300 or source!=line(source,300):
        raise BridgeError("Mənbə 1–300 simvol olmalıdır.")
    n_min,n_max={"digest":(1,5),"story":(2,4),"carousel":(3,5)}[p["kind"]]
    if (not isinstance(items,list) or not n_min<=len(items)<=n_max or
        any(not isinstance(x,str) or not 2<=len(x)<=260 or x!=line(x,260) for x in items)):
        raise BridgeError("Maddələrin sayı və ya uzunluğu uyğun deyil (hər maddə maksimum 260 simvol).")
    return p

def make(brand,kind,title,items,source,now=None):
    return validate({"v":1,"brand":brand,"kind":kind,"title":line(title,140),
                     "items":[line(i,260) for i in items],"source":line(source,300),
                     "ts":int(time.time() if now is None else now)},now)

def canonical(p):
    return json.dumps(p,sort_keys=True,ensure_ascii=False,separators=(",",":"))

def encode(token,p,now=None):
    validate(p,now)
    body=canonical(p)
    wire=PREFIX+sig(token,"growth:"+body)+" "+body
    if len(wire.encode("utf-16-le"))//2>4096:
        raise BridgeError("Growth ötürmə limiti aşıldı.")
    return wire

def decode(token,wire,now=None):
    if not isinstance(wire,str) or not wire.startswith(PREFIX) or len(wire)>4096:
        raise BridgeError("Invalid growth envelope")
    mac,sep,body=wire[len(PREFIX):].partition(" ")
    if not sep or not hmac.compare_digest(mac,sig(token,"growth:"+body)):
        raise BridgeError("Invalid growth signature")
    try:
        return validate(json.loads(body),now)
    except (ValueError,TypeError,KeyError):
        raise BridgeError("Invalid growth payload") from None

def card_text(p,token,admin):
    body="\n".join([HEADER, "Səhifə: "+BRANDS[p["brand"]], "Növ: "+TYPES[p["kind"]],
                    "Başlıq: "+p["title"],"Mənbə: "+p["source"],
                    *[f"{i}. {text}" for i,text in enumerate(p["items"],1)],
                    "Yalnız qaralama. Faktları yoxla. Son paylaşım ayrıca."])
    stamp=str(p["ts"])
    mac=sig(token,f"growth-card:{admin}:{stamp}:{body}")[:32]
    return body+"\nKod: "+stamp+"."+mac,mac

def read_card(msg,token,admin,now=None):
    if (msg.get("chat",{}).get("type")!="private" or str(msg.get("chat",{}).get("id"))!=str(admin)
        or str(msg.get("from",{}).get("id"))!=bot_id(token) or not msg.get("from",{}).get("is_bot")):
        raise BridgeError("Growth kartı yalnız redaksiya üçündür.")
    body,sep,code=str(msg.get("text","")).rpartition("\nKod: ")
    stamp,dot,mac=code.partition(".")
    if not sep or not dot or not stamp.isdigit() or len(stamp)>12 or not hmac.compare_digest(mac,sig(token,f"growth-card:{admin}:{stamp}:{body}")[:32]):
        raise BridgeError("Growth kartı etibarsızdır və ya artıq bağlanıb.")
    rows=body.splitlines()
    try:
        p={"v":1,"brand":next(k for k,v in BRANDS.items() if rows[1]=="Səhifə: "+v),
           "kind":next(k for k,v in TYPES.items() if rows[2]=="Növ: "+v),
           "title":rows[3].removeprefix("Başlıq: "), "source":rows[4].removeprefix("Mənbə: "),
           "items":[r.removeprefix(f"{i}. ") for i,r in enumerate(rows[5:-1],1)],"ts":int(stamp)}
        validate(p,now)
        if card_text(p,token,admin)[0]!=msg["text"]:
            raise ValueError
    except (ValueError,KeyError,TypeError,IndexError,StopIteration):
        raise BridgeError("Growth kartı uyğun deyil.") from None
    return p,mac

def entry_id(p):
    # Same contents on the same account and type deduplicate across retries.
    body={k:v for k,v in p.items() if k!="ts"}
    return "gr-"+hashlib.sha256(canonical(body).encode()).hexdigest()[:24]

def create_entry(p,pending,factory):
    base=entry_id(p)
    if any(x.get("id")==base or str(x.get("id","")).startswith(base+"-") for x in pending):
        return None
    e=factory(p["title"])
    e.update(id=base,account=p["brand"],acc_asked=True,kind="news",status="building",
             growth=p,headline=p["title"],summary=" ".join(p["items"])[:300],
             category="CƏMİYYƏT",raw_text="",sensitive=False)
    return e
