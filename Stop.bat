@echo off
setlocal
set "MANGO_ROOT=%LOCALAPPDATA%\MangoFetch"
if not exist "%MANGO_ROOT%\.venv\Scripts\python.exe" (
    echo MangoFetch is not installed yet.
    pause
    exit /b 1
)
"%MANGO_ROOT%\.venv\Scripts\python.exe" "%MANGO_ROOT%\install.py" --stop
if errorlevel 1 pause
