# MangoFetch

Two browser favorites for downloading video, audio and playlists from sites
supported by yt-dlp. MangoFetch runs locally on Windows in the background.

## Install on Windows

1. Download this repository as a ZIP from GitHub using **Code → Download ZIP**,
   or download the ZIP from the Releases page if one is available.
2. Extract the entire ZIP into a folder.
3. Double-click **Install.bat** and wait for the bookmark setup page to open.
4. Drag **MangoFetch Video** and **MangoFetch Audio** into your browser's bookmarks
   bar. You can also use the Copy bookmark buttons to edit an existing favorite.

You're ready to download. MangoFetch starts automatically at Windows sign-in
and does not need an open console window.

The installer targets 64-bit Windows 10 and 11. It first looks for compatible
Python, FFmpeg/FFprobe and Deno or Node.js installations, including tools already
configured for MangoFetch. Each dependency is checked independently. Compatible
tools are reused without upgrading or uninstalling them.

If needed, Python is installed for the current user without changing PATH,
the Python launcher or file associations. Missing FFmpeg/FFprobe and Deno
binaries are downloaded through Windows Package Manager (WinGet) and extracted
into MangoFetch's private tools folder. The installer uses a dedicated Python
virtual environment for yt-dlp and reuses it when it is already compatible.

An internet connection is required when dependencies need downloading. If
your PC lacks a current version of WinGet, install or update
[App Installer](https://apps.microsoft.com/detail/9nblggh4nns1) from Microsoft Store
and run Install.bat again.

## The two favorites

| Favorite | Download |
|---|---|
| MangoFetch Video | Best available video, the best version of each distinct audio track, and all creator-provided subtitles and original automatic captions when available. |
| MangoFetch Audio | High-quality MP3 with available cover art and metadata. |

Click either favorite on the page you want to download. YouTube videos and
playlists, individual Vimeo and Bilibili videos, and Twitch clips can show
progress in a floating popup. If the popup can't connect, use **Review this link in
MangoFetch**. On other sites, the bookmark opens the local review page with the
URL and format filled in. You can also use **Paste a media link** on the setup
page if a browser blocks the bookmarklet.

- A video link such as `youtube.com/watch?v=VIDEO_ID&list=PLAYLIST_ID` downloads only that video.
- A dedicated `youtube.com/playlist?list=PLAYLIST_ID` page downloads all available playlist entries.
- For a playlist on another site, review its link and select **Allow a playlist
  or collection** before confirming the download.
- Playlist files are saved in their own folder and numbered in playlist order.
- Click either favorite again to queue more downloads. Downloads run sequentially.
- The floating status popup shows progress and errors. You can dismiss it without interrupting the download.

On the first use of a popup-enabled site, your browser may ask for access to
apps on your device or the loopback network. Allow it to connect to MangoFetch.

Audio mode uses yt-dlp's best available audio source and converts it to MP3.
On YouTube it also removes identified non-music sections using SponsorBlock. Video mode
preserves the selected source quality in an MKV file, with selectable audio
languages (including descriptive tracks when available) and subtitles.
Automatic translations are excluded; the original automatic captions are
embedded alongside creator-provided subtitles on YouTube. Available formats,
audio tracks and subtitles depend on the site's [yt-dlp extractor](https://github.com/yt-dlp/yt-dlp/blob/master/supportedsites.md).
Download media you own or have permission to save.

## Download folders

Fresh installations use a **MangoFetch** subfolder in the current Windows
Music and Videos folders. Windows folder redirection is respected, including
folders moved to another drive.

Open the local MangoFetch setup page to change the music and video download
folders. **Use Windows folders** fills in the detected defaults, and **Save
folders** applies them to new downloads. Existing queued downloads retain the
folder settings they were submitted with.

You can also edit `%LOCALAPPDATA%\MangoFetch\config.json` before restarting the
server. Updates preserve existing download settings and private bookmark keys.
Users upgrading from an earlier version can use the Windows folders button to
adopt the corrected defaults.

## Open, update or stop MangoFetch

- **MangoFetch.bat** opens the bookmark setup page and starts the installed task
  if it is stopped.
- **Setup.bat** explicitly updates the private yt-dlp environment and repairs
  any missing dependencies.
  Complete any active downloads first.
- To update the application itself, download a newer ZIP and run its Install.bat.
  Replace your two favorites from the setup page once to get multi-site support.
- The setup page has a **Start automatically with Windows** toggle. The installer
  preserves this preference on updates.
- Use **Stop MangoFetch** on the setup page or run **Stop.bat** to stop the
  background server after the download queue finishes. Open MangoFetch.bat
  whenever you want to restart it.
- The MangoFetch task is also visible in Windows Task Scheduler.

To uninstall, end and delete the MangoFetch task in Task Scheduler, then remove
the application folder at `%LOCALAPPDATA%\MangoFetch`. Your downloaded media is
stored in the configured download folders outside the application by default.
Shared Python, FFmpeg or Deno installations remain available to other programs.
Private tools and the private yt-dlp environment are contained in the
application folder.

## How it works

The installer creates a per-user installation in `%LOCALAPPDATA%\MangoFetch`,
with yt-dlp and its EJS dependencies in a dedicated Python virtual environment.
A limited-privilege Windows scheduled task starts the local server with Pythonw
at sign-in. The server listens on the loopback interface only. The popup uses
download keys scoped to allowlisted HTTPS origins and media links. The review
page confirms other public URLs and uses named yt-dlp extractors. Settings,
startup and stop requests require the local page's key and exact origin.

Do not share your installed `.bookmark-token` file or generated bookmark code.
Every fresh installation creates its own key.

## Troubleshooting

- **The bookmark cannot connect** — open MangoFetch.bat and check your browser's
  YouTube loopback permission. The server normally uses port 8000, or selects an
  available port during initial setup.
- **Download failed** — the floating popup displays the yt-dlp error. Run
  Setup.bat to update the downloader if YouTube changes.
- **Python, FFmpeg/FFprobe or a JavaScript runtime is missing** — run Install.bat again.
  The installer prints dependency errors and keeps the window open if a step fails.
- Background startup and download results are recorded in the bounded
  `%LOCALAPPDATA%\MangoFetch\MangoFetch.log` file.

MangoFetch uses [yt-dlp](https://github.com/yt-dlp/yt-dlp),
[FFmpeg](https://ffmpeg.org/) and [Deno](https://deno.com/) or
[Node.js](https://nodejs.org/). Download media you have permission to save.

## Source files

- `MangoFetch.py` — local web server and download queue.
- `MangoFetch_video.py` — selection and embedding of multiple audio and subtitle tracks.
- `MangoFetch_windows.py` — Windows folder discovery and startup controls.
- `MangoFetch_dependencies.py` — dependency detection and private portable tools.
- `app.js`, `index.html`, `style.css` — bookmark generator and status interface.
- `Install.bat`, `install.py` — Windows installer and per-user background startup.
- `MangoFetch.bat`, `Setup.bat`, `Stop.bat` — open, update or stop MangoFetch.
