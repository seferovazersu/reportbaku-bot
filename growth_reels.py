"""Compact two-line captions estimated from the actual narration script."""
from PIL import Image, ImageDraw
from make_post import fit_block, highlight_indices, draw_lines
from smart_design import LIGHT_BLUE, REEL_RIGHT

def captions(script,digest,highlight,lead,speech):
    from build_video import split_chunks, chunk_weight
    # Digest numbering is retained; long digest items are split as normal
    # narration, rather than covering the entire video with eight lines.
    chunks=split_chunks(" ".join(f"{i}. {x.rstrip('.!?')}." for i,x in enumerate(digest,1)) if digest else script,5)
    if not chunks or speech<=0:return []
    width=REEL_RIGHT-64; probe=ImageDraw.Draw(Image.new("RGB",(1,1)))
    queue=list(chunks); parts=[]
    while queue:
        chunk=queue.pop(0); words=chunk.split()
        f,size,lines,trunc=fit_block(probe,words,"bold",width-48,40,26,2,1.17)
        too_wide=any(probe.textlength(w,font=f)>width-48 for w in words)
        if (trunc or too_wide) and len(words)>1:
            mid=len(words)//2
            queue[0:0]=[" ".join(words[:mid])," ".join(words[mid:])]
            continue
        parts.append((chunk,words,f,size,lines,not(trunc or too_wide)))
    total=sum(chunk_weight(x[0]) for x in parts);start=lead;acc=0;out=[]
    for chunk,words,f,size,lines,valid in parts:
        acc+=chunk_weight(chunk);end=lead+speech*acc/total
        if valid:
            height=len(lines)*int(size*1.17)+28
            layer=Image.new("RGBA",(width,height));d=ImageDraw.Draw(layer)
            d.rounded_rectangle((0,0,width-1,height-1),radius=16,fill=(5,14,31,212))
            hit=highlight_indices(words,highlight or [])
            draw_lines(d,24,12,words,lines,f,size,1.17,lambda i:LIGHT_BLUE if i in hit else (255,255,255))
            out.append((start,end,layer))
        start=end
    return out
