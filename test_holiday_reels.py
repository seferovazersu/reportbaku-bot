import unittest
from datetime import date
from PIL import Image, ImageDraw, ImageChops
from holiday_reels import EVENTS, select_theme, HolidayOverlay, sensitive_text
from make_post import MARGIN, draw_topbar, font, set_brand


class HolidayTests(unittest.TestCase):
    def select(self, y,m,d, mode="auto", **extra):
        return select_theme(date(y,m,d), env={"HOLIDAY_MODE":mode, **extra})
    def test_year_boundary(self):
        for day in (date(2026,12,1),date(2027,1,1),date(2027,1,15)):
            self.assertEqual(select_theme(day,env={"HOLIDAY_MODE":"auto"}),"new_year")
        self.assertIsNone(self.select(2027,1,16))
        self.assertIsNone(self.select(2027,11,30))
        self.assertEqual(self.select(2026,12,31),"solidarity")
    def test_fixed(self):
        for name,(theme,md) in EVENTS.items():
            if md:
                self.assertEqual(self.select(2027,*md),theme)
        for i in range(20,25):
            self.assertEqual(self.select(2027,3,i),"novruz")
        self.assertIsNone(self.select(2027,3,25))
    def test_lunar(self):
        for m,days,theme in ((3,(9,10),"ramadan"),(5,(16,17),"qurban")):
            for d in days:
                self.assertEqual(self.select(2027,m,d),theme)
                self.assertIsNone(self.select(2028,m,d))
        self.assertEqual(self.select(2028,2,20,HOLIDAY_DATES='{"ramadan":["2028-02-20","2028-02-21"]}'),"ramadan")
        self.assertIsNone(self.select(2028,2,20,HOLIDAY_DATES='invalid'))
    def test_control(self):
        self.assertIsNone(select_theme(date(2026,12,29),env={}))
        self.assertIsNone(self.select(2026,12,29,"off"))
        self.assertIsNone(self.select(2026,12,29,"typo"))
        self.assertEqual(self.select(2026,12,29,"novruz"),"novruz")
        self.assertIsNone(self.select(2026,12,29,HOLIDAY_DISABLED="new_year"))
        self.assertIsNone(self.select(2027,11,9,HOLIDAY_DISABLED="flag"))
        self.assertEqual(self.select(2027,1,20,"new_year"),"mourning")
        self.assertIsNone(self.select(2027,1,20,"off"))
        self.assertEqual(self.select(2026,12,31,HOLIDAY_DISABLED="new_year"),"flag")
        self.assertEqual(self.select(2026,12,31,HOLIDAY_DISABLED="flag"),"new_year")
    def test_risk(self):
        for text in ("Natiqin ölüm səbəbi", "Şəhidlər anılıb", "QƏZADA XƏSARƏT", "İnfarkt", "uçqun", "Vəfat edib"):
            self.assertTrue(sensitive_text(text))
            self.assertIsNone(select_theme(date(2026,12,29),text=text,env={"HOLIDAY_MODE":"auto"}))
        self.assertIsNone(select_theme(date(2026,12,29),sensitive=True,env={"HOLIDAY_MODE":"new_year"}))
        self.assertEqual(select_theme(date(2027,1,20),sensitive=True,env={"HOLIDAY_MODE":"auto"}),"mourning")
        self.assertFalse(sensitive_text("Parkda yeni festival keçirilir"))
    def test_header_bounds_and_animation(self):
        for brand,name in (("rb","REPORTBAKU"),("bz","BAKUZOOM")):
            set_brand(brand)
            base=Image.new("RGB",(1080,1920),(19,38,61))
            top=Image.new("RGBA",(1080,160));draw_topbar(top,date(2027,12,31))
            plain=base.copy();plain.paste(top,(0,120),top)
            end=MARGIN+84+22+ImageDraw.Draw(base).textlength(name,font=font(36,"extrabold"))
            for theme in set(value[0] for value in EVENTS.values()):
                o=HolidayOverlay(theme,end)
                frames=[]
                for t in (0,1.28):
                    f=base.copy();o.background(f,t);f.paste(top,(0,120),top);o.foreground(f,t);frames.append(f)
                    bbox=ImageChops.difference(f,plain).getbbox()
                    self.assertIsNotNone(bbox)
                    self.assertLessEqual(bbox[2],680) # date and main text untouched
                    self.assertLessEqual(bbox[3],330)
                if theme=="mourning":
                    self.assertIsNone(ImageChops.difference(*frames).getbbox())
                else:
                    self.assertIsNotNone(ImageChops.difference(*frames).getbbox())
        set_brand("rb")

if __name__=="__main__":
    unittest.main()
