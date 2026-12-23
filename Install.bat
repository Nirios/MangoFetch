@echo off
setlocal EnableExtensions DisableDelayedExpansion
cd /d "%~dp0"
echo.
echo MangoFetch - Windows installer
echo.

call :find_python
if defined MANGO_PYTHON goto use_python
if /i "%~1"=="--check" (
    echo No compatible Python 3.10+ installation was found.
    exit /b 1
)

where winget.exe >nul 2>nul
if errorlevel 1 (
    echo Python 3.10+ and Windows Package Manager are missing.
    echo Install App Installer from Microsoft Store or Python from python.org, then rerun Install.bat.
    goto failed
)
echo Installing a separate user-scoped Python 3.13 without changing PATH, the launcher or file associations...
winget install --id Python.Python.3.13 --exact --source winget --scope user --no-upgrade --accept-source-agreements --accept-package-agreements --override "/quiet InstallAllUsers=0 PrependPath=0 AppendPath=0 Include_launcher=0 AssociateFiles=0 Shortcuts=0 Include_test=0 Include_pip=1"
call :find_python
if not defined MANGO_PYTHON (
    echo Python could not be located. Close this window and rerun Install.bat.
    goto failed
)

:use_python
echo Reusing Python: "%MANGO_PYTHON%"
"%MANGO_PYTHON%" "%~dp0install.py" %*
if errorlevel 1 goto failed
echo.
echo MangoFetch is ready.
exit /b 0

:failed
echo.
echo Installation did not finish. Check the message above and try again.
pause
exit /b 1

:find_python
set "MANGO_PYTHON="
call :probe "%LOCALAPPDATA%\MangoFetch\.venv\Scripts\python.exe"
if defined MANGO_PYTHON exit /b

where py.exe >nul 2>nul
if not errorlevel 1 (
    rem List installed runtimes without asking the Python manager to install one.
    for /f "tokens=1,*" %%A in ('py -0p 2^>nul') do (
        call :launcher_candidate "%%B"
        if defined MANGO_PYTHON exit /b
    )
)

for /f "delims=" %%P in ('where python.exe 2^>nul') do (
    call :probe "%%P"
    if defined MANGO_PYTHON exit /b
)

for %%K in ("HKCU\Software\Python" "HKLM\Software\Python" "HKLM\Software\WOW6432Node\Python") do (
    for /f "tokens=1,2,*" %%A in ('reg query "%%~K" /s /v ExecutablePath 2^>nul') do (
        if /i "%%A"=="ExecutablePath" call :probe "%%C"
        if defined MANGO_PYTHON exit /b
    )
)

for /d %%D in ("%LOCALAPPDATA%\Programs\Python\Python*" "%LOCALAPPDATA%\Python\pythoncore-*" "%ProgramFiles%\Python*" "%ProgramFiles(x86)%\Python*") do (
    call :probe "%%~fD\python.exe"
    if defined MANGO_PYTHON exit /b
)
exit /b

:launcher_candidate
set "CANDIDATE=%~1"
if "%CANDIDATE:~0,1%"=="*" set "CANDIDATE=%CANDIDATE:~2%"
call :probe "%CANDIDATE%"
exit /b

:probe
if "%~1"=="" exit /b
if /i "%~1"=="%LOCALAPPDATA%\Microsoft\WindowsApps\python.exe" exit /b
if not exist "%~1" exit /b
"%~1" -I -c "import sys, venv, ensurepip; sys.exit(sys.version_info < (3, 10))" >nul 2>nul
if not errorlevel 1 set "MANGO_PYTHON=%~1"
exit /b
