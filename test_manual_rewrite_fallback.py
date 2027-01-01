import io
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
import finalize_news as F
from editorial_text import source_name, strip_news_credit, apply_citation
from process_news import RewriteError

# Synthetic sample; no assertion about any real event.
RAW = ('‼️ Şəhərdə avtobus qəzaya uğrayıb\n\n'
       'Bu barədə "Haber Global"a istinadən xəbər veririk.\n\n'
       'Hadisə yerinə 3 briqada yönləndirilib.\n\n'
       'Qurum rəhbəri araşdırmanın davam etdiyini açıqlayıb.')

class ManualRewriteTests(unittest.TestCase):
    def entry(self, mode='own', account='rb', manual=True):
        return dict(id='draft-'+account, kind='news', account=account,
                    custom=True, manual_text_flow=manual, text_mode=mode,
                    raw_text=RAW, headline='AI-nin fərqli başlığı', summary='AI yeni məlumat yazıb.',
                    voiceover='AI yeni məlumat yazıb.', category='HADİSƏ', sensitive=False,
                    want_post=True, want_reel=False, media=[])

    def test_standalone_source_and_quotes(self):
        self.assertEqual(source_name(RAW),'Haber Global')
        self.assertNotIn('Haber Global',strip_news_credit(RAW))
        self.assertIn('3 briqada',strip_news_credit(RAW))
        t='Şahid dedi: “Bu barədə quruma xəbər veririk.”'
        self.assertEqual(t,strip_news_credit(t))
        t='Qurum "Haber Global"a istinadən araşdırma aparıldığını bildirdi.'
        self.assertEqual(t,strip_news_credit(t))

    def test_rejected_rewrite_preview_both_accounts(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(F,'POSTS_DIR',Path(tmp)), patch.object(F,'VIDEOS_DIR',Path(tmp)), patch.object(F,'download_media'), patch.object(F,'notify') as notify, patch.object(F,'tg_post') as sent, patch.object(F,'make_post',side_effect=lambda *a,**k:Path(a[4]).write_bytes(b'photo')), patch.object(F,'make_story_image',side_effect=lambda *a,**k:Path(a[3]).write_bytes(b'story')), patch('process_news.rewrite_full',side_effect=RewriteError('API test')):
            for account, mode in [('rb','own'),('bz','ocr')]:
                e=self.entry(mode,account); pending=[]
                F.build_for(e,pending)
                post=next(x for x in pending if x['kind']=='post')
                self.assertEqual(post['status'],'pending')
                self.assertEqual(post['account'],account)
                self.assertIn('3 briqada',post['caption'])
                self.assertIn('araşdırmanın davam etdiyini',post['caption'])
                self.assertNotIn('AI yeni məlumat',post['caption'])
                self.assertNotIn('Haber Global',post['caption'])
                self.assertEqual(post['src_name'],'Haber Global')
                self.assertTrue(post['sensitive'])
                self.assertEqual(post['headline'],'Şəhərdə avtobus qəzaya uğrayıb')
                self.assertIn('Haber Global xəbərinə istinadən',apply_citation(post['caption'],post,True))
                self.assertEqual(e['status'],'built')
            self.assertFalse(any('AI redaktəsi' in x.args[0] for x in notify.call_args_list))
            self.assertTrue(any('Təsdiqlədiyiniz mətn istifadə olundu' in x.args[1].get('caption','') for x in sent.call_args_list))

    def test_nonmanual_still_fails_closed(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(F,'POSTS_DIR',Path(tmp)), patch.object(F,'VIDEOS_DIR',Path(tmp)), patch.object(F,'download_media'),patch('process_news.rewrite_full',side_effect=RewriteError('rejected')):
            e=self.entry(manual=False)
            with self.assertRaises(RewriteError):F.build_for(e,[])

    def test_original_audio_reel_still_reaches_renderer(self):
        with tempfile.TemporaryDirectory() as tmp:
            p=Path(tmp); src=p/'original.mp4';src.write_bytes(b'video')
            e=self.entry();e.update(want_post=False,want_reel=True,original_audio=True,media=[dict(type='video',file=str(src),file_id='v')]);pending=[]
            def fake_video(*a,**k):
                Path(a[4]).write_bytes(b'video')
                self.assertEqual(k['audio_from'],str(src))
                self.assertIn('3 briqada',k['voiceover'])
                return dict(duration=4,model='original')
            with patch.object(F,'POSTS_DIR',p),patch.object(F,'VIDEOS_DIR',p),patch.object(F,'download_media'),patch.object(F,'notify'),patch.object(F,'tg_post',return_value=True),patch.object(F,'extract_frame',return_value=False),patch.object(F,'make_story_image',side_effect=lambda *a,**k:Path(a[3]).write_bytes(b'story')),patch.object(F,'make_video',side_effect=fake_video),patch('process_news.rewrite_full',side_effect=RewriteError('rejected')):
                F.build_for(e,pending)
            reel=next(x for x in pending if x['kind']=='reel')
            self.assertEqual(reel['status'],'pending')
            self.assertIn('3 briqada',reel['caption'])

if __name__=='__main__':unittest.main()
