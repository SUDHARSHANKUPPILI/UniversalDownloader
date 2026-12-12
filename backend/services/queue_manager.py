"""Queue claiming, state transitions, and query operations for UniversalDownloader."""

import threading
from typing import List, Optional

from database.db import get_connection, row_to_dict, rows_to_dict
from utils.files import cleanup_task_temp_dir, list_task_temp_dirs

_claim_lock = threading.RLock()


class QueueManager:
    """Manages queue persistence, atomic task claiming, and download state queries."""

    def get_queue(self) -> List[dict]:
        """Get all queue items ordered by position."""
        conn = get_connection()
        rows = conn.execute(
            """
            SELECT q.*, d.title, d.status as download_status, d.progress, d.media_type,
                   d.quality, d.format, d.speed, d.eta_seconds, d.total_size, d.downloaded_size
            FROM queue q
            JOIN downloads d ON q.download_id = d.id
            ORDER BY q.position ASC
            """
        ).fetchall()
        conn.close()
        return rows_to_dict(rows)

    def claim_next_task(self, worker_id: str) -> Optional[dict]:
        """Atomically claim the next queued task. Returns None if no tasks available."""
        with _claim_lock:
            conn = get_connection()
            try:
                task = conn.execute(
                    """
                    SELECT * FROM queue
                    WHERE status = 'queued' AND claimed_by IS NULL
                    ORDER BY position ASC
                    LIMIT 1
                    """
                ).fetchone()
                if task is None:
                    return None

                cursor = conn.execute(
                    """
                    UPDATE queue SET claimed_by = ?, claimed_at = CURRENT_TIMESTAMP, status = 'downloading'
                    WHERE id = ? AND claimed_by IS NULL
                    """,
                    (worker_id, task["id"]),
                )
                if cursor.rowcount == 0:
                    return None

                conn.execute(
                    "UPDATE downloads SET status = 'downloading', started_at = CURRENT_TIMESTAMP, updated_at = CURRENT_TIMESTAMP WHERE id = ? AND status IN ('queued', 'paused')",
                    (task["download_id"],),
                )
                conn.commit()
                return row_to_dict(task)
            finally:
                conn.close()

    def reorder_queue(self, download_ids: List[int]) -> dict:
        """Update queue positions to match the given order of download IDs."""
        with _claim_lock:
            conn = get_connection()
            try:
                for pos, dl_id in enumerate(download_ids, start=1):
                    conn.execute(
                        "UPDATE queue SET position = ?, updated_at = CURRENT_TIMESTAMP WHERE download_id = ?",
                        (pos, dl_id),
                    )
                conn.commit()
            finally:
                conn.close()
        return {"success": True}

    def mark_paused_db(self, download_id: int) -> None:
        """Persist paused state in downloads and queue tables."""
        conn = get_connection()
        conn.execute(
            "UPDATE downloads SET status = 'paused', updated_at = CURRENT_TIMESTAMP WHERE id = ? AND status IN ('downloading', 'queued')",
            (download_id,),
        )
        conn.execute(
            "UPDATE queue SET claimed_by = NULL, status = 'paused' WHERE download_id = ?",
            (download_id,),
        )
        conn.commit()
        conn.close()

    def mark_resumed_db(self, download_id: int) -> None:
        """Persist resumed (queued) state in downloads and queue tables."""
        conn = get_connection()
        conn.execute(
            "UPDATE downloads SET status = 'queued', updated_at = CURRENT_TIMESTAMP WHERE id = ? AND status = 'paused'",
            (download_id,),
        )
        conn.execute(
            "UPDATE queue SET claimed_by = NULL, status = 'queued' WHERE download_id = ?",
            (download_id,),
        )
        conn.commit()
        conn.close()

    def mark_cancelled_db(self, download_id: int) -> None:
        """Persist cancelled state in downloads and queue tables."""
        conn = get_connection()
        conn.execute(
            "UPDATE downloads SET status = 'cancelled', updated_at = CURRENT_TIMESTAMP WHERE id = ? AND status IN ('downloading', 'queued', 'paused')",
            (download_id,),
        )
        conn.execute(
            "UPDATE queue SET status = 'cancelled', claimed_by = NULL WHERE download_id = ?",
            (download_id,),
        )
        conn.commit()
        conn.close()

    def retry_download(self, download_id: int) -> dict:
        """Re-queue a failed download if retry count permits."""
        conn = get_connection()
        current = conn.execute(
            "SELECT retry_count, max_retries FROM downloads WHERE id = ?",
            (download_id,),
        ).fetchone()
        if not current:
            conn.close()
            return {"success": False, "error": "Download not found"}
        if current["retry_count"] >= current["max_retries"]:
            conn.close()
            return {"success": False, "error": "Max retries exceeded"}

        conn.execute(
            "UPDATE downloads SET status = 'queued', retry_count = retry_count + 1, error_message = NULL, updated_at = CURRENT_TIMESTAMP WHERE id = ? AND status = 'failed'",
            (download_id,),
        )
        conn.execute(
            "UPDATE queue SET status = 'queued', claimed_by = NULL WHERE download_id = ?",
            (download_id,),
        )
        conn.commit()
        conn.close()
        return {"success": True}

    def remove_download(self, download_id: int) -> dict:
        """Remove a download (queued, completed, failed, or cancelled)."""
        conn = get_connection()
        row = conn.execute("SELECT status FROM downloads WHERE id = ?", (download_id,)).fetchone()
        if not row:
            conn.close()
            return {"success": False, "error": "Download not found"}

        status = row["status"]
        if status not in ("queued", "completed", "failed", "cancelled"):
            conn.close()
            return {"success": False, "error": f"Cannot remove active download with status '{status}'"}

        conn.execute("DELETE FROM queue WHERE download_id = ?", (download_id,))
        cursor = conn.execute(
            "DELETE FROM downloads WHERE id = ? AND status IN ('queued', 'completed', 'failed', 'cancelled')",
            (download_id,),
        )
        conn.commit()
        count = cursor.rowcount
        conn.close()
        if count > 0:
            try:
                cleanup_task_temp_dir(download_id)
            except Exception:
                pass
        return {"success": count > 0}

    def get_download_by_id(self, download_id: int) -> Optional[dict]:
        """Get a single download by ID."""
        conn = get_connection()
        row = conn.execute("SELECT * FROM downloads WHERE id = ?", (download_id,)).fetchone()
        conn.close()
        return row_to_dict(row) if row else None

    def get_statistics(self) -> dict:
        """Get download statistics."""
        conn = get_connection()
        total = conn.execute("SELECT COUNT(*) as count FROM downloads").fetchone()["count"]
        completed = conn.execute("SELECT COUNT(*) as count FROM downloads WHERE status = 'completed'").fetchone()["count"]
        failed = conn.execute("SELECT COUNT(*) as count FROM downloads WHERE status = 'failed'").fetchone()["count"]
        cancelled = conn.execute("SELECT COUNT(*) as count FROM downloads WHERE status = 'cancelled'").fetchone()["count"]
        active = conn.execute("SELECT COUNT(*) as count FROM downloads WHERE status = 'downloading'").fetchone()["count"]
        queued = conn.execute("SELECT COUNT(*) as count FROM downloads WHERE status = 'queued'").fetchone()["count"]

        total_size = conn.execute("SELECT COALESCE(SUM(total_size), 0) as size FROM downloads").fetchone()["size"]
        downloaded_size = conn.execute("SELECT COALESCE(SUM(downloaded_size), 0) as size FROM downloads").fetchone()["size"]
        storage_used = conn.execute("SELECT COALESCE(SUM(size), 0) as size FROM files").fetchone()["size"]

        success_rate = (completed / total * 100) if total > 0 else 0
        conn.close()

        return {
            "total": total, "completed": completed, "failed": failed,
            "cancelled": cancelled, "active": active, "queued": queued,
            "total_size": total_size, "downloaded_size": downloaded_size,
            "storage_used": storage_used, "success_rate": round(success_rate, 1),
        }

    def get_history(self, limit: int = 50, offset: int = 0, status_filter: Optional[str] = None) -> List[dict]:
        """Get download history."""
        conn = get_connection()
        query = "SELECT * FROM downloads WHERE 1=1"
        params: list = []
        if status_filter:
            query += " AND status = ?"
            params.append(status_filter)
        query += " ORDER BY created_at DESC LIMIT ? OFFSET ?"
        params.extend([limit, offset])
        rows = conn.execute(query, params).fetchall()
        conn.close()
        return rows_to_dict(rows)

    def get_files(self) -> List[dict]:
        """Get all recorded files."""
        conn = get_connection()
        rows = conn.execute("SELECT * FROM files ORDER BY created_at DESC").fetchall()
        conn.close()
        return rows_to_dict(rows)

    def mark_failed(self, download_id: int, error: str) -> None:
        """Mark download as failed and clean up its temp directory."""
        conn = get_connection()
        conn.execute(
            "UPDATE downloads SET status = 'failed', error_message = ?, updated_at = CURRENT_TIMESTAMP WHERE id = ? AND status != 'cancelled'",
            (error[:500], download_id),
        )
        conn.execute("UPDATE queue SET status = 'failed' WHERE download_id = ?", (download_id,))
        conn.commit()
        conn.close()

        try:
            cleanup_task_temp_dir(download_id)
        except Exception:
            pass

    def mark_paused(self, download_id: int) -> None:
        """Mark download as paused."""
        conn = get_connection()
        conn.execute(
            "UPDATE downloads SET status = 'paused', updated_at = CURRENT_TIMESTAMP WHERE id = ?",
            (download_id,),
        )
        conn.execute(
            "UPDATE queue SET status = 'paused', claimed_by = NULL WHERE download_id = ?",
            (download_id,),
        )
        conn.commit()
        conn.close()

    def recover_interrupted(self) -> None:
        """Recover interrupted downloads and clean orphaned temp task dirs."""
        conn = get_connection()
        rows = conn.execute(
            "SELECT * FROM downloads WHERE status = 'downloading'"
        ).fetchall()
        for row in rows:
            conn.execute(
                "UPDATE downloads SET status = 'queued', updated_at = CURRENT_TIMESTAMP WHERE id = ? AND status = 'downloading'",
                (row["id"],),
            )
            conn.execute(
                "UPDATE queue SET claimed_by = NULL, status = 'queued' WHERE download_id = ?",
                (row["id"],),
            )
        conn.commit()

        try:
            for dl_id, _ in list_task_temp_dirs():
                dl_row = conn.execute(
                    "SELECT status FROM downloads WHERE id = ?", (dl_id,)
                ).fetchone()
                if dl_row and dl_row["status"] in ("downloading", "queued", "paused"):
                    continue
                ref_files = conn.execute("SELECT path FROM files WHERE download_id = ?", (dl_id,)).fetchall() if dl_row else []
                ref_subs = conn.execute(
                    "SELECT path FROM subtitles WHERE download_id = ? AND (embedded = 0 OR embedded IS NULL)", (dl_id,)
                ).fetchall() if dl_row else []
                protected = {r["path"] for r in ref_files if r["path"]} | {r["path"] for r in ref_subs if r["path"]}
                cleanup_task_temp_dir(dl_id, protected_paths=protected)
        except Exception:
            pass
        finally:
            conn.close()
