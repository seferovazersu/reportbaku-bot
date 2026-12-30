"""Offline branded Growth visuals; only existing approval buttons can publish."""
import json
from datetime import datetime, timezone
from PIL import Image, ImageDraw
from make_post import font, draw_topbar, baku_today, set_brand
from growth_payload import BRANDS, validate
from smart_news import risk

W=1080
BG=(9,20,40)
WHITE=(247,249,253)
MUTED=(178,198,223)
BLUE=(68,142,255)

def block(d,text,x,y,w,h,largest=64,smallest=28,color=WHITE,weight="bold"):
    # Wrap even long tokens, avoid clipping or silently omitting facts.
    for size in range(largest,smallest-1,-2):
        f=font(size,weight); lines=[]; cur=""
        for word in text.split():
            if d.textlength(word,font=f)>w:
                if cur: lines.append(cur);cur=""
                chunk=""
                for ch in word:
                    if chunk and d.textlength(chunk+ch,font=f)>w:
                        lines.append(chunk);chunk=""
                    chunk+=ch
                cur=chunk
            elif cur and d.textlength(cur+" "+word,font=f)>w:
                lines.append(cur);cur=word
            else:cur=(cur+" "+word).strip()
        if cur:lines.append(cur)
        step=int(size*1.26)
        if len(lines)*step<=h:
            for i,line in enumerate(lines):
                d.text((x,y+i*step),line,font=f,fill=color)
            return y+len(lines)*step
    raise ValueError("Mətn vizual sahəyə sığmadı. Mətn qısaldılmalıdır.")

def base(p,h):
    set_brand(p["brand"])
    im=Image.new("RGB",(W,h),BG);d=ImageDraw.Draw(im)
    d.rectangle((0,0,W,200),fill=(14,35,69))
    from smart_design import official_visual
    draw_topbar(im,baku_today(),show_brand=not official_visual("",p.get("title",""),*(p.get("items") or [])))
    return im,d

def footer(d,source,y):
    d.line((64,y,1016,y),fill=(55,76,108),width=2)
    block(d,"Mənbə: "+source,64,y+22,952,126,27,18,MUTED,"regular")

def story(p):
    im,d=base(p,1920)
    d.text((64,250),"SİZİN FİKRİNİZ",font=font(38,"bold"),fill=BLUE)
    block(d,p["title"],64,325,952,380,76,40)
    n=len(p["items"]);step=200 if n<=3 else 175
    for i,text in enumerate(p["items"]):
        y=735+i*step
        d.rounded_rectangle((64,y,1016,y+step-20),radius=28,fill=(21,47,82))
        d.text((92,y+24),str(i+1),font=font(50,"bold"),fill=BLUE)
        block(d,text,170,y+25,805,step-52,48,26)
    block(d,"Fikrinizi bizə yazın",64,1510,952,76,44,30,WHITE)
    footer(d,p["source"],1630)
    return im

def carousel(p):
    images=[]
    total=len(p["items"])+1
    for i in range(total):
        im,d=base(p,1350)
        d.text((64,235),"İZAHLI XƏBƏR" if i else "NƏ BİLMƏLİYİK?",font=font(36,"bold"),fill=BLUE)
        d.text((900,235),f"{i+1}/{total}",font=font(32,"bold"),fill=MUTED)
        if i==0:
            block(d,p["title"],64,380,952,560,84,42)
            d.text((64,1000),"Davamı üçün sürüşdürün",font=font(37,"bold"),fill=BLUE)
        else:
            block(d,p["title"],64,310,952,180,43,28,MUTED)
            d.rounded_rectangle((64,510,1016,1080),radius=32,fill=(20,43,78))
            block(d,p["items"][i-1],105,565,870,465,64,30)
        footer(d,p["source"],1150)
        images.append(im)
    return images

def build(e,pending,F):
    p=e["growth"]
    # Signature and freshness checked at receipt. An accepted queued draft may
    # legitimately be rendered later, so validate its contents at its timestamp.
    validate(p,p["ts"])
    set_brand(p["brand"])
    kind=p["kind"];base_id=e["id"]
    body="\n\n".join([p["title"]]+[f"{i}. {x}" for i,x in enumerate(p["items"],1)])
    credit="Mənbə: "+p["source"]
    caption=body+"\n\n"+credit+"\n\n#"+BRANDS[p["brand"]]+" #Azərbaycan #Bakı"
    level,_=risk(body)
    post=dict(id=base_id+{"story":"-s","carousel":"-k","digest":"-r"}[kind],
              created=datetime.now(timezone.utc).isoformat(),status="pending",
              account=p["brand"],headline=p["title"],summary=" ".join(p["items"])[:300],
              category="CƏMİYYƏT",source_note=credit,caption=caption,tg_caption=body,
              trend_source=True,sensitive=level>=3,growth_post=True,
              link="",voiceover="")
    F.POSTS_DIR.mkdir(parents=True,exist_ok=True)
    note=("⚠️ Həssas məzmunu əl ilə yoxla.\n" if level>=3 else "")
    note+=" | "+BRANDS[p["brand"]]+" | Hələ paylaşılmayıb"
    if kind=="story":
        from control_state import enabled as control_enabled
        import story_visual
        media=(e.get("media") or [])
        if media:F.download_media(e)
        src=media[0].get("file") if media else None
        style=e.get("story_style","city")
        post.update(kind="story")
        data={"caption":"STORY"+note+"\nReal səsvermə stikeri: Instagram-da əl ilə əlavə et.","reply_markup":F.buttons("","story",post["id"])}
        if control_enabled() and not src:
            post.update(story_design=p,story_style=style,story_root=e.get("story_root",post["id"]))
            # Existing approval button plus a safe regeneration button.
            kb=json.loads(data["reply_markup"])
            kb["inline_keyboard"].insert(0,[{"text":"🔄 Dizaynı dəyiş","callback_data":"ccstyle:"+post["id"]}])
            data["reply_markup"]=json.dumps(kb)
        if src and media[0]["type"]=="video":
            F.VIDEOS_DIR.mkdir(parents=True,exist_ok=True)
            stamp=datetime.now(timezone.utc).astimezone(__import__("zoneinfo").ZoneInfo("Asia/Baku")).strftime("%Y%m%d-%H%M%S")
            path=F.VIDEOS_DIR/(stamp+"-"+post["id"]+".mp4")
            story_visual.video(p,src,path,style)
            post["video"]=path.name
            with path.open("rb") as f:ok=F.tg_post("sendVideo",dict(data,supports_streaming="true"),files={"video":f})
        else:
            path=F.POSTS_DIR/(post["id"]+".jpg")
            (story_visual.render(p,style,src) if control_enabled() or src else story(p)).save(path,quality=92)
            post["image"]=path.as_posix()
            with path.open("rb") as f:ok=F.tg_post("sendPhoto",data,files={"photo":f})
        if not ok:raise RuntimeError("Story önizləməsi göndərilmədi")
        e["media"]=[]
    elif kind=="carousel":
        post.update(kind="carousel",items=[])
        images=carousel(p)
        for i,im in enumerate(images,1):
            path=F.POSTS_DIR/(post["id"]+f"-{i}.jpg");im.save(path,quality=92)
            post["items"].append({"type":"image","path":path.as_posix()})
            with path.open("rb") as f:
                if not F.tg_post("sendPhoto",{"caption":f"KARUSEL {i}/{len(images)}"+note},files={"photo":f}):
                    raise RuntimeError("Karusel önizləməsi göndərilmədi")
        post["image"]=post["items"][0]["path"]
        if not F.tg_post("sendMessage",{"text":caption+"\n\nBütün slaydları yoxla. Son paylaşım:",
                 "reply_markup":json.dumps({"inline_keyboard":F.share_rows(post["id"],"carousel")})}):
            raise RuntimeError("Karusel paylaşım düymələri göndərilmədi")
    else:
        F.VIDEOS_DIR.mkdir(parents=True,exist_ok=True)
        stamp=datetime.now(timezone.utc).astimezone(__import__("zoneinfo").ZoneInfo("Asia/Baku")).strftime("%Y%m%d-%H%M%S")
        path=F.VIDEOS_DIR/(stamp+"-"+post["id"]+".mp4")
        script=" ".join(f"{i}. {x.rstrip('.!?')}." for i,x in enumerate(p["items"],1))
        # Reuses current TTS; if unavailable, shows the same headline sequence silently.
        import build_video as BV
        BV.TTS_PURPOSE="reel"
        res=F.make_video("GÜNÜN XƏBƏRLƏRİ",p["title"],"",BRANDS[p["brand"]],str(path),
                        voiceover=script, growth_digest=p["items"],sensitive=level>=3)
        if not res:
            res=F.make_video("GÜNÜN XƏBƏRLƏRİ",p["title"],"",BRANDS[p["brand"]],str(path),
                             voiceover=script,growth_digest=p["items"],silent=True,sensitive=level>=3)
        if not res:raise RuntimeError("Günün icmalı hazırlanmadı")
        post.update(kind="reel",video=path.name,voiceover=script)
        cover=path.with_suffix(".jpg")
        if F.extract_frame(path,cover,0.7):post["cover"]=cover.name
        with path.open("rb") as f:
            ok=F.tg_post("sendVideo",{"caption":"GÜNÜN İCMALI"+note+"\n"+res["model"],
                      "supports_streaming":"true","reply_markup":json.dumps({"inline_keyboard":F.share_rows(post["id"],"carousel")})},files={"video":f})
        if not ok:raise RuntimeError("İcmal önizləməsi göndərilmədi")
        F.notify(caption)
    pending.append(post)
    e["status"]="built"
    e.pop("growth",None)
