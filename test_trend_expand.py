"""Offline fixtures only: no external article, Gemini, Telegram or Instagram calls."""
import json
import os
import unittest
from unittest.mock import Mock,patch
from urllib.request import Request
import trend_cards as T
import trend_expand as E
import news_desk as N
import poll_approvals as P
from news_bridge import BridgeError
from test_trend_cards import TOKEN, ADMIN, fixture, card, incoming

TITLE="Bakıda yeni kitab sərgisi istifadəyə verilib"
ARTICLE1=("Paytaxtda kitab sərgisi açılıb. Tədbirin təşkilatçıları ziyarətçilərin müxtəlif mövzularda əsərlərlə tanış olacağını açıqlayıblar. "
          "Sərgi üç gün davam edəcək, müəlliflərlə görüşlər keçiriləcək. Ədəbiyyat həvəskarları üçün ayrıca guşələr qurulub. "
          "İştirakçılar nəşrlər haqqında məlumat əldə edə bilərlər. Girişin ödənişsiz olduğu qeyd edilib.")
ARTICLE2=("Yeni sərgi Bakının sakinlərinə kitablarla tanış olmaq imkanı yaradır. Təşkilat heyətinin məlumatında tədbirin üç gün keçiriləcəyi bildirilib. "
          "Proqramda müəlliflərlə oxucuların görüşləri və müxtəlif nəşrlərin nümayişi nəzərdə tutulub. "
          "Sərgiyə gələnlərdən giriş haqqı tutulmur. Tədbir kitabsevərlər üçün açıqdır.")
ARTICLES=[("APA","https://apa.az/example",ARTICLE1),("Oxu.az","https://oxu.az/example",ARTICLE2)]
RESULT={"insufficient":False,
        "paragraphs":["Bakıda kitabsevərlərə ünvanlanan sərgi fəaliyyətə başlayıb. Tədbirdə fərqli mövzularda nəşrlər nümayiş edilir.",
                      "Təşkilatçılar sərginin üç gün açıq qalacağını bildirirlər. Proqramda oxucuların müəlliflərlə tanışlığı da yer alıb.",
                      "Ziyarətçilər sərgiyə bilet almadan daxil ola, təqdim edilən kitablar barədə məlumat toplaya bilərlər."],
        "summary":"Paytaxtda kitabsevərlər üçün üç günlük ödənişsiz sərgi açılıb.",
        "voice":"Bakıda kitab sərgisi fəaliyyətə başlayıb. Üç gün davam edəcək tədbirdə müxtəlif nəşrlərlə tanış olmaq və müəlliflərlə görüşmək mümkündür. Ziyarətçilərdən giriş haqqı alınmır.",
        "used":[1,2]}

def expanded(style="rb"):
    body,summary,voice,src=E.checked_result(RESULT,ARTICLES,TITLE)
    return dict(fixture(TITLE),draft=body,summary=summary,voice=voice,sources=src,expanded="ai",suggested=style)

class ExpandTests(unittest.TestCase):
    def setUp(self):
        E.REQUESTS=0
        T.SEEN.clear()
        T.EXPANDED_SEEN.clear()

    def test_extract_jsonld_and_article(self):
        obj={"@type":"NewsArticle","headline":TITLE,"articleBody":ARTICLE1}
        page='<html><head><script type="application/ld+json">'+json.dumps(obj,ensure_ascii=False)+'</script></head><body></body></html>'
        self.assertEqual(E.extract_article(page,TITLE),ARTICLE1)
        page=f'<meta property="og:title" content="{TITLE}"><article><aside><p>{ARTICLE2}</p></aside><p>{ARTICLE1}</p></article>'
        self.assertEqual(E.extract_article(page,TITLE),ARTICLE1)
        self.assertIsNone(E.extract_article(page,"Mars planetində elmi tədqiqat"))
        self.assertIsNone(E.extract_article('<meta name="robots" content="nosnippet">'+page,TITLE))
        self.assertIsNone(E.extract_article(page.replace("<article>","<article class='paywall'>"),TITLE))
        obj["isAccessibleForFree"]=False
        self.assertIsNone(E.extract_article('<script type="application/ld+json">'+json.dumps(obj)+'</script>',TITLE))

    def test_redirect_refuses_external(self):
        redirect=E.ArticleRedirect("APA")
        with self.assertRaises(ValueError):
            redirect.redirect_request(Request("https://apa.az/example"),None,302,"",{}, "https://example.com/")
        with self.assertRaises(ValueError):
            E.NoRedirect().redirect_request(None,None,302,"",{},"https://example.com")

    def test_quality_guard(self):
        body,summary,voice,src=E.checked_result(RESULT,ARTICLES,TITLE)
        self.assertEqual(len(body.split("\n\n")),3)
        self.assertNotIn("Mənbə:",voice)
        self.assertEqual(len(src),2)
        for bad in ({"insufficient":True},dict(RESULT,used=[1]),dict(RESULT,used=["1",2]),
                    dict(RESULT,voice=RESULT["voice"]+" 999 nəfər."),
                    dict(RESULT,paragraphs=[ARTICLE1,RESULT["paragraphs"][1]]),
                    dict(RESULT,voice=RESULT["voice"]+" APA.")):
            with self.assertRaises(BridgeError):
                E.checked_result(bad,ARTICLES,TITLE)

    def test_no_key_no_network_and_insufficient(self):
        with patch.dict(os.environ,{"SMART_NEWS_EXPAND":"true","SMART_NEWS_FREE_GEMINI_KEY":""}),patch.object(E,"fetch_article") as fetch,patch.object(E,"ask_model") as ai:
            with self.assertRaises(BridgeError): E.expand(fixture(TITLE),"rb")
            fetch.assert_not_called(); ai.assert_not_called()
            os.environ["SMART_NEWS_FREE_GEMINI_KEY"]="test-fixture"
            fetch.return_value=None
            with self.assertRaises(BridgeError): E.expand(fixture(TITLE),"rb")
            ai.assert_not_called()

    def test_both_styles_separate_and_capped(self):
        def fetch(pair,title):
            return next(a for a in ARTICLES if a[:2]==tuple(pair))
        with patch.dict(os.environ,{"SMART_NEWS_EXPAND":"true","SMART_NEWS_FREE_GEMINI_KEY":"fixture"}),patch.object(E,"fetch_article",side_effect=fetch),patch.object(E,"ask_model",return_value=RESULT) as ai:
            for target in ("rb","bz"):
                d=E.expand(fixture(TITLE),target)
                self.assertEqual(d["suggested"],target)
                self.assertEqual(ai.call_args.args[-1],target)
                m,mac=card(d)
                self.assertEqual(T.read_card(m,TOKEN,ADMIN),(d,mac))
                w=T.encode(TOKEN,d,target)
                self.assertEqual(T.decode(TOKEN,w)["data"],d)
                self.assertLessEqual(len(w.encode("utf-16-le"))//2,4096)
                with self.assertRaises(BridgeError): T.encode(TOKEN,d,"both")
            with self.assertRaises(BridgeError): E.expand(fixture(TITLE),"rb")
            self.assertEqual(ai.call_count,2)

    def test_single_source_is_explicit_and_actual_credit(self):
        original=fixture(TITLE)
        sample=dict(RESULT,used=[1])
        # Model is only given the single readable source; result must be marked accordingly.
        with patch.dict(os.environ,{"SMART_NEWS_EXPAND":"true","SMART_NEWS_FREE_GEMINI_KEY":"fixture"}),patch.object(E,"fetch_article",side_effect=[ARTICLES[0],None]),patch.object(E,"ask_model",return_value=sample) as ai:
            d=E.expand(original,"rb")
            self.assertEqual(len(ai.call_args.args[2]),1)
            self.assertEqual(d["sources"],[list(ARTICLES[0][:2])])
            self.assertEqual(d["count"],2)
            m,mac=card(d)
            self.assertIn("Yalnız bir məqalədən",m["text"])
            self.assertEqual(T.read_card(m,TOKEN,ADMIN),(d,mac))
            e=T.create_entries(T.decode(TOKEN,T.encode(TOKEN,d,"rb")),[],P._new_custom_entry_base)[0]
            self.assertEqual(e["source_note"],"Mənbə: APA")
            self.assertNotIn("Oxu.az",e["source_note"])
            self.assertEqual(e["caption_text"],d["draft"])
            self.assertEqual(e["status"],"awaiting_media")
            with self.assertRaises(BridgeError):
                T.validate(dict(original,sources=d["sources"]))

    def test_automatic_correction_bounded(self):
        bad=dict(RESULT,voice=RESULT["voice"]+" 999 nəfər.")
        def fetch(pair,title):
            return next(a for a in ARTICLES if a[:2]==tuple(pair))
        with patch.dict(os.environ,{"SMART_NEWS_EXPAND":"true","SMART_NEWS_FREE_GEMINI_KEY":"fixture"}),patch.object(E,"fetch_article",side_effect=fetch),patch.object(E,"ask_model",side_effect=[bad,RESULT]) as ai:
            d=E.expand(fixture(TITLE),"bz")
            self.assertEqual(d["suggested"],"bz")
            self.assertEqual(ai.call_count,2)
            self.assertIn("rəqəm",ai.call_args.kwargs["correction"])
            self.assertEqual(E.REQUESTS,2)
            with self.assertRaises(BridgeError):
                E.expand(fixture(TITLE),"rb")
            self.assertEqual(ai.call_count,2)
        E.REQUESTS=0
        with patch.dict(os.environ,{"SMART_NEWS_EXPAND":"true","SMART_NEWS_FREE_GEMINI_KEY":"fixture"}),patch.object(E,"fetch_article",side_effect=fetch),patch.object(E,"ask_model",return_value=bad) as ai:
            with self.assertRaisesRegex(BridgeError,"Avtomatik düzəlişdən sonra"):
                E.expand(fixture(TITLE),"rb")
            self.assertEqual(ai.call_count,2)

    def test_more_article_layouts(self):
        for css in ("article__body","newsDetailText","news_text"):
            self.assertEqual(E.extract_article(f'<meta property="og:title" content="{TITLE}"><div class="{css}"><p>{ARTICLE1}</p></div>',TITLE),ARTICLE1)

    def test_extended_callback_does_not_bridge(self):
        d=fixture(TITLE);m,mac=card(d)
        with patch.dict(os.environ,{"SMART_NEWS_TREND_CARDS":"true","SMART_NEWS_EXPAND":"true"}),patch.multiple(N,ADMIN=str(ADMIN),TOKEN=TOKEN,SMART_ENABLED=True,BRIDGE_ENABLED=True,BRIDGE_TARGET_OK=True,api=Mock(),finish_prompt=Mock(),send=Mock(),ack_callback=Mock()),patch.object(E,"expand",return_value=expanded("rb")) as exp:
            q={"from":{"id":999},"message":m,"data":"tr1:expandrb:"+mac}
            N.handle_callback(q)
            exp.assert_not_called()
            q["from"]["id"]=ADMIN
            N.handle_callback(q)
            exp.assert_called_once()
            self.assertEqual(N.api.call_args.kwargs["chat_id"],ADMIN)
            self.assertIn("GENİŞ", N.api.call_args.kwargs["text"])
            self.assertNotIn(T.PREFIX,N.api.call_args.kwargs["text"])
            N.finish_prompt.assert_not_called()
            N.handle_callback(q)
            exp.assert_called_once()
            wide,wide_mac=card(expanded("rb"))
            N.api.reset_mock()
            N.handle_callback(dict(q,message=wide,data="tr1:rb:"+wide_mac))
            self.assertEqual(N.api.call_args.kwargs["chat_id"],N.APPROVAL_USERNAME)
            self.assertEqual(T.decode(TOKEN,N.api.call_args.kwargs["text"])["target"],"rb")

    def test_drafts_and_receiver(self):
        with patch.multiple(P,ND_ENABLED=True,ND_TOKEN=TOKEN,TG_TOKEN="200:fixture",TG_CHAT=str(ADMIN),save=Mock(),notify=Mock()):
            pending=[]; index={}; touched={}
            for target in ("rb","bz"):
                d=expanded(target); wire=T.encode(TOKEN,d,target)
                self.assertTrue(P.handle_bridge_message(incoming(wire),pending,index,touched))
                e=pending[-1]
                self.assertEqual(e["account"],target)
                self.assertEqual(e["headline"],TITLE)
                self.assertEqual(e["caption_text"],d["draft"])
                self.assertEqual(e["tg_caption"],TITLE+"\n\n"+d["draft"])
                self.assertEqual(e["summary"],d["summary"])
                self.assertEqual(e["voiceover"],d["voice"])
                self.assertEqual(T.credit(e),"Mənbə: APA, Oxu.az")
                self.assertEqual(e["status"],"awaiting_media")
                self.assertTrue(e["trend_expanded"])
                self.assertFalse(e["viewer_source"])
                P.handle_bridge_message(incoming(wire),pending,index,touched)
            self.assertEqual(len(pending),2)
            with patch.object(P,"tg",return_value={"message_id":88}) as tg:
                P.send_touch_messages(touched)
                self.assertEqual(tg.call_count,2)
                for c in tg.call_args_list:
                    args=c.args[1]
                    self.assertIn(TITLE,args["text"])
                    self.assertIn(d["draft"],args["text"])
                    self.assertNotIn("pub:",args["reply_markup"])

    def test_manual_edit_paragraphs_and_off_flag(self):
        data=expanded("bz")
        msg,_=card(data)
        text="Redaksiya kitab sərgisinin açılışını yoxlayıb. Tədbir üç gün davam edəcək.\n\nZiyarətçilər sərgiyə ödənişsiz daxil ola bilərlər."
        with patch.dict(os.environ,{"SMART_NEWS_EXPAND":"false"}),patch.multiple(N,ADMIN=str(ADMIN),TOKEN=TOKEN,api=Mock(),finish_prompt=Mock(),send=Mock()):
            T.edit_card(N,{"reply_to_message":msg},text)
            new,_=T.read_card(dict(msg,text=N.api.call_args.kwargs["text"]),TOKEN,ADMIN)
            self.assertEqual(new["draft"],text)
            self.assertEqual(new["expanded"],"manual")
            self.assertEqual(new["suggested"],"bz")
            self.assertNotIn("Mənbə",new["voice"])
            old=fixture(TITLE); _,mac=card(old)
            self.assertNotIn("expandrb",json.dumps(T.keyboard(mac,old)))
            self.assertEqual(T.decode(TOKEN,T.encode(TOKEN,old,"both"))["data"],old)

if __name__=="__main__":
    unittest.main()
