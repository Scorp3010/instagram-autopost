"""Checks that the token in .env can reach the Instagram account. Never prints the token."""
import os

import requests
from dotenv import load_dotenv

load_dotenv()
token = os.environ.get("IG_ACCESS_TOKEN", "").strip()
user_id = os.environ.get("IG_USER_ID", "").strip()

if not token or token.startswith("paste-"):
    raise SystemExit("No token found. Put IG_ACCESS_TOKEN=... in the .env file first.")
if not user_id or user_id == "17841400000000000":
    raise SystemExit("No Instagram user ID found. Put IG_USER_ID=... in the .env file first.")

base = f"https://graph.facebook.com/v26.0/{user_id}"
checks = [
    ("Account name", base, {"fields": "username"}),
    ("Publishing quota", f"{base}/content_publishing_limit", {}),
]
for label, url, params in checks:
    r = requests.get(url, params={**params, "access_token": token}, timeout=30)
    print(f"{label}: HTTP {r.status_code}")
    print("  ", r.json())
