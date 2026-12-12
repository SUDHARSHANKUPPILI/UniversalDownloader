"""Database connection and persistence layer for UniversalDownloader."""
import sqlite3
import threading
import json
from pathlib import Path
from contextlib import contextmanager

from config import DB_PATH, DEFAULT_SETTINGS

_DB_LOCK = threading.RLock()
_connections_local = threading.local()


def get_connection():
    """Create a new SQLite connection with foreign keys enabled."""
    conn = sqlite3.connect(DB_PATH, timeout=30, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    conn.execute("PRAGMA journal_mode = WAL")
    return conn


def get_db():
    """Return a connection for the current thread context.

    Uses thread-local storage so Flask requests and background workers
    each get their own connection safely.
    """
    if not hasattr(_connections_local, "conn") or _connections_local.conn is None:
        _connections_local.conn = get_connection()
    return _connections_local.conn


def close_db():
    """Close the thread-local connection."""
    conn = getattr(_connections_local, "conn", None)
    if conn is not None:
        try:
            conn.close()
        except Exception:
            pass
        _connections_local.conn = None


def _migrate_playlist_id_type(conn):
    """Migrate downloads.playlist_id from TEXT to INTEGER on existing databases."""
    cols = conn.execute("PRAGMA table_info(downloads)").fetchall()
    playlist_col = next((c for c in cols if c["name"] == "playlist_id"), None)
    if playlist_col is None or (playlist_col["type"] or "").upper() == "INTEGER":
        return

    conn.execute("PRAGMA foreign_keys = OFF")
    try:
        conn.executescript(
            """
            CREATE TABLE downloads_new (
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
                playlist_id INTEGER,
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
                is_duplicate INTEGER NOT NULL DEFAULT 0,
                FOREIGN KEY (playlist_id) REFERENCES downloads(id)
            );
            INSERT INTO downloads_new (
                id, url, title, media_type, quality, format, subtitle_languages,
                save_location, status, progress, total_size, downloaded_size,
                speed, eta_seconds, thumbnail, duration, uploader, playlist_id,
                playlist_position, playlist_total, output_path, error_message,
                created_at, updated_at, started_at, completed_at, retry_count,
                max_retries, source_hash, file_hash, metadata_json, is_duplicate
            )
            SELECT
                id, url, title, media_type, quality, format, subtitle_languages,
                save_location, status, progress, total_size, downloaded_size,
                speed, eta_seconds, thumbnail, duration, uploader,
                CASE
                    WHEN typeof(playlist_id) = 'integer' THEN playlist_id
                    WHEN playlist_id GLOB '[0-9]*' AND length(playlist_id) > 0 THEN CAST(playlist_id AS INTEGER)
                    ELSE NULL
                END,
                playlist_position, playlist_total, output_path, error_message,
                created_at, updated_at, started_at, completed_at, retry_count,
                max_retries, source_hash, file_hash, metadata_json, is_duplicate
            FROM downloads;
            DROP TABLE downloads;
            ALTER TABLE downloads_new RENAME TO downloads;
            CREATE INDEX IF NOT EXISTS idx_downloads_status ON downloads(status);
            CREATE INDEX IF NOT EXISTS idx_downloads_created_at ON downloads(created_at);
            CREATE INDEX IF NOT EXISTS idx_downloads_playlist_id ON downloads(playlist_id);
            CREATE INDEX IF NOT EXISTS idx_downloads_source_hash ON downloads(source_hash);
            """
        )
    finally:
        conn.execute("PRAGMA foreign_keys = ON")


def init_db():
    """Initialize the database schema and seed default settings."""
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    with _DB_LOCK:
        conn = get_connection()
        try:
            schema_path = Path(__file__).with_name("schema.sql")
            schema = schema_path.read_text(encoding="utf-8")
            conn.executescript(schema)
            _migrate_playlist_id_type(conn)
            for key, value in DEFAULT_SETTINGS.items():
                conn.execute(
                    "INSERT OR IGNORE INTO settings (key, value) VALUES (?, ?)",
                    (key, value),
                )
            conn.commit()
        finally:
            conn.close()


@contextmanager
def transaction():
    """Context manager for a transaction using the thread-local connection."""
    conn = get_db()
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise


def row_to_dict(row):
    """Convert a sqlite3.Row to a plain dict."""
    if row is None:
        return None
    return dict(row)


def rows_to_dict(rows):
    """Convert a list of sqlite3.Row to a list of plain dicts."""
    return [row_to_dict(row) for row in rows]


def save_settings(settings):
    """Persist settings key/value pairs."""
    with transaction() as conn:
        for key, value in settings.items():
            if key not in DEFAULT_SETTINGS:
                continue
            if isinstance(value, bool):
                value = "true" if value else "false"
            elif isinstance(value, (dict, list)):
                value = json.dumps(value)
            conn.execute(
                """
                INSERT INTO settings (key, value, updated_at)
                VALUES (?, ?, CURRENT_TIMESTAMP)
                ON CONFLICT(key) DO UPDATE SET
                    value = excluded.value,
                    updated_at = CURRENT_TIMESTAMP
                """,
                (key, str(value)),
            )


def get_all_settings():
    """Load all settings as a dict."""
    conn = get_db()
    rows = conn.execute("SELECT key, value FROM settings").fetchall()
    settings = dict(DEFAULT_SETTINGS)
    for row in rows:
        if row["key"] in DEFAULT_SETTINGS:
            settings[row["key"]] = row["value"]
    return settings


def get_setting(key, default=None):
    """Get a single setting value."""
    settings = get_all_settings()
    return settings.get(key, default)
