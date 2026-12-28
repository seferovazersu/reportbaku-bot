"""Offline tests: fixtures only, never send Telegram messages or contact Meta."""
import unittest
from datetime import datetime,timezone,timedelta
from unittest.mock import patch,Mock
import smart_news as S
import news_desk as N
import smm_pro

NOW=datetime(2026,12,27,18,tzinfo=timezone.utc)
class TestSmartNews(unittest.TestCase):
    def test_risk(self):
        self.assertEqual(S.risk("Rəsmi məlumatına görə kitab sərgisi açılıb.")[0],1)
        self.assertEqual(S.risk("ŞOK!! Hadisə baş verib.",media=True)[0],2)
        self.assertEqual(S.risk("Əlaqə: +994 50 123 45 67")[0],3)
        self.assertEqual(S.risk("İNTİHAR haqqında xəbər")[0],3)
        self.assertEqual(S.risk("",media=True)[0],2)
        self.assertIn("BakuZoom",S.risk_report("Rəsmi məlumat","bz"))
    def test_rss(self):
        raw=b'<rss><channel><item><title>Yeni metro stansiyasi istifadeye verildi</title><link>https://example.com/news</link><pubDate>Sun, 27 Dec 2026 16:00:00 GMT</pubDate></item><item><title>Old</title><link>https://example.com/old</link><pubDate>Fri, 25 Dec 2026 16:00:00 GMT</pubDate></item><item><title>No date</title><link>https://example.com/no</link></item></channel></rss>'
        rows=S.parse_feed(raw,"A",NOW)
        self.assertEqual(len(rows),1)
        self.assertEqual(S.parse_feed(b'<!DOCTYPE x [<!ENTITY x "a">]><x/>',"A",NOW),[])
    def test_trend(self):
        def fixture(entry,now):
            name,_=entry
            if name not in ("APA","Oxu.az","Trend.az"):
                return []
            return [{"title":"Bakıda yeni metro stansiyası istifadəyə verildi","source":name,
                      "link":"https://example.com/"+name,"date":NOW-timedelta(hours=1)}]
        with patch.object(S,"fetch_feed",side_effect=fixture):
            msg,keys,good=S.radar(NOW)
            self.assertIn("3 mənbə",msg)
            self.assertIn("BakuZoom",msg)
            self.assertEqual(good,len(S.FEEDS))
            self.assertTrue(keys)
            self.assertFalse(S.radar(NOW,{k:NOW.timestamp() for k in keys})[1])
    def test_stats_separation(self):
        rows=[{"account":"rb","status":"published","kind":"reel","published_at":NOW.isoformat()},
              {"account":"bz","status":"published","kind":"post","published_at":NOW.isoformat()},
              {"status":"published","kind":"post","published_at":NOW.isoformat()}]
        with patch.object(S,"records",return_value=rows):
            msg=S.daily(NOW)
            self.assertIn("ReportBaku: 1",msg)
            self.assertIn("BakuZoom: 1",msg)
            self.assertIn("Hesabı qeyd edilməyib: 1",msg)
    def test_smm_read_only(self):
        fake=Mock()
        fake.uid="12345"
        fake.profile.return_value={"username":"bakuzoom","followers_count":4,"media_count":4}
        fake.get.return_value={"data":[]}
        with patch.object(smm_pro,"Graph",return_value=fake):
            self.assertIn("İzləyici: 4",S.smm("bz"))
            fake.get.assert_called_once()
            self.assertTrue(fake.get.call_args.args[0].endswith("/media"))
        fake.reset_mock()
        with patch.object(smm_pro,"Graph",return_value=fake):
            self.assertIn("uyğun gəlmədi",S.smm("rb"))
            fake.get.assert_not_called()
    def test_private_admin_gate(self):
        with patch.multiple(N,ADMIN="123",SMART_ENABLED=True,smart_call=Mock(),reply_user=Mock(),ack_callback=Mock(),intake=Mock()):
            admin={"chat":{"type":"private","id":123},"from":{"id":123},"text":"/panel"}
            visitor={"chat":{"type":"private","id":456},"from":{"id":456},"text":"/panel"}
            N.handle(admin); N.smart_call.assert_called_once_with(123,"menu")
            N.handle(visitor); self.assertEqual(N.smart_call.call_count,1)
            N.handle_callback({"data":"sn1:trend","from":{"id":456},"message":{"chat":{"type":"private","id":123}}})
            self.assertEqual(N.smart_call.call_count,1)
            N.handle_callback({"data":"sn1:trend","from":{"id":123},"message":{"chat":{"type":"private","id":123}}})
            N.smart_call.assert_called_with(123,"trend")
            N.handle(dict(visitor,text="Adi xəbər mətni"))
            N.intake.assert_called_once()
    def test_disabled_and_existing_callback(self):
        with patch.multiple(N,ADMIN="123",SMART_ENABLED=False,smart_call=Mock(),reply_user=Mock(),ack_callback=Mock(),handle_review=Mock(),intake=Mock()):
            N.handle_callback({"data":"sn1:menu","from":{"id":123},"message":{"chat":{"type":"private","id":123}}})
            N.smart_call.assert_not_called()
            q={"data":"nd3:yes:1:signature"}
            N.handle_callback(q); N.handle_review.assert_called_once_with(q)
            N.handle({"chat":{"type":"private","id":456},"from":{"id":456},"text":"Adi xəbər"})
            N.intake.assert_called_once()
    def test_admin_card_and_bridge_isolation(self):
        source={"message_id":8,"chat":{"id":456,"type":"private"},"from":{"id":456,"first_name":"Test"},"date":int(NOW.timestamp()),"caption":"ŞOK!!", "photo":[{"file_id":"test"}]}
        for enabled in (False,True):
            api=Mock(side_effect=[{"message_id":19},{"message_id":20}])
            with patch.multiple(N,ADMIN="123",TOKEN="100:test",SMART_ENABLED=enabled,api=api):
                self.assertEqual(N.deliver_source(456,source),19)
                self.assertEqual(api.call_count,2)
                card=api.call_args.kwargs
                self.assertEqual(card["chat_id"],123)
                self.assertEqual(card["reply_parameters"]["message_id"],19)
                self.assertEqual("SMART NEWS" in card["text"] or "🛡️" in card["text"],enabled)
                self.assertTrue(card["reply_markup"]["inline_keyboard"][0][0]["callback_data"].startswith("nd3:yes:"))
if __name__=="__main__":
    unittest.main()
