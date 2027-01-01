"""Dedicated 9:16 NEWS Story (independent of the Reels cover and growth Stories).

Original photos remain intact with a soft photo-derived background.
"""
from pathlib import Path
from PIL import Image, ImageDraw, ImageChops
from make_post import (BRAND, MARGIN, font, fit_block, fit_headline, draw_lines, highlight_indices,
                       draw_topbar, draw_tag, az_upper, baku_today, clean_text,
                       gradient_mask, darken, branded_background, WHITE, MUTED, RED)
from smart_design import (load_photo, blurred_photo,
                          watermark, title_cap, LIGHT_BLUE, official_visual, president_visual)

W,H=1080,1920
SAFE_TOP,SAFE_BOTTOM=180,1655
STORY_MARGIN=64

def _story_canvas(src):
    """Return canvas, original source rectangles and layout class."""
    if src is None:
        return branded_background((W,H),base_y=H-4),[],"none"
    canvas,rect=blurred_photo(src,(W,H))
    return canvas,[rect],"portrait" if src.width/src.height<=0.83 else "wide"

def make_story_image(photo,category,headline,out,highlight=None,date=None,source_note="",summary="",no_brand=False,no_watermark=False):
    date=date or baku_today()
    headline=clean_text(headline) or "Xəbər"
    category=clean_text(category)
    source_note=clean_text(source_note)
    summary=clean_text(summary)
    no_brand=bool(no_brand) or president_visual(headline,summary)
    no_watermark=bool(no_watermark) or no_brand or official_visual(category,headline,summary)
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
    # In portrait stories keep the title low; preserve the faces.
    # Wide stories use an additional concise, existing summary if distinct.
    show_summary=bool(summary) and summary and summary.casefold().strip(".!? ")!=headline.casefold().strip(".!? ")
    s_words=summary.split() if show_summary else []
    sfont,ssize,slines,strunc=fit_block(d,s_words,"regular",w,35,28,3,1.23,max_h=126)
    sh=len(slines)*int(ssize*1.23) if s_words else 0
    title_end=1575-(sh+24 if sh else 0)
    allowed=320
    hf,hs,hlines,htrunc=fit_headline(d,words,w,title_cap(headline,83),38,5,1.10,max_h=allowed)
    if htrunc:
        s_words, slines, sh = [], [], 0
        title_end=1575
        hf,hs,hlines,htrunc=fit_headline(d,words,w,title_cap(headline,83),38,5,1.10,max_h=420)
    hh=len(hlines)*int(hs*1.10)
    hy=title_end-hh
    tag_y=hy-67
    # One clear, low gradient. All body pixels remain in the canvas.
    lower=gradient_mask((W,H),max(280,tag_y-100),max(300,hy-22),0.0,0.66)
    tail=gradient_mask((W,H),SAFE_BOTTOM,1900,1.0,0.44)
    top=gradient_mask((W,H),90,355,0.53,0.0)
    for rect in rects:
        # As in Reels, omit only if every candidate could obscure a subject.
        if not no_watermark:watermark(img,rect,BRAND["mode"],font,[(0,0,W,295),(0,tag_y-18,W,H)])
    shade=ImageChops.lighter(top,ImageChops.multiply(lower,tail))
    for rect in rects:
        if rect[1]>=295 and rect[3]<=tag_y:
            shade.paste(0,rect)
    img=darken(img,shade)
    bar=Image.new("RGBA",(W,160))
    draw_topbar(bar,date,show_brand=not no_brand)
    img.paste(bar,(0,120),bar)
    if category:draw_tag(img,STORY_MARGIN,tag_y,az_upper(category))
    d=ImageDraw.Draw(img)
    hits=highlight_indices(words,[clean_text(x) for x in (highlight or []) if isinstance(x,str)])
    draw_lines(d,STORY_MARGIN,hy,words,hlines,hf,hs,1.10,
               lambda i: LIGHT_BLUE if i in hits else WHITE,htrunc)
    if sh:
        draw_lines(d,STORY_MARGIN,title_end+24,s_words,slines,sfont,ssize,1.23,
                   lambda i:(235,241,252),strunc)
    # Story footer intentionally independent of fixed Reels footer.
    fy=1608
    txt=source_note or ("" if no_brand else ("BAKUZOOM · BAKININ GÜNDƏLİK ÜZÜ." if BRAND["mode"]=="bz" else "HADİSƏLƏRİN DOĞRU ÜZÜ."))
    fs=24
    while fs>17 and d.textlength(txt,font=font(fs,"semibold"))>w-22:fs-=1
    sf=font(fs,"semibold")
    while txt and d.textlength(txt+"…",font=sf)>w-22:txt=txt[:-1]
    if txt and not no_brand and txt!=(source_note or ("BAKUZOOM · BAKININ GÜNDƏLİK ÜZÜ." if BRAND["mode"]=="bz" else "HADİSƏLƏRİN DOĞRU ÜZÜ.")):txt=txt.rstrip()+"…"
    if txt:
        d.rectangle((STORY_MARGIN,fy+3,STORY_MARGIN+6,fy+27),fill=RED)
        d.text((STORY_MARGIN+15,fy),txt,font=sf,fill=MUTED)
    Path(out).parent.mkdir(parents=True,exist_ok=True)
    img.save(out,quality=94,subsampling=0)
    return out
