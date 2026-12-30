"""Local-only SMART DESIGN 2.0 rendering helpers. No model/API dependencies."""
import json
import re
import subprocess
from PIL import Image, ImageDraw, ImageOps, ImageStat, ImageFilter

NAVY = (9, 24, 56)
DEEP = (4, 12, 30)
LIGHT_BLUE = (161, 204, 255)
# Vertical Reels UI: reserve the right control strip and lower caption area.
REEL_MEDIA = (0, 250, 1080, 930)
REEL_RIGHT = 900
REEL_FOOTER = 1450
REEL_TAG = 1090
REEL_HEAD = 1158

def load_photo(path):
    with Image.open(path) as im:
        return ImageOps.exif_transpose(im).convert("RGB")

def contain_rect(source, area):
    """Largest aspect-preserving rectangle, even for tiny source images."""
    w, h = source
    x0, y0, x1, y1 = area
    if min(w, h, x1-x0, y1-y0) <= 0:
        raise ValueError("Invalid media dimensions")
    s = min((x1-x0)/w, (y1-y0)/h)
    fw, fh = min(x1-x0, max(1, round(w*s))), min(y1-y0, max(1, round(h*s)))
    x, y = x0+(x1-x0-fw)//2, y0+(y1-y0-fh)//2
    return x, y, x+fw, y+fh

def place_photo(im, size, area=None, fill=DEEP):
    im = ImageOps.exif_transpose(im).convert("RGB")
    area = area or (0, 0, *size)
    rect = contain_rect(im.size, area)
    x,y,r,b = rect
    canvas = Image.new("RGB", size, fill)
    canvas.paste(im.resize((r-x,b-y), Image.Resampling.LANCZOS), (x,y))
    return canvas, rect

def video_size(path):
    """Account for display aspect and rotation; fallback never crops."""
    try:
        p = subprocess.run(["ffprobe","-v","error","-select_streams","v:0",
                            "-show_streams","-of","json",str(path)],
                           capture_output=True, text=True, timeout=20, check=True)
        s = json.loads(p.stdout)["streams"][0]
        w,h = int(s["width"]), int(s["height"])
        sar = s.get("sample_aspect_ratio","1:1").split(":")
        if len(sar)==2 and int(sar[0])>0 and int(sar[1])>0:
            w=max(1, round(w*int(sar[0])/int(sar[1])))
        rot = next((v.get("rotation",0) for v in s.get("side_data_list",[]) if "rotation" in v),
                   s.get("tags",{}).get("rotate",0))
        if int(rot)%180 == 90:
            w,h=h,w
        return w,h
    except Exception:
        return None

def reel_area(source):
    """Use the complete available width; reserve no fixed short media slot."""
    if not source:return (0,0,1080,1520)
    ratio=source[0]/source[1]
    if ratio<=0.80:return (0,0,1080,1920)
    # Landscape media is centred higher, with text following immediately.
    # Square and portrait-like media can extend behind the lower text.
    h=min(1510,round(1080/ratio))
    top=max(110, min(320, (1180-h)//2))
    # FFmpeg YUV padding needs even offsets and dimensions.
    top=top//2*2
    h=max(2,h//2*2)
    return (0,top,1080,top+h)

def editorial_background(im,size):
    """Continuous brand-tinted colour gradient, NOT blurred/duplicated footage."""
    w,h=size
    sample=im.convert("RGB").resize((24,24))
    def tint(box, strength):
        rgb=ImageStat.Stat(sample.crop(box)).median
        return tuple(round(DEEP[i]*(1-strength)+rgb[i]*strength) for i in range(3))
    # Richer editorial colours rather than an almost-black empty slab.
    # Limit brightness so white and light-blue headlines stay legible.
    def balanced(rgb):
        rgb=tuple(max(v,base) for v,base in zip(rgb,(19,31,56)))
        scale=min(1.0,105/max(rgb))
        return tuple(round(v*scale) for v in rgb)
    if h/w>=1.7:
        top=balanced(tint((0,0,24,5),.45))
        mid=balanced(tint((0,8,24,20),.60))
        bottom=balanced(tint((0,19,24,24),.47))
    else:
        # Preserve the already-approved 4:5 photo-post design.
        top=tint((0,0,24,5),.35)
        mid=tint((0,8,24,20),.46)
        bottom=tint((0,19,24,24),.29)
    col=Image.new("RGB",(1,h))
    for y in range(h):
        t=y/max(1,h-1)
        a,b,f=(top,mid,t/.52) if t<.52 else (mid,bottom,(t-.52)/.48)
        col.putpixel((0,y),tuple(round(x+(z-x)*f) for x,z in zip(a,b)))
    return col.resize(size)

def editorial_photo(im,size=(1080,1920),area=None):
    """Fit uncropped source over a coordinated, non-photographic background."""
    im=ImageOps.exif_transpose(im).convert("RGB")
    rect=contain_rect(im.size,area or (0,0,*size))
    x,y,r,b=rect
    canvas=editorial_background(im,size)
    canvas.paste(im.resize((r-x,b-y),Image.Resampling.LANCZOS),(x,y))
    return canvas,rect

def split_portrait_collage(im, soft_separator=False):
    """Only split a wide, visibly separated pair of portrait images.
    The near-centre white/black separator must be continuous. No face inference,
    no split for ordinary landscape photos. Every column stays in one panel.
    """
    w,h=im.size
    if w<100 or not 1.25<=w/h<=2.1:return None
    # Keep original horizontal resolution, sample 100 rows for separator.
    samp=im.convert("RGB").resize((w,100))
    pix=samp.load()
    # Both panels must also have a warm-toned subject-sized region near
    # the top half; a random architectural divider alone is not enough.
    for left,right in ((0,w//2),(w//2,w)):
        sample=samp.crop((left,0,right,65)).resize((32,32))
        tones=sum(1 for r,g,b in sample.getdata() if r>72 and r>=g and r-b>=10 and g>=b-5 and r-g<=100)
        if tones<32:return None
    for x in sorted(range(int(w*.46),int(w*.54)),key=lambda q:abs(q-w/2)):
        if x<3 or x>w-4:continue
        colors=[pix[x,y] for y in range(100)]
        light=sum(min(c)>=220 and max(c)-min(c)<=18 for c in colors)
        dark=sum(max(c)<=30 for c in colors)
        # Story-only tolerance for a thin antialiased bright separator.
        if soft_separator:
            light=max(light,sum(min(c)>=170 and max(c)-min(c)<=30 and sum(c)/3>=205 for c in colors))
        if max(light,dark)<(90 if soft_separator else 94):continue
        # Thin separator must contrast with BOTH neighbouring panels.
        offset=max(3,round(w*.012))
        if x-offset<0 or x+offset>=w:continue
        differences=[]
        for side in (-offset,offset):
            differences.append(sum(sum(abs(a-b) for a,b in zip(pix[x,y],pix[x+side,y]))/3>35 for y in range(100)))
        if min(differences)<(80 if soft_separator else 60):continue
        return im.crop((0,0,x,h)),im.crop((x,0,w,h))
    return None

def media_rect(source, size):
    """Uncropped foreground; locate landscape content above the headline."""
    w,h=size
    x0,y0,x1,y1=contain_rect(source,(0,0,w,h))
    fw,fh=x1-x0,y1-y0
    if (fw,fh)==(w,h):return (0,0,w,h)
    # Align the bottom of wide media near the safe title zone.
    # 9:16 titles begin near y=1090; 4:5 captions begin higher.
    limit=int(h*(.55 if h/w>=1.7 else .64))
    y=min((h-fh)//2,max(0,limit-fh))
    return (x0,y,x0+fw,y+fh)

def blurred_photo(im,size=(1080,1920),area=None):
    """Only the background is enlarged/blurred. Every foreground edge remains."""
    im=ImageOps.exif_transpose(im).convert("RGB")
    rect=contain_rect(im.size,area) if area else media_rect(im.size,size)
    x,y,r,b=rect
    if rect==(0,0,*size):
        return im.resize(size,Image.Resampling.LANCZOS),rect
    # Low-resolution background is faster and avoids identifiable repeated faces.
    small=(max(2,size[0]//6),max(2,size[1]//6))
    bg=ImageOps.fit(im,small,Image.Resampling.LANCZOS).filter(ImageFilter.GaussianBlur(9))
    bg=bg.resize(size,Image.Resampling.BILINEAR)
    bg=Image.blend(bg,Image.new("RGB",size,DEEP),.13)
    bg.paste(im.resize((r-x,b-y),Image.Resampling.LANCZOS),(x,y))
    return bg,rect

def blurred_video_filter(width,height,fps=None,pixel_format="yuv420p"):
    """Moving blurred backdrop from each actual frame; intact foreground.

    No crop applies to the visible original. Only the blurred copy fills
    the canvas. Equal-aspect source covers the canvas naturally.
    """
    bw,bh=max(2,(width//6)//2*2),max(2,(height//6)//2*2)
    limit=int(height*(.55 if height/width>=1.7 else .64))
    chain=("scale='max(2,trunc(iw*if(gt(sar,0),sar,1)/2)*2)':ih,setsar=1")
    if fps:chain+=f",fps={fps}"
    chain+=(",split=2[safe_bg][safe_fg];"
            f"[safe_bg]scale={bw}:{bh}:force_original_aspect_ratio=increase:force_divisible_by=2,"
            f"crop={bw}:{bh},gblur=sigma=9,eq=brightness=-0.035:saturation=0.9,"
            f"scale={width}:{height},setsar=1[safe_back];"
            f"[safe_fg]scale={width}:{height}:force_original_aspect_ratio=decrease:force_divisible_by=2,"
            f"setsar=1[safe_front];[safe_back][safe_front]"
            f"overlay=x='(W-w)/2':y='min((H-h)/2,max(0,{limit}-h))':shortest=1,"
            f"setsar=1,format={pixel_format}")
    return chain

# Backward-safe names: no old call can crop the foreground.
def full_bleed_photo(im,size=(1080,1920)):
    return blurred_photo(im,size)

def full_bleed_filter(width,height,fps=None,pixel_format="yuv420p"):
    return blurred_video_filter(width,height,fps,pixel_format)

def contain_filter(width, height, area=None, fps=None, pixel_format="yuv420p"):
    """FFmpeg fit/pad, not crop/blur. Normalise SAR before fitting."""
    x,y,r,b = area or (0,0,width,height)
    aw,ah = r-x,b-y
    # force_divisible_by=2 is supported by the existing FFmpeg runners.
    # First normalise anamorphic input to square pixels.
    chain = ("scale='max(2,trunc(iw*sar/2)*2)':ih,setsar=1,"
             f"scale={aw}:{ah}:force_original_aspect_ratio=decrease:force_divisible_by=2,"
             f"pad={aw}:{ah}:(ow-iw)/2:(oh-ih)/2:color=0x040c1e")
    if (x,y,aw,ah)!=(0,0,width,height):
        chain += f",pad={width}:{height}:{x}:{y}:color=0x040c1e"
    chain += ",setsar=1"
    if fps: chain += f",fps={fps}"
    return chain + f",format={pixel_format}"

# Conservative text-only rule: never try to identify a person from a face.
# Official news disables only the watermark; the Azerbaijani president disables all branding.
_OFFICIAL_VISUAL_RX=re.compile(
    r"\b(?:siyas\w*|prezident\w*|dövlət\s+(?:başç\w*|lider\w*|rəhbər\w*|rəsm\w*|orqan\w*|təhlükəsizli[ky]\w*)|"
    r"baş\s+nazir\w*|nazir\w*|hökumət\w*|deputat\w*|parlament\w*|milli\s+məclis\w*|"
    r"səfir\w*|diplomat\w*|icra\s+(?:hakimiyyət\w*|başç\w*)|qubernator\w*|"
    r"prokuror\w*|məhkəmə\w*|general\w*|admiral\w*|polkovnik\w*|"
    r"polis\w*|ordu\w*|silahlı\s+qüvvə\w*|hərbi\s+(?:rəhbər\w*|komandan\w*|qulluqçu\w*)|"
    r"məmur\w*|rəsmi\s+(?:şəxs\w*|nümayəndə\w*)|dövlət\s+qulluqçu\w*|baş\s+komandan\w*|hərbçi\w*|baş\s+qərargah\w*|"
    r"güc\s+orqan\w*|sərhəd\s+xidmət\w*|təhlükəsizli[ky]\w*\s+xidmət\w*|"
    r"komitə\s+sədr\w*|partiya\s+(?:sədr\w*|lider\w*)|xarici\s+işlər|xin|dtx|dsx)\b",
    re.IGNORECASE)

def _az_fold(value):
    return str(value or "").replace("İ","i").replace("I","ı").casefold()

def official_visual(category="",*texts):
    cat=_az_fold(category)
    if any(x in cat for x in ("siyasət","siyaset","politic","rəsmi","hüquq","ordu","hərbi","təhlükəsizlik")):
        return True
    return bool(_OFFICIAL_VISUAL_RX.search(" ".join(_az_fold(t) for t in texts)) or re.search(r"\bDİN\b", " ".join(str(t or "") for t in texts)))

# Match the current Azerbaijani president by full name or explicit national office.
# A bare "Prezident" is never enough for the complete branding exception.
_PRESIDENT_AZ_RX=re.compile(
    r"\b(?:[iı]lham\s+(?:heydər\s+oğlu\s+)?[əae]l[iı]yev\w*|"
    r"azərbaycan(?:ın)?\s+(?:respublikasının\s+)?(?:prezident\w*|dövlət\s+başç\w*)|"
    r"azerbaijani\s+president|president\s+of\s+azerbaijan|"
    r"ильхам\s+алиев\w*|президент\s+азербайджана)\b", re.IGNORECASE)
_BRAND_TEXT_FIELDS=("headline","summary","hook","voiceover","raw_text","caption","caption_text","tg_caption")

def president_visual(*texts):
    return bool(_PRESIDENT_AZ_RX.search(" ".join(_az_fold(t) for t in texts)))

def president_entry(entry):
    # Do not interpret the old 2.6 no_brand flag as a presidential match.
    return bool(entry.get("president_brandless")) or president_visual(*(entry.get(k,"") for k in _BRAND_TEXT_FIELDS))

def official_entry(entry):
    # Old no_brand records remain watermark-free, but regain header/decor/outro.
    return bool(entry.get("no_brand") or entry.get("no_watermark")) or president_entry(entry) or official_visual(
        entry.get("category"),*(entry.get(k,"") for k in _BRAND_TEXT_FIELDS))

def title_cap(text, maximum):
    n=len(text.split())
    return maximum if n<=7 else round(maximum*0.92) if n<=12 else round(maximum*0.82)

def handle(brand):
    return "@bakuzoom" if brand=="bz" else "@reportbaku"

def watermark_geometry(img, rect, f, avoid=()):
    """Prefer safe edge areas. Refuse skin-like or very detailed areas."""
    x0,y0,x1,y1=rect
    d=ImageDraw.Draw(img)
    box=d.textbbox((0,0),"@reportbaku",font=f,stroke_width=1)
    tw,th=box[2]-box[0]+8,box[3]-box[1]+10
    if x1-x0<tw+20 or y1-y0<th+20:return None
    xs=[x0+16,x1-tw-16]
    ys=[y0+int((y1-y0)*v) for v in (.10,.22,.39,.57,.72,.86)]
    best=None
    for x in xs:
        for yy in ys:
            y=max(y0+8,min(y1-th-8,yy))
            region=(x,y,x+tw,y+th)
            if any(x<a[2] and x+tw>a[0] and y<a[3] and y+th>a[1] for a in avoid):continue
            # Look beyond the lettering itself to avoid clipping a nearby face.
            sample=img.crop((max(x0,x-15),max(y0,y-22),min(x1,x+tw+15),min(y1,y+th+22))).resize((32,16)).convert("RGB")
            stat=ImageStat.Stat(sample.convert("L"))
            pix=list(sample.getdata())
            skin=sum(1 for r,g,b in pix if r>72 and r>=g and r-b>=10 and g>=b-5 and r-g<=100)/len(pix)
            if skin>.08 or stat.stddev[0]>54:continue
            # Avoid the outermost cropped-by-UI edge; choose least detail.
            cost=stat.stddev[0]+200*skin
            if best is None or cost<best[0]:best=(cost,region)
    return best[1] if best else None

def watermark_layers(text, f, size):
    """Compact text only; no opaque square. Alpha ~30%, outline for contrast."""
    layers=[]
    for fg,stroke in (((255,255,255,88),(0,0,0,60)),((5,16,37,92),(255,255,255,62))):
        layer=Image.new("RGBA",size)
        d=ImageDraw.Draw(layer)
        d.text((4,4),text,font=f,fill=fg,stroke_width=1,stroke_fill=stroke,anchor="lt")
        layers.append(layer)
    return layers

def paste_watermark(img, rect, layers):
    if rect is None:return
    mean=ImageStat.Stat(img.crop(rect).convert("L").resize((8,4))).mean[0]
    layer=layers[1 if mean>155 else 0]
    img.paste(layer,rect[:2],layer)

def watermark(img, rect, brand, font, avoid=()):
    f=font(31,"semibold")
    pos=watermark_geometry(img,rect,f,avoid)
    if pos:
        paste_watermark(img,pos,watermark_layers(handle(brand),f,(pos[2]-pos[0],pos[3]-pos[1])))
    return img
