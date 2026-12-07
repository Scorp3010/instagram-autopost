#!/usr/bin/env python3
"""
Post a single image to Instagram using Meta's official Content Publishing API.

How Instagram publishing works (2 API calls + 1 wait):
  1. POST /{ig-user-id}/media          -> Instagram downloads your image from a PUBLIC URL
                                          and gives back a "container" id
  2. GET  /{container-id}?fields=status_code   -> wait until it says FINISHED
  3. POST /{ig-user-id}/media_publish  -> the post goes live

Usage examples:
  python post_to_instagram.py --image-url https://example.com/photo.jpg --caption "Hello!"
  python post_to_instagram.py --image-path images/queue/photo.jpg      # inside GitHub Actions
  python post_to_instagram.py --from-queue                             # next image in images/queue/
  python post_to_instagram.py --from-queue --dry-run                   # show what would happen

Required environment variables (GitHub Secrets in Actions, or a local .env file):
  IG_ACCESS_TOKEN   your access token
  IG_USER_ID        your Instagram Business/Creator account id (NOT your @username)

Optional:
  GRAPH_API_VERSION  default v26.0
  GRAPH_HOST         auto-detected; graph.facebook.com (Facebook Login tokens, start with "EAA")
                     or graph.instagram.com (Instagram Login tokens, start with "IG")
"""

from __future__ import annotations

import argparse
import os
import pathlib
import shutil
import sys
import time
from urllib.parse import quote

import requests

# Load a local .env file when running on your own computer (ignored on GitHub).
try:
    from dotenv import load_dotenv

    load_dotenv()
except ImportError:
    pass

QUEUE_DIR = pathlib.Path("images/queue")
POSTED_DIR = pathlib.Path("images/posted")
ALLOWED_EXTS = {".jpg", ".jpeg"}  # The API only accepts JPEG for image posts
MAX_CAPTION_LEN = 2200


class InstagramError(RuntimeError):
    pass


# --------------------------------------------------------------------------- #
# Step 0: configuration
# --------------------------------------------------------------------------- #
def load_config() -> dict:
    token = os.getenv("IG_ACCESS_TOKEN", "").strip()
    ig_user_id = os.getenv("IG_USER_ID", "").strip()
    missing = [name for name, val in [("IG_ACCESS_TOKEN", token), ("IG_USER_ID", ig_user_id)] if not val]
    if missing:
        sys.exit(f"Missing environment variable(s): {', '.join(missing)}")

    host = os.getenv("GRAPH_HOST") or (
        "graph.instagram.com" if token.startswith("IG") else "graph.facebook.com"
    )
    version = os.getenv("GRAPH_API_VERSION", "v26.0")
    return {"token": token, "ig_user_id": ig_user_id, "base": f"https://{host}/{version}"}


def call_api(cfg: dict, method: str, path: str, **params) -> dict:
    """Small wrapper around the Graph API that turns API errors into readable messages."""
    url = f"{cfg['base']}/{path}"
    params["access_token"] = cfg["token"]
    if method == "GET":
        resp = requests.get(url, params=params, timeout=60)
    else:
        resp = requests.post(url, data=params, timeout=60)

    try:
        body = resp.json()
    except ValueError:
        raise InstagramError(f"Non-JSON response ({resp.status_code}): {resp.text[:300]}")

    if "error" in body:
        err = body["error"]
        raise InstagramError(
            f"{err.get('message')} "
            f"(type={err.get('type')}, code={err.get('code')}, "
            f"subcode={err.get('error_subcode')}, fbtrace_id={err.get('fbtrace_id')})"
        )
    return body


# --------------------------------------------------------------------------- #
# Step 1: create the media container
# --------------------------------------------------------------------------- #
def create_container(cfg: dict, image_url: str, caption: str) -> str:
    body = call_api(cfg, "POST", f"{cfg['ig_user_id']}/media", image_url=image_url, caption=caption)
    return body["id"]


# --------------------------------------------------------------------------- #
# Step 2: wait until Instagram has finished downloading/processing the image
# --------------------------------------------------------------------------- #
def wait_until_ready(cfg: dict, container_id: str, timeout_s: int = 300, every_s: int = 5) -> None:
    deadline = time.time() + timeout_s
    while True:
        status = call_api(cfg, "GET", container_id, fields="status_code,status").get("status_code")
        print(f"  container status: {status}")
        if status == "FINISHED":
            return
        if status in {"ERROR", "EXPIRED"}:
            detail = call_api(cfg, "GET", container_id, fields="status").get("status")
            raise InstagramError(f"Container {container_id} failed: {status} – {detail}")
        if time.time() > deadline:
            raise InstagramError(f"Timed out waiting for container {container_id} (last status: {status})")
        time.sleep(every_s)


# --------------------------------------------------------------------------- #
# Step 3: publish
# --------------------------------------------------------------------------- #
def publish(cfg: dict, container_id: str) -> str:
    body = call_api(cfg, "POST", f"{cfg['ig_user_id']}/media_publish", creation_id=container_id)
    return body["id"]


def get_permalink(cfg: dict, media_id: str) -> str | None:
    try:
        return call_api(cfg, "GET", media_id, fields="permalink").get("permalink")
    except InstagramError:
        return None


def post_image(cfg: dict, image_url: str, caption: str) -> str:
    print(f"1/3 Creating media container for {image_url}")
    container_id = create_container(cfg, image_url, caption)
    print(f"    container id: {container_id}")

    print("2/3 Waiting for Instagram to process the image")
    wait_until_ready(cfg, container_id)

    print("3/3 Publishing")
    media_id = publish(cfg, container_id)
    link = get_permalink(cfg, media_id)
    print(f"Done! Media id: {media_id}" + (f"  ->  {link}" if link else ""))
    return media_id


# --------------------------------------------------------------------------- #
# Helpers for images stored in your GitHub repo
# --------------------------------------------------------------------------- #
def github_raw_url(path: pathlib.Path) -> str:
    """Turn a repo file path into a public raw.githubusercontent.com URL (public repos only)."""
    repo = os.getenv("GITHUB_REPOSITORY")  # set automatically by GitHub Actions, e.g. "me/my-repo"
    branch = os.getenv("IMAGE_BRANCH") or os.getenv("GITHUB_REF_NAME") or "main"
    if not repo:
        sys.exit("GITHUB_REPOSITORY is not set. Outside GitHub Actions, use --image-url instead, "
                 "or set GITHUB_REPOSITORY=owner/repo.")
    return f"https://raw.githubusercontent.com/{repo}/{quote(branch)}/{quote(path.as_posix())}"


def caption_for(image: pathlib.Path) -> str:
    """Use a same-named .txt file next to the image as its caption, if present."""
    txt = image.with_suffix(".txt")
    return txt.read_text(encoding="utf-8").strip() if txt.exists() else ""


def next_in_queue() -> pathlib.Path | None:
    if not QUEUE_DIR.exists():
        return None
    images = sorted(p for p in QUEUE_DIR.iterdir() if p.suffix.lower() in ALLOWED_EXTS)
    return images[0] if images else None


def mark_posted(image: pathlib.Path) -> None:
    POSTED_DIR.mkdir(parents=True, exist_ok=True)
    for f in (image, image.with_suffix(".txt")):
        if f.exists():
            shutil.move(str(f), POSTED_DIR / f.name)
    print(f"Moved {image.name} to {POSTED_DIR}/")


# --------------------------------------------------------------------------- #
# Entry point
# --------------------------------------------------------------------------- #
def main() -> None:
    parser = argparse.ArgumentParser(description="Post an image to Instagram.")
    src = parser.add_mutually_exclusive_group(required=True)
    src.add_argument("--image-url", help="Public URL of a JPEG image")
    src.add_argument("--image-path", help="Path of a JPEG inside this (public) GitHub repo")
    src.add_argument("--from-queue", action="store_true", help=f"Post the next image in {QUEUE_DIR}/")
    parser.add_argument("--caption", default=None, help="Caption text (hashtags allowed)")
    parser.add_argument("--dry-run", action="store_true", help="Print what would be posted, post nothing")
    args = parser.parse_args()

    local_image: pathlib.Path | None = None
    if args.image_url:
        image_url = args.image_url
    else:
        local_image = next_in_queue() if args.from_queue else pathlib.Path(args.image_path)
        if local_image is None:
            print(f"Nothing to post: {QUEUE_DIR}/ has no .jpg/.jpeg files.")
            return
        if not local_image.exists():
            sys.exit(f"Image not found: {local_image}")
        if local_image.suffix.lower() not in ALLOWED_EXTS:
            sys.exit(f"{local_image} is not a JPEG. Instagram's API only accepts .jpg/.jpeg images.")
        image_url = github_raw_url(local_image)

    caption = args.caption if args.caption else (caption_for(local_image) if local_image else "")
    if len(caption) > MAX_CAPTION_LEN:
        sys.exit(f"Caption is {len(caption)} characters; Instagram's limit is {MAX_CAPTION_LEN}.")

    if args.dry_run:
        print(f"[dry run] image: {image_url}\n[dry run] caption: {caption!r}")
        return

    cfg = load_config()
    try:
        post_image(cfg, image_url, caption)
    except InstagramError as e:
        sys.exit(f"Instagram API error: {e}")

    if args.from_queue and local_image:
        mark_posted(local_image)


if __name__ == "__main__":
    main()
