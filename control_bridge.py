"""Only called after existing bot identity verification; no publishing action."""
from news_bridge import BridgeError, transfer_media
import control_state as S
from growth_payload import make
def receive(P,m,pending,by_id,touched):
    if not S.enabled():return
    try:p=S.decode(P.ND_TOKEN,m["text"])
    except BridgeError:return
    if p["type"]=="setting":
        if S.set_preference(pending,p["key"],p["value"],p["stamp"]):
            item=S.record(pending);by_id[item["id"]]=item;P.save(pending)
            P.notify("✅ "+S.LABELS[p["key"]]+": "+("aktiv" if p["value"] else "söndürülüb"))
        return
    if p["type"]=="story" and not S.preference("story",pending):
        P.notify("Story köməkçisi söndürülüb.");return
    from datetime import datetime,timezone,timedelta
    stamp=datetime.fromtimestamp(p["stamp"]/10**9,timezone(timedelta(hours=4))).strftime("%Y%m%d-%H%M%S")
    eid=stamp+"-cc-"+p["ref"]
    if eid in by_id or any(e.get("control_ref")==p["ref"] or str(e.get("id","")).startswith(eid+"-") for e in pending):return
    e=P._new_custom_entry_base(p["text"])
    e.update(id=eid,account=p["brand"],acc_asked=True,control_entry=True,control_ref=p["ref"],media=[])
    if p["media"]:
        try:e["media"].append(transfer_media(P.ND_TOKEN,P.TG_TOKEN,P.TG_CHAT,p["media"],eid,label="Redaksiya materialı"))
        except BridgeError:
            P.notify("⚠️ Material ötürülmədi. Media 20 MB limitini aşmamalıdır. Yenidən cəhd et.");return
    if p["type"]=="story":
        e.update(growth=make(p["brand"],"story",p["text"],p["items"],"Redaksiya sorğusu",p["stamp"]/10**9),story_style=p["style"],status="building",raw_text="")
    elif p["format"]=="photo":
        e.update(status="building",want_post=True,want_reel=False)
    else:
        # Preserve existing sound choices; do not auto-select sound.
        e.update(status="awaiting_media",control_reel=True)
        touched.setdefault("entries",{})[eid]=e
    pending.append(e);by_id[eid]=e;P.save(pending)
    P.notify("✅ Redaksiya qaralaması qəbul edildi. Hələ yayımlanmayıb.")


def change_style(P,cq,post,pending,by_id):
    # Only generated backgrounds can be replaced without requesting another file.
    if not S.enabled() or post.get("kind")!="story" or not post.get("story_design"):
        P.answer(cq,"Bu Story üçün yeni fonu menyudan seç.");return
    p=post["story_design"];styles=["city","night","light"]
    style=styles[(styles.index(post.get("story_style","city"))+1)%len(styles)]
    base=post.get("story_root",post["id"])
    eid=base+"-"+style
    if eid in by_id:
        P.answer(cq,"Bu dizayn artıq növbədədir.");return
    e=P._new_custom_entry_base(p["title"])
    e.update(id=eid,account=p["brand"],acc_asked=True,status="building",control_entry=True,
             growth=make(p["brand"],"story",p["title"],p["items"],p["source"]),
             story_style=style,story_root=base,raw_text="")
    pending.append(e);by_id[eid]=e;P.save(pending)
    P.answer(cq,"Yeni dizayn hazırlanır. Köhnə önizləmə saxlanılır.")
