import io
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from editorial_text import strip_news_credit, source_name, apply_citation, citation_line
from build_posts import build_caption
from process_news import rewrite_full, is_official_news
import finalize_news
import poll_approvals

RAW = ('🚨 Gənclik Mall-da şəxs saxlanılıb\n\n'
       'Bakıda bir şəxs saxlanılıb.\n\n'
       'Lent.az xəbər verir ki, polis 5 şikayət əsasında araşdırma aparıb. '
       'Şəxsin “Maşın sürtülüb” qeydi yapışdırdığı bildirilir.')
REWRITTEN = ('Bakıda polis 5 şikayət əsasında araşdırma apararaq bir şəxsi saxlayıb. '
             'Həmin şəxsin avtomobillərə “Maşın sürtülüb” qeydi yerləşdirdiyi bildirilir.')

def model_reply(text):
    return io.BytesIO(json.dumps({"candidates":[{"content":{"parts":[{"text":json.dumps({"text":text})}]}}]}).encode())

class EditorialTests(unittest.TestCase):
    def test_source_extraction(self):
        self.assertEqual(source_name(RAW), "Lent.az")
        self.assertEqual(source_name("Mənbə: Example.com\nXəbər"), "Example.com")
        clean = strip_news_credit(RAW)
        self.assertNotIn("Lent.az", clean)
        self.assertIn("5 şikayət", clean)
        self.assertIn("“Maşın sürtülüb”", clean)
        self.assertIn("DİN məlumat verir ki, fakt araşdırılır.", strip_news_credit("DİN məlumat verir ki, fakt araşdırılır."))
        self.assertIn("“Lent.az xəbər verir ki, xəbər doğrudur”", strip_news_credit("O dedi: “Lent.az xəbər verir ki, xəbər doğrudur”"))

    def test_rewrite_strict(self):
        with patch("process_news.urllib.request.urlopen", return_value=model_reply(REWRITTEN)):
            self.assertEqual(rewrite_full(strip_news_credit(RAW),strict=True), REWRITTEN)
        for change in (strip_news_credit(RAW),REWRITTEN.replace("5", "6"),REWRITTEN.replace("Maşın sürtülüb","Maşın əzilib")):
            with patch("process_news.urllib.request.urlopen", return_value=model_reply(change)):
                with self.assertRaises(RuntimeError):
                    rewrite_full(strip_news_credit(RAW),strict=True)
        with patch("process_news.urllib.request.urlopen", side_effect=OSError("offline")):
            with self.assertRaises(RuntimeError):
                rewrite_full(RAW,strict=True)
        with patch("process_news.urllib.request.urlopen", side_effect=AssertionError):
            self.assertEqual(rewrite_full(RAW,political=True,strict=True),RAW)

    def test_caption_toggle(self):
        d={"headline":"Gənclik Mall-da şəxs saxlanılıb","summary":"Polis araşdırma aparıb.",
           "caption_text":"🚨 Gənclik Mall-da şəxs saxlanılıb\n\n"+REWRITTEN,
           "category":"HADİSƏ","source_note":"Mənbə: Lent.az","custom":True}
        with patch.dict(os.environ, {"TELEGRAM_CHANNEL_ID":""}):
            cap=build_caption(d)
            self.assertEqual(cap.count(d["headline"]),1)
            self.assertNotIn("Lent.az",cap)
            on=apply_citation(cap,dict(d,with_source=True))
            self.assertEqual(on.count("ReportBaku, Lent.az xəbərinə istinadən."),1)
            self.assertEqual(apply_citation(on,dict(d,with_source=True)),on)
            self.assertEqual(apply_citation(on,dict(d,with_source=False)),cap)
            self.assertIn("BakuZoom, Lent.az xəbərinə istinadən.",apply_citation(cap,dict(d,account="bz",with_source=True)))

    def test_official(self):
        for raw in ("Azərbaycan Prezidenti İlham Əliyev çıxış edib.", "Baş nazir çıxış edib.", "Dövlət rəhbəri görüş keçirib."):
            self.assertTrue(is_official_news({},raw))
        self.assertFalse(is_official_news({"category":"HADİSƏ"},RAW))
        self.assertFalse(is_official_news({"category":"İDMAN"},"Komandanın lideri qol vurdu."))
        raw="Prezident: “Bu, mühüm addımdır.”\n\nMətn olduğu kimi qalır."
        d={"headline":"Başqa başlıq","summary":"Xülasə","caption_text":raw,"preserve_text":True,"source_note":"Mənbə: APA","show_source":True}
        cap=build_caption(d)
        self.assertTrue(cap.startswith(raw))
        self.assertNotIn("Başqa başlıq",cap)
        final=apply_citation(cap,dict(d,with_source=False,generated_source_line=citation_line(d)))
        self.assertTrue(final.startswith(raw))
        self.assertNotIn("ReportBaku, APA",final)

    def test_build_manual_and_telegram(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(finalize_news,"POSTS_DIR",Path(tmp)), patch.object(finalize_news,"VIDEOS_DIR",Path(tmp)), patch.object(finalize_news,"download_media"), patch.object(finalize_news,"notify"), patch.object(finalize_news,"tg_post"), patch.object(finalize_news,"make_post",side_effect=lambda *a,**kw:Path(a[4]).write_bytes(b"photo")):
            def entry(raw,category="HADİSƏ"):
                return {"id":"test","raw_text":raw,"headline":"Şəxs saxlanılıb","summary":"Polis araşdırma aparıb.","category":category,"sensitive":False,"custom":True,"media":[],"want_post":True,"want_reel":False}
            pending=[]
            with patch("process_news.rewrite_full",return_value=REWRITTEN) as rewrite:
                finalize_news.build_for(entry(RAW),pending)
                rewrite.assert_called_once()
            post=next(p for p in pending if p["kind"]=="post")
            self.assertEqual(post["src_name"],"Lent.az")
            self.assertNotIn("Lent.az",post["caption"])
            self.assertEqual(post["tg_caption"],REWRITTEN)
            with patch.dict(os.environ,{"TELEGRAM_CHANNEL_ID":"@test"}), patch.object(poll_approvals,"_tg_send_file",return_value={"message_id":1}) as send:
                poll_approvals.publish_telegram_channel(dict(post,with_source=False))
                self.assertNotIn("Lent.az",send.call_args.args[3]["caption"])
                self.assertIn("5 şikayət",send.call_args.args[3]["caption"])
                poll_approvals.publish_telegram_channel(dict(post,with_source=True))
                self.assertIn("ReportBaku, Lent.az xəbərinə istinadən.",send.call_args.args[3]["caption"])
            raw="Azərbaycan Prezidenti İlham Əliyev çıxış edib.\n\n“Tam mətn.”"
            with patch("process_news.rewrite_full",side_effect=AssertionError):
                finalize_news.build_for(entry(raw,"SİYASƏT"),pending)
            self.assertEqual(pending[-1]["tg_caption"],raw)
            self.assertTrue(pending[-1]["caption"].startswith(raw))
            self.assertTrue(pending[-1]["president_brandless"])

if __name__=="__main__":
    unittest.main()
