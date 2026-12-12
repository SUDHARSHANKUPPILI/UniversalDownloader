"""Worker pool execution and yt-dlp progress parsing for UniversalDownloader."""

import os
import subprocess
import threading
import time
from typing import Callable, Dict, Optional

from config import DEFAULT_MAX_CONCURRENCY, MAX_CONCURRENCY, TEMP_DIR
from database.db import get_connection
from services.yt_dlp_service import parse_progress_line, spawn_download_process
from utils.files import cleanup_task_temp_dir
from utils.security import sanitize_filename


class WorkerPool:
    """Manages background worker threads, subprocess tracking, and progress updates."""

    def __init__(
        self,
        claim_next_task: Callable[[str], Optional[dict]],
        on_completed: Callable[[int], None],
        on_paused: Callable[[int], None],
        on_failed: Callable[[int, str], None],
    ):
        self._claim_next_task = claim_next_task
        self._on_completed = on_completed
        self._on_paused = on_paused
        self._on_failed = on_failed

        self.pause_flags: Dict[int, bool] = {}
        self.cancel_flags: Dict[int, bool] = {}
        self.download_processes: Dict[int, subprocess.Popen] = {}
        self.download_filepath: Dict[int, str] = {}
        self.last_error: Dict[int, str] = {}
        self.process_lock = threading.RLock()
        self.started = False
        self.thread: Optional[threading.Thread] = None
        self.worker_id = f"worker-{os.getpid()}"
        self.max_workers = DEFAULT_MAX_CONCURRENCY

    def load_max_workers(self) -> int:
        """Read max_concurrency setting from the database."""
        try:
            conn = get_connection()
            row = conn.execute("SELECT value FROM settings WHERE key = 'max_concurrency'").fetchone()
            conn.close()
            if row:
                return min(int(row["value"]), MAX_CONCURRENCY)
        except Exception:
            pass
        return DEFAULT_MAX_CONCURRENCY

    def start(self) -> None:
        """Start the background worker pool thread if not already running."""
        if self.started:
            return
        self.started = True
        self.max_workers = self.load_max_workers()
        self.thread = threading.Thread(
            target=self._worker_loop,
            args=(self.max_workers,),
            daemon=True,
        )
        self.thread.start()

    def _worker_loop(self, max_workers: int) -> None:
        """Main worker loop: claim and execute downloads."""
        active_workers: Dict[int, subprocess.Popen] = {}

        while True:
            try:
                max_workers = self.load_max_workers()
            except Exception:
                pass

            finished_ids = [
                dl_id for dl_id, proc in active_workers.items()
                if proc.poll() is not None
            ]

            for dl_id in finished_ids:
                proc = active_workers.pop(dl_id)
                if proc.returncode == 0 and not self.cancel_flags.get(dl_id):
                    self._on_completed(dl_id)
                elif not self.cancel_flags.get(dl_id):
                    if self.pause_flags.get(dl_id):
                        self.pause_flags.pop(dl_id, None)
                        self._on_paused(dl_id)
                    else:
                        err_detail = self.last_error.pop(dl_id, None)
                        msg = (
                            f"Failed (exit {proc.returncode}): {err_detail}"
                            if err_detail
                            else f"Process exited with code {proc.returncode}"
                        )
                        self._on_failed(dl_id, msg)
                else:
                    self.cancel_flags.pop(dl_id, None)
                    try:
                        cleanup_task_temp_dir(dl_id)
                    except Exception:
                        pass
                self.download_processes.pop(dl_id, None)
                self.pause_flags.pop(dl_id, None)
                self.cancel_flags.pop(dl_id, None)
                self.download_filepath.pop(dl_id, None)
                self.last_error.pop(dl_id, None)

            while len(active_workers) < max_workers:
                task = self._claim_next_task(self.worker_id)
                if task is None:
                    break
                download_id = task["download_id"]
                if self.cancel_flags.get(download_id):
                    continue
                try:
                    proc = self.execute_download(download_id)
                    if proc:
                        active_workers[download_id] = proc
                        with self.process_lock:
                            self.download_processes[download_id] = proc
                except Exception as e:
                    self._on_failed(download_id, str(e))

            time.sleep(0.5)

    def execute_download(self, download_id: int) -> Optional[subprocess.Popen]:
        """Execute a single download using yt-dlp as a subprocess."""
        conn = get_connection()
        download = conn.execute("SELECT * FROM downloads WHERE id = ?", (download_id,)).fetchone()
        conn.close()
        if not download:
            return None

        url = download["url"]
        title = download["title"]
        format_str = download["format"] or "bestvideo+bestaudio"
        quality = download["quality"] or "best"

        task_dir = TEMP_DIR / f"dl_{download_id}"
        task_dir.mkdir(parents=True, exist_ok=True)

        safe_title = sanitize_filename(title)
        outtmpl = str(task_dir / f"{safe_title}.%(ext)s")

        extract_audio = quality == "audio" or (
            "audio" in format_str.lower() and "video" not in format_str.lower()
        )

        conn = get_connection()
        rows = conn.execute(
            "SELECT key, value FROM settings WHERE key IN ('bandwidth_limit', 'embed_metadata', 'embed_thumbnail')"
        ).fetchall()
        conn.close()
        cfg = {r["key"]: r["value"] for r in rows}
        bw_val = cfg.get("bandwidth_limit")
        limit_rate = bw_val if bw_val not in ("0", "", None) else None
        embed_metadata = cfg.get("embed_metadata", "true").lower() == "true"
        embed_thumbnail = cfg.get("embed_thumbnail", "true").lower() == "true"

        proc = spawn_download_process(
            url=url,
            output_path=outtmpl,
            quality=quality,
            subtitles=None,
            format=format_str,
            extract_audio=extract_audio,
            limit_rate=limit_rate,
            embed_subtitles=False,
            skip_subtitles=True,
            embed_metadata=embed_metadata,
            embed_thumbnail=embed_thumbnail,
        )

        progress_thread = threading.Thread(
            target=self.read_progress,
            args=(proc, download_id),
            daemon=True,
        )
        progress_thread.start()

        return proc

    def read_progress(self, proc: subprocess.Popen, download_id: int) -> None:
        """Read stdout from yt-dlp and parse progress."""
        last_lines = []
        try:
            for line in iter(proc.stdout.readline, ""):
                if self.cancel_flags.get(download_id):
                    break
                s = line.strip()
                if s:
                    last_lines.append(s)
                    if len(last_lines) > 10:
                        last_lines.pop(0)
                progress = parse_progress_line(line)
                if progress and progress.get("status") == "downloading":
                    self.update_progress_db(download_id, progress)
                elif progress and progress.get("status") == "finished":
                    self.download_filepath[download_id] = progress.get("filepath")
        except Exception:
            pass
        if last_lines:
            self.last_error[download_id] = " | ".join(last_lines[-3:])
        try:
            proc.stdout.close()
        except Exception:
            pass

    def update_progress_db(self, download_id: int, progress: Dict) -> None:
        """Update download progress in the database."""
        try:
            downloaded = progress.get("downloaded_bytes", 0) or 0
            total = progress.get("total_bytes") or progress.get("total_bytes_estimate") or 0
            speed = progress.get("speed") or 0
            eta = progress.get("eta") or 0
            pct = (downloaded / total * 100) if total > 0 else 0

            conn = get_connection()
            conn.execute(
                """UPDATE downloads SET progress = ?, downloaded_size = ?, speed = ?, eta_seconds = ?, updated_at = CURRENT_TIMESTAMP
                WHERE id = ?""",
                (round(pct, 1), downloaded, speed, eta, download_id),
            )
            conn.commit()
            conn.close()
        except Exception:
            pass
