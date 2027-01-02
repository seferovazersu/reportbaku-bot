import tempfile, unittest, json
from pathlib import Path
from unittest.mock import patch
import poll_approvals as P
import finalize_news as F

class Stability(unittest.TestCase):
    def setUp(self):
        self.mid=100;self.calls=[]
    def telegram(self, method, params):
        self.calls.append((method,params))
        if method=='sendMessage':
            self.mid+=1;return {'message_id':self.mid}
        if method=='editMessageText':return {'message_id':params['message_id']}
        if method=='getFile':return {'file_path':'f.jpg'}
        return True
    def draft(self, account='rb'):
        e=P.manual_entry('Taksi sürücüsü sərnişinə kömək edib.')
        e.update(account=account,acc_asked=True,text_mode='own',media=[{'file_id':'v','type':'video'}])
        return e
    def count(self, method):return sum(x[0]==method for x in self.calls)
    def test_same_card_twice_and_edit(self):
        for account in ('rb','bz'):
            self.calls=[]
            e=self.draft(account);t={'entries':{e['id']:e}}
            with patch.object(P,'tg',side_effect=self.telegram):
                P.send_touch_messages(t);P.send_touch_messages(t)
                self.assertEqual(self.count('sendMessage'),1)
                old=e['card_id']
                P.set_manual_text(e,'Taksi sürücüsü sərnişinə pulsuz kömək edib.')
                P.send_touch_messages(t);P.send_touch_messages(t)
                self.assertEqual(self.count('sendMessage'),1)
                self.assertEqual(self.count('editMessageText'),1)
                self.assertEqual(e['card_id'],old)
    def test_reel_menu_not_duplicated_and_back(self):
        e=self.draft();t={'entries':{e['id']:e}}
        with patch.object(P,'tg',side_effect=self.telegram),patch.object(P,'save'),patch.object(P,'answer'):
            P.send_touch_messages(t);old=e['card_id']
            cq={'id':'a','from':{'id':123},'message':{'message_id':old,'chat':{'id':123}}}
            P.handle_news_action(cq,'reelq',e,[e]);P.send_touch_messages(t)
            self.assertEqual(self.count('sendMessage'),2)
            self.assertEqual(e['manual_card_phase'],'reel')
            self.assertIn('manual_reel_choice',e)
            with patch.object(P,'TG_CHAT','123'):
                P._handle_update({'callback_query':dict(cq,data='photo:'+e['id'])},[e],{e['id']:e},{})
            self.assertEqual(e['status'],'awaiting_media')
            P.handle_news_action(cq,'backformat',e,[e]);P.send_touch_messages(t)
            self.assertEqual(self.count('sendMessage'),3)
            self.assertEqual(e['manual_card_phase'],'format')
    def test_replayed_update_after_failed_ack(self):
        update={'update_id':1234,'message':{'from':{'id':123},'photo':[{'file_id':'img'}]}}
        def fake(method, params):
            if method=='getUpdates':
                if 'offset' in params:raise P.ApiError('offline ack')
                return [update]
            return self.telegram(method,params)
        with tempfile.TemporaryDirectory() as tmp, patch.object(P,'PENDING_FILE',Path(tmp)/'pending.json'),patch.object(P,'TG_TOKEN','fake'),patch.object(P,'TG_CHAT','123'),patch.object(P,'ND_ENABLED',False),patch.object(P,'tg',side_effect=fake):
            P.main();P.main()
            p=P.safe_load_pending(P.PENDING_FILE)
            self.assertEqual(len([e for e in p if e.get('kind')=='news']),1)
            self.assertEqual(self.count('sendMessage'),1)
            self.assertEqual(next(e for e in p if e['id']=='meta-approval-updates')['ids'],[1234])
    def test_short_confirmed_news_gets_rewrite(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(F,'POSTS_DIR',Path(tmp)),patch.object(F,'VIDEOS_DIR',Path(tmp)),patch.object(F,'download_media'),patch.object(F,'notify') as n,patch.object(F,'tg_post'),patch.object(F,'make_post',side_effect=lambda *a,**k:Path(a[4]).write_bytes(b'photo')),patch.object(F,'make_story_image',side_effect=lambda *a,**k:Path(a[3]).write_bytes(b'story')),patch('process_news.rewrite_full',return_value='Sərnişinə taksi sürücüsü kömək göstərib.'):
            for account in ('rb','bz'):
                e=self.draft(account);e.update(media=[],want_post=True,want_reel=False,summary='Invented',headline='Invented',sensitive=False)
                pending=[];F.build_for(e,pending)
                post=next(x for x in pending if x['kind']=='post')
                self.assertIn('Sərnişinə taksi sürücüsü kömək göstərib',post['caption'])
                self.assertNotIn('Invented',post['caption'])
                self.assertEqual(post['status'],'pending')
            self.assertFalse(any('AI redaktəsi alınmadı' in c.args[0] for c in n.call_args_list))
    def test_send_does_not_blindly_retry(self):
        with patch("poll_approvals.urllib.request.urlopen", side_effect=TimeoutError("test")) as call:
            with self.assertRaises(P.ApiError):
                P.tg("sendMessage", {"chat_id": 123, "text":"test"})
            self.assertEqual(call.call_count, 1)
    def test_existing_telegram_link_prevents_resend(self):
        post={"id":"p", "status":"pending", "tg_link":"https://t.me/test/1"}
        with patch.object(P,"publish_telegram_channel") as send, patch.object(P,"save"), patch.object(P,"finish_message"):
            P.run_share(post,"post","tg",[post],{})
            send.assert_not_called()
            self.assertEqual(post["status"],"published")

    def test_all_rebuild_modes_work(self):
        for mode in ('rebuild_orig','rebuild_mode','rebuild_voice'):
            self.assertTrue(P.has_render_work([{'kind':'reel','status':mode}]))

if __name__=='__main__':unittest.main()
