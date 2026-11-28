@echo off
setlocal
REM One-click launcher for the youtube-ready-ai web UI (Windows).
REM Double-click this file in File Explorer to run it.

cd /d "%~dp0"

REM "start.bat install" installs everything (incl. Ollama + AI model) without starting.
set "INSTALL_ONLY=0"
if /i "%~1"=="install" set "INSTALL_ONLY=1"

REM Prefer the official "py" launcher: plain "python" may be the Microsoft Store
REM placeholder that opens the Store instead of running anything.
set "PY="
where py >nul 2>nul
if not errorlevel 1 (
    py -3 -c "import sys; raise SystemExit(0 if sys.version_info >= (3, 11) else 1)" >nul 2>nul
    if not errorlevel 1 set "PY=py -3"
)
if not defined PY (
    python -c "import sys; raise SystemExit(0 if sys.version_info >= (3, 11) else 1)" >nul 2>nul
    if not errorlevel 1 set "PY=python"
)
if not defined PY (
    where winget >nul 2>nul
    if not errorlevel 1 (
        echo Python 3.11+ was not found. Installing Python 3.12 with winget...
        winget install -e --id Python.Python.3.12 --silent --accept-source-agreements --accept-package-agreements
        REM The new install isn't on this window's PATH yet; the py launcher lives in Windows' own folder.
        if exist "%LOCALAPPDATA%\Programs\Python\Python312\python.exe" set "PY=%LOCALAPPDATA%\Programs\Python\Python312\python.exe"
        if not defined PY (
            where py >nul 2>nul
            if not errorlevel 1 set "PY=py -3.12"
        )
    )
)
if not defined PY (
    echo Python 3.11 or newer is required but was not found.
    echo Install it from https://www.python.org/downloads/windows/
    echo and tick "Add python.exe to PATH" during setup, then run this again.
    echo Or in a terminal: winget install Python.Python.3.12
    pause
    exit /b 1
)

if not exist ".venv\Scripts\python.exe" (
    echo Setting up youtube-ready-ai for the first time - this only happens once...
    %PY% -m venv .venv
    if errorlevel 1 (
        echo Could not create the virtual environment.
        pause
        exit /b 1
    )
)

call .venv\Scripts\activate.bat

python -c "import fastapi, uvicorn, PIL, cv2, imageio_ffmpeg" >nul 2>nul
if errorlevel 1 (
    echo Installing dependencies - first run or after an update...
    python -m pip install --quiet --upgrade pip
    python -m pip install --quiet -e ".[web,thumbnails]"
    if errorlevel 1 (
        echo Dependency installation failed. See the messages above.
        pause
        exit /b 1
    )
)

REM Guided AI setup (Ollama + the right model): always for "install", once on first launch.
set "RUN_SETUP=%INSTALL_ONLY%"
if not exist ".venv\.ai-setup-offered" set "RUN_SETUP=1"
if "%RUN_SETUP%"=="1" (
    type nul > ".venv\.ai-setup-offered"
    echo.
    python -m youtube_ready setup
    if errorlevel 1 echo AI setup didn't finish; you can retry from the Setup button in the app.
)

if "%INSTALL_ONLY%"=="1" (
    echo.
    echo All installed. Start the app any time by double-clicking start.bat
    pause
    exit /b 0
)

echo Starting youtube-ready-ai...
python -m youtube_ready web
pause
