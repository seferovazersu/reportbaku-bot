"""Original offline illustrated backgrounds and a readable Story overlay."""
import random, math, subprocess, tempfile
from pathlib import Path
from PIL import Image, ImageDraw, ImageOps, ImageFilter
from make_post import draw_topbar, baku_today, set_brand, font
from smart_design import load_photo, blurred_photo, blurred_video_filter
W,H=1080,1920
PALETTES={"city":((46,96,142),(227,156,112),(24,58,81)),
          "night":((8,19,55),(72,61,113),(16,35,64)),
          "light":((63,142,183),(242,201,141),(36,89,105))}
def illustration(style="city"):
    a,b,c=PALETTES.get(style,PALETTES["city"])
    im=Image.new("RGB",(W,H));d=ImageDraw.Draw(im)
    for y in range(H):
        t=min(1,y/1250);d.line((0,y,W,y),fill=tuple(round(x+(z-x)*t) for x,z in zip(a,b)))
    # Layered silhouettes, warm windows and water reflections; not a documentary photo.
    r=random.Random(47);d.ellipse((730,230,875,375),fill=(255,220,167))
    for layer in range(3):
        x=-25
        while x<W:
            width=r.randint(42,120);height=r.randint(75,390)+layer*34
            bottom=1120+layer*95;y=bottom-height
            col=tuple(max(0,min(255,v+35-layer*13)) for v in c)
            d.rectangle((x,y,x+width,bottom),fill=col)
            if layer==2:
                for wx in range(x+13,x+width-6,19):
                    for wy in range(y+20,bottom-12,30):
                        if r.random()<.5:d.rectangle((wx,wy,wx+6,wy+10),fill=(225,182,111))
            x+=width+r.randint(6,18)
    # Abstract curved towers set back from waterfront.
    for x,h,w in ((180,450,105),(315,565,130),(468,410,102)):
        y=1180-h
        pts=[(x,1180),(x+8,y+80),(x+w//2,y),(x+w,y+155),(x+w,1180)]
        d.polygon(pts,fill=(25,62,88))
        for yy in range(y+160,1100,35):d.line((x+14,yy,x+w-10,yy),fill=(100,154,171),width=2)
    d.rectangle((0,1370,W,H),fill=c)
    for i in range(120):
        yy=r.randint(1380,H);xx=r.randint(0,W);length=r.randint(12,110)
        d.line((xx,yy,min(W,xx+length),yy),fill=tuple(min(255,v+r.randint(7,30)) for v in c),width=r.randint(1,4))
    return im

def photo(path):
    return blurred_photo(load_photo(path),(W,H))[0]

def overlay(p,style="city",illustrative=False):
    from growth_render import block
    set_brand(p["brand"])
    im=Image.new("RGBA",(W,H),(0,0,0,0));d=ImageDraw.Draw(im)
    for y in range(H):
        alpha=int(170*max(0,1-y/650)+145*max(0,(y-860)/1060)+12)
        d.line((0,y,W,y),fill=(4,12,28,min(235,alpha)))
    from smart_design import official_visual, president_visual
    texts=(p.get("title",""),*(p.get("items") or []))
    no_brand=president_visual(*texts)
    no_watermark=no_brand or official_visual("",*texts)
    draw_topbar(im,baku_today(),show_brand=not no_brand)
    d.rounded_rectangle((58,238,1022,695),radius=36,fill=(7,18,36,150),outline=(120,166,220,80),width=2)
    accent=(105,189,255) if p["brand"]=="rb" else (255,189,113)
    d.text((93,292),"GÜNÜN SUALI",font=font(34,"bold"),fill=accent)
    block(d,p["title"],93,360,894,305,72,38)
    n=len(p["items"]);step=155 if n==4 else 170
    for i,item in enumerate(p["items"]):
        y=940+i*step
        d.rounded_rectangle((93,y,987,y+step-25),radius=24,fill=(14,34,60,210))
        d.text((120,y+24),chr(65+i),font=font(42,"bold"),fill=accent)
        block(d,item,188,y+28,760,step-55,46,24)
    d.text((93,1590),"Fikrinizi bizə yazın",font=font(36,"semibold"),fill=(255,255,255))
    if illustrative:d.text((64,1680),"İllüstrativ fon",font=font(25,"regular"),fill=(239,244,255))
    if not no_watermark:d.text((64,1730),"@reportbaku" if p["brand"]=="rb" else "@bakuzoom",font=font(30,"bold"),fill=(255,255,255))
    return im

def render(p,style="city",path=None):
    bg=photo(path) if path else illustration(style)
    layer=overlay(p,style,not path)
    bg.paste(layer,(0,0),layer)
    return bg

def video(p,src,out,style="city"):
    # 15-second silent question clip; never adds music or reuses source sound.
    with tempfile.TemporaryDirectory() as tmp:
        layer=Path(tmp)/"overlay.png";overlay(p,style,False).save(layer)
        flt="[0:v]"+blurred_video_filter(W,H,fps=24)+"[v];[v][1:v]overlay=0:0:format=auto,format=yuv420p[o]"
        r=subprocess.run(["ffmpeg","-y","-loglevel","error","-stream_loop","-1","-i",str(src),"-i",str(layer),"-filter_complex",flt,"-map","[o]","-t","15","-an","-c:v","libx264","-preset","veryfast","-crf","23","-movflags","+faststart",str(out)],capture_output=True,timeout=180)
        if r.returncode or not Path(out).is_file():raise RuntimeError("Video Story hazırlanmadı.")
