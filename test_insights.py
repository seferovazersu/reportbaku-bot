import os, requests

TOKEN = os.environ["INSTAGRAM_TOKEN"]
IG_ID = os.environ["INSTAGRAM_ID"]
G = "https://graph.facebook.com/v21.0"

p = requests.get(f"{G}/me/permissions", params={"access_token": TOKEN}).json()
print("İCAZƏLƏR:", [x["permission"] for x in p.get("data", []) if x["status"] == "granted"])

r = requests.get(f"{G}/{IG_ID}/media", params={
    "fields": "id,media_type,timestamp,permalink",
    "limit": 5, "access_token": TOKEN}).json()
if "error" in r:
    print("MEDIA XƏTASI:", r["error"]["message"])
    raise SystemExit

for m in r["data"]:
    print(m["timestamp"][:16], m["media_type"], m["permalink"])
    for metrics in ("reach,saved,shares,likes,comments,views",
                    "reach,saved,shares,likes,comments"):
        i = requests.get(f"{G}/{m['id']}/insights", params={
            "metric": metrics, "access_token": TOKEN}).json()
        if "error" not in i:
            print("  ", {x["name"]: x["values"][0]["value"] for x in i["data"]})
            break
    else:
        print("  INSIGHTS XƏTASI:", i["error"]["message"])
