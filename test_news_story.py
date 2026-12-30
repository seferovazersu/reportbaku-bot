"""Local-only Story layout tests for both brands."""
import tempfile
import unittest
from pathlib import Path
from PIL import Image, ImageDraw
from make_post import set_brand
from story_news import make_story_image, _story_canvas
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

    def test_story_collage_full_bleed_both_panels(self):
        src=self.collage()
        out,rects,kind=_story_canvas(src)
        self.assertEqual(kind,"wide")
        self.assertEqual(out.size,(1080,1920))
        self.assertEqual(rects,[(0,0,1080,1920)])
        for y in (4,1100,1915):
            self.assertEqual(out.getpixel((20,y)),(55,100,150))
            self.assertEqual(out.getpixel((1060,y)),(75,115,65))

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

    def test_wide_media_covers_every_edge_without_drawing_a_panel(self):
        im=Image.new("RGB",(320,180),(50,100,160))
        out,rects,kind=_story_canvas(im)
        self.assertEqual(kind,"wide")
        self.assertEqual(rects,[(0,0,1080,1920)])
        for xy in ((0,0),(1079,0),(0,1919),(1079,1919),(540,1500)):
            self.assertEqual(out.getpixel(xy),(50,100,160))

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
