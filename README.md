# UniversalDownloader

[![CI](https://github.com/SUDHARSHANKUPPILI/UniversalDownloader/actions/workflows/ci.yml/badge.svg)](https://github.com/SUDHARSHANKUPPILI/UniversalDownloader/actions/workflows/ci.yml)
[![Release](https://img.shields.io/github/v/release/SUDHARSHANKUPPILI/UniversalDownloader?label=release)](https://github.com/SUDHARSHANKUPPILI/UniversalDownloader/releases/tag/v1.0.3)
[![License: MIT](https://img.shields.io/badge/License-MIT-green.svg)](LICENSE)
[![Python](https://img.shields.io/badge/Python-3.11%2B-3776AB?logo=python&logoColor=white)](https://www.python.org/)
[![React](https://img.shields.io/badge/React-19%20%2B%20TypeScript-61DAFB?logo=react&logoColor=black)](https://react.dev/)

UniversalDownloader is a self-hosted web-based media and subtitle downloading application powered by `yt-dlp` and `FFmpeg`, combining a React + TypeScript interface with a Python Flask backend.

---

## Overview & Key Features

* **Flexible Video & Audio Quality:** Supports `Best` (up to 4K / 2160p HDR), explicit resolution caps (`2160p`, `1440p`, `1080p`, `720p`, `480p`, `360p`) with safe highest-available fallback, and `Audio Only` MP3 extraction.
* **Automatic Subtitles & Container Embedding:** Prioritizes manual/native tracks before falling back to automatic captions, handles regional codes (such as `en-US` and `en-GB`), and either embeds subtitles into the video container via FFmpeg (`auto_embed_subtitles=true`) with ISO-639-2 language tags (`eng`, `spa`, `fre`, etc.) or saves standalone `.vtt` files alongside the media.
* **Customizable Filename Templates:** Configure global or per-download patterns using `{title}`, `{uploader}`, `{date}`, `{id}`, `{ext}`, `{playlist_title}`, and `{playlist_index}`, with automatic collision numbering (`Title (1).mp4`) and synchronized subtitle naming.
* **Concurrent Queue & Worker Pool:** Supports configurable concurrency (`DEFAULT_MAX_CONCURRENCY=3`, up to `6`), atomic task claiming, pause/resume/cancel/retry controls, startup recovery for interrupted tasks, and isolated per-task `temp/dl_<id>/` cleanup.
* **Notifications:** In-app toast alerts and optional browser desktop notifications with deduplication across polling, route navigation, and page refreshes.

---

## Tech Stack & Architecture

* **Frontend:** React 19, TypeScript, Vite, Tailwind CSS, Lucide icons, Framer Motion, and React Router (`frontend/`).
* **Backend:** Python Flask REST API (`/api/v1`) served on `http://127.0.0.1:5000` (`backend/app.py`, `backend/routes/api.py`).
  * `DownloadService` (`backend/services/download_service.py`) coordinates download creation and post-processing through focused modules:
    * `QueueManager` (`backend/services/queue_manager.py`): Atomic queue claiming, reordering, state transitions, statistics, and interrupted-task recovery.
    * `SubtitleService` (`backend/services/subtitle_service.py`): Regional language expansion, preferred-track selection, `yt-dlp` subtitle retrieval, and FFmpeg embedding.
    * `WorkerPool` (`backend/services/worker_pool.py`): Background worker threads, subprocess lifecycle tracking, and progress parsing.
* **Extraction & Media Processing:** `yt-dlp` invoked as `python -m yt_dlp` for Windows AppLocker compliance, paired with `FFmpeg` / `FFprobe` for remuxing and stream inspection.
* **Database:** SQLite (`data/universal_downloader.db`) with thread-local connections, WAL mode, and automatic schema migrations (`backend/database/db.py`, `backend/database/schema.sql`).
* **Production SPA Mode:** Flask serves the compiled Vite bundle from `frontend/dist/` when present, routing `/api/v1/*` to the REST API and all client routes to `index.html`.

---

## Security Highlights

* **SSRF Protection (`backend/utils/security.py`):** Enforces `http`/`https` schemes, blocks sensitive hostnames (`localhost`, `metadata.google.internal`, `169.254.169.254`), unwraps IPv4-mapped IPv6 addresses, and rejects all private, loopback, link-local, unique-local, and unspecified IPv4/IPv6 subnets—including DNS-resolved hostnames to defend against DNS rebinding.
* **Path & Filename Sanitization (`backend/utils/security.py`, `backend/utils/template.py`):** Confines save locations to permitted directories (`validate_save_path`), strips path traversal (`../`) and absolute paths, and sanitizes Windows reserved filenames (`CON`, `NUL`, `AUX`, etc.) and invalid characters.
* **API Rate Limiting & Audit Log (`backend/app.py`):** Applies an in-memory sliding-window rate limiter on `/api/v1/*` (`120` requests per `60` seconds per IP by default) and records blocked URLs, unsafe paths, duplicate detections, and rate-limit events in the `security_events` table.

---

## Quick Start

### Prerequisites

1. **Python 3.11+:** `python --version`
2. **Node.js 20+ & npm:** `node --version` and `npm --version`
3. **FFmpeg & FFprobe** on `PATH` (or configured via `FFMPEG_BIN`): `ffmpeg -version` and `ffprobe -version`
4. **Python dependencies:**
   ```powershell
   python -m pip install -r requirements.txt
   ```

### Windows One-Click Launcher

> New to the project? Follow the step-by-step cross-platform setup guide in **[INSTALL.md](INSTALL.md)** (Windows, macOS, and Linux).

* **Double-click** `start.bat` (auto-installs missing packages from `requirements.txt`, builds `frontend/dist/` if needed, starts the server, and opens the browser).
* **Or run in PowerShell:**
  ```powershell
  .\start.ps1
  ```
  * `.\start.ps1 -Dev` — Starts the Flask API (`127.0.0.1:5000`) and Vite dev server (`localhost:5173`) concurrently with HMR.
  * `.\start.ps1 -NoBrowser` — Starts the server without opening a browser tab.
  * `.\start.ps1 -Port 5050` — Uses a custom port for the launcher health check and URL.

> [!NOTE]
> **Windows / AppLocker Compliance:** UniversalDownloader executes `yt-dlp` via `[sys.executable, "-m", "yt_dlp", ...]` so Application Control / AppLocker policies that block `yt-dlp.exe` (`WinError 4551`) do not interrupt downloads.

### Manual Startup

* **Development (Backend + Vite HMR):**
  ```powershell
  # Terminal 1 (from repo root)
  python backend/app.py

  # Terminal 2
  cd frontend
  npm install
  npm run dev
  ```
* **Production / Single-Server Mode:**
  ```powershell
  cd frontend
  npm install
  npm run build
  cd ..
  python backend/app.py
  ```
  Open `http://127.0.0.1:5000/`.

### Docker

Run the full application (built frontend + Flask backend + FFmpeg) in a container:

```bash
docker compose up -d --build
```

Open `http://localhost:5000` (persists `./data` and `./downloads` via volume mounts).

---

## Testing

Unit tests are configured via `pytest.ini` (`testpaths = tests`, `python_files = test_*.py`), and CI runs both backend `pytest` and frontend `oxlint` + `vite build` on every push and pull request to `main` (`.github/workflows/ci.yml`).

### Offline Unit Tests & Frontend Checks

```powershell
# Backend unit tests (SSRF IP-range validation & schema migration)
python -m pip install -r requirements.txt pytest
python -m pytest -k "not e2e" -v

# Alternative via stdlib unittest
python -m unittest discover -s tests -v

# Frontend lint & production build
cd frontend
npm ci
npm run lint
npm run build
```

### Additional Verification & Live/E2E Suites (`tests/`)

```powershell
# Offline verification scripts
python tests/verify_temp_cleanup.py      # Temp directory lifecycle & path safety (9 tests)
python tests/verify_6_fixes.py           # Core backend regressions (15 tests)
python tests/verify_audit_fixes.py       # API pagination, DB teardown & concurrency (7 tests)
python tests/verify_notifications.py     # Notification deduplication logic (9 tests)
python tests/verify_naming_templates.py  # Filename templates & collisions (20 tests)

# Live-server & network/browser E2E scripts (require running backend on 127.0.0.1:5000)
python tests/check_api.py                # REST API smoke check
python tests/verify_abc.py               # Subtitle embedding & stale VTT protection
python tests/verify_video_quality.py     # Video quality & format resolution (14 tests)
python tests/verify_e2e_edge.py          # Full Microsoft Edge CDP browser E2E suite
```

---

## Project Structure

```text
UniversalDownloader/
├── .github/
│   └── workflows/
│       └── ci.yml                   # GitHub Actions CI (backend pytest & frontend lint/build)
├── backend/
│   ├── app.py                       # Flask entrypoint, rate limiter & SPA static server
│   ├── config.py                    # Configuration, paths, quality map & default settings
│   ├── database/
│   │   ├── db.py                    # SQLite connection management, migrations & helpers
│   │   └── schema.sql               # SQLite schema (downloads, queue, files, subtitles, settings)
│   ├── routes/
│   │   └── api.py                   # REST API blueprint (/api/v1)
│   ├── services/
│   │   ├── download_service.py      # Download lifecycle coordinator & facade
│   │   ├── process_manager.py       # Subprocess execution & process tree termination
│   │   ├── queue_manager.py         # Queue claiming, reordering & state transitions
│   │   ├── subtitle_service.py      # Subtitle filtering, downloading & FFmpeg embedding
│   │   ├── worker_pool.py           # Background worker pool & progress parsing
│   │   └── yt_dlp_service.py        # AppLocker-safe yt-dlp invocation & format options
│   └── utils/
│       ├── files.py                 # Hashing, MIME detection, safe temp dir resolution & cleanup
│       ├── security.py              # URL validation, SSRF protection & path sanitization
│       └── template.py              # Filename template rendering & collision handling
├── frontend/
│   ├── public/
│   │   └── favicon.svg              # Application icon
│   ├── src/
│   │   ├── components/              # UI primitives, forms, download cards, hooks & formatters
│   │   ├── hooks/                   # Download notification polling hook
│   │   ├── pages/                   # Dashboard, Downloads, Queue, History, Files, Analytics, Settings, Security
│   │   ├── services/api.ts          # Typed REST API client
│   │   ├── types/index.ts           # Shared TypeScript interfaces
│   │   ├── utils/notifications.ts   # Browser Notification API helpers
│   │   ├── App.tsx                  # Router configuration
│   │   └── main.tsx                 # React entrypoint
│   ├── index.html                   # HTML entrypoint
│   ├── package.json                 # Frontend dependencies & scripts
│   ├── tsconfig.json                # TypeScript configuration
│   └── vite.config.ts               # Vite configuration & /api dev proxy
├── tests/
│   ├── conftest.py                  # Pytest path configuration
│   ├── test_security.py             # SSRF IP-range & schema migration unit tests
│   ├── check_api.py                 # Live API endpoint smoke check
│   ├── verify_6_fixes.py            # Core regression verification suite
│   ├── verify_abc.py                # Subtitle embedding & stale VTT suite
│   ├── verify_audit_fixes.py        # Backend audit robustness suite
│   ├── verify_e2e_edge.py           # Microsoft Edge CDP browser E2E suite
│   ├── verify_naming_templates.py   # Filename templates & collision suite
│   ├── verify_notifications.py      # Download & queue notifications suite
│   ├── verify_temp_cleanup.py       # Temp directory lifecycle & path safety suite
│   └── verify_video_quality.py      # Video quality & format resolution suite
├── .dockerignore                    # Docker build context exclusions
├── .gitignore                       # Git ignore rules
├── CONTRIBUTING.md                  # Contribution guidelines & dev checks
├── docker-compose.yml               # Docker Compose service configuration
├── Dockerfile                       # Multi-stage production container build
├── INSTALL.md                       # Step-by-step installation & setup guide
├── LICENSE                          # MIT License
├── pytest.ini                       # Pytest discovery configuration
├── README.md                        # Project documentation
├── requirements.txt                 # Python dependencies
├── SECURITY.md                      # Security policy & vulnerability reporting
├── start.bat                        # Windows one-click launcher
└── start.ps1                        # PowerShell startup & environment check script
```

---

## Troubleshooting & Runtime Data

* **Missing formats or extractor errors:** Update `yt-dlp` with `python -m pip install --upgrade yt-dlp`.
* **Audio extraction or subtitle embedding fails:** Confirm `ffmpeg -version` and `ffprobe -version` work on your `PATH`.
* **Runtime-only directories (Git-ignored):** `data/*.db`, `downloads/`, `temp/`, `frontend/dist/`, and `.edge_test_profile/` are generated at runtime and excluded by `.gitignore`.

---

## Contributing

Contributions are welcome! Please read [CONTRIBUTING.md](CONTRIBUTING.md) for fork/setup instructions, Windows AppLocker guidelines, and the pre-PR test/lint checklist.

## Security

For supported versions and private vulnerability reporting via GitHub Security Advisories, see [SECURITY.md](SECURITY.md).

## License

UniversalDownloader is licensed under the [MIT License](LICENSE).
