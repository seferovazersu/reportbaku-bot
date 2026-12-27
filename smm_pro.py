"""ReportBaku / BakuZoom SMM PRO: read-only Instagram reports to the admin chat."""
import argparse
import json
import os
import re
import statistics
import urllib.error
import urllib.parse
import urllib.request
from collections import defaultdict
from datetime import datetime, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

BAKU = ZoneInfo("Asia/Baku")
FIELDS = "id,media_type,media_product_type,timestamp,like_count,comments_count,caption,permalink"
METRICS = ("views", "reach", "shares", "saved", "total_interactions", "follows")
NAMES = {"views": "Baxış", "reach": "Əhatə", "likes": "Bəyənmə", "comments": "Şərh",
         "shares": "Paylaşılma", "saved": "Yadda saxlanma", "follows": "Postdan izləmə"}
FORMATS = {"REELS": "Reels", "IMAGE": "Foto", "CAROUSEL_ALBUM": "Karusel", "VIDEO": "Video"}
HOSTS = ("graph.facebook.com", "graph.instagram.com")
MAX_POSTS = 60
MAX_INSIGHTS = 25
MAX_PAGES = 4
DAYS = 7


class ApiError(Exception):
    def __init__(self, status=None, code=None, subcode=None, kind="API"):
        self.status, self.code, self.subcode = status, code, subcode
        super().__init__(f"{kind}: HTTP {status or '—'} / kod {code or '—'}")


def number(value):
    return value if isinstance(value, (int, float)) and not isinstance(value, bool) and value >= 0 else None


def fmt(value):
    return "—" if value is None else f"{value:,.0f}".replace(",", " ")


def safe_text(value, limit=74):
    return " ".join(str(value or "").split())[:limit]


def timestamp(value):
    try:
        dt = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
        return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)
    except (ValueError, TypeError):
        return None


def request_json(url, data=None, headers=None):
    req = urllib.request.Request(url, data=data, headers=headers or {})
    try:
        with urllib.request.urlopen(req, timeout=12) as res:
            obj = json.load(res)
    except urllib.error.HTTPError as exc:
        try:
            err = json.loads(exc.read()).get("error", {})
            if not isinstance(err, dict):
                err = {}
        except Exception:
            err = {}
        # Never show API response messages, URLs, tokens or traceback.
        raise ApiError(exc.code, err.get("code"), err.get("error_subcode")) from None
    except (OSError, ValueError, TimeoutError):
        raise ApiError(kind="Bağlantı") from None
    if not isinstance(obj, dict):
        raise ApiError(kind="Cavab formatı")
    if "error" in obj:
        err = obj["error"] if isinstance(obj["error"], dict) else {}
        raise ApiError(code=err.get("code"), subcode=err.get("error_subcode"))
    return obj


class Graph:
    def __init__(self, token, uid, host="graph.facebook.com", version="v26.0"):
        if host not in HOSTS or not re.fullmatch(r"v\d+\.0", version):
            raise ValueError("Graph host/versiya yanlışdır")
        if not token or not str(uid).isdigit():
            raise ValueError("Token və ya hesab ID-si yoxdur")
        self.token, self.uid, self.host, self.version = token, str(uid), host, version

    def get(self, path, params):
        if not re.fullmatch(r"\d+(?:/(?:media|insights))?", path):
            raise ValueError("İcazəsiz API yolu")
        url = f"https://{self.host}/{self.version}/{path}?" + urllib.parse.urlencode(params)
        return request_json(url, headers={"Authorization": "Bearer " + self.token,
                                          "Accept": "application/json"})

    def profile(self):
        return self.get(self.uid, {"fields": "id,username,followers_count,media_count"})

    def media(self, cutoff):
        rows, ids, after, seen_cursors = [], set(), None, set()
        complete = False
        warning = None
        for _ in range(MAX_PAGES):
            params = {"fields": FIELDS, "limit": 30}
            if after:
                params["after"] = after
            try:
                answer = self.get(self.uid + "/media", params)
            except ApiError as exc:
                # Some API versions/account types omit media_product_type.
                if exc.code == 100 and "media_product_type" in params["fields"]:
                    params["fields"] = FIELDS.replace("media_product_type,", "")
                    try:
                        answer = self.get(self.uid + "/media", params)
                    except ApiError as fallback:
                        if not rows:
                            raise
                        warning = str(fallback)
                        break
                elif not rows:
                    raise
                else:
                    warning = str(exc)
                    break
            data = answer.get("data", [])
            if not isinstance(data, list):
                raise ApiError(kind="Media cavabı")
            dates = []
            for raw in data:
                if not isinstance(raw, dict):
                    continue
                dt = timestamp(raw.get("timestamp"))
                if dt:
                    dates.append(dt)
                mid = str(raw.get("id", ""))
                if not dt or dt < cutoff or not mid.isdigit() or mid in ids:
                    continue
                # Profile media endpoint normally excludes Stories; guard explicitly.
                if raw.get("media_product_type") == "STORY":
                    continue
                ids.add(mid)
                rows.append(dict(raw, id=mid, dt=dt))
                if len(rows) >= MAX_POSTS:
                    break
            if len(rows) >= MAX_POSTS:
                warning = f"Son {MAX_POSTS} postla məhdudlaşdırılıb"
                break
            paging = answer.get("paging") or {}
            after = (paging.get("cursors") or {}).get("after")
            if not paging.get("next"):
                complete = True
                break
            if dates and max(dates) < cutoff:
                complete = True
                break
            if not after or after in seen_cursors:
                warning = "Səhifələmə tamamlanmadı"
                break
            seen_cursors.add(after)
        if not complete and not warning:
            warning = "API səhifə limiti"
        return sorted(rows, key=lambda r: r["dt"], reverse=True), warning

    def insights(self, mid):
        # Prefer one request. Fall back on reduced metric sets when a metric is unsupported.
        for fields in (",".join(METRICS), "views,reach,shares,saved,total_interactions", "reach,shares,saved"):
            try:
                return parse_metrics(self.get(mid + "/insights", {"metric": fields})), None
            except ApiError as exc:
                if exc.code != 100:
                    return {}, exc
                last = exc
        return {}, last

    def follower_changes(self, now):
        # Account-level data, no local follower snapshots or repo writes.
        # Full completed 7 UTC days avoids claiming current incomplete day.
        until = now.astimezone(timezone.utc).replace(hour=0, minute=0, second=0, microsecond=0)
        since = until - timedelta(days=DAYS)
        data = self.get(self.uid + "/insights", {"metric": "follows_and_unfollows",
                        "period": "day", "metric_type": "total_value", "breakdown": "follow_type",
                        "since": int(since.timestamp()), "until": int(until.timestamp())})
        follows = unfollows = None
        for row in data.get("data", []):
            if row.get("name") != "follows_and_unfollows":
                continue
            for breakdown in (row.get("total_value") or {}).get("breakdowns", []):
                dims = [str(x).lower() for x in breakdown.get("dimension_keys", [])]
                if "follow_type" not in dims:
                    continue
                i = dims.index("follow_type")
                for result in breakdown.get("results", []):
                    vals = result.get("dimension_values") or []
                    value = number(result.get("value"))
                    if len(vals) <= i or value is None:
                        continue
                    label = str(vals[i]).upper().replace(" ", "_")
                    if label in ("FOLLOWER", "FOLLOW", "FOLLOWS", "FOLLOWED"):
                        follows = value
                    elif label in ("NON_FOLLOWER", "NONFOLLOWER", "UNFOLLOW", "UNFOLLOWS", "UNFOLLOWED"):
                        unfollows = value
        return follows, unfollows


def parse_metrics(obj):
    out = {}
    for row in obj.get("data", []):
        if not isinstance(row, dict):
            continue
        val = (row.get("total_value") or {}).get("value")
        if val is None:
            vals = row.get("values") or []
            val = vals[0].get("value") if len(vals) == 1 and isinstance(vals[0], dict) else None
        val = number(val)
        if row.get("name") in METRICS and val is not None:
            out[row["name"]] = val
    return out


def pending_index(path=Path("pending.json")):
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(raw, list):
            return {}
        return {str(r["instagram_id"]): {"category": safe_text(r.get("category")),
                                         "headline": safe_text(r.get("headline"))}
                for r in raw if isinstance(r, dict) and r.get("instagram_id")}
    except (OSError, ValueError):
        return {}


def collect(api, expected, now, lookup, report_insights=True):
    profile = api.profile()
    username = str(profile.get("username") or "")
    if username.casefold() != expected.casefold():
        raise ValueError(f"Hesab uyğun gəlmir; gözlənilən @{expected}. Secret ID/Token yoxlanmalıdır.")
    rows, warning = api.media(now - timedelta(days=DAYS))
    insights_error = None
    for i, row in enumerate(rows):
        meta = lookup.get(row["id"], {})
        row["headline"] = meta.get("headline") or safe_text(row.get("caption")) or "Başlıqsız post"
        row["category"] = meta.get("category") or "Naməlum"
        row["format"] = FORMATS.get(row.get("media_product_type"),
                                    FORMATS.get(row.get("media_type"), "Digər"))
        row["metrics"] = {}
        for key, field in (("likes", "like_count"), ("comments", "comments_count")):
            value = number(row.get(field))
            if value is not None:
                row["metrics"][key] = value
        if report_insights and i < MAX_INSIGHTS and not (insights_error and insights_error.code in (10, 190, 200, 4, 17, 32, 613)):
            result, err = api.insights(row["id"])
            row["metrics"].update(result)
            if err:
                insights_error = err
    changes = (None, None)
    change_error = None
    if report_insights:
        try:
            changes = api.follower_changes(now)
        except ApiError as exc:
            change_error = str(exc)
    return {"username": username, "followers": number(profile.get("followers_count")),
            "rows": rows, "warning": warning, "insights_error": str(insights_error) if insights_error else None,
            "changes": changes, "change_error": change_error, "full_insights": report_insights}


def values(rows, metric):
    return [r["metrics"][metric] for r in rows if metric in r["metrics"]]


def median_score(rows):
    scores = [r["metrics"]["likes"] + r["metrics"]["comments"] for r in rows
              if "likes" in r["metrics"] and "comments" in r["metrics"]]
    return statistics.median(scores) if scores else None, len(scores)


def grouped(rows, field):
    groups = defaultdict(list)
    for row in rows:
        key = row[field] if field != "hour" else row["dt"].astimezone(BAKU).hour
        if key != "Naməlum":
            groups[key].append(row)
    ranked = []
    for key, items in groups.items():
        score, n = median_score(items)
        if n >= 3:
            ranked.append((key, score, n))
    return sorted(ranked, key=lambda r: (-r[1], str(r[0])))


def report(result, now):
    rows, changes = result["rows"], result["changes"]
    lines = [f"📊 SMM PRO | @{result['username']}", f"Son {DAYS} gün • {now.astimezone(BAKU):%d.%m.%Y %H:%M} Bakı",
             f"👥 İzləyici: {fmt(result['followers'])}", f"Paylaşım nümunəsi: {len(rows)}"]
    a, b = changes
    if a is not None and b is not None:
        lines.append(f"İzləmələr +{fmt(a)} / ayrılmalar −{fmt(b)} | xalis {a-b:+.0f} (son 7 tamamlanmış UTC günü)")
    else:
        lines.append("İzləyici dəyişməsi: API-dən alınmadı (sıfır demək deyil).")
    if result["warning"]:
        lines.append("⚠️ " + result["warning"])
    if result["insights_error"]:
        lines.append("⚠️ Insights qismən/yox: " + result["insights_error"])
    if result["change_error"]:
        lines.append("⚠️ İzləyici analizi: " + result["change_error"])
    if not rows:
        return "\n".join(lines + ["Bu dövrdə analiz ediləcək post yoxdur."])
    lines.extend(["", "📌 Postların hazırkı ümumi göstəriciləri (həyatboyu; dövr ərzində deyil):"])
    for metric in NAMES:
        if metric == "follows":
            continue
        v = values(rows, metric)
        if v:
            # Reach summed across posts is not unique account reach.
            label = NAMES[metric] + (" (postlar üzrə cəm, təkrar ola bilər)" if metric == "reach" else "")
            lines.append(f"• {label}: {fmt(sum(v))} ({len(v)}/{len(rows)} post)")
        elif metric != "follows":
            lines.append(f"• {NAMES[metric]}: məlumat yoxdur")
    lines.append(f"Postdan izləmə: {fmt(sum(values(rows,'follows')))} ({len(values(rows,'follows'))}/{len(rows)} post)" if values(rows,"follows") else "Postdan izləmə: məlumat yoxdur")
    mature = [r for r in rows if now - r["dt"] >= timedelta(hours=24)]
    metric = next((k for k in ("views", "reach") if len(values(mature, k)) >= 3), None)
    if metric is None:
        metric = "likes"
    ranked = [r for r in mature if metric in r["metrics"]]
    ranked.sort(key=lambda r: -r["metrics"][metric])
    if ranked:
        lines += ["", f"🏆 Ən uğurlu postlar ({NAMES[metric]}, 24+ saatlıq postlar):"]
        for row in ranked[:3]:
            lines.append(f"• {row['headline']} — {fmt(row['metrics'][metric])}")
        if len(ranked) >= 5:
            base = statistics.median(r["metrics"][metric] for r in ranked)
            viral = [r for r in ranked if base > 0 and r["metrics"][metric] >= base*3]
            if viral:
                lines.append("🔥 Potensial trend: " + viral[0]["headline"] + f" ({viral[0]['metrics'][metric]/base:.1f}× median)")
    lines += ["", "💡 Tövsiyələr (24+ saatlıq, ən azı 3 post/qrup; bəyənmə+şərh medianı):"]
    for field, label in (("format", "Format"), ("category", "Kateqoriya"), ("hour", "Saat (Bakı)")):
        best = grouped(mature, field)
        if best:
            key, score, n = best[0]
            key = f"{key:02d}:00–{key:02d}:59" if field == "hour" else key
            lines.append(f"• {label}: {key} — {fmt(score)} ({n} post)")
        else:
            lines.append(f"• {label}: nəticə üçün məlumat azdır")
    lines += ["• Reklam: güclü postları kiçik sınaq üçün nəzərdən keçir; xərc/izləyici göstəricisi Ads API olmadan hesablanmır.",
              "Müqayisə müşahidədir, nəticə zəmanəti deyil; reklam və orqanik göstəricilər ayrılmayıb."]
    return "\n".join(lines)


def comparison(results):
    if len(results) != 2:
        return "🔁 Müqayisə: iki hesabdan da məlumat alınmadı."
    a, b = results
    lines = ["🔁 REPORTBAKU ↔ BAKUZOOM | 7 günlük post nümunəsi",
             "Müqayisə: eyni ölçü vahidi (bəyənmə+şərh medianı), 24+ saatlıq postlar."]
    for result in (a, b):
        mature = [r for r in result["rows"] if r.get("dt") and result["now"] - r["dt"] >= timedelta(hours=24)]
        med, n = median_score(mature)
        lines.append(f"@{result['username']} | izləyici {fmt(result['followers'])} | post {len(result['rows'])} | median {fmt(med)} ({n} post)")
    if a["warning"] or b["warning"]:
        lines.append("⚠️ Nümunələrdən ən azı biri natamamdır.")
    lines.append("Kiçik nümunə və fərqli auditoriyalara görə bunu qalib elan etmək kimi qəbul etmə.")
    return "\n".join(lines)


def send_telegram(token, chat, text):
    if not token or not chat:
        raise ValueError("TELEGRAM_TOKEN / TELEGRAM_CHAT_ID yoxdur")
    # Plain text: no HTML injection from captions. Only sendMessage; never consume getUpdates.
    if len(text) > 3900:
        raise ValueError("Telegram hesabatı çox uzundur")
    data = urllib.parse.urlencode({"chat_id": chat, "text": text,
                                  "disable_web_page_preview": "true"}).encode()
    answer = request_json("https://api.telegram.org/bot" + token + "/sendMessage", data=data)
    if answer.get("ok") is not True:
        raise ApiError(kind="Telegram")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--self-test", action="store_true")
    parser.add_argument("--basic-only", action="store_true", help="Yalnız əsas göstəricilər")
    args = parser.parse_args()
    if args.self_test:
        self_test()
        return 0

    now, lookup = datetime.now(timezone.utc), pending_index()
    token, chat = os.getenv("TELEGRAM_TOKEN", ""), os.getenv("TELEGRAM_CHAT_ID", "")
    results, failures = [], []
    version = os.getenv("SMM_GRAPH_VERSION") or "v26.0"
    for name, suffix in (("reportbaku", ""), ("bakuzoom", "_2")):
        try:
            api = Graph(os.getenv("INSTAGRAM_TOKEN"+suffix, ""), os.getenv("INSTAGRAM_USER_ID"+suffix, ""),
                        os.getenv("SMM_GRAPH_HOST"+suffix) or "graph.facebook.com", version)
            result = collect(api, name, now, lookup, not args.basic_only)
            result["now"] = now
            results.append(result)
            text = report(result, now)
        except (ApiError, ValueError) as exc:
            failures.append(name)
            text = f"⚠️ SMM PRO | @{name}: {exc}\nDigər hesab ayrıca yoxlanılır."
        try:
            send_telegram(token, chat, text)
            print(f"@{name}: hesabat adminə göndərildi.")
        except (ApiError, ValueError):
            print(f"@{name}: Telegram-a göndərilmədi.")
            return 2
    try:
        send_telegram(token, chat, comparison(results))
    except (ApiError, ValueError):
        print("Müqayisə göndərilmədi.")
        return 2
    return 1 if failures else 0


def self_test():
    """Offline fixture; never calls real Instagram or Telegram."""
    now = datetime(2026, 12, 27, 12, tzinfo=timezone.utc)
    class Fake:
        def profile(self):
            return {"username": "reportbaku", "followers_count": 100}
        def media(self, cutoff):
            return [{"id": str(i+1), "dt": now-timedelta(days=2), "media_type": "IMAGE",
                     "caption": "Test", "like_count": i, "comments_count": 0} for i in range(6)], None
        def insights(self, mid):
            return ({"views": int(mid)*100, "reach": 0, "saved": 0}, None)
        def follower_changes(self, now):
            return 8, 2
    rows = collect(Fake(), "reportbaku", now, {"1":{"category":"Xəbər", "headline":"Yerli test"}})
    assert rows["rows"][0]["category"] == "Xəbər"
    assert len(values(rows["rows"], "reach")) == 6 and sum(values(rows["rows"], "reach")) == 0
    assert "xalis +6" in report(rows, now)
    assert "0 (6/6 post)" in report(rows, now)
    assert "Paylaşılma: məlumat yoxdur" in report(rows, now)
    assert parse_metrics({"data":[{"name":"views", "values":[{"value":0}]}, {"name":"reach", "total_value":{"value":45}}]}) == {"views":0,"reach":45}
    try:
        collect(Fake(), "bakuzoom", now, {})
        raise AssertionError("wrong account accepted")
    except ValueError:
        pass
    rows["now"] = now
    other = dict(rows, username="bakuzoom", followers=200)
    assert "@bakuzoom" in comparison([rows,other])
    basic = collect(Fake(), "reportbaku", now, {}, False)
    assert not values(basic["rows"], "views") and len(values(basic["rows"], "likes")) == 6
    assert len(report(rows, now)) < 3900
    class FakeGraph(Graph):
        def __init__(self):
            self.uid = "123"
            self.calls = []
        def get(self, path, params):
            self.calls.append((path, params.copy()))
            if path.endswith("/media"):
                if params.get("after") == "cursor1":
                    return {"data":[{"id":"10", "timestamp":"2026-12-26T00:00:00+00:00"},
                                    {"id":"11", "timestamp":"2026-12-26T01:00:00+00:00"},
                                    {"id":"99", "timestamp":"2026-11-01T00:00:00+00:00"}]}
                return {"data":[{"id":"10", "timestamp":"2026-12-26T00:00:00+00:00"}],
                        "paging":{"next":"https://untrusted.example/ignored", "cursors":{"after":"cursor1"}}}
            if path == "123/insights":
                return {"data":[{"name":"follows_and_unfollows", "total_value":{"breakdowns":[
                    {"dimension_keys":["follow_type"], "results":[{"dimension_values":["FOLLOWER"],"value":7},
                       {"dimension_values":["NON_FOLLOWER"],"value":2}]}]}}]}
            if "follows" in params.get("metric", ""):
                raise ApiError(400,100)
            return {"data":[{"name":"reach","values":[{"value":42}]}]}
    mock=FakeGraph()
    found, warning=mock.media(now-timedelta(days=7))
    assert len(found)==2 and warning is None and mock.calls[1][1]["after"]=="cursor1"
    assert mock.follower_changes(now)==(7,2)
    assert mock.insights("10")==({"reach":42},None)
    assert len(report(rows, now).split("Postdan izləmə:")) == 2
    print("SMM PRO offline tests: PASS")


if __name__ == "__main__":
    raise SystemExit(main())
