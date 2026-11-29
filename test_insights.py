import os, requests

TOKEN = os.environ["INSTAGRAM_TOKEN"]
IG_ID = os.environ["INSTAGRAM_ID"]
G = "https://graph.facebook.com/v21.0"

print("ID uzunluğu:", len(IG_ID), "| başlanğıc:", IG_ID[:5])

a = requests.get(f"{G}/me/accounts", params={
    "fields": "name,instagram_business_account", "access_token": TOKEN}).json()
print("SƏHİFƏLƏR:", a)

u = requests.get(f"{G}/{IG_ID}", params={
    "fields": "username", "access_token": TOKEN}).json()
print("HESAB:", u)
