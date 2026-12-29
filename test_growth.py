import os, time, unittest
from datetime import datetime,timezone
from unittest.mock import patch,Mock
from tempfile import TemporaryDirectory
from pathlib import Path
import growth_payload as G
import growth_news as N
import news_desk
import poll_approvals as P
import growth_render as R
from growth_reels import captions

class TestGrowth(unittest.TestCase):
    def setUp(self):
        self.stamp=int(time.time())
        self.token="12345:fake"
        self.data=G.make("rb","story","Bakıda nə görmək istəyirsiniz?",["Park","Muzey"],"Redaksiya",self.stamp)
    def test_signature(self):
        wire=G.encode(self.token,self.data)
        self.assertEqual(G.decode(self.token,wire),self.data)
        with self.assertRaises(G.BridgeError):G.decode(self.token,wire.replace("Park","Bağ"))
        with self.assertRaises(G.BridgeError):G.decode(self.token,wire,self.stamp+86401)
    def test_card(self):
        text,mac=G.card_text(self.data,self.token,22)
        msg={"chat":{"type":"private","id":22},"from":{"id":12345,"is_bot":True},"text":text}
        self.assertEqual(G.read_card(msg,self.token,22)[0],self.data)
        with self.assertRaises(G.BridgeError):G.read_card(msg,self.token,23)
    def test_admin_gate(self):
        with patch.dict(os.environ,{"SMART_GROWTH_ENABLED":"true"}):
            with patch.object(news_desk,"ADMIN","22"),patch.object(news_desk,"reply_user") as reply:
                news_desk.handle({"chat":{"type":"private","id":33},"from":{"id":33},"text":"/gunun5 rb"})
                reply.assert_called_once()
        self.assertEqual(news_desk.command("/gunun5 rb"),("gunun5","rb"))
    def test_digest(self):
        now=datetime(2026,12,29,19,30,tzinfo=timezone.utc)
        def row(headline,account="rb",status="published",at="2026-12-29T19:00:00+00:00"):
            return dict(headline=headline,account=account,status=status,published_at=at,kind="post")
        rows=[row("Bakıda yeni park açılıb"),row("Bakıda yeni park açılıb"),row("Yeni avtobus xətti açılıb"),
              row("BakuZoom üçün ayrı xəbər","bz"),row("Yayımlanmamış xəbər",status="pending"),
              row("Dünənki xəbər burada",at="2026-12-28T11:00:00+00:00")]
        self.assertEqual(len(N.digest_data("rb",rows,now)["items"]),2)
        self.assertEqual(len(N.digest_data("bz",rows,now)["items"]),1)
    def test_bridge(self):
        pending=[];by_id={}
        msg={"text":G.encode(self.token,self.data),"from":{"id":12345,"is_bot":True},"chat":{"type":"private","id":12345}}
        with patch.dict(os.environ,{"SMART_GROWTH_ENABLED":"true"}),patch.object(P,"ND_ENABLED",True),patch.object(P,"ND_TOKEN",self.token),patch.object(P,"TG_TOKEN","999:old"),patch.object(P,"TG_CHAT","22"),patch.object(P,"save"),patch.object(P,"notify"):
            self.assertTrue(P.handle_bridge_message(msg,pending,by_id,{}))
            self.assertTrue(P.handle_bridge_message(msg,pending,by_id,{}))
            self.assertEqual(len(pending),1);self.assertEqual(pending[0]["status"],"building")
    def test_visuals_both_brands(self):
        for brand in G.BRANDS:
            story=G.make(brand,"story","Siz hansı parkı seçirsiniz?",["Park","Muzey","Bulvar"],"Redaksiya")
            self.assertEqual(R.story(story).size,(1080,1920))
            carousel=G.make(brand,"carousel","Nə baş verib?",["Birinci məlumat","İkinci məlumat","Üçüncü məlumat"],"Redaksiya")
            ims=R.carousel(carousel)
            self.assertEqual(len(ims),4);self.assertTrue(all(im.size==(1080,1350) for im in ims))
    def test_approval_only(self):
        with TemporaryDirectory() as tmp,patch.dict(os.environ,{"SMART_GROWTH_ENABLED":"true"}):
            F=Mock();F.POSTS_DIR=Path(tmp)/"posts";F.tg_post.return_value=True
            e=G.create_entry(self.data,[],P._new_custom_entry_base)
            pending=[e];R.build(e,pending,F)
            self.assertEqual(e["status"],"built");self.assertEqual(pending[1]["status"],"pending")
            self.assertEqual(pending[1]["kind"],"story");self.assertTrue(Path(pending[1]["image"]).exists())
            self.assertEqual(F.tg_post.call_args.args[0],"sendPhoto")
    def test_timing(self):
        layers=captions("Bu gün Bakı şəhərində yeni park açıldı.",None,["Bakı"],0.15,4)
        self.assertGreater(len(layers),1);self.assertAlmostEqual(layers[-1][1],4.15)
        self.assertTrue(all(layer.width<=850 for _,_,layer in layers))
    def test_disabled(self):
        with patch.dict(os.environ,{"SMART_GROWTH_ENABLED":"false"}):
            self.assertFalse(G.enabled())
if __name__=="__main__":unittest.main()
