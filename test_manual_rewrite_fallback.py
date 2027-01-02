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

    def test_rejected_rewrite_never_publishes_raw(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(F,'POSTS_DIR',Path(tmp)), patch.object(F,'VIDEOS_DIR',Path(tmp)), patch.object(F,'download_media'), patch.object(F,'make_post') as render, patch.object(F,'tg_post') as sent, patch('process_news.rewrite_full',side_effect=RewriteError('API test')):
            for account, mode in [('rb','own'),('bz','ocr')]:
                e=self.entry(mode,account); pending=[]
                with self.assertRaises(RewriteError):
                    F.build_for(e,pending)
                self.assertEqual(pending,[])
                self.assertEqual(e['src_name'],'Haber Global')
            render.assert_not_called()
            sent.assert_not_called()

    def test_editorial_protection_and_foreign_detection(self):
        from process_news import preserve_official_statement, rewrite_rejection
        self.assertTrue(preserve_official_statement('Prezident bildirib: “Bu qərar qüvvədədir.”'))
        self.assertFalse(preserve_official_statement('Nazirlik yeni qərarın qəbul edildiyini bildirib.'))
        self.assertFalse(preserve_official_statement('Prezident görüş keçirib.'))
        self.assertEqual(rewrite_rejection('Şəhərdə tədbir keçirilib.', 'Şəhərdə tədbir keçirilib.'), 'unchanged')
        self.assertEqual(rewrite_rejection('The event was held.', 'The event has been held.'), 'untranslated')
        self.assertEqual(rewrite_rejection('Taksi sürücüsü isdən cıxıb.', 'Taksi sürücüsü işdən çıxıb.'), '')
        for name in ('Qafqazinfo','oxu.az','lent.az','apa.az'):
            raw=f'{name} xəbər verir ki, şəhərdə tədbir keçirilib.'
            self.assertEqual(source_name(raw).lower(),name.lower())
            clean=strip_news_credit(raw)
            self.assertNotIn(name.lower(),clean.lower())
            for brand in ('rb','bz'):
                e=dict(account=brand,src_name=name)
                self.assertNotIn(name,apply_citation(clean,e,False))
                self.assertIn(name,apply_citation(clean,e,True))
                self.assertEqual(apply_citation(apply_citation(clean,e,True),e,True),apply_citation(clean,e,True))
    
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
            with patch.object(F,'POSTS_DIR',p),patch.object(F,'VIDEOS_DIR',p),patch.object(F,'download_media'),patch.object(F,'notify'),patch.object(F,'tg_post',return_value=True),patch.object(F,'extract_frame',return_value=False),patch.object(F,'make_story_image',side_effect=lambda *a,**k:Path(a[3]).write_bytes(b'story')),patch.object(F,'make_video',side_effect=fake_video),patch('process_news.rewrite_full',return_value='Şəhərdə avtobus qəzası baş verib. Hadisə yerinə 3 briqada göndərilib. Qurumun rəhbəri araşdırmanın davam etdiyini bildirib.'):
                F.build_for(e,pending)
            reel=next(x for x in pending if x['kind']=='reel')
            self.assertEqual(reel['status'],'pending')
            self.assertIn('3 briqada',reel['caption'])

if __name__=='__main__':unittest.main()
