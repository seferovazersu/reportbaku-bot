"""Offline tests of the official-news branding exception."""
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from PIL import Image
from smart_design import official_visual, official_entry
from make_post import set_brand, draw_topbar, baku_today, make_post
from story_news import make_story_image
from build_video import make_cover_image

class OfficialBrandTests(unittest.TestCase):
    def test_classification(self):
        for title in ("Azərbaycan Prezidenti görüş keçirib","Dövlət başçısı çıxış edib",
                      "İcra başçısının müavini","DİN məlumat yayıb","Polis əməkdaşı",
                      "Müdafiə naziri açıqlama verib","Dövlət Təhlükəsizliyi Xidməti"):
            self.assertTrue(official_visual("CƏMİYYƏT",title),title)
        self.assertTrue(official_visual("SİYASƏT","Görüş keçirilib"))
        self.assertTrue(official_entry({"headline":"Görüş keçirilib","raw_text":"Prezident iştirak edib"}))
        self.assertFalse(official_visual("İDMAN","Komandanın lideri qol vurdu"))
        self.assertFalse(official_visual("TEXNOLOGİYA","Yeni telefon satışa çıxıb"))

    def test_all_news_image_paths(self):
        try:
            with tempfile.TemporaryDirectory() as tmp:
                p=Path(tmp); photo=p/"src.png"
                Image.new("RGB",(640,480),(30,80,160)).save(photo)
                for brand in ("rb","bz"):
                    set_brand(brand)
                    bar=Image.new("RGBA",(1080,160))
                    draw_topbar(bar,baku_today(),show_brand=False)
                    self.assertIsNone(bar.crop((0,0,550,160)).getbbox())
                    self.assertIsNotNone(bar.getbbox())
                    draw_topbar(bar,baku_today())
                    self.assertIsNotNone(bar.crop((0,0,550,160)).getbbox())
                    with patch("make_post.draw_logo",side_effect=AssertionError("logo")), \
                         patch("make_post.watermark",side_effect=AssertionError("watermark")), \
                         patch("story_news.watermark",side_effect=AssertionError("watermark")), \
                         patch("build_video.watermark",side_effect=AssertionError("watermark")):
                        make_post(str(photo),"SİYASƏT","Prezident görüş keçirib","",str(p/"post.jpg"))
                        make_story_image(str(photo),"SİYASƏT","Prezident görüş keçirib",str(p/"story.jpg"))
                        make_cover_image(str(photo),"SİYASƏT","Prezident görüş keçirib",str(p/"cover.jpg"))
                    with Image.open(p/"story.jpg") as story:self.assertEqual(story.size,(1080,1920))
        finally:set_brand("rb")

    def test_reel_no_brand(self):
        from build_video import make_video
        import shutil
        if not shutil.which("ffmpeg"):self.skipTest("ffmpeg required")
        try:
            with tempfile.TemporaryDirectory() as tmp:
                p=Path(tmp);src=p/"src.png";Image.new("RGB",(480,270),(50,100,180)).save(src)
                for brand in ("rb","bz"):
                    set_brand(brand)
                    with patch("build_video.FPS",2), \
                         patch("build_video.select_theme",side_effect=AssertionError("holiday")) as theme, \
                         patch("build_video.add_intro",side_effect=AssertionError("outro")), \
                         patch("build_video.watermark_geometry",side_effect=AssertionError("watermark")), \
                         patch("make_post.draw_logo",side_effect=AssertionError("logo")):
                        r=make_video("SİYASƏT","Prezident görüş keçirib","","",str(p/(brand+".mp4")),photo=str(src),silent=True)
                    theme.assert_not_called()
                    self.assertTrue(r)
        finally:set_brand("rb")

if __name__=="__main__":unittest.main()
