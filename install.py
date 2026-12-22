"""Install or update MangoFetch for the current Windows user."""

import argparse
import json
import os
import re
import shutil
import socket
import subprocess
import sys
import tempfile
import time
import webbrowser
from pathlib import Path
from urllib.request import urlopen


SOURCE = Path(__file__).resolve().parent
FILES = (
    "MangoFetch.py", "MangoFetch_video.py", "app.js", "index.html", "style.css", "bookmarklet.txt",
    "Install.bat", "install.py", "MangoFetch.bat", "Setup.bat", "README.md", "LICENSE",
)

TASK_PREPARE = r"""
$ErrorActionPreference = 'Stop'
$root = $env:MANGOFETCH_INSTALL_ROOT
$exe = Join-Path $root '.venv\Scripts\pythonw.exe'
$app = Join-Path $root 'MangoFetch.py'
$task = Get-ScheduledTask -TaskPath '\' -TaskName 'MangoFetch' -ErrorAction SilentlyContinue
if (-not $task) { Write-Output 'missing'; exit 0 }
if ($task.Actions.Count -ne 1 -or $task.Actions[0].Execute -ne $exe -or
    -not $task.Actions[0].Arguments.Contains($app)) {
    throw 'A different task named MangoFetch already exists.'
}
if ($task.State -ne 'Running') { Write-Output 'stopped'; exit 0 }
$port = [int]$env:MANGOFETCH_PORT
$listeners = @(Get-NetTCPConnection -State Listen | Where-Object LocalPort -eq $port)
foreach ($listener in $listeners) {
    $proc = Get-CimInstance Win32_Process -Filter ('ProcessId=' + $listener.OwningProcess)
    if (-not $proc.CommandLine -or -not $proc.CommandLine.Contains($app)) {
        throw 'The configured port is in use by another application.'
    }
    if (@(Get-CimInstance Win32_Process -Filter ('ParentProcessId=' + $proc.ProcessId)).Count -gt 0) {
        throw 'MangoFetch is downloading. Wait for the queue to finish before updating.'
    }
}
Stop-ScheduledTask -TaskName 'MangoFetch' -TaskPath '\'
$deadline = (Get-Date).AddSeconds(15)
do {
    $state = (Get-ScheduledTask -TaskName 'MangoFetch' -TaskPath '\').State
    if ($state -ne 'Running' -and -not (Get-NetTCPConnection -State Listen | Where-Object LocalPort -eq $port)) {
        Write-Output 'running'; exit 0
    }
    Start-Sleep -Milliseconds 250
} while ((Get-Date) -lt $deadline)
throw 'MangoFetch did not stop in time.'
"""

TASK_DEFINITION = r"""
$ErrorActionPreference = 'Stop'
$root = $env:MANGOFETCH_INSTALL_ROOT
$exe = Join-Path $root '.venv\Scripts\pythonw.exe'
$app = Join-Path $root 'MangoFetch.py'
$account = [Security.Principal.WindowsIdentity]::GetCurrent().Name
$action = New-ScheduledTaskAction -Execute $exe -Argument ('"' + $app + '" --background') -WorkingDirectory $root
$trigger = New-ScheduledTaskTrigger -AtLogOn -User $account
$principal = New-ScheduledTaskPrincipal -UserId $account -LogonType Interactive -RunLevel Limited
$settings = New-ScheduledTaskSettingsSet -ExecutionTimeLimit ([TimeSpan]::Zero) -MultipleInstances IgnoreNew -StartWhenAvailable -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries
$definition = New-ScheduledTask -Action $action -Trigger $trigger -Principal $principal -Settings $settings -Description 'MangoFetch local media downloader, started at sign-in.'
"""

TASK_REGISTER = TASK_DEFINITION + r"""
$existing = Get-ScheduledTask -TaskPath '\' -TaskName 'MangoFetch' -ErrorAction SilentlyContinue
if ($existing) {
    if ($existing.Actions.Count -ne 1 -or $existing.Actions[0].Execute -ne $exe -or
        -not $existing.Actions[0].Arguments.Contains($app)) {
        throw 'A different task named MangoFetch already exists.'
    }
    Register-ScheduledTask -TaskName 'MangoFetch' -TaskPath '\' -InputObject $definition -Force | Out-Null
} else {
    Register-ScheduledTask -TaskName 'MangoFetch' -TaskPath '\' -InputObject $definition | Out-Null
}
Start-ScheduledTask -TaskName 'MangoFetch' -TaskPath '\'
"""

TASK_CONTROL = r"""
$ErrorActionPreference = 'Stop'
$task = Get-ScheduledTask -TaskName 'MangoFetch' -TaskPath '\'
$exe = Join-Path $env:MANGOFETCH_INSTALL_ROOT '.venv\Scripts\pythonw.exe'
$app = Join-Path $env:MANGOFETCH_INSTALL_ROOT 'MangoFetch.py'
if ($task.Actions.Count -ne 1 -or $task.Actions[0].Execute -ne $exe -or
    -not $task.Actions[0].Arguments.Contains($app)) {
    throw 'A different task named MangoFetch already exists.'
}
"""
TASK_START = TASK_CONTROL + "\nStart-ScheduledTask -TaskName 'MangoFetch' -TaskPath '\\'"
TASK_STOP = TASK_CONTROL + "\nStop-ScheduledTask -TaskName 'MangoFetch' -TaskPath '\\'"
TASK_STATE = TASK_CONTROL + "\n$task.State"
TASK_REMOVE = r"""
$ErrorActionPreference = 'Stop'
$task = Get-ScheduledTask -TaskName 'MangoFetch' -TaskPath '\' -ErrorAction SilentlyContinue
$exe = Join-Path $env:MANGOFETCH_INSTALL_ROOT '.venv\Scripts\pythonw.exe'
if ($task -and $task.Actions.Count -eq 1 -and $task.Actions[0].Execute -eq $exe) {
    if ($task.State -eq 'Running') { Stop-ScheduledTask -TaskName 'MangoFetch' -TaskPath '\' }
    Unregister-ScheduledTask -TaskName 'MangoFetch' -TaskPath '\' -Confirm:$false
}
"""


def install_root():
    return Path(os.environ["LOCALAPPDATA"]) / "MangoFetch"


def task_command(script, root, port):
    env = dict(os.environ, MANGOFETCH_INSTALL_ROOT=str(root), MANGOFETCH_PORT=str(port))
    result = subprocess.run(
        ["powershell.exe", "-NoProfile", "-NonInteractive", "-Command", script],
        capture_output=True, encoding="utf-8", errors="replace", env=env,
    )
    if result.returncode:
        raise RuntimeError(result.stderr.strip() or result.stdout.strip() or "Task Scheduler failed.")
    return result.stdout.strip()


def refresh_path():
    """Make newly installed WinGet commands visible in this installer process."""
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
    values += [str(Path(os.environ["LOCALAPPDATA"]) / "Microsoft" / "WinGet" / "Links"),
               str(Path(os.environ["ProgramFiles"]) / "WinGet" / "Links")]
    os.environ["PATH"] = os.pathsep.join(dict.fromkeys(
        item for value in values for item in value.split(os.pathsep) if item
    ))


def binary_candidates(name, package):
    found = shutil.which(name + ".exe")
    if found:
        yield Path(found)
    for folder in (Path(os.environ["LOCALAPPDATA"]) / "Microsoft" / "WinGet",
                   Path(os.environ["ProgramFiles"]) / "WinGet"):
        alias = folder / "Links" / (name + ".exe")
        if alias.is_file():
            yield alias
        for package_dir in (folder / "Packages").glob(package + "_*"):
            yield from package_dir.rglob(name + ".exe")


def program_version(path, flag):
    try:
        result = subprocess.run([str(path), flag], capture_output=True, encoding="utf-8",
                                errors="replace", timeout=10)
        if result.returncode == 0:
            return result.stdout
    except (OSError, subprocess.TimeoutExpired):
        pass
    return ""


def find_ffmpeg():
    for ffmpeg in binary_candidates("ffmpeg", "Gyan.FFmpeg"):
        ffprobe = ffmpeg.with_name("ffprobe.exe")
        if ffprobe.is_file() and program_version(ffmpeg, "-version") and program_version(ffprobe, "-version"):
            return ffmpeg.parent
    return None


def find_runtime():
    for name, package, minimum in (("deno", "DenoLand.Deno", (2, 3)),
                                   ("node", "OpenJS.NodeJS", (22, 0))):
        for executable in binary_candidates(name, package):
            output = program_version(executable, "--version")
            match = re.search(r"^(?:deno |v)(\d+)\.(\d+)", output, re.MULTILINE)
            if match and tuple(map(int, match.groups())) >= minimum:
                return name, executable
    return None


def install_package(package):
    winget = shutil.which("winget.exe")
    if not winget:
        raise RuntimeError("WinGet is missing. Install App Installer from Microsoft Store and retry.")
    print(f"Installing {package} from the WinGet community repository...", flush=True)
    subprocess.run([winget, "install", "--id", package, "--exact", "--source", "winget",
                    "--scope", "user", "--silent", "--accept-source-agreements",
                    "--accept-package-agreements"], check=True)
    refresh_path()


def ensure_dependencies():
    refresh_path()
    ffmpeg_dir = find_ffmpeg()
    if not ffmpeg_dir:
        install_package("Gyan.FFmpeg")
        ffmpeg_dir = find_ffmpeg()
    runtime = find_runtime()
    if not runtime:
        install_package("DenoLand.Deno")
        runtime = find_runtime()
    if not ffmpeg_dir or not runtime:
        raise RuntimeError("FFmpeg/FFprobe or a supported JavaScript runtime could not be located.")
    return {"ffmpeg_dir": str(ffmpeg_dir), "js_runtime": runtime[0],
            "js_runtime_path": str(runtime[1])}


def free_port():
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as listener:
        try:
            listener.bind(("127.0.0.1", 8000))
        except OSError:
            listener.bind(("127.0.0.1", 0))
        return listener.getsockname()[1]


def port_available(port):
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as listener:
        try:
            listener.bind(("127.0.0.1", port))
            return True
        except OSError:
            return False


def app_config(root):
    config_path = root / "config.json"
    if config_path.is_file():
        config = json.loads(config_path.read_text(encoding="utf-8-sig"))
        if (not isinstance(config, dict) or type(config.get("port")) is not int
                or not 1 <= config["port"] <= 65535
                or not all(isinstance(config.get(key), str) and config[key].strip()
                           for key in ("audio_path", "video_path"))):
            raise RuntimeError("Existing config.json is invalid. Correct its port and download folders.")
        return config
    return {"port": free_port(), "audio_path": str(Path.home() / "Music" / "MangoFetch"),
            "video_path": str(Path.home() / "Videos" / "MangoFetch")}


def setup_environment(root):
    python = root / ".venv" / "Scripts" / "python.exe"
    if not python.is_file() or not program_version(python, "--version"):
        subprocess.run([sys.executable, "-m", "venv", str(root / ".venv")], check=True)
    print("Installing or updating yt-dlp and its dependencies...", flush=True)
    subprocess.run([str(python), "-m", "pip", "install", "--upgrade", "--pre", "yt-dlp[default]"],
                   check=True)
    return python


def ready(address):
    try:
        with urlopen(address + "api/health", timeout=2) as response:
            return json.load(response).get("app") == "MangoFetch"
    except (OSError, ValueError, AttributeError):
        return False


def wait_for_server(address, timeout=20):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if ready(address):
            return
        time.sleep(0.4)
    raise RuntimeError("The MangoFetch background server did not start. Check MangoFetch.log.")


def install(root):
    root.mkdir(parents=True, exist_ok=True)
    config = app_config(root)
    config.update(ensure_dependencies())
    port = config["port"]
    address = f"http://127.0.0.1:{port}/"
    prior_task = task_command(TASK_PREPARE, root, port)
    if not port_available(port):
        if prior_task == "running":
            task_command(TASK_START, root, port)
        raise RuntimeError(f"Port {port} is already in use. Close the other app or change the port in config.json.")
    attempted_registration = False

    with tempfile.TemporaryDirectory(prefix="mangofetch-backup-") as backup_name:
        backup = Path(backup_name)
        for name in (*FILES, "config.json"):
            if (root / name).is_file():
                shutil.copy2(root / name, backup / name)
        try:
            setup_environment(root)
            if SOURCE.resolve() != root.resolve():
                for name in FILES:
                    shutil.copy2(SOURCE / name, root / name)
            pending_config = root / "config.json.new"
            pending_config.write_text(json.dumps(config, indent=2) + "\n", encoding="utf-8")
            pending_config.replace(root / "config.json")
            attempted_registration = True
            task_command(TASK_REGISTER, root, port)
            wait_for_server(address)
            if task_command(TASK_STATE, root, port) != "Running":
                raise RuntimeError("The scheduled MangoFetch task is not running.")
        except Exception:
            if attempted_registration:
                try:
                    task_command(TASK_REMOVE if prior_task == "missing" else TASK_STOP, root, port)
                except RuntimeError as error:
                    print(f"Could not stop the installation's task: {error}", file=sys.stderr)
            for name in (*FILES, "config.json"):
                if (backup / name).is_file():
                    shutil.copy2(backup / name, root / name)
            if prior_task == "running":
                try:
                    task_command(TASK_START, root, port)
                except RuntimeError as error:
                    print(f"Could not restart the previous task: {error}", file=sys.stderr)
            raise

    print(f"Installed to {root}\nMusic: {config['audio_path']}\nVideos: {config['video_path']}")
    print("MangoFetch will start silently when you sign in to Windows.")
    webbrowser.open(address)


def open_dashboard(root):
    config_path = root / "config.json"
    if not config_path.is_file():
        raise RuntimeError("Run Install.bat first.")
    config = app_config(root)
    address = f"http://127.0.0.1:{config['port']}/"
    if not ready(address):
        task_command(TASK_START, root, config["port"])
        wait_for_server(address)
    webbrowser.open(address)


def main():
    parser = argparse.ArgumentParser(description="MangoFetch Windows installer")
    parser.add_argument("--open", action="store_true", help="Start MangoFetch and open its bookmark setup")
    parser.add_argument("--check", action="store_true", help="Report available dependencies without installing")
    args = parser.parse_args()
    if os.name != "nt" or sys.version_info < (3, 10):
        print("MangoFetch requires Windows and Python 3.10 or later.", file=sys.stderr)
        return 1
    try:
        if args.check:
            refresh_path()
            print(f"Python: {sys.version.split()[0]}\nFFmpeg: {find_ffmpeg()}\nJavaScript runtime: {find_runtime()}")
        elif args.open:
            open_dashboard(install_root())
        else:
            install(install_root())
    except (OSError, ValueError, RuntimeError, subprocess.CalledProcessError) as error:
        print(f"MangoFetch: {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
