"""Install or update MangoFetch for the current Windows user."""

import argparse
import json
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import time
import webbrowser
from pathlib import Path
from urllib.error import HTTPError
from urllib.request import Request, urlopen

from MangoFetch_dependencies import ensure_dependencies, find_ffmpeg, find_runtime, refresh_path
from MangoFetch_windows import default_download_paths, startup_status, task_command


SOURCE = Path(__file__).resolve().parent
FILES = (
    "MangoFetch.py", "MangoFetch_video.py", "app.js", "index.html", "style.css", "bookmarklet.txt",
    "MangoFetch_windows.py", "MangoFetch_dependencies.py",
    "Install.bat", "install.py", "MangoFetch.bat", "Setup.bat", "Stop.bat", "README.md", "LICENSE",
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
$trigger.Enabled = $env:MANGOFETCH_STARTUP_ENABLED -eq 'true'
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
        if not isinstance(config, dict) or type(config.get("port")) is not int or not 1 <= config["port"] <= 65535:
            raise RuntimeError("Existing config.json is invalid. Correct its port and download folders.")
        for key, value in default_download_paths().items():
            config.setdefault(key, value)
        if not all(isinstance(config.get(key), str) and config[key].strip()
                   for key in ("audio_path", "video_path")):
            raise RuntimeError("Existing config.json has invalid download folders.")
        return config
    return {"port": free_port(), **default_download_paths()}


def downloader_ready(python):
    test = (
        "import sys, yt_dlp, yt_dlp_ejs, mutagen; "
        "assert sys.version_info >= (3, 10); "
        "yt_dlp.parse_options(['--ignore-config', '--no-plugin-dirs', "
        "'--js-runtimes', 'node', '--audio-multistreams', '--write-auto-subs', "
        "'https://www.youtube.com/watch?v=aqz-KE-bpKQ'])"
    )
    try:
        for arguments in (["-I", "-c", test], ["-I", "-m", "pip", "--isolated", "check"]):
            result = subprocess.run([str(python), *arguments], capture_output=True, timeout=20)
            if result.returncode:
                return False
        return True
    except (OSError, subprocess.TimeoutExpired):
        return False


def setup_environment(root, update=False):
    python = root / ".venv" / "Scripts" / "python.exe"
    try:
        usable = subprocess.run(
            [str(python), "-I", "-c",
             "import sys, venv, ensurepip; assert sys.version_info >= (3, 10) and sys.prefix != sys.base_prefix"],
            capture_output=True, timeout=10,
        ).returncode == 0
    except (OSError, subprocess.TimeoutExpired):
        usable = False
    if not usable:
        subprocess.run([sys.executable, "-m", "venv", str(root / ".venv")], check=True)
    if not update and downloader_ready(python):
        print("Reusing the existing MangoFetch yt-dlp environment.", flush=True)
        return python
    print("Installing or updating yt-dlp and its dependencies...", flush=True)
    subprocess.run([str(python), "-I", "-m", "pip", "--isolated", "--require-virtualenv",
                    "install", "--upgrade", "--pre", "yt-dlp[default]"],
                   check=True)
    return python


def ready(address):
    try:
        with urlopen(address + "api/health", timeout=2) as response:
            return json.load(response).get("app") == "MangoFetch"
    except (OSError, ValueError, AttributeError):
        return False


def stop_dashboard(root, wait=False):
    config = app_config(root)
    address = f"http://127.0.0.1:{config['port']}/"
    if not ready(address):
        print("MangoFetch is already stopped.")
        return
    token = (root / ".bookmark-token").read_text(encoding="ascii").strip()
    request = Request(address + "api/stop", data=b"{}", headers={
        "Origin": address.rstrip("/"), "X-MangoFetch-Key": token,
        "Content-Type": "application/json",
    }, method="POST")
    try:
        with urlopen(request, timeout=10):
            pass
    except HTTPError as error:
        try:
            message = json.load(error).get("error")
        except ValueError:
            message = None
        raise RuntimeError(message or "The server could not be stopped. Update MangoFetch first.") from error
    if wait:
        deadline = time.monotonic() + 15
        while ready(address) and time.monotonic() < deadline:
            time.sleep(0.25)
        if ready(address):
            raise RuntimeError("MangoFetch did not stop in time.")
    print("MangoFetch stopped. Run MangoFetch.bat to start it again.")


def wait_for_server(address, timeout=20):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if ready(address):
            return
        time.sleep(0.4)
    raise RuntimeError("The MangoFetch background server did not start. Check MangoFetch.log.")


def install(root, update_downloader=False):
    root.mkdir(parents=True, exist_ok=True)
    config = app_config(root)
    status = startup_status(root)
    startup_enabled = status["enabled"] if status["available"] else True
    config.update(ensure_dependencies(root, config))
    port = config["port"]
    address = f"http://127.0.0.1:{port}/"
    was_running = ready(address)
    with tempfile.TemporaryDirectory(prefix="mangofetch-backup-") as backup_name:
        backup = Path(backup_name)
        for name in (*FILES, "config.json"):
            if (root / name).is_file():
                shutil.copy2(root / name, backup / name)
        prior_task = None
        attempted_registration = False
        changed_files = False
        try:
            if was_running:
                with urlopen(address + "api/health", timeout=2) as response:
                    if json.load(response).get("controls"):
                        stop_dashboard(root, wait=True)
            prior_task = task_command(TASK_PREPARE, root, port)
            if not port_available(port):
                raise RuntimeError(f"Port {port} is already in use. Close the other app or change the port in config.json.")
            setup_environment(root, update=update_downloader)
            changed_files = True
            if SOURCE.resolve() != root.resolve():
                for name in FILES:
                    shutil.copy2(SOURCE / name, root / name)
            pending_config = root / "config.json.new"
            pending_config.write_text(json.dumps(config, indent=2) + "\n", encoding="utf-8")
            pending_config.replace(root / "config.json")
            attempted_registration = True
            task_command(TASK_REGISTER, root, port, startup_enabled=startup_enabled)
            wait_for_server(address)
            if task_command(TASK_STATE, root, port) != "Running":
                raise RuntimeError("The scheduled MangoFetch task is not running.")
        except Exception:
            if attempted_registration:
                try:
                    task_command(TASK_REMOVE if prior_task == "missing" else TASK_STOP, root, port)
                except RuntimeError as error:
                    print(f"Could not stop the installation's task: {error}", file=sys.stderr)
            if changed_files:
                for name in (*FILES, "config.json"):
                    if (backup / name).is_file():
                        shutil.copy2(backup / name, root / name)
            if (was_running or prior_task == "running") and not ready(address):
                try:
                    task_command(TASK_START, root, port)
                except RuntimeError as error:
                    print(f"Could not restart the previous task: {error}", file=sys.stderr)
            raise

    print(f"Installed to {root}\nMusic: {config['audio_path']}\nVideos: {config['video_path']}")
    print("Automatic Windows startup is " + ("enabled." if startup_enabled else "disabled."))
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
    parser.add_argument("--stop", action="store_true", help="Stop MangoFetch when the download queue is idle")
    parser.add_argument("--update-downloader", action="store_true", help="Update the private yt-dlp environment")
    args = parser.parse_args()
    if os.name != "nt" or sys.version_info < (3, 10):
        print("MangoFetch requires Windows and Python 3.10 or later.", file=sys.stderr)
        return 1
    try:
        if args.check:
            refresh_path()
            root = install_root()
            config = app_config(root)
            print(f"Python: {sys.version.split()[0]}\nFFmpeg: {find_ffmpeg(root, config)}\nJavaScript runtime: {find_runtime(root, config)}")
        elif args.stop:
            stop_dashboard(install_root(), wait=True)
        elif args.open:
            open_dashboard(install_root())
        else:
            install(install_root(), update_downloader=args.update_downloader)
    except (OSError, ValueError, RuntimeError, subprocess.CalledProcessError) as error:
        print(f"MangoFetch: {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
