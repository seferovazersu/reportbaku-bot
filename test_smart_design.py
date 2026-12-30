"""Offline checks for SMART DESIGN PRO 2.0; no Telegram or AI calls."""
import tempfile
import unittest
from pathlib import Path
from PIL import Image, ImageDraw
from smart_design import contain_rect, place_photo, DEEP, reel_area, handle, watermark
from make_post import set_brand, font, make_post
from growth_reels import captions
from build_video import make_cover_image

class SmartDesignTests(unittest.TestCase):
    def test_upscale_and_keep_edges(self):
        original=Image.new("RGB",(160,90),(245,245,245))
        d=ImageDraw.Draw(original)
        d.rectangle((0,0,12,12),fill=(255,0,0))
        d.rectangle((147,77,159,89),fill=(0,255,0))
        frame,rect=place_photo(original,(1080,1920),reel_area(original.size))
        self.assertEqual(rect[2]-rect[0],1080)
        self.assertEqual(frame.getpixel((rect[0]+5,rect[1]+5)),(255,0,0))
        self.assertEqual(frame.getpixel((rect[2]-6,rect[3]-6)),(0,255,0))
        self.assertEqual(frame.getpixel((0,0)),DEEP)
        self.assertEqual(contain_rect((1080,1920),reel_area((1080,1920))),(0,0,1080,1920))
    def test_brand_watermark_and_contrast(self):
        self.assertEqual(handle("rb"),"@reportbaku")
        self.assertEqual(handle("bz"),"@bakuzoom")
        for color in ((255,255,255),(8,12,30)):
            src=Image.new("RGB",(1080,700),color)
            a=watermark(src.copy(),(0,0,1080,700),"rb",font)
            b=watermark(src.copy(),(0,0,1080,700),"bz",font)
            self.assertNotEqual(a.tobytes(),src.tobytes())
            self.assertNotEqual(a.tobytes(),b.tobytes())
    def test_caption_dimensions(self):
        c=captions("Bu gün şəhərdə yeni layihənin təqdimatı keçirildi. Əlavə məlumat açıqlanacaq.",None,["şəhərdə"],0.15,6)
        self.assertGreater(len(c),1)
        self.assertAlmostEqual(c[0][0],0.15)
        self.assertAlmostEqual(c[-1][1],6.15)
        for start,end,im in c:
            self.assertLess(start,end)
            self.assertLessEqual(im.height,122)
            self.assertLessEqual(im.width,836)
    def test_photo_and_cover_both_brands(self):
        with tempfile.TemporaryDirectory() as tmp:
            p=Path(tmp)
            photo=p/"small.jpg";Image.new("RGB",(240,140),"white").save(photo)
            for brand in ("rb","bz"):
                set_brand(brand)
                make_post(str(photo),"CƏMİYYƏT","Şəhərdə yeni layihə təqdim edildi","Məlumat açıqlanıb.",str(p/"post.jpg"),highlight=["Şəhərdə"])
                make_cover_image(str(photo),"CƏMİYYƏT","Şəhərdə yeni layihə təqdim edildi",str(p/"cover.jpg"))
                with Image.open(p/"post.jpg") as im:self.assertEqual(im.size,(1080,1350))
                with Image.open(p/"cover.jpg") as im:self.assertEqual(im.size,(1080,1920))
        set_brand("rb")

if __name__=="__main__":unittest.main()
