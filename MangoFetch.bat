@echo off
setlocal
set "MANGO_ROOT=%LOCALAPPDATA%\MangoFetch"
if not exist "%MANGO_ROOT%\.venv\Scripts\python.exe" (
    echo MangoFetch is not installed yet. Run Install.bat first.
    pause
    exit /b 1
)
"%MANGO_ROOT%\.venv\Scripts\python.exe" "%MANGO_ROOT%\install.py" --open
if errorlevel 1 pause
