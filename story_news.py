"""Dedicated 9:16 NEWS Story (independent of the Reels cover and growth Stories).

All source photos are fitted without cropping; clearly separated portrait
collages are reorganized vertically. Background only extends colour, not pixels.
"""
from pathlib import Path
from PIL import Image, ImageDraw, ImageChops
from make_post import (BRAND, MARGIN, font, fit_block, draw_lines, highlight_indices,
                       draw_topbar, draw_tag, az_upper, baku_today, clean_text,
                       gradient_mask, darken, branded_background, WHITE, MUTED, RED)
from smart_design import (load_photo, editorial_photo, editorial_background, contain_rect,
                          split_portrait_collage, watermark, title_cap, LIGHT_BLUE)

W,H=1080,1920
SAFE_TOP,SAFE_BOTTOM=180,1655
STORY_MARGIN=64

def _fit_paste(canvas, source, area):
    rect=contain_rect(source.size,area)
    x,y,r,b=rect
    # Extend colour only into unused side space. A 12-row colour palette
    # contains no recognizable copy of the photograph, and leaves all real
    # source pixels and proportions unchanged.
    scaled=source.resize((r-x,b-y),Image.Resampling.LANCZOS)
    for start,stop,side in ((0,x,"left"),(r,W,"right")):
        if stop<=start:continue
        sw=max(1,source.width//12)
        edge=source.crop((0,0,sw,source.height) if side=="left" else (source.width-sw,0,source.width,source.height))
        palette=edge.resize((1,12),Image.Resampling.BOX).resize((1,b-y),Image.Resampling.BILINEAR)
        colour=palette.resize((stop-start,b-y))
        base=canvas.crop((start,y,stop,b))
        mask=Image.new("L",(stop-start,1))
        for xx in range(stop-start):
            t=xx/max(1,stop-start-1)
            if side=="right":t=1-t
            mask.putpixel((xx,0),round(38+185*t))
        fill=Image.composite(colour,base,mask.resize((stop-start,b-y)))
        canvas.paste(fill,(start,y))
    canvas.paste(scaled,(x,y))
    return rect

def _story_canvas(src):
    """Return canvas, original source rectangles and layout class."""
    if src is None:
        return branded_background((W,H),base_y=H-4),[],"none"
    pair=split_portrait_collage(src,soft_separator=True)
    if pair:
        # Keep each portrait intact, vertically arranged. The lower headline
        # overlays the lower-body region instead of shrinking both portraits
        # into one short landscape row.
        canvas=editorial_background(src,(W,H))
        canvas.paste(editorial_background(pair[0],(W,960)),(0,0))
        canvas.paste(editorial_background(pair[1],(W,960)),(0,960))
        r1=_fit_paste(canvas,pair[0],(0,100,W,960))
        r2=_fit_paste(canvas,pair[1],(0,960,W,H))
        return canvas,[r1,r2],"duo"
    if src.width/src.height<=0.83:
        canvas,rect=editorial_photo(src,(W,H))
        return canvas,[rect],"portrait"
    # Enlarge square and wide photos to their maximum intact width.
    # Keep the image under the header, above the lower story text.
    height=min(1340,round(W*src.height/src.width))
    y=max(100,min(320,(1420-height)//2))
    canvas,rect=editorial_photo(src,(W,H),(0,y,W,y+height))
    return canvas,[rect],"wide"

def make_story_image(photo,category,headline,out,highlight=None,date=None,source_note="",summary=""):
    date=date or baku_today()
    headline=clean_text(headline) or "Xəbər"
    category=clean_text(category)
    source_note=clean_text(source_note)
    summary=clean_text(summary)
    src=None
    if photo and Path(photo).is_file():
        try:src=load_photo(photo)
        except (OSError,ValueError):pass
    if photo and src is None:
        raise ValueError("Story üçün şəkil oxunmadı")
    img,rects,layout=_story_canvas(src)
    d=ImageDraw.Draw(img)
    w=W-2*STORY_MARGIN
    words=headline.split()
    # In portrait/duo stories keep the title low; preserve the faces.
    # Wide stories use an additional concise, existing summary if distinct.
    show_summary=layout in ("wide","none") and summary and summary.casefold().strip(".!? ")!=headline.casefold().strip(".!? ")
    s_words=summary.split() if show_summary else []
    sfont,ssize,slines,strunc=fit_block(d,s_words,"regular",w,39,30,4,1.27,max_h=196)
    sh=len(slines)*int(ssize*1.27) if s_words else 0
    title_end=970 if layout=="duo" else 1575-(sh+24 if sh else 0)
    # Limit the duo title area so the second person's upper face stays visible.
    allowed=225 if layout=="duo" else 320
    hf,hs,hlines,htrunc=fit_block(d,words,"extrabold",w,title_cap(headline,83),38,5,1.10,max_h=allowed)
    hh=len(hlines)*int(hs*1.10)
    hy=title_end-hh
    tag_y=hy-67
    if layout=="wide" and rects:
        # Keep the wording near the image; avoid wasting the lower half.
        # Never push last line outside the safe text zone.
        desired=max(670,rects[0][3]+24)
        shift=min(0,desired-tag_y)
        tag_y+=shift;hy+=shift;title_end+=shift
    # One clear, low gradient. All body pixels remain in the canvas.
    lower=gradient_mask((W,H),max(280,tag_y-210),max(300,hy-22),0.0,0.84)
    tail=gradient_mask((W,H),1000,1170,1.0,0.0) if layout=="duo" else gradient_mask((W,H),SAFE_BOTTOM,1900,1.0,0.52)
    top=gradient_mask((W,H),90,355,0.72,0.0)
    for rect in rects:
        # As in Reels, omit only if every candidate could obscure a subject.
        watermark(img,rect,BRAND["mode"],font,[(0,0,W,295),(0,tag_y-18,W,1030),(0,1580,W,H)] if layout=="duo" else [(0,0,W,295),(0,tag_y-18,W,H)])
    shade=ImageChops.lighter(top,ImageChops.multiply(lower,tail))
    if layout=="duo":
        footshade=ImageChops.multiply(gradient_mask((W,H),1540,1600,0.0,0.74),gradient_mask((W,H),1650,1750,1.0,0.0))
        shade=ImageChops.lighter(shade,footshade)
    img=darken(img,shade)
    bar=Image.new("RGBA",(W,160))
    draw_topbar(bar,date)
    img.paste(bar,(0,120),bar)
    if category:draw_tag(img,STORY_MARGIN,tag_y,az_upper(category))
    d=ImageDraw.Draw(img)
    hits=highlight_indices(words,[clean_text(x) for x in (highlight or []) if isinstance(x,str)])
    draw_lines(d,STORY_MARGIN,hy,words,hlines,hf,hs,1.10,
               lambda i: LIGHT_BLUE if i in hits else WHITE,htrunc)
    if sh:
        draw_lines(d,STORY_MARGIN,title_end+24,s_words,slines,sfont,ssize,1.27,
                   lambda i:(235,241,252),strunc)
    # Story footer intentionally independent of fixed Reels footer.
    fy=1608
    txt=source_note or ("BAKUZOOM · BAKININ GÜNDƏLİK ÜZÜ." if BRAND["mode"]=="bz" else "HADİSƏLƏRİN DOĞRU ÜZÜ.")
    fs=24
    while fs>17 and d.textlength(txt,font=font(fs,"semibold"))>w-22:fs-=1
    sf=font(fs,"semibold")
    while txt and d.textlength(txt+"…",font=sf)>w-22:txt=txt[:-1]
    if txt!=(source_note or ("BAKUZOOM · BAKININ GÜNDƏLİK ÜZÜ." if BRAND["mode"]=="bz" else "HADİSƏLƏRİN DOĞRU ÜZÜ.")):txt=txt.rstrip()+"…"
    d.rectangle((STORY_MARGIN,fy+3,STORY_MARGIN+6,fy+27),fill=RED)
    d.text((STORY_MARGIN+15,fy),txt,font=sf,fill=MUTED)
    Path(out).parent.mkdir(parents=True,exist_ok=True)
    img.save(out,quality=94,subsampling=0)
    return out
