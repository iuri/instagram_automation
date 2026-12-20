"""
Daily auto-repost: pick 1-3 recent reels from accounts we follow and repost
each one as a reel + story teaser (via repost_reel2reel.repost_reel).

Usage:
    python3 repost_auto.py              # pick and repost
    python3 repost_auto.py --dry-run    # only show what would be reposted
    python3 repost_auto.py --jitter 60  # wait 0-60 min first (used by the daily job)
"""
import argparse
import json
import random
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

from utils import MEDIA_ROOT, authenticate
from repost_reel2reel import repost_reel

# --- Settings -----------------------------------------------------------------
MIN_REELS, MAX_REELS = 1, 3        # reels reposted per run (random in this range)
ACCOUNTS_TO_SCAN = 15              # followed accounts sampled per run (keeps API calls low)
REELS_PER_ACCOUNT = 6              # latest reels checked per account
MAX_AGE_DAYS = 7                   # only reels published in the last N days
ONLY_BUSINESS_OR_CREATOR = True    # same filter as repost_stories.py
DELAY_BETWEEN_REPOSTS = (5 * 60, 20 * 60)  # seconds, so posts don't land all at once
API_DELAY = (2, 6)                 # seconds between API calls while scanning
STATE_FILE = Path("state/reposted.json")  # history of reposted reels; committed by the
                                          # GitHub Action so runs don't repeat reels
# -----------------------------------------------------------------------------


def log(msg):
    print(f"[{datetime.now():%Y-%m-%d %H:%M:%S}] {msg}", flush=True)


def load_state():
    try:
        return json.loads(STATE_FILE.read_text())
    except (OSError, json.JSONDecodeError):
        return {}


def record_repost(username, code):
    state = load_state()
    state[code] = {"username": username, "at": datetime.now().isoformat(timespec="seconds")}
    STATE_FILE.parent.mkdir(parents=True, exist_ok=True)
    STATE_FILE.write_text(json.dumps(state, indent=2, sort_keys=True) + "\n")


def already_reposted_codes():
    """Shortcodes of source reels we already reposted (history file + local media folders)."""
    codes = set(load_state())
    for meta in (MEDIA_ROOT / "reels").glob("*/metadata.json"):
        try:
            data = json.loads(meta.read_text())
        except (OSError, json.JSONDecodeError):
            continue
        if any(p.get("type") == "reel" for p in data.get("posted", [])):
            codes.add(meta.parent.name)
    return codes


def reel_score(media):
    """Rank candidates by reach: plays if available, otherwise likes."""
    return getattr(media, "play_count", None) or getattr(media, "view_count", None) or media.like_count or 0


def pick_reels(cl, how_many):
    my_id = cl.user_id  # the logged-in account
    following = list(cl.user_following(my_id).values())
    random.shuffle(following)
    log(f"Following {len(following)} accounts; scanning up to {ACCOUNTS_TO_SCAN}.")

    done = already_reposted_codes()
    cutoff = datetime.now(timezone.utc) - timedelta(days=MAX_AGE_DAYS)
    picks = []

    for user in following[:ACCOUNTS_TO_SCAN]:
        if len(picks) >= how_many:
            break
        try:
            if ONLY_BUSINESS_OR_CREATOR:
                info = cl.user_info(user.pk)
                time.sleep(random.uniform(*API_DELAY))
                if info.account_type not in (2, 3):  # 2: Business, 3: Creator
                    continue
            clips = cl.user_clips(user.pk, amount=REELS_PER_ACCOUNT)
            time.sleep(random.uniform(*API_DELAY))
        except Exception as e:
            log(f"  skip @{user.username}: {e}")
            continue

        candidates = [
            m for m in clips
            if m.code not in done
            and m.taken_at and m.taken_at.astimezone(timezone.utc) >= cutoff
        ]
        if not candidates:
            continue
        best = max(candidates, key=reel_score)  # one reel per account, for variety
        picks.append((user.username, best))
        log(f"  picked @{user.username} {best.code} (score {reel_score(best)})")

    return picks


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--dry-run", action="store_true", help="only list what would be reposted")
    parser.add_argument("--jitter", type=int, default=0, help="wait a random 0-N minutes before starting")
    args = parser.parse_args()

    if args.jitter:
        wait = random.uniform(0, args.jitter * 60)
        log(f"Waiting {wait / 60:.0f} min before starting.")
        time.sleep(wait)

    cl = authenticate()
    how_many = random.randint(MIN_REELS, MAX_REELS)
    log(f"Looking for {how_many} reel(s) to repost.")
    picks = pick_reels(cl, how_many)

    if not picks:
        log("No new reels found today.")
        return

    for i, (username, media) in enumerate(picks):
        if args.dry_run:
            log(f"[dry-run] would repost @{username} https://www.instagram.com/reel/{media.code}/")
            continue
        if i:
            pause = random.uniform(*DELAY_BETWEEN_REPOSTS)
            log(f"Waiting {pause / 60:.0f} min before the next repost.")
            time.sleep(pause)
        log(f"Reposting @{username} {media.code}")
        error = repost_reel(cl, username, media.code)
        if error:
            log(f"  FAILED: {error}")
        else:
            record_repost(username, media.code)
            log("  done")


if __name__ == "__main__":
    main()
