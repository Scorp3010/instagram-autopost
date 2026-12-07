#!/usr/bin/env python3
"""
One-time helper, run on YOUR computer (not on GitHub):
  1. swaps your short-lived token (expires in ~1 hour) for a long-lived one (~60 days)
  2. finds your Instagram user id (the number the API needs, not your @username)

Works with tokens from "API setup with Unified login", "API setup with Facebook login"
and "API setup with Instagram login".

Usage:
  python setup_helper.py --token <SHORT_LIVED_TOKEN> --app-id <APP_ID> --app-secret <APP_SECRET>
  python setup_helper.py --token <TOKEN>          # just look up the Instagram user id

App ID and App Secret: developers.facebook.com -> your app -> App settings -> Basic.
Never commit the output of this script to GitHub — put it in GitHub Secrets.
"""

import argparse
import sys

import requests

VERSION = "v26.0"


def get(url: str, **params) -> dict:
    body = requests.get(url, params=params, timeout=60).json()
    if "error" in body:
        sys.exit(f"API error: {body['error'].get('message')}")
    return body


ERRORS: list[str] = []


def try_get(url: str, **params) -> dict | None:
    """Like get(), but records the API error and returns None instead of stopping."""
    body = requests.get(url, params=params, timeout=60).json()
    if "error" in body:
        ERRORS.append(f"{url.split('/v')[-1]}: {body['error'].get('message')}")
        return None
    return body


def explain_token(base: str, token: str) -> bool:
    """Ask Meta what this token is and which Instagram accounts it was granted."""
    info = try_get(f"{base}/debug_token", input_token=token, access_token=token)
    data = (info or {}).get("data", {})
    if not data:
        return False
    print("\nToken details from Meta:")
    print(f"  type: {data.get('type')}   valid: {data.get('is_valid')}   "
          f"expires_at: {data.get('expires_at')} (0 = never)")
    print(f"  permissions: {', '.join(data.get('scopes', [])) or '(none)'}")
    for gs in data.get("granular_scopes", []):
        if gs.get("scope", "").startswith("instagram") and gs.get("target_ids"):
            print(f"  {gs['scope']} granted for account id(s): {', '.join(gs['target_ids'])}")
    ig_ids = {t for gs in data.get("granular_scopes", [])
              if gs.get("scope") == "instagram_content_publish" for t in gs.get("target_ids", [])}
    for ig_id in ig_ids:
        who = try_get(f"{base}/{ig_id}", access_token=token, fields="username")
        name = f"@{who['username']}  " if who and who.get("username") else ""
        print(f"\n{name}IG_USER_ID = {ig_id}   (from the token's publish permission)")
    return bool(ig_ids)


def facebook_login_flow(token: str, app_id: str | None, app_secret: str | None) -> None:
    base = f"https://graph.facebook.com/{VERSION}"
    if app_id and app_secret:
        token = get(f"{base}/oauth/access_token", grant_type="fb_exchange_token",
                    client_id=app_id, client_secret=app_secret, fb_exchange_token=token)["access_token"]
        print("Long-lived token (valid ~60 days):\n", token, "\n")

    found = False

    # Unified login tokens (generated in "API setup with Unified login"): no Facebook Page needed
    assigned = try_get(f"{base}/me/assigned_instagram_accounts", access_token=token)
    for ig in (assigned or {}).get("data", []):
        found = True
        print(f"@{ig.get('username', '?')}  IG_USER_ID = {ig['id']}")

    # Facebook login tokens: Instagram is reached through a linked Facebook Page
    pages = try_get(f"{base}/me/accounts", access_token=token,
                    fields="name,instagram_business_account{id,username}")
    for page in (pages or {}).get("data", []):
        ig = page.get("instagram_business_account")
        if ig:
            found = True
            print(f"Page '{page['name']}'  ->  @{ig.get('username')}  IG_USER_ID = {ig['id']}")

    if not found:
        if explain_token(base, token):
            return
        if ERRORS:
            print("\nMeta's replies:")
            for e in ERRORS:
                print("  -", e)
        sys.exit("\nNo Instagram account found for this token.\n"
                 "- Unified login: make sure you accepted the tester invite in Instagram and used "
                 "'Generate token' after that.\n"
                 "- Facebook login: the token needs pages_show_list and Instagram must be linked to a Page.")


def instagram_login_flow(token: str, app_secret: str | None) -> None:
    base = "https://graph.instagram.com"
    if app_secret:
        token = get(f"{base}/access_token", grant_type="ig_exchange_token",
                    client_secret=app_secret, access_token=token)["access_token"]
        print("Long-lived token (valid ~60 days):\n", token, "\n")
    me = get(f"{base}/{VERSION}/me", access_token=token, fields="user_id,username")
    print(f"@{me.get('username')}  IG_USER_ID = {me.get('user_id')}")


def main() -> None:
    p = argparse.ArgumentParser()
    p.add_argument("--token", required=True)
    p.add_argument("--app-id")
    p.add_argument("--app-secret")
    a = p.parse_args()
    if a.token.startswith("IG"):
        instagram_login_flow(a.token, a.app_secret)
    else:
        facebook_login_flow(a.token, a.app_id, a.app_secret)


if __name__ == "__main__":
    main()
