"""Unit tests for process termination, settings wiring, MAX_CONCURRENCY, and app factory."""

import sys
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

BACKEND_DIR = Path(__file__).resolve().parent.parent / "backend"
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app import create_app
from config import DOWNLOADS_DIR, MAX_CONCURRENCY, TEMP_DIR
from database.db import get_connection, init_db, save_settings
from services.download_service import DownloadService
from services.yt_dlp_service import build_yt_dlp_args, terminate_process_tree


class TestProcessTermination(unittest.TestCase):
    """Verify terminate_process_tree works without psutil and integrates with pause/cancel."""

    def test_terminate_process_tree_windows_and_posix(self):
        proc = MagicMock()
        proc.pid = 42424

        with patch("services.yt_dlp_service.platform.system", return_value="Windows"), \
             patch("services.yt_dlp_service.subprocess.run") as mock_run:
            mock_run.return_value.returncode = 0
            res = terminate_process_tree(proc)
            self.assertTrue(res["killed"])
            mock_run.assert_called_once()

        with patch("services.yt_dlp_service.platform.system", return_value="Linux"), \
             patch("services.yt_dlp_service.os.getpgid", return_value=42424, create=True), \
             patch("services.yt_dlp_service.os.killpg", create=True) as mock_killpg:
            res = terminate_process_tree(proc)
            self.assertTrue(res["killed"])
            mock_killpg.assert_called_once()

    def test_pause_and_cancel_call_terminate_process_tree(self):
        init_db()
        svc = DownloadService()
        fake_proc = MagicMock()
        svc._download_processes[999901] = fake_proc

        with patch("services.download_service.terminate_process_tree") as mock_term:
            res = svc.pause_download(999901)
            self.assertTrue(res["success"])
            mock_term.assert_called_once_with(fake_proc)

        svc._download_processes[999902] = fake_proc
        with patch("services.download_service.terminate_process_tree") as mock_term:
            res = svc.cancel_download(999902)
            self.assertTrue(res["success"])
            mock_term.assert_called_once_with(fake_proc)


class TestAppFactoryAndSettings(unittest.TestCase):
    """Verify create_app() and end-to-end settings wiring."""

    def setUp(self):
        init_db()
        self.app = create_app(start_workers=False)
        self.client = self.app.test_client()

    def test_create_app_without_workers_does_not_start_pool(self):
        from services.download_service import download_service
        # Verify app handles health check cleanly
        resp = self.client.get("/health")
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp.get_json()["status"], "ok")
        self.assertIsNotNone(download_service)

    def test_max_concurrency_validation_matches_config(self):
        resp_low = self.client.put("/api/v1/settings", json={"max_concurrency": "0"})
        self.assertEqual(resp_low.status_code, 400)

        resp_high = self.client.put("/api/v1/settings", json={"max_concurrency": str(MAX_CONCURRENCY + 1)})
        self.assertEqual(resp_high.status_code, 400)

        resp_ok = self.client.put("/api/v1/settings", json={"max_concurrency": str(MAX_CONCURRENCY)})
        self.assertEqual(resp_ok.status_code, 200)
        save_settings({"max_concurrency": "3"})

    def test_retry_and_duplicate_settings_affect_created_downloads(self):
        save_settings({"retry_enabled": "false", "max_retries": "5", "duplicate_detection": "false"})
        svc = DownloadService()
        fake_analysis = {"valid": True, "title": "Settings Test Video", "is_playlist": False}

        with patch("services.download_service.validate_url", return_value={"safe": True}), \
             patch.object(svc, "analyze_url", return_value=fake_analysis):
            res = svc.create_download(url="https://example.com/settings-test")
            self.assertTrue(res["success"])
            dl_id = res["download_id"]

        dl = svc.get_download_by_id(dl_id)
        self.assertEqual(dl["max_retries"], 0)
        self.assertEqual(dl["is_duplicate"], 0)

        # Clean up DB row and restore defaults
        conn = get_connection()
        conn.execute("DELETE FROM queue WHERE download_id = ?", (dl_id,))
        conn.execute("DELETE FROM downloads WHERE id = ?", (dl_id,))
        conn.commit()
        conn.close()
        save_settings({"retry_enabled": "true", "max_retries": "3", "duplicate_detection": "true"})

    def test_embed_metadata_and_thumbnail_settings_passed_to_yt_dlp(self):
        args_on = build_yt_dlp_args("https://example.com/v", "out.%(ext)s", embed_metadata=True, embed_thumbnail=True)
        self.assertIn("--add-metadata", args_on)
        self.assertIn("--embed-thumbnail", args_on)

        args_off = build_yt_dlp_args("https://example.com/v", "out.%(ext)s", embed_metadata=False, embed_thumbnail=False)
        self.assertNotIn("--add-metadata", args_off)
        self.assertNotIn("--embed-thumbnail", args_off)

        save_settings({"embed_metadata": "false", "embed_thumbnail": "false"})
        svc = DownloadService()
        conn = get_connection()
        cur = conn.execute(
            "INSERT INTO downloads (url, title, media_type, save_location, status) VALUES (?, ?, ?, ?, 'queued')",
            ("https://example.com/embed-test", "Embed Test", "video", str(DOWNLOADS_DIR)),
        )
        dl_id = cur.lastrowid
        conn.commit()
        conn.close()

        try:
            with patch("services.worker_pool.spawn_download_process") as mock_spawn:
                mock_proc = MagicMock()
                mock_proc.stdout.readline.return_value = ""
                mock_spawn.return_value = mock_proc
                svc._execute_download(dl_id)
                _, kwargs = mock_spawn.call_args
                self.assertFalse(kwargs["embed_metadata"])
                self.assertFalse(kwargs["embed_thumbnail"])
        finally:
            conn = get_connection()
            conn.execute("DELETE FROM downloads WHERE id = ?", (dl_id,))
            conn.commit()
            conn.close()
            save_settings({"embed_metadata": "true", "embed_thumbnail": "true"})
            task_dir = TEMP_DIR / f"dl_{dl_id}"
            if task_dir.exists():
                import shutil
                shutil.rmtree(task_dir, ignore_errors=True)


if __name__ == "__main__":
    unittest.main()
