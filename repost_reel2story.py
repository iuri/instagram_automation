import os
from dotenv import load_dotenv
from instagrapi.types import StoryMedia
from moviepy import VideoFileClip


from utils import authenticate, media_folder, build_story_credits, save_metadata

load_dotenv()
ACCOUNT_USERNAME = os.environ.get("USERNAME")


INTRO_DURATION = 20  # seconds of the reel to post as a story teaser


def post_intro_story(cl, video_path, folder, source_media, full_reel):
    """
    Post the first INTRO_DURATION seconds of `video_path` to our story with
    Instagram's own reel sticker ("tap to watch") linking to `full_reel`.

    :param video_path: The full reel video file on disk.
    :param folder: Where to write story_intro.mp4 and metadata.json.
    :param source_media: Media of the original reel (for creator credits/location).
    :param full_reel: Media of the reel the sticker should open.
    :return: The published Story.
    """
    story_path = folder / "story_intro.mp4"

    # Keep only the introduction of the video
    clip = VideoFileClip(str(video_path))
    intro = clip.subclipped(0, min(INTRO_DURATION, clip.duration))
    intro.write_videofile(str(story_path), codec="libx264", audio_codec="aac", fps=24)
    clip.close()

    # Native reel sticker: a small portrait card near the bottom of the story
    reel_sticker = StoryMedia(
        media_pk=int(full_reel.pk),
        user_id=int(full_reel.user.pk),
        media_code=full_reel.code,
        x=0.5, y=0.78, width=0.3, height=0.29,
    )
    story = cl.video_upload_to_story(
        story_path,
        medias=[reel_sticker],
        **build_story_credits(source_media),  # @creator mention + location
    )
    full_reel_url = f"https://www.instagram.com/reel/{full_reel.code}/"
    save_metadata(folder, source_media, {
        "type": "story", "pk": str(story.pk), "file": str(story_path),
        "links_to": full_reel_url,
    })

    # Instagram can silently drop stickers, so check what it actually kept
    published = cl.private_request(f"media/{story.pk}/info/")["items"][0]
    if published.get("story_feed_media"):
        print(f"✅ Story posted with a reel sticker linking to {full_reel_url}")
    else:
        print(f"⚠️  Story posted, but Instagram did not keep the reel sticker ({full_reel_url}).")
    return story


def repost_reel(cl, username, code):
    """
    Download a user's Reel and post its first INTRO_DURATION seconds to the
    story, with Instagram's reel sticker linking to the full Reel.

    :param cl: Instagrapi Client instance.
    :param username: Username of the source account (for credits).
    :param code: Shortcode of the Reel (the part after /reel/ in the URL).
    """
    try:
        folder = media_folder("reels", code)
        media_info = cl.media_info(cl.media_pk_from_code(code))
        media_path = cl.video_download(media_info.pk, folder=folder)
        print(f"Downloaded Reel to {media_path}")

        post_intro_story(cl, media_path, folder, media_info, full_reel=media_info)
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