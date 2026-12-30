"""Local-only Story layout tests for both brands."""
import tempfile
import unittest
from pathlib import Path
from PIL import Image, ImageDraw
from make_post import set_brand
from story_news import make_story_image, _story_canvas
from smart_design import split_portrait_collage
from build_video import make_cover_image

class NewsStoryTests(unittest.TestCase):
    def collage(self):
        im=Image.new("RGB",(800,500),(55,100,150))
        d=ImageDraw.Draw(im)
        d.rectangle((402,0,799,499),fill=(75,115,65))
        d.rectangle((398,0,401,499),fill=(228,224,213))
        d.ellipse((125,50,275,200),fill=(202,166,143))
        d.ellipse((525,50,675,200),fill=(202,166,143))
        return im

    def test_story_duo_keeps_both_full_panels(self):
        src=self.collage()
        pair=split_portrait_collage(src,soft_separator=True)
        self.assertIsNotNone(pair)
        self.assertEqual(sum(x.width for x in pair),src.width)
        out,rects,kind=_story_canvas(src)
        self.assertEqual(kind,"duo")
        self.assertEqual(out.size,(1080,1920))
        self.assertEqual(len(rects),2)
        self.assertGreater(rects[0][2]-rects[0][0],540)
        self.assertGreater(rects[1][2]-rects[1][0],540)
        self.assertGreaterEqual(rects[1][1],rects[0][3])
        self.assertEqual(rects[1][3],1920)

    def test_full_vertical_has_no_padded_edges(self):
        src=Image.new("RGB",(108,192),(40,70,120))
        d=ImageDraw.Draw(src)
        d.rectangle((0,0,8,8),fill="red")
        d.rectangle((99,183,107,191),fill="lime")
        out,rects,kind=_story_canvas(src)
        self.assertEqual(kind,"portrait")
        self.assertEqual(rects,[(0,0,1080,1920)])
        self.assertEqual(out.getpixel((5,5)),(255,0,0))
        self.assertEqual(out.getpixel((1074,1914)),(0,255,0))

    def test_wide_media_keeps_all_edges(self):
        im=Image.new("RGB",(320,180),(50,100,160))
        d=ImageDraw.Draw(im);d.rectangle((0,0,12,12),fill="red");d.rectangle((307,167,319,179),fill="lime")
        out,rects,kind=_story_canvas(im)
        self.assertEqual(kind,"wide")
        x,y,r,b=rects[0]
        self.assertEqual(r-x,1080)
        self.assertEqual(out.getpixel((x+4,y+4)),(255,0,0))
        self.assertEqual(out.getpixel((r-5,b-5)),(0,255,0))

    def test_story_and_cover_separate_both_brands(self):
        with tempfile.TemporaryDirectory() as tmp:
            p=Path(tmp)
            files=[]
            for name,im in (("duo",self.collage()),("vertical",Image.new("RGB",(108,192),"white")),("wide",Image.new("RGB",(320,180),"white"))):
                path=p/(name+".png");im.save(path);files.append(path)
            for brand in ("rb","bz"):
                set_brand(brand)
                for src in files+[None]:
                    story=p/"story.jpg"
                    make_story_image(src,"CƏMİYYƏT","Şəhərdə yeni layihənin təqdimatı ilə bağlı məlumat açıqlanıb",story,summary="Layihənin növbəti mərhələsi haqqında məlumat verilib.",source_note="Mənbə: izləyicidən gələn məlumat")
                    with Image.open(story) as im:self.assertEqual(im.size,(1080,1920))
                cover=p/"cover.jpg"
                make_cover_image(str(files[0]),"CƏMİYYƏT","Şəhərdə yeni layihə təqdim edildi",str(cover))
                make_story_image(files[0],"CƏMİYYƏT","Şəhərdə yeni layihə təqdim edildi",story)
                self.assertNotEqual(story.read_bytes(),cover.read_bytes())
        set_brand("rb")

if __name__=="__main__":unittest.main()
