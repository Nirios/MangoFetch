@echo off
setlocal EnableExtensions DisableDelayedExpansion
cd /d "%~dp0"
echo.
echo MangoFetch - Windows installer
echo.

where py.exe >nul 2>nul
if not errorlevel 1 (
    py -3 -c "import sys; sys.exit(sys.version_info < (3, 10))" >nul 2>nul
    if not errorlevel 1 goto use_launcher
)

for /f "delims=" %%P in ('where python.exe 2^>nul') do (
    if /i not "%%P"=="%LOCALAPPDATA%\Microsoft\WindowsApps\python.exe" (
        "%%P" -c "import sys; sys.exit(sys.version_info < (3, 10))" >nul 2>nul
        if not errorlevel 1 (
            set "MANGO_PYTHON=%%P"
            goto use_python
        )
    )
)

set "MANGO_PYTHON=%LOCALAPPDATA%\Programs\Python\Python313\python.exe"
if exist "%MANGO_PYTHON%" goto use_python
where winget.exe >nul 2>nul
if errorlevel 1 (
    echo Python 3.10+ and Windows Package Manager are missing.
    echo Install App Installer from Microsoft Store or Python from python.org, then rerun Install.bat.
    goto failed
)
echo Installing Python 3.13 for this Windows account...
winget install --id Python.Python.3.13 --exact --source winget --scope user --silent --accept-source-agreements --accept-package-agreements --location "%LOCALAPPDATA%\Programs\Python\Python313"
if exist "%MANGO_PYTHON%" goto use_python
where py.exe >nul 2>nul
if not errorlevel 1 (
    py -3 -c "import sys; sys.exit(sys.version_info < (3, 10))" >nul 2>nul
    if not errorlevel 1 goto use_launcher
)
echo Python could not be located. Close this window and rerun Install.bat.
goto failed

:use_launcher
py -3 "%~dp0install.py" %*
goto finished

:use_python
"%MANGO_PYTHON%" "%~dp0install.py" %*
goto finished

:finished
if errorlevel 1 goto failed
echo.
echo MangoFetch is ready.
exit /b 0

:failed
echo.
echo Installation did not finish. Check the message above and try again.
pause
exit /b 1
