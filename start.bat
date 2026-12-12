@echo off
setlocal
cd /d "%~dp0"
title UniversalDownloader

if exist "%~dp0requirements.txt" (
    python -c "import flask, flask_cors, yt_dlp" >nul 2>&1
    if errorlevel 1 (
        echo [!] Missing Python dependencies. Installing from requirements.txt...
        python -m pip install -r "%~dp0requirements.txt"
        if errorlevel 1 (
            echo [!] Failed to install Python dependencies from requirements.txt.
            pause >nul
            exit /b 1
        )
    )
)

powershell.exe -NoProfile -ExecutionPolicy Bypass -File "%~dp0start.ps1" %*
if errorlevel 1 (
    echo.
    echo [!] UniversalDownloader encountered an error during startup.
    echo Press any key to exit...
    pause >nul
)
