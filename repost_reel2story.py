import os
from dotenv import load_dotenv
from moviepy import VideoFileClip
from instagrapi.types import StoryMedia


from utils import authenticate, media_folder, build_story_credits, save_metadata

load_dotenv()
ACCOUNT_USERNAME = os.environ.get("USERNAME")


INTRO_DURATION = 20  # seconds of the reel to post as a story teaser


def repost_reel(cl, username, code):
    """
    Download a user's Reel and post its first INTRO_DURATION seconds to the
    story, with a reel sticker linking to the full Reel.

    :param cl: Instagrapi Client instance.
    :param username: Username of the source account (for credits).
    :param code: Shortcode of the Reel (the part after /reel/ in the URL).
    """
    folder = media_folder("reels", code)
    story_path = folder / "story_intro.mp4"
    try:
        media_pk = cl.media_pk_from_code(code)
        media_info = cl.media_info(media_pk)
        media_path = cl.video_download(media_info.pk, folder=folder)
        print(f"Downloaded Reel to {media_path}")

        # Keep only the introduction of the video
        clip = VideoFileClip(str(media_path))
        intro = clip.subclipped(0, min(INTRO_DURATION, clip.duration))
        intro.write_videofile(str(story_path), codec="libx264", audio_codec="aac", fps=24)
        clip.close()

        # Native "tap to watch" reel card linking to the full Reel. A small
        # portrait card near the bottom so it doesn't cover the video.
        reel_sticker = StoryMedia(
            media_pk=int(media_info.pk),
            user_id=int(media_info.user.pk),
            media_code=code,
            x=0.5, y=0.78, width=0.3, height=0.29,
        )
        story = cl.video_upload_to_story(
            story_path,
            medias=[reel_sticker],
            **build_story_credits(media_info),  # @creator mention + location
        )
        save_metadata(folder, media_info, {"type": "story", "pk": str(story.pk), "file": str(story_path)})

        # Instagram can silently drop stickers, so check what it actually kept
        published = cl.private_request(f"media/{story.pk}/info/")["items"][0]
        if published.get("story_feed_media"):
            print(f"Reposted Reel intro to story with a sticker linking to the full Reel ({code}).")
        else:
            print("⚠️  Story posted, but Instagram did not keep the reel sticker.")
    except Exception as e:
        print(f"Error reposting Reel: {e}")
        return f"Error reposting Reel: {e}"
    return


def main():
    cl = authenticate()
    target_username = input("Enter the username to fetch the Reel from: ").strip()
    reel_id = input("Enter the Reel code to repost (from instagram.com/reel/<code>/): ").strip()

    print(f"Reposting Reel from @{target_username} with ID {reel_id}...")
    repost_reel(cl, target_username, reel_id)



if __name__ == "__main__":  
    main()