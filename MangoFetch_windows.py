"""Windows folder discovery and per-user startup controls."""

import ctypes
import json
import os
import subprocess
import sys
import uuid
from pathlib import Path


class GUID(ctypes.Structure):
    _fields_ = [
        ("Data1", ctypes.c_uint32), ("Data2", ctypes.c_uint16),
        ("Data3", ctypes.c_uint16), ("Data4", ctypes.c_ubyte * 8),
    ]


def known_folder(folder_id, fallback):
    if sys.platform != "win32":
        return fallback

    ole32 = ctypes.windll.ole32
    shell32 = ctypes.windll.shell32
    ole32.CoInitializeEx.argtypes = [ctypes.c_void_p, ctypes.c_ulong]
    ole32.CoInitializeEx.restype = ctypes.c_long
    ole32.CoTaskMemFree.argtypes = [ctypes.c_void_p]
    shell32.SHGetKnownFolderPath.argtypes = [
        ctypes.POINTER(GUID), ctypes.c_uint32, ctypes.c_void_p,
        ctypes.POINTER(ctypes.c_wchar_p),
    ]
    shell32.SHGetKnownFolderPath.restype = ctypes.c_long
    initialized = ole32.CoInitializeEx(None, 2)
    if initialized < 0 and initialized != -2147417850:  # Existing COM apartment
        return fallback
    result = ctypes.c_wchar_p()
    try:
        guid = GUID.from_buffer_copy(uuid.UUID(folder_id).bytes_le)
        # DONT_VERIFY retrieves the configured location even if a redirected
        # drive is temporarily unavailable.
        hr = shell32.SHGetKnownFolderPath(ctypes.byref(guid), 0x4000, None, ctypes.byref(result))
        return Path(result.value) if hr >= 0 and result.value else fallback
    finally:
        if result:
            ole32.CoTaskMemFree(ctypes.cast(result, ctypes.c_void_p))
        if initialized >= 0:
            ole32.CoUninitialize()


def default_download_paths():
    music = known_folder("4BD8D571-6D19-48D3-BE97-422220080E43", Path.home() / "Music")
    videos = known_folder("18989B1D-99B5-455B-841C-AB7C74E4DDFC", Path.home() / "Videos")
    return {"audio_path": str(music / "MangoFetch"), "video_path": str(videos / "MangoFetch")}


TASK_LOOKUP = r"""
$ErrorActionPreference = 'Stop'
$root = $env:MANGOFETCH_INSTALL_ROOT
$exe = Join-Path $root '.venv\Scripts\pythonw.exe'
$app = Join-Path $root 'MangoFetch.py'
$task = Get-ScheduledTask -TaskPath '\' -TaskName 'MangoFetch' -ErrorAction SilentlyContinue
if (-not $task) {
    @{available=$false; enabled=$false} | ConvertTo-Json -Compress
    exit 0
}
if ($task.Actions.Count -ne 1 -or $task.Actions[0].Execute -ne $exe -or
    $task.Actions[0].Arguments -ne ('"' + $app + '" --background') -or
    $task.Principal.RunLevel -ne 'Limited') {
    throw 'The MangoFetch task belongs to another installation.'
}
"""

TASK_STARTUP_STATUS = TASK_LOOKUP + r"""
$logon = @($task.Triggers | Where-Object { $_.CimClass.CimClassName -eq 'MSFT_TaskLogonTrigger' })
$enabled = $task.Settings.Enabled -and @($logon | Where-Object Enabled).Count -gt 0
@{available=$true; enabled=[bool]$enabled} | ConvertTo-Json -Compress
"""

TASK_SET_STARTUP = TASK_LOOKUP + r"""
$enabled = $env:MANGOFETCH_STARTUP_ENABLED -eq 'true'
$triggers = @($task.Triggers)
$logon = @($triggers | Where-Object { $_.CimClass.CimClassName -eq 'MSFT_TaskLogonTrigger' })
if ($enabled -and $logon.Count -eq 0) {
    $new = New-ScheduledTaskTrigger -AtLogOn -User ([Security.Principal.WindowsIdentity]::GetCurrent().Name)
    $triggers += $new
    $logon = @($new)
}
foreach ($trigger in $logon) { $trigger.Enabled = $enabled }
if ($logon.Count -gt 0) {
    Set-ScheduledTask -TaskName 'MangoFetch' -TaskPath '\' -Trigger $triggers | Out-Null
}
if ($enabled -and -not $task.Settings.Enabled) {
    Enable-ScheduledTask -TaskName 'MangoFetch' -TaskPath '\' | Out-Null
}
"""


def task_command(script, root, port=0, startup_enabled=True):
    if sys.platform != "win32":
        raise RuntimeError("Windows Task Scheduler is unavailable.")
    env = dict(os.environ, MANGOFETCH_INSTALL_ROOT=str(root), MANGOFETCH_PORT=str(port),
               MANGOFETCH_STARTUP_ENABLED=str(startup_enabled).lower())
    powershell = Path(os.environ["SystemRoot"]) / "System32" / "WindowsPowerShell" / "v1.0" / "powershell.exe"
    try:
        result = subprocess.run(
            [str(powershell), "-NoProfile", "-NonInteractive", "-Command", script],
            capture_output=True, encoding="utf-8", errors="replace", env=env,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0), timeout=35,
        )
    except (OSError, subprocess.TimeoutExpired) as error:
        raise RuntimeError("Windows Task Scheduler did not respond.") from error
    if result.returncode:
        raise RuntimeError(result.stderr.strip() or result.stdout.strip() or "Task Scheduler failed.")
    return result.stdout.strip()


def startup_status(root):
    return json.loads(task_command(TASK_STARTUP_STATUS, root))


def set_startup(root, enabled):
    if not startup_status(root)["available"]:
        raise RuntimeError("Run Install.bat to create the MangoFetch startup task.")
    task_command(TASK_SET_STARTUP, root, startup_enabled=enabled)
    status = startup_status(root)
    if status["enabled"] != enabled:
        raise RuntimeError("The startup setting could not be changed.")
    return status
