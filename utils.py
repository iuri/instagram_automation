import json
import os
import re
import sys
import time
import uuid
from datetime import datetime
from pathlib import Path
from dotenv import load_dotenv
from instagrapi import Client
from instagrapi.exceptions import (
    BadPassword,
    ChallengeError,
    ClientNeedsUpgradeError,
    LoginRequired,
    TwoFactorRequired,
)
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

TWO_FACTOR_METHODS = {
    "1": ("totp", "authenticator app"),
    "2": ("sms", "SMS"),
    "3": ("backup_codes", "backup code"),
}
MAX_CODE_ATTEMPTS = 3


def _two_factor_hint(result):
    """Pick Instagram's readable error (e.g. "code is incorrect") out of a raw reply."""
    action = result.get("layout", {}).get("bloks_payload", {}).get("action", "")
    texts = re.findall(r'"([^"\\]{8,160})"', action if isinstance(action, str) else "")
    return next((t for t in texts if " " in t and re.search(
        r"\b(code|incorrect|expired|try again|wait)\b", t, re.I)), "")


def complete_two_factor(cl, username, password, error):
    """
    Finish the login that asked for a 2FA code.

    Calling cl.login() again with the code would start a *new* login, which
    invalidates SMS codes, and instagrapi assumes an authenticator app when it
    can't tell the method. So we continue the same login with the chosen method.
    """
    if not sys.stdin.isatty():
        raise SystemExit("❌ Instagram wants a 2FA code. Log in from a terminal to refresh session.json.")

    context = getattr(error, "two_step_verification_context", "")
    if not context:  # other kinds of verification: leave it to instagrapi
        code = input("Enter your 2FA verification code: ").strip()
        cl.login(username, password, verification_code=code)
        return

    print("Instagram wants a 2FA code. Which method does your account use?")
    for key, (_, label) in TWO_FACTOR_METHODS.items():
        print(f"  {key}. {label}")
    choice = ""
    while choice not in TWO_FACTOR_METHODS:
        choice = input("Choose 1, 2 or 3: ").strip()
    method, label = TWO_FACTOR_METHODS[choice]

    cl.bloks_two_step_verification_entrypoint(context)
    cl.bloks_two_step_verification_method_picker(context)
    cl.bloks_two_step_verification_select_method(context, selected_method=method)  # sends the SMS
    if method == "backup_codes":
        cl.bloks_two_step_verification_enter_backup_code(context)

    for _ in range(MAX_CODE_ATTEMPTS):
        code = re.sub(r"[\s-]+", "", input(f"Enter the newest code ({label}), or leave empty to cancel: "))
        if not code:
            break
        result = cl.bloks_two_step_verification_verify_code(context, code, challenge=method)
        if cl.bloks_apply_login_response(result):
            cl.last_login = time.time()
            cl.relogin_attempt = 0
            return
        print(f"⚠️  Code not accepted. {_two_factor_hint(result)}".rstrip())
    raise SystemExit("❌ 2FA was not completed. Wait a while before trying again.")


def authenticate():
    """
    Return a logged-in Client, reusing session.json when it is still valid.

    Makes at most one password login per run: repeated failed logins make
    Instagram more likely to lock the account.
    """
    cl = Client()
    username = os.environ.get("USERNAME")
    password = os.environ.get("PASSWORD")
    had_session = os.path.exists(SESSION_FILE)

    # Reuse the saved session. Only a real logout falls through to a password
    # login; other errors (network, rate limit, checkpoint) are raised as they are.
    if had_session:
        cl.load_settings(SESSION_FILE)
        try:
            cl.account_info()
            print("✅ Logged in from saved session.")
            return cl
        except LoginRequired:
            print("⚠️  Instagram ended the saved session, logging in with password...")

    # relogin=True drops the dead session but keeps the same device identity
    try:
        try:
            cl.login(username, password, relogin=had_session)
        except TwoFactorRequired as e:
            complete_two_factor(cl, username, password, e)
    except (BadPassword, ChallengeError, ClientNeedsUpgradeError) as e:
        raise SystemExit(
            f"❌ Instagram refused the login ({type(e).__name__}: {e})\n\n"
            "An 'out of date' message here does not necessarily mean instagrapi is old:\n"
            "Instagram also sends it after refusing the normal login.\n"
            "Before running this again:\n"
            "  1. Open Instagram on your phone and approve any security or login alert.\n"
            "  2. Check that the password in .env still works.\n"
            "  3. Don't retry repeatedly; wait a few hours if it still fails."
        ) from None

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


