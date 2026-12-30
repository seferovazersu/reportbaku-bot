import os,time,unittest,tempfile
from pathlib import Path
from unittest.mock import Mock,patch
import control_center as C
import control_state as S
import control_bridge as B
import growth_render as G
import growth_payload as GP
import news_desk as N
import poll_approvals as P
import story_visual as V
class ControlTest(unittest.TestCase):
    def setUp(self):
        self.env=patch.dict(os.environ,{"CONTROL_CENTER_ENABLED":"true","SMART_GROWTH_ENABLED":"true"})
        self.env.start();self.addCleanup(self.env.stop)
    def test_settings(self):
        p=[];self.assertTrue(S.set_preference(p,"daily",True,10))
        self.assertFalse(S.set_preference(p,"daily",False,9))
        self.assertTrue(S.preference("daily",p))
        with patch.dict(os.environ,{"CONTROL_CENTER_ENABLED":"false","SMART_GROWTH_DAILY_AUTO":"false"}):
            self.assertFalse(S.preference("daily",p))
    def test_wire(self):
        wire=S.encode("123:key",dict(type="setting",key="story",value=False))
        self.assertFalse(S.decode("123:key",wire)["value"])
        with self.assertRaises(Exception):S.decode("123:key",wire.replace("false","true"))
    def test_menu_admin_only(self):
        n=Mock(ADMIN="22",TOKEN="123:key")
        m=dict(chat=dict(type="private",id=22),text="/panel")
        self.assertFalse(C.handle(n,dict(m,**{"from":{"id":33}})))
        self.assertTrue(C.handle(n,dict(m,**{"from":{"id":22}})))
        self.assertTrue(n.api.call_args.kwargs["reply_markup"]["is_persistent"])
    def test_story_bridge_no_publication(self):
        p=[];by={};data=dict(type="story",brand="bz",style="night",format="story",text="Harada gəzmək istəyirsiniz?",items=["Park","Bulvar"],media=None,ref="a"*24)
        wire=S.encode("123:key",data)
        f=Mock(ND_TOKEN="123:key",_new_custom_entry_base=P._new_custom_entry_base)
        B.receive(f,{"text":wire},p,by,{})
        B.receive(f,{"text":wire},p,by,{})
        self.assertEqual(len(p),1);self.assertEqual(p[0]["status"],"building");self.assertEqual(p[0]["account"],"bz")
    def test_render(self):
        for brand in ("rb","bz"):
            p=GP.make(brand,"story","Bakıda hansı məkanı seçirsiniz?",["Park","Muzey","Bulvar"],"Redaksiya")
            for style in ("city","night","light"):
                im=V.render(p,style);self.assertEqual(im.size,(1080,1920))
            with tempfile.TemporaryDirectory() as tmp:
                path=Path(tmp)/"photo.jpg";im.save(path);self.assertEqual(V.render(p,"city",path).size,(1080,1920))
    def test_story_preview_and_style(self):
        p=GP.make("rb","story","Sizin fikriniz nədir?",["Bəli","Xeyr"],"Redaksiya")
        e=GP.create_entry(p,[],P._new_custom_entry_base)
        pending=[e]
        with tempfile.TemporaryDirectory() as tmp:
            f=Mock();f.POSTS_DIR=Path(tmp)/"posts";f.tg_post.return_value=True
            f.buttons.return_value='{"inline_keyboard":[]}'
            G.build(e,pending,f)
            self.assertEqual(pending[1]["status"],"pending");self.assertIn("story_design",pending[1])
            f._new_custom_entry_base=P._new_custom_entry_base
            B.change_style(f,{},pending[1],pending,{x["id"]:x for x in pending})
            self.assertEqual(pending[-1]["story_style"],"night");self.assertEqual(pending[1]["status"],"pending")
if __name__=="__main__":unittest.main()
