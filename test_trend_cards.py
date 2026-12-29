"""Offline tests; no Telegram, Meta or external traffic."""
import unittest
import json
from datetime import datetime,timezone,timedelta
from unittest.mock import Mock,patch
import trend_cards as T
import smart_news as S
import news_desk as N
import poll_approvals as P
from news_bridge import BridgeError,payload_for,encode as viewer_encode

TOKEN="100:fixture"; ADMIN=123
def fixture(title="Bakıda yeni kitab sərgisi istifadəyə verilib"):
    now=datetime.now(timezone.utc)
    return T.make_data([{"title":title,"source":"APA","link":"https://apa.az/example","date":now},
                        {"title":title,"source":"Oxu.az","link":"https://oxu.az/example","date":now}],
                       "both",now)
def card(data):
    text,mac=T.card_text(data,TOKEN,ADMIN)
    return {"text":text,"from":{"id":100,"is_bot":True},"chat":{"id":ADMIN,"type":"private"},"message_id":42},mac
def incoming(text):
    return {"from":{"id":100,"is_bot":True},"chat":{"id":100,"type":"private"},"text":text}

class TrendTests(unittest.TestCase):
    def setUp(self):
        T.SEEN.clear()
    def test_roundtrip_and_forgery(self):
        d=fixture(); m,mac=card(d)
        self.assertEqual(T.read_card(m,TOKEN,ADMIN),(d,mac))
        for altered in (dict(m,text=m["text"].replace("kitab","saxta")),dict(m,from_={"id":5}),
                        dict(m,chat={"id":99,"type":"private"})):
            if "from_" in altered:
                altered["from"]=altered.pop("from_")
            with self.assertRaises(BridgeError):T.read_card(altered,TOKEN,ADMIN)
        wire=T.encode(TOKEN,d,"both")
        self.assertEqual(T.decode(TOKEN,wire)["data"],d)
        with self.assertRaises(BridgeError):T.decode(TOKEN,wire.replace("kitab","saxta"))
        with self.assertRaises(BridgeError):T.read_card(m,TOKEN,ADMIN,now=d["ts"]+T.MAX_AGE+1)
        self.assertFalse(T.canonical_url("APA","https://apa.az.evil.example/foo"))
        self.assertFalse(T.canonical_url("APA","https://apa.az@evil.example/foo"))
        self.assertFalse(T.canonical_url("APA","https://apa.az/foo\nbar"))
        for row in T.keyboard(mac)["inline_keyboard"]:
            for button in row:self.assertLessEqual(len(button["callback_data"].encode()),64)
    def test_separate_accounts_and_dedup(self):
        d=fixture(); p=T.decode(TOKEN,T.encode(TOKEN,d,"both"))
        entries=T.create_entries(p,[],P._new_custom_entry_base)
        self.assertEqual({e["account"] for e in entries},{"rb","bz"})
        self.assertEqual(len({e["id"] for e in entries}),2)
        for e in entries:
            self.assertEqual(e["status"],"awaiting_media")
            self.assertFalse(e["viewer_source"])
            self.assertEqual(T.credit(e),"Mənbə: APA, Oxu.az")
            self.assertEqual(e["voiceover"],d["draft"])
            self.assertTrue(e["acc_asked"])
            self.assertEqual(e["media"],[])
        self.assertEqual(T.create_entries(p,entries,P._new_custom_entry_base),[])
        self.assertEqual(len(T.create_entries(p,entries[:1],P._new_custom_entry_base)),1)
        edited=dict(d,draft="Redaksiyanın yoxladığı yeni mətn")
        self.assertEqual(T.create_entries(T.decode(TOKEN,T.encode(TOKEN,edited,"both")),entries,P._new_custom_entry_base),[])
    def test_receiver_and_legacy(self):
        with patch.multiple(P,ND_ENABLED=True,ND_TOKEN=TOKEN,TG_TOKEN="200:fixture",TG_CHAT=str(ADMIN),save=Mock(),notify=Mock()):
            pending=[]; index={}; touched={}
            m=incoming(T.encode(TOKEN,fixture(),"both"))
            self.assertTrue(P.handle_bridge_message(m,pending,index,touched))
            self.assertEqual(len(pending),2)
            self.assertNotIn("current",touched)
            self.assertTrue(P.handle_bridge_message(m,pending,index,touched))
            self.assertEqual(len(pending),2)
            self.assertFalse(P.handle_bridge_message(dict(m,chat={"id":200,"type":"private"}),pending,index,touched))
            v=payload_for(TOKEN,ADMIN,{"message_id":7},"Köhnə izləyici xəbəri yalnız lokal yoxlama üçündür.")
            self.assertTrue(P.handle_bridge_message(incoming(viewer_encode(TOKEN,v)),pending,index,touched))
            self.assertEqual(len(pending),3)
            self.assertTrue(pending[-1]["viewer_source"])
            self.assertFalse(pending[-1].get("trend_source",False))
    def test_admin_callback_and_skip(self):
        d=fixture(); m,mac=card(d)
        with patch.dict("os.environ",{"SMART_NEWS_TREND_CARDS":"true"}),patch.multiple(N,ADMIN=str(ADMIN),TOKEN=TOKEN,SMART_ENABLED=True,BRIDGE_ENABLED=True,BRIDGE_TARGET_OK=True,api=Mock(),finish_prompt=Mock(),send=Mock(),ack_callback=Mock()):
            q={"from":{"id":ADMIN},"message":m,"data":"tr1:both:"+mac}
            N.handle_callback(dict(q,from_={"id":456}) | {"from":{"id":456}})
            N.api.assert_not_called()
            N.handle_callback(q)
            N.api.assert_called_once()
            self.assertEqual(T.decode(TOKEN,N.api.call_args.kwargs["text"])["target"],"both")
            N.handle_callback(q)
            N.api.assert_called_once()
            T.SEEN.clear(); N.api.reset_mock()
            N.handle_callback(dict(q,data="tr1:skip:"+mac))
            N.api.assert_not_called()
    def test_edited_card_preserves_original(self):
        d=fixture(); m,_=card(d)
        with patch.multiple(N,ADMIN=str(ADMIN),TOKEN=TOKEN,api=Mock(),finish_prompt=Mock(),send=Mock()):
            T.edit_card(N,{"reply_to_message":m},"Dəqiqləşdirilmiş xəbər mətni.")
            kwargs=N.api.call_args.kwargs
            changed,_=T.read_card(dict(m,text=kwargs["text"]),TOKEN,ADMIN)
            self.assertEqual(changed["title"],d["title"])
            self.assertEqual(changed["sources"],d["sources"])
            self.assertEqual(changed["draft"],"Dəqiqləşdirilmiş xəbər mətni.")
    def test_radar_cards_topic_selection(self):
        now=datetime.now(timezone.utc)
        pol=[{"title":"Prezident Bakıda rəsmi görüşdə iştirak edib","source":n,"link":u+"/politics","date":now} for n,u in S.FEEDS[:3]]
        city=[{"title":"Bakıda yeni teatr festivalı başlayıb","source":n,"link":u+"/culture","date":now} for n,u in S.FEEDS[:2]]
        api=Mock()
        with patch.object(S,"scan_radar",return_value=([pol,city],8,5)):
            keys,good=S.interactive_radar(api,ADMIN,TOKEN,now)
        self.assertTrue(keys);self.assertEqual(good,8)
        self.assertEqual(api.call_count,3) # header and two cards, no duplicate topic
        texts=[c.kwargs["text"] for c in api.call_args_list[1:]]
        self.assertIn("Tövsiyə: ReportBaku\n",texts[0])
        self.assertIn("Tövsiyə: ReportBaku və BakuZoom",texts[1])
    def test_old_bot_draft_card(self):
        e=T.create_entries(T.decode(TOKEN,T.encode(TOKEN,fixture(),"bz")),[],P._new_custom_entry_base)[0]
        with patch.multiple(P,TG_CHAT=str(ADMIN),tg=Mock(return_value={"message_id":50})):
            P.send_touch_messages({"entries":{e["id"]:e}})
            self.assertEqual(e["card_id"],50)
            self.assertTrue(e["card_sent"])
            args=P.tg.call_args.args[1]
            self.assertIn("BakuZoom",args["text"])
            self.assertNotIn("izləyicidən",args["text"])
            self.assertIn("Mənbə: APA, Oxu.az",args["text"])
            actions=[x["callback_data"] for r in json.loads(args["reply_markup"])["inline_keyboard"] for x in r]
            self.assertTrue(any(a.startswith("photo:tr-") for a in actions))
            self.assertFalse(any(a.startswith("pub:") for a in actions))

if __name__=="__main__":
    unittest.main()
