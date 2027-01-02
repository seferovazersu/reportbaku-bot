import io
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch, Mock
from PIL import Image
import poll_approvals as P
import finalize_news as F
import media_text as M

def cq(id_=1):
    return {"id":"c","message":{"chat":{"id":123},"message_id":id_}}

class MediaFlowTests(unittest.TestCase):
    def setUp(self):
        self.patches=[patch.object(P,"TG_CHAT","123"),patch.object(P,"ND_ENABLED",False),
                      patch.object(P,"tg",side_effect=self.telegram),patch.object(P,"save"),
                      patch.object(P,"answer"),patch.object(P,"finish_message"),patch.object(P,"notify")]
        for x in self.patches:x.start()
        self.mid=0
        self.pending=[];self.by_id={};self.touched={}
    def tearDown(self):
        for x in reversed(self.patches):x.stop()
    def telegram(self, method, params):
        if method=="getFile":return {"file_path":"file.jpg"}
        if method=="sendMessage":
            self.mid+=1
            return {"message_id":self.mid}
        if method=="editMessageText":
            return {"message_id":params["message_id"]}
        return {}
    def message(self,**kw):
        P.handle_message(dict({"from":{"id":123}},**kw),self.pending,self.by_id,self.touched)
    def card(self,e):
        P.send_touch_messages({"entries":{e["id"]:e}})
        for call in reversed(P.tg.call_args_list):
            args=call.args
            if args[0] in ("sendMessage", "editMessageText") and args[1].get("reply_markup"):
                rows=json.loads(args[1]["reply_markup"])["inline_keyboard"]
                if rows:
                    return rows
        self.fail("No active card")
    def actions(self,rows):
        return [b["callback_data"].split(":")[0] for row in rows for b in row]
    def test_media_only_account_and_ocr_review(self):
        self.message(photo=[{"file_id":"p1","width":300,"height":400}])
        e=self.pending[0]
        self.assertEqual(e["raw_text"],"")
        self.assertIn("accboth",self.actions(self.card(e)))
        P.handle_news_action(cq(),"accboth",e,self.pending)
        self.assertTrue(e["dual_accounts"])
        self.assertEqual(set(self.actions(self.card(e))),{"textocr","textown","del"})
        P.handle_news_action(cq(),"photo",e,self.pending)
        self.assertEqual(e["status"],"awaiting_media")
        P.handle_news_action(cq(),"textocr",e,self.pending)
        self.assertEqual(e["status"],"reading_media")
        with patch.object(F,"download_media"),patch.object(M,"recognize",return_value="Müğənni yeni albom təqdim etdi.") as read,patch.object(F,"notify"):
            F.read_media_draft(e)
            read.assert_called_once()
        self.assertTrue(e["ocr_done"])
        self.assertEqual(e["status"],"awaiting_media")
        self.assertIn("photo",self.actions(self.card(e)))
        P.handle_news_action(cq(),"photo",e,self.pending)
        self.assertEqual(e["status"],"building")
        F.expand_dual(self.pending);F.expand_dual(self.pending)
        self.assertEqual(len(self.pending),2)
        self.assertEqual({x["account"] for x in self.pending},{"rb","bz"})
        self.assertEqual(len({x["id"] for x in self.pending}),2)
        self.assertEqual(self.pending[0]["raw_text"],self.pending[1]["raw_text"])
        self.assertIsNot(self.pending[0]["media"],self.pending[1]["media"])

    def test_manual_text_reply_and_selected_brand(self):
        self.message(video={"file_id":"v1"})
        e=self.pending[0];self.card(e)
        P.handle_news_action(cq(),"accbz",e,self.pending)
        P.handle_news_action(cq(),"textown",e,self.pending)
        self.assertTrue(e["await_manual_text"])
        self.message(text="Müğənni yeni mahnı təqdim etdi.",reply_to_message={"message_id":e["card_id"]})
        self.assertEqual(e["text_mode"],"own")
        self.assertEqual(len(self.pending),1)
        P.handle_news_action(cq(),"reelq",e,self.pending)
        P.handle_news_action(cq(),"rmorig",e,self.pending)
        self.assertTrue(e["original_audio"])
        F.expand_dual(self.pending)
        self.assertEqual(len(self.pending),1)
        self.assertEqual(e["account"],"bz")

    def test_media_only_ocr_failure_then_own(self):
        self.message(photo=[{"file_id":"p1"}])
        e=self.pending[0];self.card(e)
        P.handle_news_action(cq(),"accrb",e,self.pending)
        P.handle_news_action(cq(),"textocr",e,self.pending)
        with patch.object(F,"download_media"),patch.object(M,"recognize",side_effect=M.MediaTextError("limit")),patch.object(F,"notify"):
            F.read_media_draft(e)
        self.assertEqual(e["status"],"awaiting_media")
        self.assertNotIn("text_mode",e)
        self.assertIn("textown",self.actions(self.card(e)))
        P.handle_news_action(cq(),"textown",e,self.pending)
        self.message(text="Bu xəbəri özüm yazıram.")
        self.assertEqual(e["raw_text"],"Bu xəbəri özüm yazıram.")
        
    def test_album_and_late_caption(self):
        self.message(photo=[{"file_id":"p1"}],media_group_id="g")
        e=self.pending[0];self.card(e)
        self.touched={}
        self.message(photo=[{"file_id":"p2"}],media_group_id="g",caption="Yeni layihənin təqdimatı")
        self.assertEqual(len(self.pending),1)
        self.assertEqual(len(e["media"]),2)
        self.assertEqual(e["raw_text"],"Yeni layihənin təqdimatı")

    def test_standalone_media_does_not_attach_to_collected_item(self):
        old={"id":"old","kind":"news","status":"awaiting_media","raw_text":"Köhnə xəbər","media":[]}
        self.pending.append(old)
        self.message(photo=[{"file_id":"p1"}])
        self.assertEqual(len(self.pending),2)
        self.assertEqual(old["media"],[])
        self.assertTrue(self.pending[1]["manual_text_flow"])

    def test_nonmanual_legacy_card(self):
        e=P._new_custom_entry_base("Köhnə xəbər")
        self.pending.append(e)
        self.assertNotIn("accboth",self.actions(self.card(e)))
        P.handle_news_action(cq(),"accrb",e,self.pending)
        self.assertIn("photo",self.actions(self.card(e)))

class OCRTests(unittest.TestCase):
    def test_real_video_frame_sampling(self):
        import shutil, subprocess
        if not shutil.which("ffmpeg") or not shutil.which("ffprobe"):
            self.skipTest("ffmpeg required")
        with tempfile.TemporaryDirectory() as tmp:
            p=Path(tmp)
            subprocess.run(["ffmpeg","-y","-loglevel","error","-f","lavfi","-i","color=c=navy:s=320x240:r=10:d=2",
                            "-c:v","libx264","-pix_fmt","yuv420p",str(p/"v.mp4")],check=True)
            frames=M._video_parts(p/"v.mp4",p,6)
            self.assertGreaterEqual(len(frames),1)
            self.assertLessEqual(len(frames),6)
            self.assertTrue(all(x["inline_data"]["mime_type"]=="image/jpeg" for x in frames))

    def test_dual_visuals_get_distinct_accounts_and_ids(self):
        # Use actual offline image generation, mock the Telegram sends and AI rewriting.
        with tempfile.TemporaryDirectory() as tmp:
            p=Path(tmp); source=p/"source.jpg";Image.new("RGB",(640,480),"navy").save(source)
            e=P.manual_entry("Azərbaycan Prezidenti İlham Əliyev görüş keçirib.")
            e.update(account="rb",dual_accounts=True,text_mode="own",status="building",want_post=True,want_reel=False,
                     headline="Azərbaycan Prezidenti görüş keçirib",summary="Görüş keçirilib.",category="SİYASƏT",
                     media=[{"file_id":"pic","type":"photo","file":str(source)}])
            pending=[e];F.expand_dual(pending)
            for item in pending:item["media"][0]["file"]=str(source)
            with patch.object(F,"POSTS_DIR",p/"posts"),patch.object(F,"VIDEOS_DIR",p/"videos"),patch.object(F,"download_media"),patch.object(F,"tg_post"),patch.object(F,"notify"),patch("process_news.rewrite_full",return_value="Azərbaycan Prezidenti İlham Əliyev bir görüş keçirib."):
                for item in list(pending):
                    F.build_for(item,pending)
            posts=[x for x in pending if x.get("kind")=="post"]
            self.assertEqual({x["account"] for x in posts},{"rb","bz"})
            self.assertEqual(len({x["id"] for x in posts}),2)
            self.assertTrue(all(x["president_brandless"] for x in posts))
            self.assertTrue(all(Path(x["image"]).is_file() for x in posts))
            self.assertTrue(all(x["status"]=="pending" for x in posts))

    def test_one_bounded_request_and_uncertain_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            path=Path(tmp)/"photo.jpg";Image.new("RGB",(500,600),"white").save(path)
            media=[{"type":"photo","file":str(path)}]
            def response(txt,uncertain):
                return io.BytesIO(json.dumps({"candidates":[{"finishReason":"STOP","content":{"parts":[{"text":json.dumps({"text":txt,"uncertain":uncertain,"excluded_comments":[]})}]}}]}).encode())
            with patch("process_news.API_KEY","test"),patch("media_text.urllib.request.urlopen",return_value=response("Müğənni yeni layihə təqdim edib.",False)) as api:
                self.assertEqual(M.recognize(media),"Müğənni yeni layihə təqdim edib.")
                api.assert_called_once()
                body=json.loads(api.call_args.args[0].data)
                self.assertEqual(len([p for p in body["contents"][0]["parts"] if "inline_data" in p]),1)
            with patch("process_news.API_KEY","test"),patch("media_text.urllib.request.urlopen",return_value=response("Məlum deyil",True)):
                with self.assertRaises(M.MediaTextError):M.recognize(media)
            with patch("process_news.API_KEY",""):
                with self.assertRaises(M.MediaTextError):M.recognize(media)

if __name__=="__main__":unittest.main()
