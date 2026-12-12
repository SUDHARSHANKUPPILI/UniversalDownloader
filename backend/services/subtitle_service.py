"""Subtitle filtering, downloading, and FFmpeg container embedding service."""

import platform
import shutil
import subprocess
from pathlib import Path
from typing import Dict, List, Optional

from config import FFMPEG_BIN
from database.db import get_connection
from services.yt_dlp_service import YT_DLP_CMD, terminate_process_tree
from utils.files import compute_file_hash

ISO_639_MAP: Dict[str, str] = {
    "en": "eng",
    "es": "spa",
    "fr": "fre",
    "de": "ger",
    "it": "ita",
    "pt": "por",
    "hi": "hin",
    "te": "tel",
    "ta": "tam",
    "ja": "jpn",
    "ko": "kor",
    "zh": "chi",
    "ru": "rus",
    "ar": "ara",
    "nl": "dut",
    "pl": "pol",
    "tr": "tur",
    "sv": "swe",
    "no": "nor",
    "da": "dan",
    "fi": "fin",
    "cs": "cze",
    "el": "gre",
    "he": "heb",
    "id": "ind",
    "vi": "vie",
    "th": "tha",
    "uk": "ukr",
}

COMMON_REGIONAL_SUBTITLE_VARIANTS: Dict[str, List[str]] = {
    "en": [
        "en-US", "en-GB", "en", "en-orig", "en-en",
        "en-CA", "en-AU", "en-NZ", "en-IE", "en-IN", "en-ZA",
    ],
    "es": ["es-ES", "es-419", "es", "es-orig"],
    "pt": ["pt-BR", "pt-PT", "pt", "pt-orig"],
    "zh": ["zh-Hans", "zh-Hant", "zh-CN", "zh-TW", "zh", "zh-orig"],
    "fr": ["fr-FR", "fr-CA", "fr", "fr-orig"],
    "de": ["de-DE", "de-AT", "de-CH", "de", "de-orig"],
}


def normalize_subtitle_language_tag(lang: Optional[str]) -> str:
    """Map a language code (e.g. 'en', 'en-US', 'es', 'fr') to an ISO 639-2 3-letter code for FFmpeg metadata."""
    if not lang:
        return "eng"
    code = lang.strip().lower()
    primary = code.split("-")[0].split("_")[0]
    if primary in ISO_639_MAP:
        return ISO_639_MAP[primary]
    if len(code) == 3 and code.isalpha():
        return code
    return ISO_639_MAP.get(primary, "eng")


class SubtitleService:
    """Handles subtitle language expansion, selection, downloading, and FFmpeg embedding."""

    COMMON_REGIONAL_SUBTITLE_VARIANTS = COMMON_REGIONAL_SUBTITLE_VARIANTS

    def expand_subtitle_languages(self, subtitle_list: List[str]) -> List[str]:
        """Expand language codes to match base codes, regional variants, and captions.

        For base code 'en', expands to specific regional variants ('en-US', 'en-GB', etc.),
        exact base match ('en'), and original captions ('en-orig') rather than a wildcard
        regex like 'en-.*' which would trigger yt-dlp to download ~100 auto-translated tracks.
        """
        expanded: List[str] = []
        for lang in subtitle_list:
            clean = lang.strip()
            if not clean:
                continue
            lower = clean.lower()
            if lower in self.COMMON_REGIONAL_SUBTITLE_VARIANTS:
                for variant in self.COMMON_REGIONAL_SUBTITLE_VARIANTS[lower]:
                    if variant not in expanded:
                        expanded.append(variant)
            elif clean.isalpha() and len(clean) in (2, 3):
                orig_tag = f"{clean}-orig"
                if orig_tag not in expanded:
                    expanded.append(orig_tag)
                if clean not in expanded:
                    expanded.append(clean)
            else:
                if clean not in expanded:
                    expanded.append(clean)
        return expanded

    def select_preferred_subtitle(self, candidate_files: List[Path], requested_langs: List[str]) -> Path:
        """Select the best subtitle file from multiple candidates.

        Priority hierarchy:
        1. Manual / native regional or base track (clean tag like 'en-US', 'en', 'es').
        2. Original automatic caption track ('-orig').
        3. Auto-translated caption track.
        Ties broken by larger file size and newest mtime.
        """
        def score(p: Path) -> tuple:
            name_lower = p.name.lower()
            stem = p.stem
            parts = stem.rsplit(".", 1)
            lang_tag = parts[1].lower() if len(parts) == 2 else ""

            is_orig = "orig" in name_lower
            is_translation = any(x in lang_tag for x in ["-en-", "-es-", "-fr-", "-de-"]) or (
                len(lang_tag) > 3 and lang_tag.count("-") >= 2
            )

            if not is_orig and not is_translation:
                priority = 3
            elif is_orig:
                priority = 2
            else:
                priority = 1

            return (priority, p.stat().st_size, p.stat().st_mtime)

        return max(candidate_files, key=score)

    def derive_subtitle_language(self, subtitle_path: Path, subtitle_list: List[str]) -> str:
        """Derive the subtitle language from the filename or fall back to the first requested language."""
        stem = subtitle_path.stem
        parts = stem.rsplit(".", 1)
        if len(parts) == 2:
            lang_candidate = parts[1].lower()
            if len(lang_candidate) >= 2 and lang_candidate.replace("-", "").replace("_", "").isalpha():
                return lang_candidate
        for lang in subtitle_list:
            if lang == lang.lower() and "-" not in lang and "_" not in lang:
                return lang
        return subtitle_list[0] if subtitle_list else "en"

    def download_subtitles(
        self,
        download_id: int,
        url: str,
        task_dir: Path,
        subtitle_list: List[str],
        last_error: Optional[Dict[int, str]] = None,
    ) -> Optional[Path]:
        """Download subtitles as a best-effort operation after video completion."""
        if not subtitle_list:
            return None

        try:
            existing_vtt_files = set(task_dir.glob("*.vtt"))
            subtitle_outtmpl = str(task_dir / "%(title)s.%(language)s.%(ext)s")
            expanded_langs = self.expand_subtitle_languages(subtitle_list)

            subtitle_args = list(YT_DLP_CMD) + [
                "--skip-download",
                "--write-subs",
                "--write-auto-subs",
                "--sub-format", "vtt",
                "--sub-langs", ",".join(expanded_langs),
                "--ignore-no-formats-error",
                "--ignore-errors",
                "-o", subtitle_outtmpl,
                url,
            ]

            if FFMPEG_BIN:
                subtitle_args.extend(["--ffmpeg-location", FFMPEG_BIN])

            subtitle_args.extend([
                "--no-overwrites",
                "--continue",
                "--newline",
                "--no-warnings",
            ])

            try:
                subtitle_proc = subprocess.Popen(
                    subtitle_args,
                    stdout=subprocess.PIPE,
                    stderr=subprocess.STDOUT,
                    text=True,
                    bufsize=0,
                    cwd=str(task_dir),
                    creationflags=subprocess.CREATE_NO_WINDOW if platform.system() == "Windows" else 0,
                    encoding="utf-8",
                    errors="replace",
                )

                try:
                    subtitle_proc.wait(timeout=120)
                except subprocess.TimeoutExpired:
                    terminate_process_tree(subtitle_proc)
                    if last_error is not None:
                        last_error[download_id] = "Subtitle download timed out"
                    return None

                current_vtt_files = set(task_dir.glob("*.vtt"))
                new_vtt_files = current_vtt_files - existing_vtt_files
                valid_new_files = [f for f in new_vtt_files if f.is_file() and f.stat().st_size > 0]

                if valid_new_files:
                    return self.select_preferred_subtitle(valid_new_files, subtitle_list)

                if subtitle_proc.returncode != 0:
                    output = ""
                    try:
                        output = subtitle_proc.stdout.read() if subtitle_proc.stdout else ""
                    except Exception:
                        pass
                    if last_error is not None:
                        last_error[download_id] = f"Subtitle download failed: {output[:200] if output else 'Unknown error'}"
                    return None

                if last_error is not None:
                    last_error[download_id] = "No new subtitle file found after download"
                return None

            except Exception as e:
                if last_error is not None:
                    last_error[download_id] = f"Subtitle exception: {str(e)[:200]}"
                return None
        except Exception:
            return None

    def embed_subtitle(
        self,
        download_id: int,
        video_file: Path,
        subtitle_path: Path,
        final_save_dir: Path,
        language: str = "en",
        last_error: Optional[Dict[int, str]] = None,
    ) -> None:
        """Embed a subtitle into a video using FFmpeg."""
        temp_output = final_save_dir / f"{video_file.stem}_temp{video_file.suffix}"
        container = video_file.suffix.lower()

        if container in (".mp4", ".mov"):
            subtitle_codec = "mov_text"
        elif container in (".mkv", ".webm"):
            subtitle_codec = "srt"
        else:
            if last_error is not None:
                last_error[download_id] = f"Unsupported container {container} for subtitle embedding"
            return

        try:
            lang_tag = normalize_subtitle_language_tag(language)
            ffmpeg_args = [
                FFMPEG_BIN,
                "-y",
                "-i", str(video_file),
                "-i", str(subtitle_path),
                "-c:v", "copy",
                "-c:a", "copy",
                "-c:s", subtitle_codec,
                "-map", "0",
                "-map", "1",
                "-metadata:s:s:0", f"language={lang_tag}",
                str(temp_output),
            ]

            ffmpeg_proc = subprocess.Popen(
                ffmpeg_args,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
                encoding="utf-8",
                errors="replace",
                cwd=str(final_save_dir),
            )

            try:
                _, stderr = ffmpeg_proc.communicate(timeout=60)
                if ffmpeg_proc.returncode == 0 and temp_output.exists():
                    shutil.move(str(temp_output), str(video_file))
                    new_size = video_file.stat().st_size if video_file.exists() else None
                    new_hash = compute_file_hash(str(video_file)) if video_file.exists() else None

                    conn = get_connection()
                    conn.execute(
                        "UPDATE subtitles SET embedded = 1 WHERE download_id = ? AND path = ?",
                        (download_id, str(subtitle_path)),
                    )
                    if new_size is not None and new_hash:
                        conn.execute(
                            "UPDATE files SET size = ?, file_hash = ? WHERE download_id = ? AND path = ?",
                            (new_size, new_hash, download_id, str(video_file)),
                        )
                        conn.execute(
                            "UPDATE downloads SET total_size = ?, downloaded_size = ?, file_hash = ?, updated_at = CURRENT_TIMESTAMP WHERE id = ?",
                            (new_size, new_size, new_hash, download_id),
                        )
                    conn.commit()
                    conn.close()
                else:
                    if temp_output.exists():
                        temp_output.unlink()
                    if last_error is not None:
                        error_msg = stderr[:200] if stderr else "Unknown FFmpeg error"
                        last_error[download_id] = f"Subtitle embedding failed: {error_msg}"
            except subprocess.TimeoutExpired:
                ffmpeg_proc.kill()
                if temp_output.exists():
                    temp_output.unlink()
                if last_error is not None:
                    last_error[download_id] = "Subtitle embedding timed out"
            except Exception as e:
                if temp_output.exists():
                    temp_output.unlink()
                if last_error is not None:
                    last_error[download_id] = f"Subtitle embedding exception: {str(e)[:200]}"
        except Exception as e:
            if temp_output.exists():
                temp_output.unlink()
            if last_error is not None:
                last_error[download_id] = f"Subtitle embedding setup failed: {str(e)[:200]}"
