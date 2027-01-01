"""Durable GitHub state / Telegram update acknowledgement regression tests."""
import json
import os
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
import poll_approvals as P
import state_sync as S

def git(cwd,*args):
    return subprocess.run(["git",*args],cwd=cwd,check=True,capture_output=True,text=True).stdout

class StateSyncTests(unittest.TestCase):
    def test_local_remote_persistence_and_nonforce_rebase(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);remote=root/"origin.git";a=root/"runner";b=root/"editor"
            git(root,"init","--bare","--initial-branch=main",str(remote))
            git(root,"clone",str(remote),str(a))
            git(a,"config","user.name","test");git(a,"config","user.email","test@example.invalid")
            (a/"code.txt").write_text("v1")
            git(a,"add","code.txt");git(a,"commit","-m","base");git(a,"push","origin","main")
            git(root,"clone",str(remote),str(b))
            git(b,"config","user.name","test");git(b,"config","user.email","test@example.invalid")
            (b/"code.txt").write_text("v2")
            git(b,"commit","-am","human edit");git(b,"push","origin","main")
            (a/"pending.json").write_text('[{"id":"new-draft"}]')
            old=os.getcwd()
            try:
                os.chdir(a)
                with patch.dict(os.environ,{"GITHUB_REF_NAME":"main","GITHUB_REF_TYPE":"branch"}):
                    S.sync_state()
                    S.sync_state() # no duplicate commit
            finally: os.chdir(old)
            git(b,"pull","--ff-only")
            self.assertEqual((b/"code.txt").read_text(),"v2")
            self.assertEqual(json.loads((b/"pending.json").read_text()),[{"id":"new-draft"}])

    def test_before_card_and_ack_and_fail_closed(self):
        update={"update_id":123,"message":{"from":{"id":1},"text":"Bu, sınaq məqsədilə yazılmış kifayət qədər uzun xəbər mətnidir."}}
        for failure in (False,True):
            events=[]
            def tg(method,params):
                if method=="getUpdates":
                    if "offset" in params:
                        events.append("ack");return []
                    return [update]
                if method=="sendMessage":
                    events.append("card");return {"message_id":12}
                return True
            def checkpoint():
                events.append("checkpoint")
                self.assertTrue(any(x.get("kind")=="news" for x in json.loads(P.PENDING_FILE.read_text())))
                if failure: raise S.StateSyncError("test offline")
            with tempfile.TemporaryDirectory() as tmp,patch.object(P,"PENDING_FILE",Path(tmp)/"pending.json"),patch.object(P,"TG_TOKEN","fake"),patch.object(P,"TG_CHAT","1"),patch.object(P,"ND_ENABLED",False),patch.object(P,"tg",side_effect=tg),patch.object(P,"checkpoint",side_effect=checkpoint):
                if failure:
                    with self.assertRaises(S.StateSyncError):P.main()
                    self.assertEqual(events,["checkpoint"])
                else:
                    P.main()
                    self.assertEqual(events,["checkpoint","card","checkpoint","ack"])

    def test_corrupt_remote_not_replaced_by_empty_state(self):
        with tempfile.TemporaryDirectory() as tmp,patch.dict(os.environ,{"BOT_STATE_CHECKPOINT":"1"}):
            p=Path(tmp)/"pending.json";p.write_text("broken")
            Path(str(p)+".bak").write_text("[]")
            with self.assertRaises(S.StateSyncError):P.safe_load_pending(p)
            self.assertEqual(p.read_text(),"broken")

if __name__=="__main__":unittest.main()
