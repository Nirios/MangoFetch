"""Locate compatible tools without changing existing installations."""

import os
import re
import shutil
import subprocess
import tempfile
from pathlib import Path, PurePosixPath
from zipfile import ZipFile, is_zipfile


def program_version(path, flag):
    try:
        result = subprocess.run([str(path), flag], capture_output=True, encoding="utf-8",
                                errors="replace", timeout=10)
        if result.returncode == 0:
            return result.stdout + result.stderr
    except (OSError, subprocess.TimeoutExpired):
        pass
    return ""


def refresh_path():
    """Read Windows PATH values into this process only."""
    import winreg

    values = [os.environ.get("PATH", "")]
    for hive, key in (
        (winreg.HKEY_LOCAL_MACHINE, r"SYSTEM\CurrentControlSet\Control\Session Manager\Environment"),
        (winreg.HKEY_CURRENT_USER, r"Environment"),
    ):
        try:
            with winreg.OpenKey(hive, key) as handle:
                values.append(os.path.expandvars(winreg.QueryValueEx(handle, "Path")[0]))
        except OSError:
            pass
    os.environ["PATH"] = os.pathsep.join(dict.fromkeys(
        entry for value in values for entry in value.split(os.pathsep) if entry
    ))


def candidate_paths(name, root, configured):
    executable = name + ".exe"
    local = Path(os.environ["LOCALAPPDATA"])
    program_files = Path(os.environ["ProgramFiles"])
    package_roots = (local / "Microsoft" / "WinGet", program_files / "WinGet")
    yield from (Path(p) for p in configured if p)
    if name in ("ffmpeg", "ffprobe"):
        yield root / "tools" / "ffmpeg" / executable
        package_patterns = ("Gyan.FFmpeg", "BtbN.FFmpeg")
    elif name == "deno":
        yield root / "tools" / "deno" / executable
        yield Path.home() / ".deno" / "bin" / executable
        package_patterns = ("DenoLand.Deno",)
    else:
        yield program_files / "nodejs" / executable
        package_patterns = ("OpenJS.NodeJS", "OpenJS.NodeJS.LTS")

    # Check every PATH directory, including candidates behind older versions.
    for entry in os.environ.get("PATH", "").split(os.pathsep):
        if entry:
            yield Path(os.path.expandvars(entry.strip('"'))) / executable
    yield Path.home() / "scoop" / "shims" / executable
    yield Path(os.environ.get("ProgramData", "C:/ProgramData")) / "chocolatey" / "bin" / executable
    for folder in package_roots:
        yield folder / "Links" / executable
        for pattern in package_patterns:
            for package in (folder / "Packages").glob(pattern + "_*"):
                yield from package.rglob(executable)


def binary_candidates(name, root, configured=()):
    seen = set()
    for path in candidate_paths(name, root, configured):
        key = os.path.normcase(os.path.abspath(path))
        if key not in seen and path.is_file():
            seen.add(key)
            yield path.absolute()


def find_ffmpeg(root, config):
    configured_dir = config.get("ffmpeg_dir")
    ffmpeg_config = [config.get("ffmpeg_path")]
    ffprobe_config = [config.get("ffprobe_path")]
    if configured_dir:
        ffmpeg_config.append(Path(configured_dir) / "ffmpeg.exe")
        ffprobe_config.append(Path(configured_dir) / "ffprobe.exe")
    def valid(path, name):
        if not path.is_file() or f"{name} version" not in program_version(path, "-version").lower():
            return False
        if name == "ffmpeg":
            # A minimal custom build may be missing the MP3 encoder or MKV muxer.
            encoders = program_version(path, "-encoders").lower()
            muxers = program_version(path, "-muxers").lower()
            return "libmp3lame" in encoders and "subrip" in encoders and "matroska" in muxers
        return True

    def pair_directories(ffmpeg, ffprobe):
        if ffmpeg.parent == ffprobe.parent:
            return [ffmpeg.parent]
        for directories in ([ffmpeg.parent, ffprobe.parent], [ffprobe.parent, ffmpeg.parent]):
            path = os.pathsep.join(map(str, directories))
            found_ffmpeg = shutil.which("ffmpeg.exe", path=path)
            found_ffprobe = shutil.which("ffprobe.exe", path=path)
            if (found_ffmpeg and found_ffprobe and Path(found_ffmpeg).resolve() == ffmpeg.resolve()
                    and Path(found_ffprobe).resolve() == ffprobe.resolve()):
                return directories
        return None

    if config.get("ffmpeg_path") and config.get("ffprobe_path"):
        ffmpeg, ffprobe = Path(config["ffmpeg_path"]), Path(config["ffprobe_path"])
        if valid(ffmpeg, "ffmpeg") and valid(ffprobe, "ffprobe"):
            directories = pair_directories(ffmpeg, ffprobe)
            if directories:
                return ffmpeg, ffprobe, directories

    ffmpegs = []
    for ffmpeg in binary_candidates("ffmpeg", root, ffmpeg_config):
        if not valid(ffmpeg, "ffmpeg"):
            continue
        ffprobe = ffmpeg.with_name("ffprobe.exe")
        if valid(ffprobe, "ffprobe"):
            return ffmpeg, ffprobe, [ffmpeg.parent]
        ffmpegs.append(ffmpeg)
    if not ffmpegs:
        return None
    ffprobes = [p for p in binary_candidates("ffprobe", root, ffprobe_config) if valid(p, "ffprobe")]
    # yt-dlp also accepts FFmpeg and FFprobe in separate PATH locations.
    for ffmpeg in ffmpegs:
        for ffprobe in ffprobes:
            directories = pair_directories(ffmpeg, ffprobe)
            if directories:
                return ffmpeg, ffprobe, directories
    return None


def find_runtime(root, config):
    # Prefer the currently configured compatible runtime on existing installs.
    runtimes = ["deno", "node"]
    if config.get("js_runtime") == "node":
        runtimes.reverse()
    for name in runtimes:
        minimum = (2, 3) if name == "deno" else (22, 0)
        configured = [config.get("js_runtime_path")] if config.get("js_runtime") == name else []
        for program in binary_candidates(name, root, configured):
            output = program_version(program, "--version")
            pattern = r"^deno (\d+)\.(\d+)" if name == "deno" else r"^v(\d+)\.(\d+)"
            match = re.search(pattern, output, re.MULTILINE)
            if match and tuple(map(int, match.groups())) >= minimum:
                return name, program
    return None


def extract_binaries(archives, destination, required):
    """Extract only the known executable names from a downloaded package."""
    for archive in archives:
        if not is_zipfile(archive):
            continue
        with ZipFile(archive) as source:
            members = {}
            for name in required:
                matches = [item for item in source.infolist()
                           if not item.is_dir() and PurePosixPath(item.filename.replace("\\", "/")).name.lower() == name]
                if len(matches) == 1:
                    members[name] = matches[0]
            if set(members) != set(required):
                continue
            destination.mkdir(parents=True, exist_ok=True)
            for name, member in members.items():
                with source.open(member) as src, (destination / name).open("wb") as target:
                    shutil.copyfileobj(src, target)
            return
    raise RuntimeError("The downloaded WinGet archive did not contain the expected executables.")


def download_private_tools(root, package, folder, required):
    winget = shutil.which("winget.exe")
    if not winget:
        raise RuntimeError("WinGet is missing. Install or update Microsoft App Installer.")
    print(f"Downloading {package} to MangoFetch's own tools folder...", flush=True)
    with tempfile.TemporaryDirectory(prefix="mangofetch-tools-") as directory:
        subprocess.run(
            [winget, "download", "--id", package, "--exact", "--source", "winget",
             "--architecture", "x64", "--installer-type", "zip", "--download-directory", directory,
             "--skip-dependencies", "--accept-source-agreements", "--accept-package-agreements"],
            check=True,
        )
        extract_binaries(Path(directory).rglob("*.zip"), root / "tools" / folder, required)


def ensure_dependencies(root, config):
    refresh_path()
    ffmpeg = find_ffmpeg(root, config)
    runtime = find_runtime(root, config)
    errors = []
    if ffmpeg:
        print(f"Reusing FFmpeg and FFprobe: {ffmpeg[0].parent}", flush=True)
    else:
        try:
            download_private_tools(root, "Gyan.FFmpeg", "ffmpeg", ("ffmpeg.exe", "ffprobe.exe"))
            ffmpeg = find_ffmpeg(root, config)
            if not ffmpeg:
                raise RuntimeError("FFmpeg/FFprobe validation failed.")
        except (OSError, RuntimeError, subprocess.CalledProcessError) as error:
            errors.append(f"FFmpeg: {error}")
    if runtime:
        print(f"Reusing {runtime[0]}: {runtime[1]}", flush=True)
    else:
        try:
            download_private_tools(root, "DenoLand.Deno", "deno", ("deno.exe",))
            runtime = find_runtime(root, config)
            if not runtime:
                raise RuntimeError("JavaScript runtime validation failed.")
        except (OSError, RuntimeError, subprocess.CalledProcessError) as error:
            errors.append(f"Deno: {error}")
    if errors:
        raise RuntimeError("\n".join(errors))
    return {
        "ffmpeg_dir": str(ffmpeg[2][0]) if len(ffmpeg[2]) == 1 else None,
        "ffmpeg_path": str(ffmpeg[0]), "ffprobe_path": str(ffmpeg[1]),
        "ffmpeg_dirs": list(map(str, ffmpeg[2])),
        "js_runtime": runtime[0], "js_runtime_path": str(runtime[1]),
    }
