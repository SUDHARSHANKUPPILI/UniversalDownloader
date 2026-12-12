# Installation & Setup Guide

This guide walks you through installing and running **UniversalDownloader** step by step on **Windows**, **macOS**, and **Linux**.

---

## Prerequisites

Install the following tools for your operating system before continuing:

### Windows (PowerShell)

```powershell
# Install Git, Python 3.11+, Node.js LTS, and FFmpeg via winget
winget install Git.Git
winget install Python.Python.3.11
winget install OpenJS.NodeJS.LTS
winget install Gyan.FFmpeg
```
*(Or with Chocolatey: `choco install git python311 nodejs-lts ffmpeg -y`)*

> **Important:** During Python installation (if using the GUI installer), check **"Add python.exe to PATH"**. Close and reopen your terminal after installing so `PATH` updates take effect.

### macOS (Homebrew)

```bash
# Install Homebrew if not already installed: https://brew.sh
brew install git python@3.11 node ffmpeg
```

### Linux

* **Ubuntu / Debian:**
  ```bash
  sudo apt update
  sudo apt install -y git python3 python3-venv python3-pip nodejs npm ffmpeg
  ```
* **Fedora:**
  ```bash
  sudo dnf install -y git python3 python3-pip nodejs npm ffmpeg
  ```
* **Arch Linux:**
  ```bash
  sudo pacman -S --needed git python python-pip nodejs npm ffmpeg
  ```

### Verify Prerequisites

Run these checks in your terminal—every command should print a version number:

```bash
git --version
python --version        # Python 3.11+ (use python3 on macOS/Linux if needed)
node --version          # Node.js 18+ (20+ recommended)
npm --version
ffmpeg -version
ffprobe -version
```

---

## Step 1 — Clone the Repository

```bash
git clone https://github.com/SUDHARSHANKUPPILI/UniversalDownloader.git
cd UniversalDownloader
```

---

## Step 2 — Python Environment & Backend Dependencies

Create and activate an isolated Python virtual environment, then install the backend dependencies from `requirements.txt`:

* **Windows (PowerShell):**
  ```powershell
  python -m venv .venv
  .\.venv\Scripts\Activate.ps1
  python -m pip install -r requirements.txt
  ```
* **Windows (Command Prompt):**
  ```cmd
  python -m venv .venv
  .venv\Scripts\activate.bat
  python -m pip install -r requirements.txt
  ```
* **macOS / Linux:**
  ```bash
  python3 -m venv .venv
  source .venv/bin/activate
  python -m pip install -r requirements.txt
  ```

---

## Step 3 — Build the Frontend

Install the Node.js packages and compile the production React + TypeScript bundle (`frontend/dist/`):

```bash
cd frontend
npm install
npm run build
cd ..
```

---

## Step 4 — Run the Application

### Windows (Quick Launch)

* **Double-click** `start.bat` in File Explorer—it checks `requirements.txt`, ensures `frontend/dist/` is built, starts the server, and opens your browser.
* **Or run in PowerShell:**
  ```powershell
  .\start.ps1
  ```
  * `.\start.ps1 -Dev` — Starts both the Flask API (`127.0.0.1:5000`) and Vite dev server (`localhost:5173`) with hot reload.
  * `.\start.ps1 -NoBrowser` — Starts the server without opening a browser window.
  * `.\start.ps1 -Port 5001` — Uses a custom port for the health check and browser URL (pair with `$env:FLASK_PORT=5001` if changing the backend listen port).

> **Note:** On Windows, `yt-dlp` is invoked via `python -m yt_dlp` so AppLocker / Application Control policies that block `yt-dlp.exe` (`WinError 4551`) do not interfere.

### macOS / Linux (and Manual Cross-Platform)

* **Production / Single-Server Mode** (serves both the API and the built UI from Flask):
  ```bash
  python backend/app.py
  ```
  Open **`http://127.0.0.1:5000`** in your browser.

* **Development Mode (Two Terminals with Vite HMR):**
  * **Terminal 1 (Backend):**
    ```bash
    python backend/app.py
    ```
  * **Terminal 2 (Frontend):**
    ```bash
    cd frontend
    npm run dev
    ```
  Open **`http://localhost:5173`** in your browser (Vite proxies `/api` requests to `http://127.0.0.1:5000`).

### Docker (Alternative)

If you have Docker and Docker Compose installed, you can build and run the full stack in a single container without installing Python, Node.js, or FFmpeg locally:

```bash
docker compose up -d --build
```

Open **`http://localhost:5000`** in your browser. Database state (`./data`) and downloaded files (`./downloads`) are persisted on the host via volume mounts.

---

## Step 5 — Verify Setup

1. **Check the backend health endpoint** (while `backend/app.py` is running):
   ```bash
   curl http://127.0.0.1:5000/health
   ```
   Expected response: `{"service":"UniversalDownloader","status":"ok"}`.

2. **Run the offline unit tests** (install `pytest` if not already present):
   ```bash
   python -m pip install pytest
   python -m pytest -k "not e2e" -v
   ```

---

## Troubleshooting

* **`ffmpeg` or `ffprobe` not found in `PATH`:**
  * Restart your terminal after installing FFmpeg, or point directly to the binary using `FFMPEG_BIN`:
    * PowerShell: `$env:FFMPEG_BIN = "C:\path\to\ffmpeg.exe"`
    * macOS/Linux: `export FFMPEG_BIN=/usr/local/bin/ffmpeg`

* **Port `5000` already in use (common on macOS due to AirPlay Receiver):**
  * Disable **AirPlay Receiver** in macOS *System Settings → General → AirDrop & Handoff*, **or** run Flask on a different port with `FLASK_PORT`:
    * macOS/Linux:
      ```bash
      FLASK_PORT=5001 python backend/app.py
      ```
    * Windows PowerShell:
      ```powershell
      $env:FLASK_PORT = "5001"
      .\start.ps1 -Port 5001
      ```
    *(Note: In Vite dev mode, `frontend/vite.config.ts` proxies `/api` to `127.0.0.1:5000` by default; production single-server mode works on any `FLASK_PORT` without changes.)*

* **Windows PowerShell `ExecutionPolicy` error when running `.\start.ps1`:**
  * Double-click `start.bat` (which runs PowerShell with `-ExecutionPolicy Bypass`), or run:
    ```powershell
    powershell.exe -ExecutionPolicy Bypass -File .\start.ps1
    ```

* **Video download or extractor errors from `yt-dlp`:**
  * Sites change frequently; upgrade `yt-dlp` inside your active virtual environment:
    ```bash
    python -m pip install --upgrade yt-dlp
    ```
