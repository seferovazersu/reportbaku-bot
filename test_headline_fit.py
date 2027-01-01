"""Regression: preserve complete sentence in manual fallback and visual templates."""
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from PIL import Image, ImageDraw
import finalize_news as F
import make_post as P
import build_video as V
import story_news as S
from smart_design import title_cap, REEL_HEAD, REEL_FOOTER, REEL_RIGHT

# Synthetic completion of the screenshot, not a claim about actual news.
HEAD="Dünyanın müxtəlif ölkələrində 2027-ci ilin gəlişi möhtəşəm atəşfəşanlıq, konsert və bayram tədbirləri ilə qeyd olunub"
LONG="Şəhərin müxtəlif ərazilərində ictimai nəqliyyatın hərəkəti ilə bağlı aparılan yenidənqurma işləri başa çatıb və yeni marşrutların sakinlərin istifadəsinə verilməsi planlaşdırılır"

class HeadlineFit(unittest.TestCase):
    def test_fallback_never_cuts_complete_sentence_at_100_chars(self):
        for account in ("rb","bz"):
            e=dict(account=account)
            F._manual_exact_fields(e,HEAD+".\n\nBu, nümunə məlumatdır.",fallback=True)
            self.assertEqual(e["headline"],HEAD)
            self.assertEqual(e["hook"],HEAD)
            self.assertGreater(len(e["headline"]),100)
            self.assertTrue(e["headline"].endswith("qeyd olunub"))
        with patch("process_news.ask_gemini",return_value=None):
            e=dict(raw_text=HEAD+".",headline="x",account="bz",manual_text_flow=True,text_mode="own")
            self.assertTrue(F.fill_from_text(e))
            self.assertEqual(e["headline"],HEAD)
        self.assertEqual(F.complete_input_headline("A. Əliyev görüşdə iştirak edib. Sonra çıxış edib."),"A. Əliyev görüşdə iştirak edib")

    def assert_complete(self, words, lines, truncated):
        self.assertFalse(truncated)
        self.assertEqual([i for line in lines for i in line],list(range(len(words))))

    def test_reel_title_fits_safe_region(self):
        d=ImageDraw.Draw(Image.new("RGB",(1080,1920)))
        for h in (HEAD,LONG):
            words=h.split()
            f,size,lines,cut=P.fit_headline(d,words,REEL_RIGHT-P.MARGIN,title_cap(h,76),38,5,1.10,max_h=REEL_FOOTER-40-REEL_HEAD)
            self.assert_complete(words,lines,cut)
            self.assertLessEqual(len(lines)*int(size*1.10),REEL_FOOTER-40-REEL_HEAD)
            self.assertGreaterEqual(size,30)

    def test_real_story_cover_photo_both_brands(self):
        with tempfile.TemporaryDirectory() as tmp:
            p=Path(tmp);src=p/"source.jpg"
            Image.new("RGB",(900,500),"#385c7e").save(src)
            for brand in ("rb","bz"):
                P.set_brand(brand)
                for module,method,filename in [(P,P.make_post,"post.jpg"),(V,V.make_cover_image,"cover.jpg"),(S,S.make_story_image,"story.jpg")]:
                    captured=[]
                    original=module.draw_lines
                    def check(d,x,y,words,lines,f,size,line_h,colors,truncated=False):
                        if words==LONG.split():
                            self.assert_complete(words,lines,truncated)
                            captured.append(True)
                        return original(d,x,y,words,lines,f,size,line_h,colors,truncated)
                    with patch.object(module,"draw_lines",side_effect=check):
                        if module is P:
                            method(str(src),"CƏMİYYƏT",LONG,"Nümunə xülasə.",str(p/filename))
                        elif module is S:
                            method(str(src),"CƏMİYYƏT",LONG,str(p/filename),summary="Nümunə xülasə.")
                        else:
                            method(str(src),"CƏMİYYƏT",LONG,str(p/filename))
                    self.assertTrue(captured,filename)
                    with Image.open(p/filename) as im:
                        self.assertEqual(im.size,(1080,1350) if module is P else (1080,1920))
        P.set_brand("rb")

    def test_extreme_text_explicitly_marked(self):
        d=ImageDraw.Draw(Image.new("RGB",(1080,1920)))
        _,_,_,cut=P.fit_headline(d,("xəbər "*400).split(),836,76,38,5,1.10,max_h=252)
        self.assertTrue(cut)

if __name__=="__main__":unittest.main()
