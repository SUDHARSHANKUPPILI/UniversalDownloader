"""Core download service coordinator for UniversalDownloader.

Coordinates URL analysis, download creation, queue management, worker pool
execution, post-download file organization, and subtitle processing.
"""

import hashlib
import json
import re
import shutil
import subprocess
from pathlib import Path
from typing import Dict, List, Optional

from config import DEFAULT_SETTINGS, DOWNLOADS_DIR, TEMP_DIR
from database.db import get_connection, transaction
from services.queue_manager import QueueManager
from services.subtitle_service import (
    COMMON_REGIONAL_SUBTITLE_VARIANTS,
    ISO_639_MAP,
    SubtitleService,
    normalize_subtitle_language_tag,
)
from services.worker_pool import WorkerPool
from services.yt_dlp_service import (
    ENGLISH_SUBTITLE_PATTERNS,
    analyze_url as yt_dlp_analyze_url,
    terminate_process_tree,
)
from utils.files import cleanup_task_temp_dir, compute_file_hash, get_file_type, organize_file
from utils.security import validate_save_path, validate_url
from utils.template import render_filename, resolve_unique_filename


def analyze_url_impl(url: str) -> dict:
    """Analyze a URL using the yt-dlp service."""
    return yt_dlp_analyze_url(url)


class DownloadService:
    """Coordinator facade for download lifecycle, queue, worker pool, and subtitles."""

    COMMON_REGIONAL_SUBTITLE_VARIANTS = COMMON_REGIONAL_SUBTITLE_VARIANTS

    def __init__(self):
        self.queue_manager = QueueManager()
        self.subtitle_service = SubtitleService()
        self.worker_pool = WorkerPool(
            claim_next_task=self.claim_next_task,
            on_completed=self._mark_completed,
            on_paused=self._mark_paused,
            on_failed=self._mark_failed,
        )

    # Expose worker pool runtime state for backwards compatibility
    @property
    def _pause_flags(self) -> Dict[int, bool]:
        return self.worker_pool.pause_flags

    @property
    def _cancel_flags(self) -> Dict[int, bool]:
        return self.worker_pool.cancel_flags

    @property
    def _download_processes(self) -> Dict[int, subprocess.Popen]:
        return self.worker_pool.download_processes

    @property
    def _download_filepath(self) -> Dict[int, str]:
        return self.worker_pool.download_filepath

    @property
    def _last_error(self) -> Dict[int, str]:
        return self.worker_pool.last_error

    @property
    def _process_lock(self):
        return self.worker_pool.process_lock

    @property
    def _worker_pool_started(self) -> bool:
        return self.worker_pool.started

    @_worker_pool_started.setter
    def _worker_pool_started(self, value: bool) -> None:
        self.worker_pool.started = value

    def _load_max_workers(self) -> int:
        return self.worker_pool.load_max_workers()

    # ---- URL Analysis & Download Creation ----

    def analyze_url(self, url: str) -> dict:
        """Analyze a URL and return metadata."""
        validation = validate_url(url)
        if not validation["safe"]:
            try:
                conn = get_connection()
                reason = validation.get("reason", "URL validation failed")
                severity = "critical" if any(k in reason.lower() for k in ["blocked", "private", "loopback"]) else "warning"
                conn.execute(
                    "INSERT INTO security_events (event_type, severity, description, url) VALUES (?, ?, ?, ?)",
                    ("ssrf_blocked", severity, reason, url),
                )
                conn.commit()
                conn.close()
            except Exception:
                pass
            return {"valid": False, "error": validation["reason"]}

        return analyze_url_impl(url)

    def create_download(
        self,
        url: str,
        quality: str = "best",
        format_str: str = "bestvideo+bestaudio",
        subtitle_languages: List[str] | str | None = None,
        save_location: str | None = None,
        filename_template: Optional[str] = None,
    ) -> dict:
        """Create a new download and add it to the queue."""
        validation = validate_url(url)
        if not validation["safe"]:
            try:
                conn = get_connection()
                reason = validation.get("reason", "URL validation failed")
                severity = "critical" if any(k in reason.lower() for k in ["blocked", "private", "loopback"]) else "warning"
                conn.execute(
                    "INSERT INTO security_events (event_type, severity, description, url) VALUES (?, ?, ?, ?)",
                    ("invalid_url", severity, reason, url),
                )
                conn.commit()
                conn.close()
            except Exception:
                pass
            return {"success": False, "error": validation["reason"]}

        analysis = self.analyze_url(url)
        if not analysis.get("valid"):
            return {"success": False, "error": analysis.get("error", "Analysis failed")}

        title = analysis.get("title", "Unknown")
        is_playlist = analysis.get("is_playlist", False)
        is_audio_only = quality == "audio" or ("audio" in format_str.lower() and "video" not in format_str.lower())
        media_type = "playlist" if is_playlist else ("audio" if is_audio_only else "video")

        conn = get_connection()
        setting_rows = conn.execute("SELECT key, value FROM settings").fetchall()
        conn.close()
        settings = dict(DEFAULT_SETTINGS)
        for row in setting_rows:
            settings[row["key"]] = row["value"]

        if save_location is None:
            candidate_save = settings.get("save_location") or str(DOWNLOADS_DIR)
            if validate_save_path(candidate_save)["safe"]:
                save_location = candidate_save
            else:
                save_location = str(DOWNLOADS_DIR)
        path_validation = validate_save_path(save_location)
        if not path_validation["safe"]:
            try:
                conn = get_connection()
                conn.execute(
                    "INSERT INTO security_events (event_type, severity, description) VALUES (?, ?, ?)",
                    ("unsafe_path", "critical", f"Blocked unsafe save location: {save_location}"),
                )
                conn.commit()
                conn.close()
            except Exception:
                pass
            return {"success": False, "error": path_validation["reason"]}

        source_hash = hashlib.md5(url.encode()).hexdigest()

        if subtitle_languages is None:
            sub_langs_db = None
        elif isinstance(subtitle_languages, str):
            sub_langs_db = subtitle_languages.strip()
        elif isinstance(subtitle_languages, list):
            sub_langs_db = ",".join(subtitle_languages) if subtitle_languages else ""
        else:
            sub_langs_db = None

        duplicate_detection_enabled = str(settings.get("duplicate_detection", "true")).lower() == "true"
        retry_enabled = str(settings.get("retry_enabled", "true")).lower() == "true"
        try:
            configured_retries = max(0, int(settings.get("max_retries", "3")))
        except (TypeError, ValueError):
            configured_retries = 3
        max_retries_val = configured_retries if retry_enabled else 0

        with transaction() as conn:
            is_duplicate = False
            if duplicate_detection_enabled:
                existing = conn.execute(
                    "SELECT id FROM downloads WHERE source_hash = ? AND status = 'completed'",
                    (source_hash,),
                ).fetchone()
                is_duplicate = existing is not None

            cursor = conn.execute(
                """
                INSERT INTO downloads
                (url, title, media_type, quality, format, subtitle_languages, save_location,
                 status, max_retries, source_hash, is_duplicate, created_at, updated_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, 'queued', ?, ?, ?, CURRENT_TIMESTAMP, CURRENT_TIMESTAMP)
                """,
                (
                    url, title, media_type, quality, format_str,
                    sub_langs_db, save_location, max_retries_val, source_hash, int(is_duplicate),
                ),
            )
            download_id = cursor.lastrowid

            conn.execute(
                "INSERT INTO queue (download_id, position, status) VALUES (?, (SELECT COALESCE(MAX(position), 0) + 1 FROM queue), 'queued')",
                (download_id,),
            )

            if is_duplicate:
                conn.execute(
                    "INSERT INTO security_events (event_type, severity, description) VALUES ('duplicate_detected', 'info', ?)",
                    (f"Duplicate detected for URL: {url}",),
                )

        if filename_template:
            analysis["filename_template"] = filename_template

        self._update_download_metadata(download_id, analysis)

        return {
            "success": True,
            "download_id": download_id,
            "title": title,
            "is_playlist": is_playlist,
            "is_duplicate": is_duplicate,
            "media_type": media_type,
        }

    # ---- Queue Management ----

    def get_queue(self) -> List[dict]:
        return self.queue_manager.get_queue()

    def claim_next_task(self, worker_id: str) -> Optional[dict]:
        return self.queue_manager.claim_next_task(worker_id)

    def reorder_queue(self, download_ids: List[int]) -> dict:
        return self.queue_manager.reorder_queue(download_ids)

    # ---- Download Control ----

    def pause_download(self, download_id: int) -> dict:
        """Pause an active download."""
        with self._process_lock:
            self._pause_flags[download_id] = True
            self._cancel_flags.pop(download_id, None)
            self.queue_manager.mark_paused_db(download_id)
            proc = self._download_processes.pop(download_id, None)

        if proc:
            terminate_process_tree(proc)

        return {"success": True}

    def resume_download(self, download_id: int) -> dict:
        """Resume a paused download."""
        with self._process_lock:
            self.queue_manager.mark_resumed_db(download_id)
            self._pause_flags.pop(download_id, None)
            self._cancel_flags.pop(download_id, None)
            return {"success": True}

    def cancel_download(self, download_id: int) -> dict:
        """Cancel an active or queued download."""
        with self._process_lock:
            self._cancel_flags[download_id] = True
            self._pause_flags.pop(download_id, None)
            self.queue_manager.mark_cancelled_db(download_id)
            proc = self._download_processes.pop(download_id, None)

        if proc:
            terminate_process_tree(proc)

        try:
            cleanup_task_temp_dir(download_id)
        except Exception:
            pass

        return {"success": True}

    def retry_download(self, download_id: int) -> dict:
        with self._process_lock:
            return self.queue_manager.retry_download(download_id)

    def remove_download(self, download_id: int) -> dict:
        with self._process_lock:
            return self.queue_manager.remove_download(download_id)

    def get_download_by_id(self, download_id: int) -> Optional[dict]:
        return self.queue_manager.get_download_by_id(download_id)

    # ---- Statistics & History ----

    def get_statistics(self) -> dict:
        return self.queue_manager.get_statistics()

    def get_history(self, limit: int = 50, offset: int = 0, status_filter: str | None = None) -> List[dict]:
        return self.queue_manager.get_history(limit=limit, offset=offset, status_filter=status_filter)

    def get_files(self) -> List[dict]:
        return self.queue_manager.get_files()

    # ---- Worker Pool ----

    def start_worker_pool(self):
        self.worker_pool.start()

    def _execute_download(self, download_id: int) -> Optional[subprocess.Popen]:
        return self.worker_pool.execute_download(download_id)

    def _read_progress(self, proc: subprocess.Popen, download_id: int):
        self.worker_pool.read_progress(proc, download_id)

    def _update_progress_db(self, download_id: int, progress: Dict):
        self.worker_pool.update_progress_db(download_id, progress)

    # ---- Subtitle Delegation ----

    def _expand_subtitle_languages(self, subtitle_list: List[str]) -> List[str]:
        return self.subtitle_service.expand_subtitle_languages(subtitle_list)

    def _select_preferred_subtitle(self, candidate_files: List[Path], requested_langs: List[str]) -> Path:
        return self.subtitle_service.select_preferred_subtitle(candidate_files, requested_langs)

    def _derive_subtitle_language(self, subtitle_path: Path, subtitle_list: List[str]) -> str:
        return self.subtitle_service.derive_subtitle_language(subtitle_path, subtitle_list)

    def _download_subtitles(self, download_id: int, url: str, task_dir: Path, subtitle_list: List[str]) -> Optional[Path]:
        return self.subtitle_service.download_subtitles(
            download_id, url, task_dir, subtitle_list, last_error=self._last_error
        )

    def _embed_subtitle(self, download_id: int, video_file: Path, subtitle_path: Path, final_save_dir: Path, language: str = "en"):
        self.subtitle_service.embed_subtitle(
            download_id, video_file, subtitle_path, final_save_dir, language=language, last_error=self._last_error
        )

    # ---- Post-Download Completion & State Transitions ----

    def _mark_completed(self, download_id: int):
        """Mark download as completed and handle post-download file moves and subtitles."""
        conn = get_connection()
        setting_rows = conn.execute(
            "SELECT key, value FROM settings WHERE key IN ('auto_embed_subtitles', 'auto_organize', 'duplicate_detection')"
        ).fetchall()
        conn.close()
        snap = {r["key"]: r["value"] for r in setting_rows}
        auto_embed_subtitles: bool = snap.get("auto_embed_subtitles", "true").lower() == "true"
        auto_organize: bool = snap.get("auto_organize", "false").lower() == "true"
        duplicate_detection: bool = snap.get("duplicate_detection", "true").lower() == "true"

        download = self.get_download_by_id(download_id)
        if not download:
            conn = get_connection()
            conn.execute(
                "UPDATE downloads SET status = 'completed', completed_at = CURRENT_TIMESTAMP, updated_at = CURRENT_TIMESTAMP WHERE id = ?",
                (download_id,),
            )
            conn.execute("UPDATE queue SET status = 'completed' WHERE download_id = ?", (download_id,))
            conn.commit()
            conn.close()
            return

        task_dir = TEMP_DIR / f"dl_{download_id}"
        final_save_dir = Path(download["save_location"])
        final_save_dir.mkdir(parents=True, exist_ok=True)

        _SUBTITLE_EXTS = {
            ".vtt", ".srt", ".ass", ".ssa", ".sub", ".sbv", ".lrc", ".ttml",
        }
        _NON_MEDIA_EXTS = {
            ".jpg", ".jpeg", ".webp", ".png", ".gif",
            ".nfo", ".txt", ".json", ".xml",
        } | _SUBTITLE_EXTS

        captured_path = self._download_filepath.pop(download_id, None)
        if captured_path and Path(captured_path).exists():
            media_files = [Path(captured_path)]
        elif task_dir.exists():
            media_files = [
                f for f in task_dir.iterdir()
                if f.is_file() and f.suffix.lower() not in _NON_MEDIA_EXTS
            ]
        else:
            media_files = []

        video_extensions = {".mp4", ".mkv", ".webm", ".avi", ".mov"}
        final_video_file: Optional[Path] = None

        conn = get_connection()
        tpl_row = conn.execute("SELECT value FROM settings WHERE key = 'filename_template'").fetchone()
        default_tpl = tpl_row["value"] if tpl_row and tpl_row["value"] else "{title}.{ext}"

        custom_tpl = None
        if download.get("metadata_json"):
            try:
                parsed_meta = json.loads(download["metadata_json"])
                custom_tpl = parsed_meta.get("filename_template")
            except Exception:
                pass
        active_template = custom_tpl or default_tpl

        for f in media_files:
            file_hash = compute_file_hash(str(f))
            file_size = f.stat().st_size
            media_type = get_file_type(str(f))

            if active_template == "{title}.{ext}":
                target_filename = f.name
            else:
                meta = {}
                if download.get("metadata_json"):
                    try:
                        meta = json.loads(download["metadata_json"])
                    except Exception:
                        pass
                meta["title"] = download.get("title") or meta.get("title") or f.stem
                meta["uploader"] = download.get("uploader") or meta.get("uploader") or ""
                meta["ext"] = f.suffix.lstrip(".")
                if not meta.get("id") and download.get("url"):
                    m = re.search(r'(?:v=|youtu\.be/|shorts/)([a-zA-Z0-9_-]{6,15})', download["url"])
                    if m:
                        meta["id"] = m.group(1)
                target_filename = render_filename(active_template, meta, default_ext=f.suffix)

            dest_path = resolve_unique_filename(final_save_dir, target_filename)
            try:
                shutil.move(str(f), str(dest_path))
                file_record_path = str(dest_path)
                moved_to = dest_path
            except Exception:
                file_record_path = str(f)
                moved_to = f

            if auto_organize and moved_to.exists():
                org = organize_file(str(moved_to))
                if org.get("success") and org.get("destination"):
                    moved_to = Path(org["destination"])
                    dest_path = moved_to
                    file_record_path = str(moved_to)

            if final_video_file is None and moved_to.suffix.lower() in video_extensions and moved_to.exists():
                final_video_file = moved_to

            conn.execute(
                """INSERT OR REPLACE INTO files (download_id, path, filename, size, media_type, file_hash)
                VALUES (?, ?, ?, ?, ?, ?)""",
                (download_id, file_record_path, dest_path.name, file_size, media_type, file_hash),
            )
            conn.execute(
                "UPDATE downloads SET output_path = ?, total_size = ?, downloaded_size = ?, progress = 100, file_hash = ?, updated_at = CURRENT_TIMESTAMP WHERE id = ?",
                (file_record_path, file_size, file_size, file_hash, download_id),
            )

            if duplicate_detection and download["is_duplicate"] and file_hash:
                existing = conn.execute(
                    "SELECT id FROM files WHERE file_hash = ? AND download_id != ?",
                    (file_hash, download_id),
                ).fetchone()
                if existing:
                    conn.execute(
                        "INSERT INTO security_events (event_type, severity, description) VALUES ('duplicate_detected', 'info', ?)",
                        (f"Duplicate file detected: {f.name}",),
                    )
            conn.commit()
        conn.close()

        extract_audio = (
            download["quality"] == "audio"
            or (
                "audio" in (download["format"] or "").lower()
                and "video" not in (download["format"] or "").lower()
            )
        )

        if not extract_audio and task_dir.exists():
            subtitle_langs = download["subtitle_languages"]
            subtitle_list = None

            if subtitle_langs and isinstance(subtitle_langs, str) and subtitle_langs.strip():
                subtitle_list = [lang.strip() for lang in subtitle_langs.split(",") if lang.strip()]
            elif subtitle_langs is None:
                subtitle_list = list(ENGLISH_SUBTITLE_PATTERNS)

            if subtitle_list:
                subtitle_path = self._download_subtitles(
                    download_id, download["url"], task_dir, subtitle_list
                )

                if subtitle_path and subtitle_path.exists():
                    subtitle_language = self._derive_subtitle_language(subtitle_path, subtitle_list)

                    if auto_embed_subtitles:
                        conn = get_connection()
                        conn.execute(
                            """INSERT OR REPLACE INTO subtitles
                            (download_id, language, format, path, embedded, created_at)
                            VALUES (?, ?, ?, ?, 0, CURRENT_TIMESTAMP)""",
                            (download_id, subtitle_language, "vtt", str(subtitle_path)),
                        )
                        conn.commit()
                        conn.close()

                        if final_video_file and final_video_file.exists():
                            self._embed_subtitle(
                                download_id, final_video_file, subtitle_path, final_save_dir, subtitle_language
                            )
                        else:
                            self._last_error[download_id] = "No video file found for subtitle embedding"
                    else:
                        sub_ext = subtitle_path.suffix if subtitle_path.suffix else ".vtt"
                        if final_video_file and final_video_file.exists():
                            sub_name = f"{final_video_file.stem}.{subtitle_language}{sub_ext}"
                        else:
                            sub_name = f"{subtitle_path.stem}{sub_ext}"
                        dest_sub = resolve_unique_filename(final_save_dir, sub_name)
                        try:
                            shutil.move(str(subtitle_path), str(dest_sub))
                            final_sub_record = str(dest_sub)
                        except Exception:
                            final_sub_record = str(subtitle_path)

                        conn = get_connection()
                        conn.execute(
                            """INSERT OR REPLACE INTO subtitles
                            (download_id, language, format, path, embedded, created_at)
                            VALUES (?, ?, ?, ?, 0, CURRENT_TIMESTAMP)""",
                            (download_id, subtitle_language, "vtt", final_sub_record),
                        )
                        conn.commit()
                        conn.close()
                elif subtitle_path is None:
                    error_msg = self._last_error.get(download_id, "Unknown subtitle error")
                    self._last_error[download_id] = f"Subtitle download warning: {error_msg}"

        conn = get_connection()
        conn.execute(
            "UPDATE downloads SET status = 'completed', completed_at = CURRENT_TIMESTAMP, updated_at = CURRENT_TIMESTAMP WHERE id = ?",
            (download_id,),
        )
        conn.execute("UPDATE queue SET status = 'completed' WHERE download_id = ?", (download_id,))
        conn.commit()
        conn.close()

        try:
            conn = get_connection()
            ref_files = conn.execute(
                "SELECT path FROM files WHERE download_id = ?", (download_id,)
            ).fetchall()
            ref_subs = conn.execute(
                "SELECT path FROM subtitles WHERE download_id = ? AND (embedded = 0 OR embedded IS NULL)",
                (download_id,),
            ).fetchall()
            conn.close()
            protected = {r["path"] for r in ref_files if r["path"]} | {r["path"] for r in ref_subs if r["path"]}
            cleanup_task_temp_dir(download_id, protected_paths=protected)
        except Exception:
            pass

    def _mark_failed(self, download_id: int, error: str):
        self.queue_manager.mark_failed(download_id, error)

    def _mark_paused(self, download_id: int):
        self.queue_manager.mark_paused(download_id)

    def _update_download_metadata(self, download_id: int, analysis: dict):
        """Update download record with analysis data."""
        conn = get_connection()
        conn.execute(
            """UPDATE downloads SET title = ?, thumbnail = ?, duration = ?, uploader = ?,
            metadata_json = ? WHERE id = ?""",
            (
                analysis.get("title"),
                analysis.get("thumbnail"),
                analysis.get("duration"),
                analysis.get("uploader"),
                json.dumps({k: v for k, v in analysis.items() if k not in ("formats",)}),
                download_id,
            ),
        )
        conn.commit()
        conn.close()

    def recover_interrupted(self):
        self.queue_manager.recover_interrupted()


# Global download service instance
download_service = DownloadService()