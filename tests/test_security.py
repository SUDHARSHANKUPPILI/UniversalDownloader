"""Unit tests for SSRF IP-range validation and schema migration."""

import socket
import sqlite3
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

BACKEND_DIR = Path(__file__).resolve().parent.parent / "backend"
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from database.db import _migrate_playlist_id_type
from utils.security import validate_url


class TestSSRFValidation(unittest.TestCase):
    """Verify private, loopback, link-local, and reserved IPs are rejected."""

    def test_rejects_private_ipv4_literals(self):
        for url in [
            "http://10.0.0.1/admin",
            "http://10.255.255.254:8080/secret",
            "http://172.16.0.1/internal",
            "http://172.31.255.254/internal",
            "http://192.168.0.1/",
            "http://192.168.1.1:5000/api",
        ]:
            res = validate_url(url)
            self.assertFalse(res["safe"], f"Expected rejection for {url}, got {res}")

    def test_rejects_loopback_and_unspecified_literals(self):
        for url in [
            "http://127.0.0.1/",
            "http://127.0.1.1:5000/health",
            "http://0.0.0.0/",
            "http://[::1]/",
            "http://[::1]:5000/api",
            "http://[::]/",
            "http://[::ffff:127.0.0.1]/",
        ]:
            res = validate_url(url)
            self.assertFalse(res["safe"], f"Expected rejection for {url}, got {res}")

    def test_rejects_link_local_and_unique_local_literals(self):
        for url in [
            "http://169.254.169.254/latest/meta-data/",
            "http://169.254.1.1/",
            "http://[fe80::1]/",
            "http://[fc00::1]/",
            "http://[fd12:3456::1]/",
        ]:
            res = validate_url(url)
            self.assertFalse(res["safe"], f"Expected rejection for {url}, got {res}")

    def test_rejects_cgnat_multicast_and_non_global_ranges(self):
        for url in [
            "http://100.64.0.1/",
            "http://100.127.255.254/",
            "http://224.0.0.1/",
            "http://239.255.255.250/",
            "http://[ff02::1]/",
            "http://192.0.2.1/",
            "http://[2001:db8::1]/",
        ]:
            res = validate_url(url)
            self.assertFalse(res["safe"], f"Expected non-global rejection for {url}, got {res}")

    def test_rejects_dns_resolved_private_ipv4_and_ipv6(self):
        cases = [
            ("http://internal.test/video", [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("127.0.0.1", 0))]),
            ("http://corp.test/video", [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("10.0.0.42", 0))]),
            ("http://nas.test/video", [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("192.168.1.50", 0))]),
            ("http://meta.test/video", [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("169.254.169.254", 0))]),
            ("http://v6loop.test/video", [(socket.AF_INET6, socket.SOCK_STREAM, 6, "", ("::1", 0, 0, 0))]),
            ("http://v6ll.test/video", [(socket.AF_INET6, socket.SOCK_STREAM, 6, "", ("fe80::1", 0, 0, 0))]),
            # Mixed public + private (DNS rebinding) must still be rejected
            (
                "http://rebind.test/video",
                [
                    (socket.AF_INET, socket.SOCK_STREAM, 6, "", ("93.184.216.34", 0)),
                    (socket.AF_INET, socket.SOCK_STREAM, 6, "", ("10.0.0.1", 0)),
                ],
            ),
        ]
        for url, fake_addrinfo in cases:
            with patch("utils.security.socket.getaddrinfo", return_value=fake_addrinfo):
                res = validate_url(url)
                self.assertFalse(res["safe"], f"Expected DNS rejection for {url}, got {res}")

    def test_allows_valid_public_urls(self):
        for url in [
            "https://8.8.8.8/watch",
            "https://[2001:4860:4860::8888]/watch",
        ]:
            res = validate_url(url)
            self.assertTrue(res["safe"], f"Expected public IP URL to pass: {url}, got {res}")

        public_dns = [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("93.184.216.34", 0))]
        with patch("utils.security.socket.getaddrinfo", return_value=public_dns):
            res = validate_url("https://example.com/watch?v=123")
            self.assertTrue(res["safe"], f"Expected public hostname URL to pass, got {res}")


class TestSchemaMigration(unittest.TestCase):
    """Verify downloads.playlist_id TEXT -> INTEGER migration."""

    def test_migrates_text_playlist_id_to_integer(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            db_file = Path(tmpdir) / "test_migrate.db"
            conn = sqlite3.connect(db_file)
            conn.row_factory = sqlite3.Row
            conn.executescript(
                """
                CREATE TABLE downloads (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    url TEXT NOT NULL,
                    title TEXT NOT NULL,
                    media_type TEXT NOT NULL,
                    quality TEXT,
                    format TEXT,
                    subtitle_languages TEXT,
                    save_location TEXT NOT NULL,
                    status TEXT NOT NULL DEFAULT 'queued',
                    progress REAL NOT NULL DEFAULT 0,
                    total_size INTEGER,
                    downloaded_size INTEGER,
                    speed REAL,
                    eta_seconds INTEGER,
                    thumbnail TEXT,
                    duration INTEGER,
                    uploader TEXT,
                    playlist_id TEXT,
                    playlist_position INTEGER,
                    playlist_total INTEGER,
                    output_path TEXT,
                    error_message TEXT,
                    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                    updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                    started_at TEXT,
                    completed_at TEXT,
                    retry_count INTEGER NOT NULL DEFAULT 0,
                    max_retries INTEGER NOT NULL DEFAULT 3,
                    source_hash TEXT,
                    file_hash TEXT,
                    metadata_json TEXT,
                    is_duplicate INTEGER NOT NULL DEFAULT 0
                );
                INSERT INTO downloads (url, title, media_type, save_location, playlist_id)
                VALUES ('https://example.com/1', 'Parent', 'playlist', '/downloads', NULL);
                INSERT INTO downloads (url, title, media_type, save_location, playlist_id)
                VALUES ('https://example.com/2', 'Child', 'video', '/downloads', '1');
                """
            )

            _migrate_playlist_id_type(conn)

            cols = conn.execute("PRAGMA table_info(downloads)").fetchall()
            playlist_col = next(c for c in cols if c["name"] == "playlist_id")
            self.assertEqual(playlist_col["type"].upper(), "INTEGER")

            rows = conn.execute("SELECT id, playlist_id FROM downloads ORDER BY id").fetchall()
            self.assertIsNone(rows[0]["playlist_id"])
            self.assertEqual(rows[1]["playlist_id"], 1)
            conn.close()


if __name__ == "__main__":
    unittest.main()
