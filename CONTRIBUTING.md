# Contributing to UniversalDownloader

Thank you for your interest in contributing to UniversalDownloader!

## Getting Started

1. **Fork & Clone**
   ```powershell
   git clone https://github.com/<your-username>/UniversalDownloader.git
   cd UniversalDownloader
   ```

2. **Prerequisites**
   - Python 3.11+
   - Node.js 20+ and `npm`
   - `ffmpeg` and `ffprobe` on your `PATH`

3. **Backend Setup**
   ```powershell
   python -m pip install -r requirements.txt pytest
   ```

4. **Frontend Setup**
   ```powershell
   cd frontend
   npm install
   cd ..
   ```

## Running in Development Mode

On Windows PowerShell:
```powershell
.\start.ps1 -Dev
```
Or manually in two terminals:
- Backend: `python backend/app.py` (`http://127.0.0.1:5000`)
- Frontend: `cd frontend; npm run dev` (`http://localhost:5173`)

> **Note:** Always invoke `yt-dlp` via `[sys.executable, "-m", "yt_dlp", ...]` rather than calling `yt-dlp.exe` directly so Windows AppLocker policies are respected.

## Checks Before Opening a Pull Request

Run all offline backend tests and frontend lint/build checks from the repository root:

```powershell
# Backend unit tests
python -m pytest -k "not e2e" -v

# Frontend lint & production build
cd frontend
npm run lint
npm run build
```

All checks must pass with **0 errors** and **0 warnings** before submitting a pull request.
