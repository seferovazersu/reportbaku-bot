"""Persist bot state on the selected GitHub branch without force-pushing.

The poller calls this before Telegram update acknowledgement. The workflows
also call it after rendering. No credentials or remote URLs are logged.
"""
import os
import subprocess
import sys
from pathlib import Path

class StateSyncError(RuntimeError):
    pass

def git(*args, check=True):
    try:
        result = subprocess.run(["git", *args], capture_output=True, text=True, timeout=45)
    except (OSError, subprocess.TimeoutExpired) as ex:
        raise StateSyncError("GitHub state əməliyyatı alınmadı: "+args[0]) from ex
    if check and result.returncode:
        raise StateSyncError("GitHub state əməliyyatı alınmadı: "+args[0])
    return result

def sync_state():
    branch = os.environ.get("GITHUB_REF_NAME","")
    if not branch or os.environ.get("GITHUB_REF_TYPE","branch") != "branch":
        raise StateSyncError("GitHub branch müəyyən edilmədi.")
    if git("branch","--show-current").stdout.strip() != branch:
        raise StateSyncError("GitHub branch checkout uyğun deyil.")
    git("config","user.name","reportbaku-bot")
    git("config","user.email","bot@users.noreply.github.com")
    paths = [p for p in ("pending.json","posts") if Path(p).exists()]
    if paths:
        git("add","-A","--",*paths)
    diff = git("diff","--cached","--quiet",check=False)
    if diff.returncode == 1:
        git("commit","-qm","bot: state checkpoint")
    elif diff.returncode != 0:
        raise StateSyncError("GitHub state diff alınmadı.")
    # Avoid extra network round-trips in the idle fast-poll loop.
    ahead = git("rev-list","--count","origin/"+branch+"..HEAD",check=False)
    if ahead.returncode == 0 and ahead.stdout.strip() == "0":
        return
    # If a human committed code during the job, rebase safely. Never force push.
    if git("push","-q","origin","HEAD:refs/heads/"+branch,check=False).returncode:
        print("  GitHub state push yenidən yoxlanılır.")
        pull=git("pull","--rebase","--autostash","origin",branch,check=False)
        if pull.returncode:
            raise StateSyncError("GitHub state sinxronlaşmadı (rebase). Telegram sorğuları təsdiqlənmədi.")
        git("push","-q","origin","HEAD:refs/heads/"+branch)
    print("  GitHub state saxlanıldı.")

def checkpoint():
    if os.environ.get("BOT_STATE_CHECKPOINT","") == "1":
        sync_state()

if __name__=="__main__":
    try:
        sync_state()
    except StateSyncError as ex:
        print(str(ex),file=sys.stderr)
        sys.exit(1)
