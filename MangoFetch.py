import argparse
import hmac
import html
import importlib.util
import json
import logging
import os
import queue
import re
import secrets
import shutil
import subprocess
import sys
import threading
import uuid
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from logging.handlers import RotatingFileHandler
from pathlib import Path
from urllib.parse import parse_qs, urlparse
from urllib.request import urlopen

from MangoFetch_windows import default_download_paths, set_startup, startup_status


ROOT = Path(__file__).resolve().parent
YOUTUBE_HOSTS = {"www.youtube.com", "youtube.com", "music.youtube.com", "m.youtube.com"}
YOUTUBE_ORIGINS = {f"https://{host}" for host in YOUTUBE_HOSTS | {"youtu.be"}}
BILIBILI_HOSTS = {"bilibili.com", "www.bilibili.com"}
BILIBILI_VIDEO = r"(?:/[a-z]{2}(?:-[a-zA-Z]{2})?)?(/video/(?:[Bb][Vv][A-Za-z0-9]{10}|[Aa][Vv][0-9]+)/?)"
POPUP_MEDIA = {
    "https://vimeo.com": r"/[0-9]+/?",
    "https://www.vimeo.com": r"/[0-9]+/?",
    "https://clips.twitch.tv": r"/[A-Za-z0-9_-]+/?",
    "https://www.twitch.tv": r"/[A-Za-z0-9_]+/clip/[A-Za-z0-9_-]+/?",
    **{f"https://{host}": BILIBILI_VIDEO for host in BILIBILI_HOSTS},
}
POPUP_ORIGINS = YOUTUBE_ORIGINS | POPUP_MEDIA.keys()
KEY_HEADER = "X-MangoFetch-Key"
ACTIVE_STATES = {"queued", "downloading"}
LOG = logging.getLogger("MangoFetch")


def load_config(path):
    with path.open(encoding="utf-8-sig") as file:
        config = json.load(file)
    if not isinstance(config, dict):
        raise ValueError("config.json must contain a JSON object")
    port = config.get("port")
    if type(port) is not int or not 1 <= port <= 65535:
        raise ValueError("port must be a number between 1 and 65535")
    for key, value in default_download_paths().items():
        config.setdefault(key, value)
    config.update(resolve_folders(config, path.parent))
    return config


def resolve_folders(values, base, require_absolute=False):
    folders = {}
    for key in ("audio_path", "video_path"):
        value = values.get(key)
        if not isinstance(value, str) or not value.strip() or len(value) > 4096 or "\0" in value:
            raise ValueError(f"{key} must be a valid folder path.")
        directory = Path(os.path.expandvars(value.strip())).expanduser()
        if not directory.is_absolute():
            if require_absolute:
                raise ValueError(f"Enter an absolute path for {key.replace('_path', '')}.")
            directory = base / directory
        folders[key] = str(directory.resolve())
    for folder in folders.values():
        Path(folder).mkdir(parents=True, exist_ok=True)
    return folders


def downloader_environment(config):
    env = os.environ.copy()
    directories = config.get("ffmpeg_dirs") or []
    if directories:
        env["PATH"] = os.pathsep.join([*directories, env.get("PATH", "")])
    return env


def normalize_youtube_url(parsed):
    host = parsed.hostname
    parts = parsed.path.strip("/").split("/")
    if host in YOUTUBE_HOSTS and parsed.path.rstrip("/") == "/playlist":
        playlist_id = parse_qs(parsed.query).get("list", [""])[0]
        if not re.fullmatch(r"[A-Za-z0-9_-]{2,128}", playlist_id):
            raise ValueError("Open a YouTube playlist page with a valid playlist link.")
        return "https://www.youtube.com/playlist?list=" + playlist_id, True
    if host == "youtu.be" and len(parts) == 1:
        video_id = parts[0]
    elif host in YOUTUBE_HOSTS and parsed.path == "/watch":
        video_id = parse_qs(parsed.query).get("v", [""])[0]
    elif host in YOUTUBE_HOSTS and len(parts) == 2 and parts[0] in ("shorts", "live", "embed"):
        video_id = parts[1]
    else:
        video_id = ""
    if not re.fullmatch(r"[A-Za-z0-9_-]{11}", video_id):
        raise ValueError("Open an individual YouTube video, Short or playlist page and try again.")
    return "https://www.youtube.com/watch?v=" + video_id, False


def normalize_download_url(value, origin=None, playlist=False):
    if not isinstance(value, str) or not 0 < len(value) <= 4096 or re.search(r"[\s\\\x00-\x1f\x7f]", value):
        raise ValueError("Enter a valid public web URL.")
    parsed = urlparse(value)
    if (parsed.scheme not in ("http", "https") or not parsed.hostname
            or parsed.username is not None or parsed.password is not None
            or parsed.port is not None or parsed.netloc.lower() != parsed.hostname):
        raise ValueError("Use a public HTTP or HTTPS link without credentials or a port.")
    host = parsed.hostname
    labels = host.split(".")
    if (len(labels) < 2 or not re.fullmatch(r"[a-z][a-z0-9-]*", labels[-1])
            or labels[-1] in {"localhost", "local", "internal", "lan", "home", "test", "invalid"}
            or not all(re.fullmatch(r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?", label)
                       for label in labels)):
        raise ValueError("Use a public website address.")
    if host in YOUTUBE_HOSTS or host == "youtu.be":
        if origin and origin not in YOUTUBE_ORIGINS:
            raise ValueError("Open the link on YouTube or review it in MangoFetch.")
        url, is_playlist = normalize_youtube_url(parsed)
        return url, is_playlist, True
    if origin:
        pattern = POPUP_MEDIA.get(origin)
        if (not pattern or origin != f"https://{host}" or parsed.scheme != "https"
                or not re.fullmatch(pattern, parsed.path)):
            raise ValueError("Review this link in MangoFetch.")
    if host in BILIBILI_HOSTS:
        bilibili_video = re.fullmatch(BILIBILI_VIDEO, parsed.path)
        if bilibili_video:
            parsed = parsed._replace(path=bilibili_video[1])
    return parsed.geturl(), False if origin else playlist, False


def build_command(config, url, mode, is_playlist=False, youtube=False):
    if importlib.util.find_spec("yt_dlp") is None:
        if mode == "video" or not youtube:
            raise RuntimeError("Run Install.bat or Setup.bat to install MangoFetch's downloader.")
        executable = shutil.which("yt-dlp")
        if not executable:
            raise RuntimeError("yt-dlp is missing. Run Setup.bat, then restart MangoFetch.")
        command = [executable]
    else:
        python = Path(sys.executable)
        if python.name.lower() == "pythonw.exe":
            python = python.with_name("python.exe")
        if mode == "video" or not youtube:
            command = [str(python), str(ROOT / "MangoFetch_video.py"), mode]
            if not youtube and not is_playlist:
                command.append("--mango-single-item")
        else:
            command = [str(python), "-m", "yt_dlp"]

    ffmpeg_dir = config.get("ffmpeg_dir")
    if ffmpeg_dir:
        suffix = ".exe" if sys.platform == "win32" else ""
        ffmpeg = Path(ffmpeg_dir) / ("ffmpeg" + suffix)
        ffprobe = Path(ffmpeg_dir) / ("ffprobe" + suffix)
        ffmpeg_available = ffmpeg.is_file() and ffprobe.is_file()
    else:
        executable_path = downloader_environment(config).get("PATH")
        ffmpeg_available = bool(shutil.which("ffmpeg", path=executable_path)
                                and shutil.which("ffprobe", path=executable_path))
    if not ffmpeg_available:
        raise RuntimeError("MangoFetch cannot find FFmpeg or FFprobe. Run Install.bat to repair the installation.")

    command += ["--newline", "--encoding", "utf-8", "--ignore-config",
                "--no-plugin-dirs", "--no-overwrites"]
    if ffmpeg_dir:
        command += ["--ffmpeg-location", ffmpeg_dir]
    if is_playlist:
        command += ["--yes-playlist", "--no-abort-on-error"]
        output = ("%(playlist_title,playlist_id).100B [%(playlist_id)s]/"
                  "%(playlist_index)03d - %(title).140B [%(id)s].%(ext)s")
    else:
        command += ["--no-playlist"]
        output = "%(title)s.%(ext)s"
    if youtube:
        add_youtube_runtime(command, config)
    else:
        command += ["--use-extractors", "default,-generic,end"]
    directory = config[f"{mode}_path"]
    command += ["-P", directory, "-o", output]
    if mode == "audio":
        command += ["-f", "bestaudio/best", "-x", "--audio-format", "mp3",
                    "--audio-quality", "0", "--embed-thumbnail", "--embed-metadata"]
        if youtube:
            command += ["--sponsorblock-remove", "music_offtopic"]
    else:
        command += ["--audio-multistreams", "--merge-output-format", "mkv", "--remux-video", "mkv",
                    "--embed-metadata", "--write-subs", "--write-auto-subs", "--embed-subs",
                    "--sub-langs", "all,-live_chat,-danmaku", "--sub-format", "vtt/best",
                    "--convert-subs", "srt", "--compat-options", "no-keep-subs"]
        if youtube:
            command += ["--extractor-args", "youtube:skip=translated_subs"]
    return command + ["--", url]


def add_youtube_runtime(command, config):
    runtime = config.get("js_runtime")
    runtime_path = config.get("js_runtime_path")
    if runtime in ("deno", "node") and runtime_path and Path(runtime_path).is_file():
        command += ["--no-js-runtimes", "--js-runtimes", f"{runtime}:{runtime_path}"]
    else:
        deno = shutil.which("deno")
        node = shutil.which("node")
        if not deno and not node:
            raise RuntimeError("Install Deno or Node.js 22+ for YouTube support, then restart.")
        if deno:
            command += ["--js-runtimes", f"deno:{deno}"]
        if node:
            command += ["--js-runtimes", f"node:{node}"]



class DownloadQueue:
    def __init__(self, config):
        self.config = config
        self.jobs = {}
        self.lock = threading.Lock()
        self.pending = queue.Queue()
        self.accepting = True
        threading.Thread(target=self.worker, daemon=True).start()

    def submit(self, url, mode, origin=None, playlist=False, request_id=None):
        if mode not in ("audio", "video") or type(playlist) is not bool:
            raise ValueError("Choose video or audio and a valid playlist option.")
        url, is_playlist, youtube = normalize_download_url(url, origin, playlist)
        if request_id is not None and (not isinstance(request_id, str)
                or not re.fullmatch(r"[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}", request_id)):
            raise ValueError("Invalid download request ID.")
        job_id = request_id or str(uuid.uuid4())
        with self.lock:
            if job_id in self.jobs:
                existing = self.jobs[job_id]
                if (url, mode, is_playlist) == (existing["url"], existing["mode"], existing["is_playlist"]) and (
                        origin is None or origin == existing["origin"]):
                    return job_id
                raise ValueError("This download request ID is already in use.")
            if not self.accepting:
                raise RuntimeError("MangoFetch is stopping.")
            self.jobs[job_id] = {"url": url, "mode": mode, "is_playlist": is_playlist,
                                 "youtube": youtube, "origin": origin,
                                 "state": "queued",
                                 "message": "Playlist waiting to start" if is_playlist else "Waiting to start"}
            self.pending.put((job_id, self.config.copy()))
        return job_id

    def folders(self):
        with self.lock:
            return {key: self.config[key] for key in ("audio_path", "video_path")}

    def save_folders(self, values, config_path):
        folders = resolve_folders(values, config_path.parent, require_absolute=True)
        with self.lock:
            updated = {**self.config, **folders}
            pending = config_path.with_name(config_path.name + ".new")
            pending.write_text(json.dumps(updated, indent=2) + "\n", encoding="utf-8")
            pending.replace(config_path)
            self.config.update(folders)
        return folders

    def request_stop(self):
        with self.lock:
            if any(job["state"] in ACTIVE_STATES for job in self.jobs.values()):
                return False
            self.accepting = False
            return True

    def update(self, job_id, **changes):
        with self.lock:
            self.jobs[job_id].update(changes)

    def status(self, job_id, origin=None):
        with self.lock:
            if job_id not in self.jobs:
                return None
            job = self.jobs[job_id].copy()
            if origin and origin != job["origin"]:
                return None
            active = [key for key, value in self.jobs.items() if value["state"] in ACTIVE_STATES]
            if job_id in active:
                job.update(position=active.index(job_id) + 1, total=len(active))
            return job

    def worker(self):
        while True:
            job_id, job_config = self.pending.get()
            self.update(job_id, state="downloading", message="Starting yt-dlp...")
            job = self.status(job_id)
            try:
                command = build_command(job_config, job["url"], job["mode"], job["is_playlist"], job["youtube"])
                last_error = ""
                last_line = ""
                item_label = ""
                with subprocess.Popen(command, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                                      stderr=subprocess.STDOUT, encoding="utf-8", errors="replace",
                                      text=True, env=downloader_environment(job_config),
                                      creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0)) as process:
                    for line in process.stdout:
                        line = line.strip()
                        if line:
                            last_line = line
                            if line.startswith("ERROR:"):
                                last_error = line
                            if job["is_playlist"]:
                                item = re.match(r"\[download\] Downloading item (\d+) of (\d+)", line)
                                if item:
                                    item_label = f"Playlist item {item[1]} of {item[2]}"
                            LOG.debug("%s", line)
                            self.update(job_id, message=f"{item_label} | {line}" if item_label else line)
                    result = process.wait()
                if result:
                    raise RuntimeError(last_error or last_line or f"yt-dlp exited with code {result}")
                self.update(job_id, state="completed",
                            message="Playlist download finished" if job["is_playlist"] else "Download finished")
                LOG.info("%s download finished", job["mode"])
            except Exception as error:
                self.update(job_id, state="failed", message=str(error))
                LOG.error("Download failed: %s", error)
            finally:
                self.pending.task_done()


class Handler(BaseHTTPRequestHandler):
    def log_message(self, format, *args):
        pass

    def setup(self):
        super().setup()
        self.connection.settimeout(15)

    def local_host(self):
        return self.headers.get("Host") in self.server.hosts

    def bookmark_origin(self):
        origin = self.headers.get("Origin")
        return origin if origin in POPUP_ORIGINS and self.local_host() else None

    def bookmark_key(self, origin):
        return hmac.digest(self.server.token.encode(), ("bookmark:" + origin).encode(), "sha256").hex()

    def bookmark_allowed(self, origin):
        key = self.headers.get(KEY_HEADER, "")
        return (hmac.compare_digest(key.encode(), self.bookmark_key(origin).encode())
                or (origin in YOUTUBE_ORIGINS and self.valid_key(key)))

    def valid_key(self, token):
        return isinstance(token, str) and hmac.compare_digest(token.encode(), self.server.token.encode())

    def admin_allowed(self, require_origin=True):
        origin = self.headers.get("Origin")
        return (self.local_host()
                and (origin == "http://" + self.headers["Host"] or (not require_origin and origin is None))
                and self.valid_key(self.headers.get(KEY_HEADER)))

    def read_json(self):
        length = int(self.headers.get("Content-Length", "0"))
        if not 0 < length <= 16384:
            raise ValueError("Invalid request length")
        data = json.loads(self.rfile.read(length))
        if not isinstance(data, dict):
            raise ValueError("Invalid request")
        return data

    def respond(self, code, body="", content_type="text/plain; charset=utf-8",
                cors_origin=None, preflight_method=None):
        if isinstance(body, str):
            body = body.encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("X-Frame-Options", "DENY")
        self.send_header("Content-Security-Policy",
                         "default-src 'self'; base-uri 'none'; frame-ancestors 'none'; object-src 'none'")
        if cors_origin:
            self.send_header("Access-Control-Allow-Origin", cors_origin)
            self.send_header("Vary", "Origin, Access-Control-Request-Method, Access-Control-Request-Headers"
                             if preflight_method else "Origin")
            if preflight_method:
                self.send_header("Access-Control-Allow-Methods", preflight_method)
                self.send_header("Access-Control-Allow-Headers", "Content-Type, " + KEY_HEADER)
                self.send_header("Access-Control-Max-Age", "300")
        try:
            self.end_headers()
            self.wfile.write(body)
        except ConnectionError:
            # A bookmark popup can be dismissed while a response is in flight.
            pass

    def json_response(self, code, value, cors_origin=None):
        self.respond(code, json.dumps(value, ensure_ascii=False), "application/json; charset=utf-8",
                     cors_origin=cors_origin)

    def do_OPTIONS(self):
        cors = self.bookmark_origin()
        path = urlparse(self.path).path
        method = {"/api/download": "POST", "/api/status": "GET"}.get(path)
        requested = {name.strip().lower() for name in
                     self.headers.get("Access-Control-Request-Headers", "").split(",") if name.strip()}
        allowed = {KEY_HEADER.lower(), "content-type"}
        if (not cors or not method or self.headers.get("Access-Control-Request-Method") != method
                or KEY_HEADER.lower() not in requested or not requested <= allowed):
            self.respond(403, "Forbidden")
            return
        self.respond(204, cors_origin=cors, preflight_method=method)

    def do_GET(self):
        if not self.local_host():
            self.respond(403, "Forbidden")
            return
        request = urlparse(self.path)
        params = parse_qs(request.query)
        if request.path == "/" and "url" in params:
            self.respond(403, "Open MangoFetch and use the updated bookmarks.")
            return
        if request.path == "/api/status":
            origin = self.headers.get("Origin")
            cors = self.bookmark_origin()
            if origin and origin != "http://" + self.headers["Host"] and not cors:
                self.json_response(403, {"error": "Forbidden"})
                return
            if not (self.bookmark_allowed(cors) if cors else self.admin_allowed(require_origin=False)):
                self.json_response(403, {"error": "Bookmark expired. Replace it from MangoFetch."}, cors)
                return
            job = self.server.downloads.status(params.get("id", [""])[0], cors)
            if job:
                status = {name: job[name] for name in ("state", "mode", "message", "position", "total")
                          if name in job}
                self.json_response(200, status, cors)
            else:
                self.json_response(404, {"error": "Download not found."}, cors)
            return
        if request.path == "/":
            page = (ROOT / "index.html").read_text(encoding="utf-8")
            page = page.replace("__BOOKMARK_TOKEN__", self.server.token)
            keys = {origin: self.bookmark_key(origin) for origin in sorted(POPUP_ORIGINS)}
            page = page.replace("__POPUP_KEYS__", html.escape(json.dumps(keys), quote=True))
            self.respond(200, page, "text/html; charset=utf-8")
        elif request.path in ("/app.js", "/style.css"):
            content_type = "text/javascript" if request.path.endswith(".js") else "text/css"
            self.respond(200, (ROOT / request.path[1:]).read_bytes(), content_type + "; charset=utf-8")
        elif request.path == "/api/config":
            self.json_response(200, self.server.downloads.folders())
        elif request.path == "/api/settings":
            if not self.admin_allowed(require_origin=False):
                self.json_response(403, {"error": "Forbidden"})
                return
            try:
                startup = startup_status(ROOT)
            except (OSError, ValueError, RuntimeError) as error:
                startup = {"available": False, "enabled": False, "error": str(error)}
            self.json_response(200, {"folders": self.server.downloads.folders(),
                                     "defaults": default_download_paths(), "startup": startup})
        elif request.path == "/api/health":
            self.json_response(200, {"app": "MangoFetch", "controls": True})
        else:
            self.respond(404, "Not found")

    def do_POST(self):
        if self.path in ("/api/settings", "/api/startup", "/api/stop"):
            self.post_admin()
            return
        origin = self.headers.get("Origin")
        cors = self.bookmark_origin()
        if not self.local_host() or (origin != "http://" + self.headers["Host"] and not cors):
            self.json_response(403, {"error": "Forbidden"})
            return
        if self.path != "/api/download":
            self.json_response(404, {"error": "Not found"})
            return
        if not (self.bookmark_allowed(cors) if cors else self.admin_allowed()):
            self.json_response(403, {"error": "Bookmark expired. Replace it from MangoFetch."}, cors)
            return
        if self.headers.get_content_type() != "application/json":
            self.json_response(415, {"error": "Expected a JSON request"}, cors)
            return
        try:
            data = self.read_json()
            job_id = self.server.downloads.submit(
                data.get("url"), data.get("mode"), origin=cors,
                playlist=data.get("playlist", False) if not cors else False,
                request_id=data.get("request_id"))
        except (ValueError, UnicodeError) as error:
            self.json_response(400, {"error": str(error)}, cors)
            return
        except RuntimeError as error:
            self.json_response(409, {"error": str(error)}, cors)
            return
        self.json_response(202, {"id": job_id}, cors)

    def post_admin(self):
        if not self.admin_allowed():
            self.json_response(403, {"error": "Forbidden"})
            return
        if self.headers.get_content_type() != "application/json":
            self.json_response(415, {"error": "Expected a JSON request"})
            return
        try:
            data = self.read_json()
            if self.path == "/api/settings":
                if set(data) != {"audio_path", "video_path"}:
                    raise ValueError("Only download folder settings can be changed here.")
                folders = self.server.downloads.save_folders(data, self.server.config_path)
                self.json_response(200, {"folders": folders})
            elif self.path == "/api/startup":
                if set(data) != {"enabled"} or type(data["enabled"]) is not bool:
                    raise ValueError("Invalid startup setting.")
                self.json_response(200, {"startup": set_startup(ROOT, data["enabled"])})
            else:
                if data:
                    raise ValueError("Invalid stop request.")
                if not self.server.downloads.request_stop():
                    self.json_response(409, {"error": "Wait for the download queue to finish before stopping."})
                    return
                try:
                    self.json_response(200, {"stopped": True})
                finally:
                    threading.Thread(target=self.server.shutdown, daemon=True).start()
        except (ValueError, UnicodeError) as error:
            self.json_response(400, {"error": str(error)})
        except (OSError, RuntimeError) as error:
            self.json_response(500, {"error": str(error)})

def load_token(path):
    if path.exists():
        token = path.read_text(encoding="ascii").strip()
        if re.fullmatch(r"[A-Za-z0-9_-]{32,64}", token):
            return token
    token = secrets.token_urlsafe(32)
    path.write_text(token, encoding="ascii")
    return token


def configure_logging(background):
    handler = (RotatingFileHandler(ROOT / "MangoFetch.log", maxBytes=256_000,
                                   backupCount=2, encoding="utf-8")
               if background else logging.StreamHandler())
    logging.basicConfig(level=logging.INFO if background else logging.DEBUG,
                        format="%(asctime)s %(levelname)s %(message)s", handlers=[handler])


def existing_mangofetch(address):
    try:
        with urlopen(address + "api/health", timeout=2) as response:
            return json.load(response).get("app") == "MangoFetch"
    except (OSError, ValueError, AttributeError):
        return False


def main():
    parser = argparse.ArgumentParser(description="MangoFetch local download server")
    parser.add_argument("--config", type=Path, default=ROOT / "config.json")
    parser.add_argument("--open", action="store_true", help="Open the bookmark setup page")
    parser.add_argument("--background", action="store_true", help="Use a rotating local log")
    args = parser.parse_args()
    configure_logging(args.background)
    try:
        config = load_config(args.config.resolve())
        token = load_token(ROOT / ".bookmark-token")
        address = f"http://127.0.0.1:{config['port']}/"
        try:
            server = ThreadingHTTPServer(("127.0.0.1", config["port"]), Handler)
        except OSError:
            if args.open and existing_mangofetch(address):
                webbrowser.open(address)
                return 0
            raise
        with server:
            port = server.server_address[1]
            server.hosts = {f"127.0.0.1:{port}", f"localhost:{port}"}
            server.config = config
            server.config_path = args.config.resolve()
            server.token = token
            server.downloads = DownloadQueue(config)
            LOG.info("MangoFetch is running at %s", address)
            if args.open:
                webbrowser.open(address)
            server.serve_forever()
    except KeyboardInterrupt:
        LOG.info("MangoFetch stopped.")
    except (OSError, ValueError, TypeError) as error:
        LOG.error("MangoFetch could not start: %s", error)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
