# UniversalDownloader

**A fast, self-hosted web app for downloading videos, audio, and subtitles from YouTube and 1,000+ sites—powered by `yt-dlp`, FFmpeg, Flask, and React.**

[![CI](https://github.com/SUDHARSHANKUPPILI/UniversalDownloader/actions/workflows/ci.yml/badge.svg)](https://github.com/SUDHARSHANKUPPILI/UniversalDownloader/actions/workflows/ci.yml)
[![Release](https://img.shields.io/github/v/release/SUDHARSHANKUPPILI/UniversalDownloader?label=release)](https://github.com/SUDHARSHANKUPPILI/UniversalDownloader/releases/tag/v1.0.4)
[![License: MIT](https://img.shields.io/badge/License-MIT-green.svg)](LICENSE)
[![Platform: Windows](https://img.shields.io/badge/Windows-10%20%2F%2011-0078D6?logo=windows&logoColor=white)](#-installation-windows--recommended)
[![Docker](https://img.shields.io/badge/Docker-Compose-2496ED?logo=docker&logoColor=white)](#-installation-docker--1-command)

![UniversalDownloader Dashboard](docs/screenshots/dashboard.png)

---

## ✨ What It Does

* **Download Video or Audio in Any Quality:** Grab 4K / 1080p / 720p video or extract MP3 audio with a single URL paste.
* **Automatic Subtitles Included:** Finds English and regional subtitles (`en-US`, `en-GB`, etc.) and embeds them straight into your video file—or saves them alongside it.
* **Smart Queue & Concurrency:** Run multiple downloads at once, pause/resume/retry tasks anytime, and track live progress and speed.
* **Custom File Naming:** Organize saved files automatically using templates like `{uploader} - {title}.{ext}` without duplicates or broken characters.
* **Built-In Safety & Privacy:** Runs 100% locally on your machine with built-in SSRF URL protection, safe save-path checks, and rate limiting.

---

## 📸 Preview

| Downloads & Progress | Downloaded Files |
| :---: | :---: |
| ![Downloads Page](docs/screenshots/downloads.png) | ![Files Page](docs/screenshots/files.png) |

| Settings & Templates | Animated Walkthrough |
| :---: | :---: |
| ![Settings Page](docs/screenshots/settings.png) | ![App Walkthrough](docs/screenshots/preview.gif) |

> **Video Walkthrough Tip:** Want to add a full MP4 screen recording later? Edit `README.md` directly on GitHub and drag-and-drop an `.mp4` file into the editor to embed a native video player.

---

## 🚀 Installation (Windows — Recommended)

1. **Install Prerequisites** (skip any you already have):
   ```powershell
   winget install Python.Python.3.11
   winget install OpenJS.NodeJS.LTS
   winget install Gyan.FFmpeg
   ```
   *(Make sure **"Add python.exe to PATH"** is enabled, then open a fresh terminal.)*

2. **Download the Repository:**
   ```powershell
   git clone https://github.com/SUDHARSHANKUPPILI/UniversalDownloader.git
   cd UniversalDownloader
   ```

3. **Launch UniversalDownloader:**
   * **Double-click `start.bat`** in File Explorer — it automatically installs missing Python packages from `requirements.txt`, builds the UI if needed, starts the server, and opens your browser.
   * Or run from PowerShell:
     ```powershell
     .\start.ps1
     ```
     *(Use `.\start.ps1 -Dev` for live-reloading frontend development.)*

---

## 🐳 Installation (Docker — 1 Command)

Run the full app (React UI + Flask API + FFmpeg) in a single container:

```bash
git clone https://github.com/SUDHARSHANKUPPILI/UniversalDownloader.git
cd UniversalDownloader
docker compose up -d --build
```

Then open **`http://localhost:5000`** (bound to `127.0.0.1:5000` by default). Your database (`./data`) and downloaded media (`./downloads`) stay saved on your computer.

---

## 🍎🐧 macOS & Linux

Looking for Homebrew, `apt`/`dnf`/`pacman`, virtual environment (`.venv`), or troubleshooting steps (such as port `5000` AirPlay conflicts)? Follow **[INSTALL.md](INSTALL.md)**.

---

## 🧩 Features & Architecture

* **Frontend:** React 19, TypeScript, Vite, Tailwind CSS, Framer Motion, and Lucide icons (`frontend/`), with the Add Download form pre-filled from saved settings.
* **Backend:** Python Flask REST API (`/api/v1`) via the [`create_app()`](backend/app.py) factory, with [`DownloadService`](backend/services/download_service.py) coordinating [`QueueManager`](backend/services/queue_manager.py), [`SubtitleService`](backend/services/subtitle_service.py), and [`WorkerPool`](backend/services/worker_pool.py) (up to `MAX_CONCURRENCY = 6`).
* **Engine, Settings & Security:** AppLocker-safe `python -m yt_dlp`, `FFmpeg`/`FFprobe`, SQLite (`data/universal_downloader.db`), end-to-end settings (`auto_organize`, `duplicate_detection`, `retry_enabled`/`max_retries`, `embed_metadata`/`embed_thumbnail`), and hardened IPv4/IPv6 SSRF validation ([`backend/utils/security.py`](backend/utils/security.py)).

### Quick Checks

```powershell
# Offline backend unit & regression suite (18 pytest tests)
python -m pytest -k "not e2e" -v

# Frontend lint & production build
cd frontend && npm ci && npm run lint && npm run build
```

---

## 🤝 Contributing, Security & License

* **Contributing:** See [CONTRIBUTING.md](CONTRIBUTING.md) for dev setup and pre-PR checks.
* **Security:** See [SECURITY.md](SECURITY.md) for supported versions and private vulnerability reporting.
* **License:** Released under the [MIT License](LICENSE).
