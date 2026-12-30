"""Standalone offline tests for OCR comment rules and conservative video cleanup."""
import io
import json
import subprocess
import sys
import tempfile
import types
import unittest
from pathlib import Path
from unittest.mock import patch
from PIL import Image
import media_text as M


def response(**fields):
    return io.BytesIO(json.dumps({"candidates":[{"finishReason":"STOP","content":{"parts":[{"text":json.dumps(fields)}]}}]}).encode())


class CleanupTests(unittest.TestCase):
    def test_ocr_accepts_only_separated_original_text(self):
        with tempfile.TemporaryDirectory() as tmp:
            path=Path(tmp)/"photo.jpg"
            Image.new("RGB",(120,200),"white").save(path)
            media=[{"type":"photo","file":str(path)}]
            stub=types.SimpleNamespace(API_KEY="test",MODEL="test")
            fields=dict(text="Röya Mir Yusifin evində onlar üçün süfrə açdı",
                        uncertain=False,excluded_comments=["Toyuğun bir qanadıdır, bir də iki dənə."],
                        video_overlays=[])
            with patch.dict(sys.modules,{"process_news":stub}), patch.object(M.urllib.request,"urlopen",return_value=response(**fields)) as api:
                self.assertEqual(M.recognize(media),fields["text"])
                api.assert_called_once()
                payload=json.loads(api.call_args.args[0].data)
                self.assertIn("ŞƏRHLƏRİ HEÇ VAXT ÇIXARTMA",payload["contents"][0]["parts"][0]["text"])
            fields["text"] += "\nTOYUĞUN BİR QANADIDIR, BİR DƏ İKİ DƏNƏ."
            with patch.dict(sys.modules,{"process_news":stub}), patch.object(M.urllib.request,"urlopen",return_value=response(**fields)):
                with self.assertRaises(M.MediaTextError): M.recognize(media)
            fields.pop("excluded_comments")
            with patch.dict(sys.modules,{"process_news":stub}), patch.object(M.urllib.request,"urlopen",return_value=response(**fields)):
                with self.assertRaises(M.MediaTextError): M.recognize(media)

    def test_crop_plan_refuses_large_center_or_invalid_regions(self):
        media=[{"type":"video"},{"type":"photo"},{"type":"video"},{"type":"video"}]
        M._apply_overlay_plan(media,[
            {"index":1,"status":"edge","top":60,"bottom":80},
            {"index":2,"status":"edge","top":10,"bottom":0},
            {"index":3,"status":"unsafe","top":0,"bottom":0},
            {"index":4,"status":"edge","top":100,"bottom":100}])
        self.assertEqual(media[0]["overlay_crop"],[60,80])
        self.assertNotIn("overlay_crop",media[1])
        self.assertEqual(media[2]["overlay_status"],"unsafe")
        self.assertEqual(media[3]["overlay_status"],"unsafe")
        M._apply_overlay_plan(media,None)
        self.assertNotIn("overlay_crop",media[0])
        self.assertEqual(media[0]["overlay_status"],"unknown")
        self.assertFalse(M.valid_crop([True,0]))
        self.assertFalse(M.valid_crop([0,0]))
        self.assertFalse(M.valid_crop([-5,10]))

    def test_real_ffmpeg_crop_preserves_audio_and_source(self):
        with tempfile.TemporaryDirectory() as tmp:
            src=Path(tmp)/"clip.mp4"
            subprocess.run(["ffmpeg","-y","-loglevel","error","-f","lavfi","-i","color=c=blue:s=320x480:r=10:d=2",
                            "-f","lavfi","-i","anullsrc=r=44100:cl=mono","-t","2","-vf","drawbox=x=0:y=0:w=iw:h=36:color=white:t=fill",
                            "-c:v","libx264","-pix_fmt","yuv420p","-c:a","aac",str(src)],check=True)
            before=src.read_bytes()
            dst=M.clean_video_edges(src,[80,0])
            self.assertEqual(src.read_bytes(),before)
            info=json.loads(subprocess.check_output(["ffprobe","-v","error","-show_streams","-show_format","-of","json",dst]))
            video=next(s for s in info["streams"] if s["codec_type"]=="video")
            self.assertEqual((video["width"],video["height"]),(320,440))
            self.assertTrue(any(s["codec_type"]=="audio" for s in info["streams"]))
            self.assertAlmostEqual(float(info["format"]["duration"]),2,delta=.15)
            with self.assertRaises(M.MediaTextError): M.clean_video_edges(src,[0,500])

if __name__=="__main__":
    unittest.main()
