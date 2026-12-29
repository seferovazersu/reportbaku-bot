"""Timings estimated from the actual narration script, not speech recognition."""
from PIL import Image, ImageDraw
from make_post import font, fit_block, highlight_indices, draw_lines, ELECTRIC

def captions(script,digest,highlight,lead,speech):
    from build_video import split_chunks, chunk_weight
    chunks=[f"{i}. {x}" for i,x in enumerate(digest,1)] if digest else split_chunks(script,5)
    if not chunks or speech<=0:return []
    weights=[chunk_weight(x) for x in chunks];total=sum(weights)
    start=lead;acc=0;out=[]
    for chunk,w in zip(chunks,weights):
        acc+=w;end=lead+speech*acc/total
        width=850;words=chunk.split()
        probe=ImageDraw.Draw(Image.new("RGB",(1,1)))
        f,size,lines,trunc=fit_block(probe,words,"bold",width-64,54 if digest else 45,26,8 if digest else 3,1.20)
        # Unrenderable long words should not extend out of the box.
        if trunc or any(probe.textlength(x,font=f)>width-64 for x in words):
            # Skip unrenderable captions, never replace speech with invented words.
            start=end;continue
        height=len(lines)*int(size*1.20)+52
        layer=Image.new("RGBA",(width,height));d=ImageDraw.Draw(layer)
        d.rounded_rectangle((0,0,width-1,height-1),radius=25,fill=(5,14,31,224))
        hit=highlight_indices(words,highlight or [])
        if not hit:
            hit={i for i,word in enumerate(words) if any(ch.isdigit() for ch in word)}
        if not hit and digest:hit={0}
        draw_lines(d,32,22,words,lines,f,size,1.20,lambda i:ELECTRIC if i in hit else (255,255,255))
        out.append((start,end,layer));start=end
    return out
