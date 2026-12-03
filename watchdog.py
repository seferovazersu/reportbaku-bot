"""
ReportBaku - növbə gözətçisi: 30 dəqiqədən çox işləyən və ya növbədə qalan işləri ləğv edir.
Özü və digər gözətçi işləri ləğv edilmir.
"""
import json
import os
import urllib.parse
import urllib.request
from datetime import datetime, timedelta, timezone

REPO = os.environ.get("GITHUB_REPOSITORY", "")
TOKEN = os.environ.get("GH_TOKEN", "")
ME = "Növbə gözətçisi"
LIMIT = timedelta(minutes=30)
API = "https://api.github.com/repos/%s/actions" % REPO


def call(method, url):
    req = urllib.request.Request(url, method=method, headers={
        "Authorization": "Bearer " + TOKEN, "Accept": "application/vnd.github+json"})
    with urllib.request.urlopen(req, timeout=60) as r:
        body = r.read()
        return json.loads(body) if body else {}


def runs(status):
    return call("GET", API + "/runs?status=%s&per_page=100" % status).get("workflow_runs", [])


def main():
    now = datetime.now(timezone.utc)
    cancelled = []
    for status in ("in_progress", "queued"):
        for r in runs(status):
            if r.get("name") == ME:
                continue
            started = datetime.fromisoformat(r["run_started_at"].replace("Z", "+00:00")) if r.get("run_started_at") else None
            created = datetime.fromisoformat(r["created_at"].replace("Z", "+00:00"))
            age = now - (started or created)
            if age > LIMIT:
                try:
                    call("POST", API + "/runs/%d/cancel" % r["id"])
                    cancelled.append("%s (#%d, %d dəq.)" % (r["name"], r["run_number"], age.total_seconds() // 60))
                except Exception as e:
                    print("Ləğv olunmadı:", r["name"], str(e)[:100])
    print("Ləğv edilən işlər:", cancelled or "yoxdur")
    tok, chat = os.environ.get("TELEGRAM_TOKEN", ""), os.environ.get("TELEGRAM_CHAT_ID", "")
    if cancelled and tok and chat:
        text = "🛑 Növbə gözətçisi tıxanmış işləri ləğv etdi:\n\n" + "\n".join("• " + c for c in cancelled)
        data = urllib.parse.urlencode({"chat_id": chat, "text": text[:4000]}).encode()
        urllib.request.urlopen("https://api.telegram.org/bot%s/sendMessage" % tok, data=data, timeout=60)


if __name__ == "__main__":
    main()
