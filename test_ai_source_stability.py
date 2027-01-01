import io
import json
import os
import tempfile
import unittest
import urllib.error
from pathlib import Path
from datetime import datetime, timezone
from contextlib import ExitStack
from unittest.mock import patch

import editorial_text as E
import process_news as N
import finalize_news as F
import poll_approvals as P

RAW = "Mərkəzdə yeni kitabxana açılıb. Müəssisədə 300 kitab oxuculara təqdim edilib. Oxu.az-ın məlumatına görə, kitabxana hər gün fəaliyyət göstərəcək."
REWRITE = "Şəhərin mərkəzində yeni kitabxana istifadəyə verilib. Oxucular burada 300 kitabdan yararlana biləcəklər. Bildirilib ki, kitabxana hər gün açıq olacaq."

class AITest(unittest.TestCase):
    def test_source_forms_preserve_facts(self):
        for text, name in [
            ("Lent.az-a istinadən xəbər veririk.", "Lent.az"),
            ("Bu barədə Lent.az xəbər verir ki, tədbir keçiriləcək.", "Lent.az"),
            ("APA-nın məlumatına görə, tədbir keçiriləcək.", "APA"),
            ('Bu barədə "Haber Global"a istinadən xəbər veririk.', "Haber Global"),
            ("Mənbə: https://www.oxu.az/news/123", "oxu.az"),
            ("Xəbər\n\nhttps://lent.az/news/123", "lent.az"),
            ("Xəbər\n\nReport.az", "Report.az"),
            ("Xəbər\n\n— Trend", "Trend")]:
            with self.subTest(text=text):
                self.assertEqual(E.source_name(text), name)
        self.assertIn("tədbir keçiriləcək", E.strip_news_credit("Bu barədə Lent.az xəbər verir ki, tədbir keçiriləcək."))
        stated = 'O dedi: “Lent.az xəbər verir ki, məlumat doğrudur”'
        self.assertEqual(E.strip_news_credit(stated), stated)
        self.assertFalse(E.source_name(stated))

    def test_source_kept_after_text_edit(self):
        e = P.manual_entry("Yeni kitabxana açılıb.\nMənbə: Lent.az")
        P.set_manual_text(e, "Yeni kitabxana istifadəyə verilib.")
        self.assertEqual(E.source_label(e), "Lent.az")
        P.set_manual_text(e, "Yeni kitabxana açılıb.\nMənbə: APA")
        self.assertEqual(E.source_label(e), "APA")

    def test_diagnostic_safety(self):
        for new, reason in [(RAW, "unchanged"), ("", "empty"), (REWRITE.replace("300","400"), "numbers")]:
            self.assertEqual(N.rewrite_rejection(RAW,new),reason)
        err=urllib.error.HTTPError("https://example.org",429,"limit",{},None)
        with patch.object(N.urllib.request,"urlopen",side_effect=err) as call:
            with self.assertRaises(N.RewriteError) as ctx:
                N.rewrite_full(RAW,strict=True)
            self.assertEqual(ctx.exception.reason,"http_429")
            self.assertEqual(call.call_count,1)

    def test_reuse_initial_ai_caption_and_source(self):
        raw="Şəhərin mərkəzində yeni kitabxana istifadəyə verilib. Kitabxanada 300 kitab var və hər gün fəaliyyət göstərir.\nMənbə: Oxu.az"
        res=dict(skip=False,headline="Yeni kitabxana açılıb",summary="Kitabxana hər gün açıqdır.",caption=REWRITE,category="CƏMİYYƏT",sensitive=False)
        with tempfile.TemporaryDirectory() as tmp, ExitStack() as st:
            for key in ("POSTS_DIR","VIDEOS_DIR"):
                st.enter_context(patch.object(F,key,Path(tmp)))
            st.enter_context(patch.object(F,"download_media"))
            st.enter_context(patch.object(F,"notify"))
            st.enter_context(patch.object(F,"tg_post"))
            st.enter_context(patch.object(F,"make_post",side_effect=lambda *a,**k:Path(a[4]).write_bytes(b"photo")))
            st.enter_context(patch.object(F,"make_story_image",side_effect=lambda *a,**k:Path(a[3]).write_bytes(b"story")))
            ai=st.enter_context(patch.object(N,"ask_gemini",return_value=res))
            st.enter_context(patch.object(N,"rewrite_full",side_effect=AssertionError("no second request")))
            for account in ("rb","bz"):
                e=P.manual_entry(raw)
                e.update(account=account,text_mode="own",want_post=True,want_reel=False)
                pending=[]
                F.build_for(e,pending)
                post=next(p for p in pending if p["kind"]=="post")
                self.assertEqual(post["src_name"],"Oxu.az")
                self.assertIn("300",post["caption"])
                self.assertIn("Oxu.az",E.apply_citation(post["caption"],post,True))
                self.assertFalse(e.get("manual_exact_fallback"))
            self.assertEqual(ai.call_count,2)

    def test_source_missing_blocks_publish_then_reply(self):
        post=dict(id="p",kind="post",status="pending",created=datetime.now(timezone.utc).isoformat(),
                  headline="Kitabxana",caption="Kitabxana açılıb",tg_caption="Kitabxana açılıb",account="rb")
        callback={"from":{"id":1},"message":{"message_id":9,"chat":{"id":1}},"data":"bothsrc:p"}
        with patch.object(P,"TG_CHAT","1"),patch.object(P,"save"),patch.object(P,"answer"),patch.object(P,"tg",return_value={"message_id":42}),patch.object(P,"notify"),patch.object(P,"run_share") as share:
            P._handle_update({"callback_query":callback},[post],{"p":post},{})
            share.assert_not_called()
            self.assertEqual(post["source_request_id"],42)
            P.handle_message({"from":{"id":1},"text":"Lent.az","reply_to_message":{"message_id":42}},[post],{"p":post},{})
            share.assert_not_called()
            self.assertEqual(E.source_label(post),"Lent.az")
            P._handle_update({"callback_query":callback},[post],{"p":post},{})
            share.assert_called_once()
            self.assertTrue(post["with_source"])

if __name__=="__main__":unittest.main()
