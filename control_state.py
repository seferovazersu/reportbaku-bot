"""Non-secret admin preferences in the existing, serialized approval state."""
import json, os, time, hmac, hashlib
from pathlib import Path
from datetime import datetime, timezone
from news_bridge import BridgeError

PREFIX="RBCONTROL2 "
META="meta-control-center"
LABELS={"reels":"Reels altyazıları","holiday":"Bayram dekorları","trend":"Trend radarı","daily":"Avtomatik günlük icmal","story":"Story köməkçisi","viral":"Viral köməkçi"}
DEFAULTS={"reels":("SMART_REELS_PRO",False),"holiday":("HOLIDAY_MODE",True),"trend":("SMART_NEWS_RADAR_AUTO",True),"daily":("SMART_GROWTH_DAILY_AUTO",False),"story":("SMART_GROWTH_ENABLED",True),"viral":("SMART_GROWTH_ENABLED",True)}

def enabled():
    return os.getenv("CONTROL_CENTER_ENABLED","").lower()=="true"

def rows():
    try:
        d=json.loads(Path("pending.json").read_text(encoding="utf-8"))
        return d if isinstance(d,list) else []
    except (OSError,ValueError):return []

def record(pending=None):
    return next((x for x in (rows() if pending is None else pending) if isinstance(x,dict) and x.get("id")==META),{})

def override(key,pending=None):
    return record(pending).get("preferences",{}).get(key) if enabled() else None

def preference(key,pending=None):
    if enabled():
        val=record(pending).get("preferences",{}).get(key)
        if type(val) is bool:return val
    var,default=DEFAULTS[key]
    env=os.getenv(var,"").strip().lower()
    if key=="holiday":return bool(env) and env not in ("off","false","0","none")
    return env=="true" if env else default

def apply_render(pending):
    if not enabled():return
    p=record(pending).get("preferences",{})
    if type(p.get("reels")) is bool:os.environ["SMART_REELS_PRO"]=str(p["reels"]).lower()
    if type(p.get("holiday")) is bool:
        if not p["holiday"]:os.environ["HOLIDAY_MODE"]="off"
        elif os.getenv("HOLIDAY_MODE","").lower() in ("","off","false","0","none"):os.environ["HOLIDAY_MODE"]="auto"

def set_preference(pending,key,value,stamp):
    if key not in LABELS or type(value) is not bool:raise BridgeError("Ayar etibarsızdır.")
    meta=record(pending)
    if not meta:
        meta={"id":META,"kind":"meta","status":"ok","created":datetime.now(timezone.utc).isoformat(),"preferences":{},"stamps":{}}
        pending.append(meta)
    if stamp<=meta.setdefault("stamps",{}).get(key,0):return False
    meta.setdefault("preferences",{})[key]=value;meta["stamps"][key]=stamp
    return True

def sign(token,body):
    return hmac.new(token.encode(),body.encode(),hashlib.sha256).hexdigest()

def encode(token,p):
    obj=dict(p,stamp=time.time_ns())
    body=json.dumps(obj,ensure_ascii=False,sort_keys=True,separators=(",",":"))
    wire=PREFIX+sign(token,"control:"+body)+" "+body
    if len(wire.encode("utf-16-le"))//2>4096:raise BridgeError("Mətn ötürmə limitini aşır.")
    return wire

def decode(token,wire):
    if not isinstance(wire,str) or not wire.startswith(PREFIX) or len(wire)>4096:raise BridgeError("Invalid control envelope")
    mac,_,body=wire[len(PREFIX):].partition(" ")
    if not hmac.compare_digest(mac,sign(token,"control:"+body)):raise BridgeError("Invalid signature")
    try:
        p=json.loads(body);stamp=p["stamp"];now=time.time_ns()
        if type(stamp) is not int or not now-86400*10**9<=stamp<=now+300*10**9:raise ValueError
        typ=p["type"]
        if typ=="setting":
            if set(p)!={"stamp","type","key","value"} or p["key"] not in LABELS or type(p["value"]) is not bool:raise ValueError
        elif typ in ("story","news"):
            import re
            if set(p)!={"stamp","type","brand","style","format","text","items","media","ref"}:raise ValueError
            if p["brand"] not in ("rb","bz") or p["style"] not in ("city","night","light") or p["format"] not in ("story","photo","reel"):raise ValueError
            if not isinstance(p["ref"],str) or not re.fullmatch("[0-9a-f]{24}",p["ref"]):raise ValueError
            if not isinstance(p["text"],str) or not isinstance(p["items"],list):raise ValueError
            from news_bridge import visual_text
            if p["text"]!=visual_text(p["text"],multiline=typ=="news"):raise ValueError
            if typ=="story":
                from growth_payload import make
                if p["format"]!="story" or not 5<=len(p["text"])<=140 or not 2<=len(p["items"])<=4 or any(not isinstance(x,str) or not 2<=len(x)<=90 or x!=visual_text(x) for x in p["items"]):raise ValueError
                make(p["brand"],"story",p["text"],p["items"],"Redaksiya sorğusu")
            elif not 40<=len(p["text"])<=3000 or p["items"] or p["format"]=="story":raise ValueError
            m=p["media"]
            if m is not None and (not isinstance(m,dict) or set(m)!={"type","file_id"} or m["type"] not in ("photo","video") or not isinstance(m["file_id"],str) or not re.fullmatch(r"[A-Za-z0-9_=-]{1,512}",m["file_id"])):raise ValueError
        else:raise ValueError
        return p
    except (KeyError,TypeError,ValueError):raise BridgeError("Control sorğusu etibarsızdır.") from None
