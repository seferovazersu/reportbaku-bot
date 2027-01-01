"""Regression tests for Story delivery independent of the Reels preview."""
import json
import subprocess
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import patch
from PIL import Image
import finalize_news as F
import poll_approvals as P

class ReelStoryDelivery(unittest.TestCase):
    def reel(self,brand="rb"):
        return dict(id="news-"+brand+"-r",kind="reel",status="pending",
                    created=datetime.now(timezone.utc).isoformat(),account=brand,
                    category="CƏMİYYƏT",headline="Yeni kitabxana açılıb",
                    summary="Oxucular üçün kitabxana istifadəyə verilib.",
                    caption="Xəbər",tg_caption="Xəbər",video="test.mp4")

    def test_story_comes_before_reel_and_is_9x16_both_brands(self):
        with tempfile.TemporaryDirectory() as tmp:
            p=Path(tmp)
            photo=p/"original.jpg";Image.new("RGB",(500,350),"steelblue").save(photo)
            def make_video(*a,**k):
                Path(a[4]).write_bytes(b"mock-video")
                return dict(duration=6,model="original")
            for brand in ("rb","bz"):
                pending=[]
                e=self.reel(brand)
                e.update(id="draft-"+brand,kind="news",status="building",custom=False,
                         sensitive=False,media=[dict(type="photo",file=str(photo),file_id="test")],
                         want_post=False,want_reel=True)
                calls=[]
                def send(method,data,files=None):
                    calls.append(method)
                    if method=="sendPhoto":
                        with Image.open(files["photo"]) as im:self.assertEqual(im.size,(1080,1920))
                        self.assertIn("ig:draft-"+brand+"-r-st",data["reply_markup"])
                    return True
                with patch.object(F,"POSTS_DIR",p),patch.object(F,"VIDEOS_DIR",p),patch.object(F,"download_media"),patch.object(F,"make_video",side_effect=make_video),patch.object(F,"tg_post",side_effect=send):
                    F.build_for(e,pending)
                self.assertEqual(calls,["sendPhoto","sendVideo"])
                story=next(x for x in pending if x["kind"]=="story")
                self.assertEqual(story["account"],brand)
                self.assertTrue(story["story_preview_sent"])
                self.assertNotIn("video",story)
                self.assertEqual(story["status"],"pending")

    def test_photo_rejection_document_fallback_and_no_repeat(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(F,"POSTS_DIR",Path(tmp)):
            r=self.reel();pending=[]
            def send(method,*args,**kwargs):
                F.TG_LAST_ERR="400: photo rejected" if method=="sendPhoto" else ""
                return method=="sendDocument"
            with patch.object(F,"tg_post",side_effect=send) as tg:
                self.assertTrue(F.reel_story_preview(r,pending))
                self.assertTrue(F.reel_story_preview(r,pending))
                self.assertEqual([x.args[0] for x in tg.call_args_list],["sendPhoto","sendDocument"])
                self.assertEqual(len(pending),1)

    def test_unknown_delivery_not_retried_until_explicit_command(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(F,"POSTS_DIR",Path(tmp)),patch.object(F,"TG_LAST_ERR","unknown: Timeout"):
            pending=[];r=self.reel("bz")
            with patch.object(F,"tg_post",return_value=False) as tg:
                self.assertFalse(F.reel_story_preview(r,pending))
                tg.assert_called_once()
            self.assertFalse(pending[0]["story_preview_sent"])
            self.assertIn("Timeout",pending[0]["story_preview_error"])
            with patch.object(F,"tg_post",return_value=True):
                self.assertTrue(F.reel_story_preview(r,pending))
            self.assertEqual(len(pending),1)
            self.assertTrue(pending[0]["story_preview_sent"])

    def test_renderer_failure_uses_actual_video_frame(self):
        with tempfile.TemporaryDirectory() as tmp,patch.object(F,"POSTS_DIR",Path(tmp)):
            p=Path(tmp);video=p/"test.mp4"
            subprocess.run(["ffmpeg","-v","error","-f","lavfi","-i","color=c=blue:s=360x640:r=5","-t","1","-c:v","libx264","-pix_fmt","yuv420p",str(video)],check=True)
            pending=[]
            with patch.object(F,"make_story_image",side_effect=ValueError("render failed")),patch.object(F,"tg_post",return_value=True):
                self.assertTrue(F.reel_story_preview(self.reel(),pending,video=video))
            with Image.open(pending[0]["image"]) as im:self.assertEqual(im.size,(1080,1920))

    def test_retry_only_queues_story_not_auto_publish(self):
        r=self.reel()
        c={"from":{"id":1},"message":{"message_id":8,"chat":{"id":1}},"data":"storyretry:"+r["id"]}
        with patch.object(P,"TG_CHAT","1"),patch.object(P,"save"),patch.object(P,"answer"),patch.object(P,"run_share") as share:
            P._handle_update({"callback_query":c},[r],{r["id"]:r},{})
            self.assertTrue(r["story_retry_requested"])
            self.assertTrue(P.has_render_work([r]))
            self.assertEqual(r["status"],"pending")
            share.assert_not_called()

if __name__=="__main__":unittest.main()
