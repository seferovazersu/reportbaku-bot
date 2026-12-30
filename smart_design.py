"""Local-only SMART DESIGN 2.0 rendering helpers. No model/API dependencies."""
import json
import subprocess
from PIL import Image, ImageDraw, ImageOps, ImageStat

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
    # Vertical media gets the full canvas; wide/square lives in a dedicated
    # large space above captions/headline. Never crop or zoom into source.
    if source and source[0]/source[1] <= 0.80:
        return (0,0,1080,1920)
    if source and source[0]/source[1] < 1.45:
        # Square-ish media benefits from a taller viewport, but the
        # lower caption may overlap slightly; header reserves the top.
        return (0,190,1080,1020)
    return REEL_MEDIA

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

def title_cap(text, maximum):
    n=len(text.split())
    return maximum if n<=7 else round(maximum*0.92) if n<=12 else round(maximum*0.82)

def handle(brand):
    return "@bakuzoom" if brand=="bz" else "@reportbaku"

def watermark_geometry(img, rect, f, avoid=()):
    """Choose a quiet edge region within the actual image, not padded margins.
    This is a deterministic brightness/detail/skin-colour heuristic, not face AI.
    """
    x0,y0,x1,y1=rect
    d=ImageDraw.Draw(img)
    box=d.textbbox((0,0),"@reportbaku",font=f,stroke_width=1)
    tw,th=box[2]-box[0]+8,box[3]-box[1]+10
    if x1-x0<tw+16 or y1-y0<th+16:return None
    xs=[x0+12,x1-tw-12]
    ys=[y0+int((y1-y0)*v) for v in (.22,.39,.57,.72)]
    best=None
    for x in xs:
        for yy in ys:
            y=max(y0+8,min(y1-th-8,yy))
            region=(x,y,x+tw,y+th)
            if any(x<a[2] and x+tw>a[0] and y<a[3] and y+th>a[1] for a in avoid):continue
            sample=img.crop(region).resize((24,8)).convert("RGB")
            stat=ImageStat.Stat(sample.convert("L"))
            pix=list(sample.getdata())
            skin=sum(1 for r,g,b in pix if r>90 and r>g*1.08 and g>b*1.05 and r-b>18)/len(pix)
            cost=stat.stddev[0]+70*skin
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
