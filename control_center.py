"""One private admin keyboard. Stateless signed prompts survive GitHub runner restarts."""
import time, re, hmac
from news_bridge import BridgeError, visual_text, MAX_FILE, bot_id
import control_state as S

HOME="🏠 Əsas menyu"
MENU=[("🚀 Trend xəbərləri","trend"),("📩 İzləyici xəbərləri","inbox"),("📝 Xəbər hazırla","news"),("🛡️ Risk və redaktə","review"),("📲 Story hazırla","story"),("🖼️ Karusel hazırla","carousel"),("🎬 Reels hazırla","reel"),("📰 Günün xəbərləri","digest"),("📊 Səhifə statistikası","stats"),("🏙️ Bakı rubrikaları","city"),("🎄 Bayram dekorları","holiday"),("⚙️ Sistem ayarları","settings")]
NAMES=dict(MENU)
BRANDS={"rb":"ReportBaku","bz":"BakuZoom"}
HEADER="SMART CONTROL | CAVAB"
DONE=set()
def admin(N,m):
    return (m.get("chat",{}).get("type")=="private" and str(m.get("chat",{}).get("id"))==N.ADMIN and str(m.get("from",{}).get("id"))==N.ADMIN)
def button(label,action):
    return {"text":label,"callback_data":"cc2:"+action}
def send(N,text,rows=None,**kw):
    if rows is not None:kw["reply_markup"]={"inline_keyboard":rows+[[button("🏠 Əsas menyu","home")]]}
    return N.api("sendMessage",chat_id=int(N.ADMIN),text=text,**kw)
def home(N):
    keys=[[{"text":a[0]},{"text":b[0]}] for a,b in zip(MENU[::2],MENU[1::2])]
    keys.append([{"text":HOME},{"text":"❔ Kömək"},{"text":"Əvvəlki menyu"}])
    send(N,"SMART CONTROL CENTER | ReportBaku & BakuZoom\nAşağıdakı daimi menyudan bölmə seç. Düymələr News Desk növbəti dəfə işləyəndə cavab verir.",reply_markup={"keyboard":keys,"resize_keyboard":True,"is_persistent":True})
def help_menu(N):
    send(N,"Trend — mənbələrdən aktual xəbərlər.\nİzləyici xəbərləri — qəbul statistikası və əvvəlki kartlar.\nXəbər/Reels — öz materialını təsdiqə göndər.\nRisk — ilkin mətn yoxlaması.\nStory — foto/video fonlu sual.\nKarusel — 4–6 izahlı slayd.\nGünün xəbərləri — həmin gün yayımlanan son 5 fərqli xəbər.\nStatistika — mövcud SMM məlumatı.\nBakı rubrikaları — hazır sual ideyaları.\nAyarlar — istədiyin funksiyanı aç/söndür.",[[button("⚙️ Ayarlar","settings")]])
def choose(N,action):
    send(N,"Hansı səhifə üçün? ",[[button("📰 ReportBaku",action+"_rb"),button("🎪 BakuZoom",action+"_bz")]])
def settings(N):
    rows=[]
    for k,label in S.LABELS.items():
        active=S.preference(k)
        rows.append([button(("✅ " if active else "⏸ ")+label+" · "+("Söndür" if active else "Aktiv et"),"set_"+k+"_"+("0" if active else "1"))])
    send(N,"Sistem ayarları\nDəyişiklik əsas paylaşım botunda emal olunub GitHub-a saxlanandan sonra qüvvəyə minir. Mövcud GitHub Secrets dəyişmir.",rows)
def transmit(N,p):
    if not N.BRIDGE_ENABLED or not N.BRIDGE_TARGET_OK:raise BridgeError("Əsas bot ilə təhlükəsiz ötürmə aktiv deyil.")
    N.api("sendMessage",chat_id=N.APPROVAL_USERNAME,text=S.encode(N.TOKEN,p),link_preview_options={"is_disabled":True})
def prompt(N,action,brand,style="city"):
    explain={
      "story":"Sualı birinci sətirdə, 2–4 cavabı ayrı sətirlərdə yaz. İstəsən foto/video göndər və açıqlamasında eyni qaydada yaz. Öz və ya icazəli media olmalıdır.",
      "carousel":"Başlıq, mənbə, sonra 3–5 təsdiqlənmiş faktı ayrı sətirlərdə yaz.",
      "news":"Xəbər mətnini (40–3000 simvol), yaxud foto/videonu xəbər açıqlaması ilə göndər. Sonra formatı seçəcəksən.",
      "reel":"Video və xəbər açıqlaması (40–3000 simvol) göndər. Sonra əsas botda səs rejimini seçə bilərsən.",
      "review":"Yoxlanılacaq mətni və ya açıqlaması olan foto/videonu göndər."
    }[action]
    stamp=str(int(time.time()));code=f"{action}:{brand}:{style}:{stamp}";tag=S.sign(N.TOKEN,"prompt:"+N.ADMIN+":"+code)[:20]
    send(N,f"{HEADER}\n{BRANDS[brand]}\n{explain}\n\nBu mesaja cavab (Reply) olaraq göndər.\nKod: {code}:{tag}",reply_markup={"force_reply":True,"selective":False,"input_field_placeholder":"Mətni və ya medianı göndər"})
def read_prompt(N,m):
    r=m.get("reply_to_message") or {}
    if str(r.get("from",{}).get("id"))!=bot_id(N.TOKEN) or not r.get("from",{}).get("is_bot") or str(r.get("chat",{}).get("id"))!=N.ADMIN:return None
    text=str(r.get("text",""))
    if not text.startswith(HEADER):return None
    code=text.rpartition("\nKod: ")[2];parts=code.split(":")
    if len(parts)!=5:raise BridgeError("Köhnə sorğu. Menyudan yenisini aç.")
    action,brand,style,stamp,tag=parts
    if not stamp.isdigit() or not 0<=time.time()-int(stamp)<=86400 or not hmac.compare_digest(tag,S.sign(N.TOKEN,"prompt:"+N.ADMIN+":"+":".join(parts[:4]))[:20]):raise BridgeError("Sorğunun vaxtı keçib. Menyudan yenisini aç.")
    if brand not in BRANDS or style not in ("city","night","light") or action not in ("story","carousel","news","reel","review"):raise BridgeError("Sorğu uyğun deyil.")
    return action,brand,style
def extract_media(m):
    node=(m.get("photo") or [{}])[-1] if m.get("photo") else m.get("video")
    if not node:return None
    if (node.get("file_size") or 0)>MAX_FILE:raise BridgeError("Foto/video 20 MB-dan çoxdur.")
    return {"type":"photo" if m.get("photo") else "video","file_id":node["file_id"]}
def news_card(N,m,brand,action):
    mid=m["message_id"];tag=S.sign(N.TOKEN,f"choice:{N.ADMIN}:{brand}:{mid}")[:16]
    def b(label,fmt):return button(label,f"n:{brand}:{mid}:{fmt}:{tag}")
    rows=[[b("🖼 Foto post","photo"),b("🎬 Reels","reel")],[b("🛡 Risk və redaktə","review")],[b("❌ Ləğv et","skip")]]
    if action=="reel":rows[0]=[b("🎬 Reels hazırla","reel")]
    send(N,"Material alındı. Formatı seç. Son paylaşım əsas botda ayrıca təsdiqlənir.",rows,reply_parameters={"message_id":mid,"allow_sending_without_reply":False})
def review(N,brand,text,media=False):
    from smart_news import risk_report
    revised,changes,notes,warnings=N.edit(text,BRANDS[brand].lower())
    send(N,risk_report(text,brand,media=media)[:3900])
    send(N,"Redaktə təklifi:\n"+revised[:3000])
def on_reply(N,m,action,brand,style):
    text=str(m.get("text") or m.get("caption") or "")
    if action=="review":
        if not text.strip():raise BridgeError("Yoxlama üçün mətn lazımdır.")
        review(N,brand,text[:3000],bool(extract_media(m)));return
    if action in ("news","reel"):
        if not 40<=len(visual_text(text,multiline=True))<=3000:raise BridgeError("Mətn 40–3000 simvol olmalıdır. Yenidən həmin sorğuya cavab ver.")
        extract_media(m);news_card(N,m,brand,action);return
    lines=[visual_text(x) for x in text.splitlines() if visual_text(x)]
    if action=="carousel":
        if not 5<=len(lines)<=7 or len(lines[0])>140 or len(lines[1])>260 or any(len(x)>260 for x in lines[2:]):raise BridgeError("Başlıq, mənbə, 3–5 fakt yaz. Yenidən həmin sorğuya cavab ver.")
        import growth_news as G
        G.send_card(N,G.make(brand,"carousel",lines[0],lines[2:],lines[1]));return
    if not S.preference("story"):raise BridgeError("Story köməkçisi söndürülüb.")
    if not 3<=len(lines)<=5 or not 5<=len(lines[0])<=140 or any(not 2<=len(x)<=90 for x in lines[1:]):raise BridgeError("Sual 5–140, 2–4 cavab isə hər biri 2–90 simvol olmalıdır.")
    p={"type":"story","brand":brand,"style":style,"format":"story","text":lines[0],"items":lines[1:],"media":extract_media(m),"ref":S.sign(N.TOKEN,f"story:{N.ADMIN}:{m['message_id']}:{brand}")[:24]}
    transmit(N,p)
    send(N,"✅ Story önizləmə sorğusu əsas bota göndərildi. TEST workflow-u işə sal. Instagram-da hələ yayımlanmayıb.")
def handle(N,m):
    if not admin(N,m):return False
    text=str(m.get("text") or "").strip()
    if not S.enabled():
        if text in NAMES or text in (HOME,"❔ Kömək","Əvvəlki menyu"):
            send(N,"Yeni panel söndürülüb. Əvvəlki /panel və /growth komandaları işləyir.",reply_markup={"remove_keyboard":True})
            return True
        return False
    try:
        if text in (HOME,"/start","/panel","/growth","/menu"):
            home(N);return True
        if text=="❔ Kömək":help_menu(N);return True
        if text=="Əvvəlki menyu":N.smart_call(int(N.ADMIN),"menu");return True
        if text in NAMES:action(N,NAMES[text]);return True
        r=read_prompt(N,m)
        if r:on_reply(N,m,*r);return True
    except BridgeError as e:send(N,"⚠️ "+str(e));return True
    return False
def action(N,a):
    import growth_news as G
    if a=="home":home(N);return
    if a=="help":help_menu(N);return
    if a=="settings":settings(N);return
    if a=="holiday":
        send(N,"Bayram dekorları yalnız Reels üçündür. Təqvim rejimi saxlanılır.",[[button("🎄 Aktiv et","set_holiday_1"),button("Söndür","set_holiday_0")],[button("⚙️ Bütün ayarlar","settings")]]);return
    if a in ("trend","inbox"):
        if not N.SMART_ENABLED:raise BridgeError("SMART NEWS aktiv deyil.")
        if a=="trend":
            if S.override("trend") is False:raise BridgeError("Trend radarı söndürülüb. Ayarlardan aktiv et.")
            N.smart_call(int(N.ADMIN),"trend")
        else:N.smart_call(int(N.ADMIN),"inbox")
        return
    if a.startswith("set_"):
        _,k,v=a.split("_")
        if k not in S.LABELS or v not in ("0","1"):return
        transmit(N,{"type":"setting","key":k,"value":v=="1"})
        send(N,"Ayar sorğusu göndərildi: "+S.LABELS[k]+(" aktiv" if v=="1" else " söndürülür")+". Əsas TEST workflow-u işə sal. Sonra paneli yenidən aç.");return
    if a=="stats":
        send(N,"Statistika və hesabatlar",[[button("ReportBaku","stats_rb"),button("BakuZoom","stats_bz")],[button("Günlük hesabat","report"),button("Sistem vəziyyəti","status")],[{"text":"Tam SMM workflow","url":"https://github.com/seferovazersu/reportbaku-bot/actions/workflows/smm_pro.yml"}]]);return
    if a in ("report","status"):
        N.smart_call(int(N.ADMIN),"daily" if a=="report" else "status");return
    if a in ("news","reel","review","story","carousel","digest","city"):
        choose(N,a);return
    parts=a.split("_")
    if len(parts)<2 or parts[1] not in BRANDS:return
    kind,brand=parts[:2]
    if kind=="stats":
        N.smart_call(int(N.ADMIN),"smm_"+brand);return
    if kind=="digest":G.command(N,"gunun5",brand);return
    if kind=="city":G.city(N,brand);return
    if kind=="story":
        if not S.preference("story"):raise BridgeError("Story köməkçisi söndürülüb.")
        if len(parts)==2:
            send(N,"Story fonunu seç. Hazır fonlar orijinal illüstrasiyadır; öz foto və ya videonu da əlavə edə bilərsən.",[[button("🏙 Şəhər fonu",f"story_{brand}_city"),button("🌃 Gecə fonu",f"story_{brand}_night")],[button("☀️ İşıqlı fon",f"story_{brand}_light"),button("📷 Öz foto/video",f"story_{brand}_city")],[button("Hazır sual",f"template_{brand}")]]);return
        if parts[2] in ("city","night","light"):prompt(N,kind,brand,parts[2]);return
    if kind=="template":
        if not S.preference("story"):raise BridgeError("Story köməkçisi söndürülüb.")
        G.send_card(N,G.story_data(brand));return
    if kind in ("news","reel","review","carousel"):prompt(N,kind,brand)
def callback(N,q):
    if not S.enabled():return
    m=q.get("message") or {}
    if m.get("chat",{}).get("type")!="private" or str(m.get("chat",{}).get("id"))!=N.ADMIN or str(q.get("from",{}).get("id"))!=N.ADMIN:return
    a=str(q.get("data","")).removeprefix("cc2:")
    try:
        if a.startswith("n:"):
            _,brand,mid,fmt,tag=a.split(":")
            src=m.get("reply_to_message") or {}
            if brand not in BRANDS or fmt not in ("photo","reel","review","skip") or str(src.get("message_id"))!=mid or not admin(N,src) or not hmac.compare_digest(tag,S.sign(N.TOKEN,f"choice:{N.ADMIN}:{brand}:{mid}")[:16]):raise BridgeError("Material kartı etibarsızdır.")
            text=visual_text(src.get("text") or src.get("caption") or "",multiline=True)
            if fmt=="review":review(N,brand,text,bool(extract_media(src)));return
            if m.get("message_id") in DONE:return
            if fmt!="skip":
                transmit(N,{"type":"news","brand":brand,"style":"city","format":fmt,"text":text,"items":[],"media":extract_media(src),"ref":S.sign(N.TOKEN,f"own:{N.ADMIN}:{mid}:{brand}:{fmt}")[:24]})
            DONE.add(m.get("message_id"))
            N.finish_prompt(int(N.ADMIN),m["message_id"],"✅ Əsas bota göndərildi. TEST workflow-u işə sal." if fmt!="skip" else "❌ Ləğv edildi.")
            return
        action(N,a)
    except (BridgeError,ValueError) as e:send(N,"⚠️ "+str(e))
