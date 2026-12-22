# MangoFetch

Two browser favorites. One click to download a YouTube video, audio track or
playlist. MangoFetch runs locally on Windows in the background and shows a
small progress popup directly on YouTube.

## Install on Windows

1. Download this repository as a ZIP from GitHub using **Code → Download ZIP**,
   or download the ZIP from the Releases page if one is available.
2. Extract the entire ZIP into a folder.
3. Double-click **Install.bat** and wait for the bookmark setup page to open.
4. Drag **MangoFetch Video** and **MangoFetch Audio** into your browser's bookmarks
   bar. You can also use the Copy bookmark buttons to edit an existing favorite.

You're ready to download. MangoFetch starts automatically at Windows sign-in
and does not need an open console window.

The installer targets 64-bit Windows 10 and 11. It uses Windows Package Manager
(WinGet, included with Microsoft App Installer) to install missing Python,
FFmpeg and Deno dependencies. Existing compatible tools are reused. An internet
connection is required during setup. If your PC lacks WinGet, install
[App Installer](https://apps.microsoft.com/detail/9nblggh4nns1) from Microsoft Store
and run Install.bat again.

## The two favorites

| Favorite | Download |
|---|---|
| MangoFetch Video | Best available video, the best version of each distinct audio track, and all creator-provided subtitles and original automatic captions when available. |
| MangoFetch Audio | High-quality MP3 with available cover art and metadata. |

Click either favorite while watching a YouTube video.

- A video link such as `youtube.com/watch?v=VIDEO_ID&list=PLAYLIST_ID` downloads only that video.
- A dedicated `youtube.com/playlist?list=PLAYLIST_ID` page downloads all available playlist entries.
- Playlist files are saved in their own folder and numbered in playlist order.
- Click either favorite again to queue more downloads. Downloads run sequentially.
- The floating status popup shows progress and errors. You can dismiss it without interrupting the download.

On the first use, your browser may ask YouTube for access to apps on your device
or the loopback network. Allow the site-specific permission so the favorite can
connect to MangoFetch.

Audio mode uses yt-dlp's best available audio source, converts it to high-quality
MP3 and removes identified non-music sections using SponsorBlock. Video mode
preserves the selected source quality in an MKV file, with selectable audio
languages (including descriptive tracks when available) and subtitles.
Automatic translations are excluded; the original automatic captions are
embedded alongside creator-provided subtitles.

## Download folders

Fresh Windows installations use:

- Music: `%USERPROFILE%\Music\MangoFetch`
- Videos: `%USERPROFILE%\Videos\MangoFetch`

Edit `%LOCALAPPDATA%\MangoFetch\config.json` if you want different folders.
Restart the scheduled MangoFetch task after changing the configuration. The
installer preserves existing download paths and private bookmark keys on updates.

## Open, update or stop MangoFetch

- **MangoFetch.bat** opens the bookmark setup page and starts the installed task
  if it is stopped.
- **Setup.bat** reruns the installer to repair dependencies and update yt-dlp.
  Complete any active downloads first.
- To update the application itself, download a newer ZIP and run its Install.bat.
  There is no need to replace the favorites when the port and installation key
  stay the same.
- To control automatic startup, open Windows **Task Scheduler** and find the
  **MangoFetch** task. Run, end, enable or disable it from there.

To uninstall, end and delete the MangoFetch task in Task Scheduler, then remove
the application folder at `%LOCALAPPDATA%\MangoFetch`. Your downloaded media is
stored in the configured download folders outside the application by default.
Shared Python, FFmpeg or Deno installations remain available to other programs.

## How it works

The installer creates a per-user installation in `%LOCALAPPDATA%\MangoFetch`,
with yt-dlp and its EJS dependencies in a dedicated Python virtual environment.
A limited-privilege Windows scheduled task starts the local server with Pythonw
at sign-in. The server listens on the loopback interface only. Download requests
require an installation-specific key and a validated YouTube video or playlist
URL. Browser requests are restricted to the configured local origin and the
allowlisted HTTPS YouTube origins. The setup page does not permit external sites
to read the private key.

Do not share your installed `.bookmark-token` file or generated bookmark code.
Every fresh installation creates its own key.

## Troubleshooting

- **The bookmark cannot connect** — open MangoFetch.bat and check your browser's
  YouTube loopback permission. The server normally uses port 8000, or selects an
  available port during initial setup.
- **Download failed** — the floating popup displays the yt-dlp error. Run
  Setup.bat to update the downloader if YouTube changes.
- **Python, FFmpeg or Deno is missing** — run Install.bat again. The installer
  prints dependency errors and keeps the window open if a step fails.
- Background startup and download results are recorded in the bounded
  `%LOCALAPPDATA%\MangoFetch\MangoFetch.log` file.

MangoFetch uses [yt-dlp](https://github.com/yt-dlp/yt-dlp),
[FFmpeg](https://ffmpeg.org/) and [Deno](https://deno.com/) or
[Node.js](https://nodejs.org/). Download media you have permission to save.

## Source files

- `MangoFetch.py` — local web server and download queue.
- `MangoFetch_video.py` — selection and embedding of multiple audio and subtitle tracks.
- `app.js`, `index.html`, `style.css` — bookmark generator and status interface.
- `Install.bat`, `install.py` — Windows installer and per-user background startup.
- `MangoFetch.bat`, `Setup.bat` — open the setup page or repair/update the installation.
