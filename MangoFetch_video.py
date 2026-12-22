"""Select distinct YouTube audio tracks and embed original subtitles with yt-dlp."""

import os
import sys
from urllib.parse import parse_qs, urlparse

# The background server only uses the bundled, trusted yt-dlp entry points.
os.environ["YTDLP_NO_PLUGINS"] = "1"

from yt_dlp import YoutubeDL, parse_options
from yt_dlp.postprocessor.common import PostProcessor
from yt_dlp.utils import DownloadError


def has_video(fmt):
    return fmt.get("vcodec") not in (None, "none")


def has_audio(fmt):
    return fmt.get("acodec") not in (None, "none")


def select_tracks(formats):
    """yt-dlp supplies formats sorted from worst to best."""
    ranked = list(reversed(formats))
    video = next((fmt for fmt in ranked if has_video(fmt)), None)
    if video is None:
        return []

    audio_formats = [fmt for fmt in ranked if has_audio(fmt) and not has_video(fmt)]
    if not audio_formats and not has_audio(video):
        video = next((fmt for fmt in ranked if has_video(fmt) and has_audio(fmt)), video)

    # Unlabelled encodings normally belong to the original/default audio track.
    # Retain descriptive tracks separately: YouTube exposes them as e.g. en-desc.
    preferred = max(
        (fmt for fmt in audio_formats if fmt.get("language") and (fmt.get("language_preference") or 0) > 0),
        key=lambda fmt: fmt["language_preference"], default=None,
    )
    default_language = preferred["language"] if preferred else None

    def track_key(fmt):
        return fmt.get("language") or default_language or "und"

    selected = [video]
    seen = {track_key(video)} if has_audio(video) else set()
    for fmt in audio_formats:
        key = track_key(fmt)
        if key not in seen:
            selected.append(fmt)
            seen.add(key)
    return selected


def original_captions(automatic_captions):
    """Keep actual ASR captions and discard on-demand translations and aliases."""
    result = {}
    for code, formats in (automatic_captions or {}).items():
        original_formats = []
        for fmt in formats:
            query = parse_qs(urlparse(fmt.get("url") or "").query)
            if query.get("tlang") and query.get("tlang") != query.get("lang"):
                continue
            if code.endswith("-orig") or query.get("kind") == ["asr"]:
                original_formats.append(fmt)
        if original_formats:
            # A separate key retains the automatic track even if a manually
            # authored subtitle also exists in the same language.
            key = code if code.endswith("-orig") else code + "-orig"
            if key not in result or code.endswith("-orig"):
                result[key] = original_formats
    return result


class SubtitleLabelsPP(PostProcessor):
    def run(self, info):
        manual = info.get("subtitles") or {}
        automatic = original_captions(info.get("automatic_captions"))
        for code, subtitle in (info.get("requested_subtitles") or {}).items():
            source = (manual.get(code) or automatic.get(code) or [])
            name = subtitle.get("name") or next((fmt["name"] for fmt in source if fmt.get("name")), None)
            if code in automatic and code not in manual:
                name = (name or code.removesuffix("-orig")).removesuffix(" (Original)")
                if "automatic" not in name.lower() and "auto-generated" not in name.lower():
                    name += " (automatic)"
            subtitle["name"] = name or code
        return [], info


class MangoVideoDL(YoutubeDL):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        # Subtitle conversion erases the original track names. Restore them
        # after conversion so the player can distinguish manual and auto tracks.
        self.add_post_processor(SubtitleLabelsPP(self), when="before_dl")

    def process_subtitles(self, video_id, normal_subtitles, automatic_captions):
        return super().process_subtitles(video_id, normal_subtitles, original_captions(automatic_captions))

    def select_all_tracks(self, context):
        chosen = select_tracks(context["formats"])
        if chosen:
            # Reuse yt-dlp's merge selector on precisely the selected formats.
            # It handles stream mappings, protocol combinations and MKV metadata.
            yield from self.build_format_selector("mergeall")({
                **context, "formats": list(reversed(chosen))
            })


def main(argv=None):
    parsed = parse_options(argv)
    opts = parsed.ydl_opts
    try:
        with MangoVideoDL(opts) as downloader:
            downloader.format_selector = downloader.select_all_tracks
            return downloader.download(parsed.urls)
    except DownloadError:
        return 1
    except KeyboardInterrupt:
        return 1


if __name__ == "__main__":
    sys.exit(main())
