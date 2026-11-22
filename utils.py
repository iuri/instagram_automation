import json
import os
import re
import uuid
from datetime import datetime
from pathlib import Path
from dotenv import load_dotenv
from instagrapi import Client
from instagrapi.exceptions import TwoFactorRequired
from instagrapi.types import StoryLocation, StoryMention, Usertag

import random

from moviepy import VideoFileClip
load_dotenv()
ACCOUNT_USERNAME = os.environ.get("USERNAME")
ACCOUNT_PASSWORD = os.environ.get("PASSWORD")




SESSION_FILE = "session.json"
MEDIA_ROOT = Path("media")


def media_folder(kind, media_id):
    """
    Return (and create) the folder for one item's files:
    media/<kind>/<media_id>/  e.g. media/reels/DgDHEH1KUo7/
    kind is "reels", "posts" or "stories".
    """
    folder = MEDIA_ROOT / kind / str(media_id)
    folder.mkdir(parents=True, exist_ok=True)
    return folder


# ---------------------------------------------------------------------------
# Credits & metadata for reposted content
# ---------------------------------------------------------------------------

CAPTION_MAX_LENGTH = 2200  # Instagram caption limit
MAX_USERTAGS = 20          # Instagram tag limit per photo/video


def credit_line(media):
    return f"📸 Credits: @{media.user.username}"


def build_caption(media):
    """
    Original caption (trimmed to fit) followed by a credit line for the creator.
    """
    credit = f"\n\n{credit_line(media)}"
    original = (media.caption_text or "").strip()
    room = CAPTION_MAX_LENGTH - len(credit)
    if len(original) > room:
        original = original[: room - 1].rstrip() + "…"
    return f"{original}{credit}".strip()


def _with_creator_tag(media, usertags):
    """
    Keep the original tags and tag the creator too (if not already tagged).
    """
    tags = list(usertags or [])
    if not any(t.user.pk == media.user.pk for t in tags):
        tags.insert(0, Usertag(user=media.user, x=0.5, y=0.5))
    return tags[:MAX_USERTAGS]


def build_usertags(media):
    """Usertags for a single photo or reel."""
    return _with_creator_tag(media, media.usertags)


def build_album_usertags(media):
    """Per-slide usertags for a carousel; the creator is tagged on slide 1."""
    per_slide = [list(r.usertags or []) for r in media.resources]
    if per_slide:
        per_slide[0] = _with_creator_tag(media, per_slide[0])
    return per_slide


def build_story_credits(media):
    """
    Keyword arguments for *_upload_to_story: a tappable @mention of the
    creator plus the original location, when there is one.
    """
    credits = {
        "caption": credit_line(media),
        "mentions": [
            StoryMention(user=media.user, x=0.5, y=0.1, width=0.5, height=0.06)
        ],
    }
    if media.location:
        credits["locations"] = [
            StoryLocation(location=media.location, x=0.5, y=0.18, width=0.5, height=0.06)
        ]
    return credits


def save_metadata(folder, media, posted=None):
    """
    Write metadata.json in the item's folder: source info + what we posted.
    `posted` is a dict like {"type": "reel", "url": "..."} (one per upload).
    """
    path = Path(folder) / "metadata.json"
    data = json.loads(path.read_text()) if path.exists() else {"posted": []}
    data["source"] = {
        "code": media.code,
        "pk": str(media.pk),
        "url": f"https://www.instagram.com/p/{media.code}/",
        "username": media.user.username,
        "user_id": str(media.user.pk),
        "caption": media.caption_text,
        "hashtags": re.findall(r"#(\w+)", media.caption_text or ""),
        "usertags": [t.user.username for t in media.usertags],
        "location": media.location.name if media.location else None,
        "taken_at": media.taken_at.isoformat() if media.taken_at else None,
        "like_count": media.like_count,
        "media_type": media.media_type,
    }
    if posted:
        data["posted"].append({**posted, "at": datetime.now().isoformat(timespec="seconds")})
    path.write_text(json.dumps(data, indent=2, ensure_ascii=False))
    return path

def authenticate():
    cl = Client()
    username = os.environ.get("USERNAME")
    password = os.environ.get("PASSWORD")

    # Reuse saved session if it exists
    if os.path.exists(SESSION_FILE):
        try:
            cl.load_settings(SESSION_FILE)
            cl.login(username, password)
            print("✅ Logged in from saved session.")
            return cl
        except Exception:
            print("⚠️  Session expired, logging in fresh...")

    # Fresh login
    try:
        cl.login(username, password)
    except TwoFactorRequired:
        code = input("Enter your 2FA verification code: ").strip()
        cl.login(username, password, verification_code=code)

    # Save session for next time
    cl.dump_settings(SESSION_FILE)
    print("✅ Logged in and session saved.")
    return cl




def generate_device(username):
    return {
        "app_version": "246.0.0.54.120",
        "android_version": random.randint(23, 30),
        "android_release": "11",
        "dpi": "420dpi",
        "resolution": "1080x1920",
        "manufacturer": "Samsung",
        "device": "SM-G991B",
        "model": "Galaxy S21",
        "cpu": "exynos2100",
        "version_code": "306115652",
        "phone_id": str(uuid.uuid4()),
        "device_id": f"android-{uuid.uuid4().hex[:16]}",
        "adid": str(uuid.uuid4()),
        "session_id": str(uuid.uuid4()),
        "uuid": str(uuid.uuid4())
    }


def authenticate1():
    cl = Client()
    device = generate_device(ACCOUNT_USERNAME)  # Generate a realistic random mobile device profile
    cl.set_device(device)
    #cl.load_settings("settings.json")
    cl.login(ACCOUNT_USERNAME, ACCOUNT_PASSWORD)
    cl.dump_settings("settings.json")
    print(f"Authenticated as {ACCOUNT_USERNAME}")
    return cl







def split_video_for_stories(input_path, output_dir, max_duration=15):
    """
    Splits a video into multiple parts, each no longer than max_duration seconds.

    Args:
        input_path (str): Path to the input video file.
        output_dir (str): Directory where the split clips will be saved.
        max_duration (int): Maximum duration of each story part in seconds (default: 15).
    """
    clip = VideoFileClip(input_path)
    total_duration = clip.duration
    parts = int(total_duration // max_duration) + (1 if total_duration % max_duration > 0 else 0)

    filenames = []

    for i in range(parts):
        start = i * max_duration
        end = min((i + 1) * max_duration, total_duration)

        subclip = clip.subclipped(start, end)
        output_path = f"{output_dir}/story_part_{i + 1}.mp4"
        subclip.write_videofile(output_path, codec="libx264", audio_codec="aac", fps=24)

        filenames.append(output_path)

    clip.close()
    return filenames


def get_stories_from_user(cl, username):
    """
    Retrieve all current stories from a specific following channel by username.
    """
    try:
        user_id = cl.user_id_from_username(username)
        stories = cl.user_stories(user_id)
        # print(f"Found {len(stories)} stories for user '{username}'.")
        return stories
    except Exception as e:
        # print(f"Error retrieving stories for {username}: {e}")
        return []
    



def get_following_user_ids(cl):
    """
    Get the list of user IDs the account is following.
    """
    user_id = cl.user_id_from_username(ACCOUNT_USERNAME)
    following = cl.user_following(user_id)
    return [user.pk for user in following.values()]


