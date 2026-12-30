"""Offline checks for SMART DESIGN PRO 2.0; no Telegram or AI calls."""
import tempfile
import json
import subprocess
import shutil
from unittest.mock import patch
import unittest
from pathlib import Path
from PIL import Image, ImageDraw
from smart_design import (contain_rect, place_photo, DEEP, reel_area, handle, watermark,
    editorial_photo, editorial_background, split_portrait_collage, watermark_geometry, blurred_photo, blurred_video_filter, media_rect)
from make_post import set_brand, font, make_post
from growth_reels import captions
from build_video import make_cover_image, make_video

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
    def test_square_uses_full_width(self):
        src=Image.new("RGB",(100,100),(20,160,210))
        im,rect=editorial_photo(src,(1080,1920),reel_area(src.size))
        self.assertEqual(rect[2]-rect[0],1080)
        self.assertEqual(rect[3]-rect[1],1080)
        self.assertEqual(im.getpixel((500,rect[1]+10)),(20,160,210))
        self.assertNotEqual(im.getpixel((0,0)),im.getpixel((0,1919)))
    def test_collage_split_preserves_all_columns_and_rejects_plain_photo(self):
        src=Image.new("RGB",(800,500),(65,110,160))
        d=ImageDraw.Draw(src)
        d.rectangle((402,0,799,499),fill=(145,90,45))
        d.rectangle((398,0,401,499),fill="white")
        d.ellipse((125,50,275,210),fill=(202,166,143))
        d.ellipse((525,50,675,210),fill=(202,166,143))
        pair=split_portrait_collage(src)
        self.assertIsNotNone(pair)
        a,b=pair
        self.assertEqual(a.width+b.width,src.width)
        self.assertEqual(a.height,b.height)
        self.assertIsNone(split_portrait_collage(Image.new("RGB",(800,500),(145,90,45))))
    def test_watermark_avoids_skin_regions(self):
        src=Image.new("RGB",(1080,700),(202,166,143))
        self.assertIsNone(watermark_geometry(src,(0,0,1080,700),font(31,"semibold")))
        d=ImageDraw.Draw(src)
        d.rectangle((0,0,285,699),fill=(35,75,125))
        pos=watermark_geometry(src,(0,0,1080,700),font(31,"semibold"))
        self.assertIsNotNone(pos)
        self.assertLess(pos[2],285)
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
    @unittest.skipUnless(shutil.which("ffmpeg"),"ffmpeg required")
    def test_reel_opening_title_and_collage_stay_visible(self):
        with tempfile.TemporaryDirectory() as tmp:
            p=Path(tmp)
            src=Image.new("RGB",(800,500),(65,110,160))
            d=ImageDraw.Draw(src)
            d.rectangle((402,0,799,499),fill=(145,90,45))
            d.rectangle((398,0,401,499),fill="white")
            d.ellipse((125,50,275,210),fill=(202,166,143))
            d.ellipse((525,50,675,210),fill=(202,166,143))
            photo=p/"source.png";src.save(photo)
            for brand in ("rb","bz"):
                set_brand(brand)
                out=p/(brand+".mp4")
                with patch("build_video.FPS",2), patch("build_video.select_theme",return_value=None):
                    result=make_video("CƏMİYYƏT","Şəhərdə yeni layihə təqdim edildi","","",str(out),
                        photo=str(photo),silent=True,skip_brand=True)
                self.assertTrue(result)
                for n,t in enumerate((0,2,5)):
                    frame=p/(brand+str(n)+".png")
                    subprocess.run(["ffmpeg","-y","-loglevel","error","-ss",str(t),"-i",str(out),
                        "-frames:v","1",str(frame)],check=True)
                    with Image.open(frame) as im:
                        self.assertEqual(im.size,(1080,1920))
                        # Both sides of the original collage stay in the frame,
                        # including after the previous 1.4-second split point.
                        l=im.getpixel((40,870));r=im.getpixel((1030,870))
                        self.assertGreater(l[2],l[0]+40)
                        self.assertGreater(r[0],r[2]+40)
                        # Headline white pixels are present from frame zero,
                        # not only after the former fade-in.
                        text=im.crop((64,1010,900,1310))
                        self.assertGreater(sum(min(c)>220 for c in text.getdata()),1000)
        set_brand("rb")

    @unittest.skipUnless(shutil.which("ffmpeg"),"ffmpeg required")
    def test_landscape_video_has_all_four_edges_and_moving_blur(self):
        with tempfile.TemporaryDirectory() as tmp:
            p=Path(tmp)
            for i,base in enumerate(((47,109,186),(160,80,50))):
                im=Image.new("RGB",(640,360),base);d=ImageDraw.Draw(im)
                d.rectangle((0,0,40,40),fill="red")
                d.rectangle((599,0,639,40),fill="lime")
                d.rectangle((0,319,40,359),fill="blue")
                d.rectangle((599,319,639,359),fill="yellow")
                im.save(p/f"src{i}.png")
            subprocess.run(["ffmpeg","-y","-loglevel","error","-filter_threads","1","-framerate","1","-i",
                str(p/"src%d.png"),"-vf",blurred_video_filter(1080,1920,pixel_format="rgb24"),
                "-frames:v","2",str(p/"frame%d.png")],check=True)
            x,y,r,b=media_rect((640,360),(1080,1920))
            with Image.open(p/"frame1.png") as im,Image.open(p/"frame2.png") as im2:
                self.assertEqual(im.size,(1080,1920))
                corners=[im.getpixel(pt) for pt in ((x+10,y+10),(r-10,y+10),(x+10,b-10),(r-10,b-10))]
                self.assertGreater(corners[0][0],200);self.assertGreater(corners[1][1],200)
                self.assertGreater(corners[2][2],200);self.assertGreater(corners[3][0],200)
                self.assertNotEqual(im.getpixel((540,1800)),im2.getpixel((540,1800)))

    @unittest.skipUnless(shutil.which("ffmpeg"),"ffmpeg required")
    def test_original_audio_keeps_duration_stereo_and_does_not_call_tts_or_outro(self):
        with tempfile.TemporaryDirectory() as tmp:
            p=Path(tmp);src=p/"original.mp4";out=p/"out.mp4"
            subprocess.run(["ffmpeg","-y","-loglevel","error","-f","lavfi","-i","color=c=blue:s=640x360:r=8:d=2",
                "-f","lavfi","-i","sine=frequency=440:sample_rate=48000:duration=2",
                "-ac","2","-c:v","libx264","-c:a","aac","-shortest",str(src)],check=True)
            with patch("build_video.FPS",8),patch("build_video.select_theme",return_value=None), \
                 patch("build_video.tts_pcm",side_effect=AssertionError("No TTS")), \
                 patch("build_video.add_intro",side_effect=AssertionError("No outro")):
                result=make_video("CƏMİYYƏT","Sınaq xəbəri","","",str(out),
                    inset={"kind":"video","path":str(src)},audio_from=str(src))
            self.assertTrue(result)
            probe=json.loads(subprocess.check_output(["ffprobe","-v","error","-show_streams","-of","json",str(out)]))
            a=next(s for s in probe["streams"] if s["codec_type"]=="audio")
            v=next(s for s in probe["streams"] if s["codec_type"]=="video")
            self.assertEqual(a["channels"],2);self.assertEqual(a["sample_rate"],"48000")
            self.assertAlmostEqual(float(v["duration"]),2,delta=.15)
            self.assertAlmostEqual(float(a["duration"]),2,delta=.15)
            self.assertEqual((v["width"],v["height"]),(1080,1920))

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
