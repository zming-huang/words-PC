#!/usr/bin/env python3
"""
download_audio.py — Download pronunciation MP3s for dict.db words
=================================================================
Reads words from the dict.db database created by build_dict.py,
downloads MP3 audio files from Youdao's pronunciation API,
and saves them as audio/{id}.mp3 (e.g. audio/1024.mp3).

Usage:
    python download_audio.py                         # default: American accent, 5 workers
    python download_audio.py --accent 1             # British accent
    python download_audio.py --workers 10 --delay 0.1  # faster (more aggressive)
    python download_audio.py --resume               # skip already-downloaded files

Dependencies: none (uses only stdlib: sqlite3, urllib, concurrent.futures)
"""

import sqlite3
import os
import sys
import time
import json
import urllib.parse
import urllib.request
import urllib.error
import logging
import argparse
import threading
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor, as_completed

# ── Constants ──────────────────────────────────────────────────────────

YOUDAO_URL = "http://dict.youdao.com/dictvoice?type={accent}&audio={word}"

DEFAULT_DB_PATH = "dict.db"
DEFAULT_AUDIO_DIR = "audio"
DEFAULT_DELAY = 0.2       # global delay between requests (seconds)
DEFAULT_WORKERS = 5       # number of parallel download threads
DEFAULT_ACCENT = 2        # 1 = British (UK), 2 = American (US)

# ── Logging ────────────────────────────────────────────────────────────

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
    datefmt="%H:%M:%S",
)
log = logging.getLogger("download_audio")


# ── Rate Limiter (thread-safe) ─────────────────────────────────────────

class RateLimiter:
    """Global rate limiter: ensures at most one request per `delay` seconds."""

    def __init__(self, delay: float):
        self.delay = delay
        self._lock = threading.Lock()
        self._last_time = 0.0

    def wait(self):
        """Block until the next request is allowed."""
        with self._lock:
            now = time.time()
            elapsed = now - self._last_time
            if elapsed < self.delay:
                sleep_time = self.delay - elapsed
                time.sleep(sleep_time)
            self._last_time = time.time()


# ── Single-word download ───────────────────────────────────────────────

def download_mp3(
    word_id: int,
    word: str,
    accent: int,
    audio_dir: Path,
    rate_limiter: RateLimiter,
) -> tuple[int, bool, str]:
    """
    Download MP3 for a single word from Youdao.

    Returns:
        (word_id, success, message)
    """
    out_path = audio_dir / f"{word_id}.mp3"

    # Skip if already exists and looks valid
    if out_path.exists() and out_path.stat().st_size > 500:
        return (word_id, True, "already exists")

    # URL-encode the word
    safe_word = urllib.parse.quote(word, safe="")
    url = YOUDAO_URL.format(accent=accent, word=safe_word)

    # Wait for rate limiter
    rate_limiter.wait()

    try:
        req = urllib.request.Request(
            url,
            headers={
                "User-Agent": (
                    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                    "AppleWebKit/537.36 (KHTML, like Gecko) "
                    "Chrome/120.0.0.0 Safari/537.36"
                ),
                "Referer": "http://dict.youdao.com/",
            },
        )
        with urllib.request.urlopen(req, timeout=15) as resp:
            data = resp.read()

        # Youdao returns a tiny HTML fragment for missing words
        if len(data) < 500:
            return (word_id, False, f"response too small ({len(data)} bytes)")

        # Quick check: MP3 header starts with ID3 or ff fb / ff f3 / ff f2
        if data[0:3] not in (b"ID3", b"\xff\xfb", b"\xff\xf3", b"\xff\xf2"):
            # Some valid MP3s still might not match; let size be the gate
            pass

        out_path.write_bytes(data)
        return (word_id, True, f"ok ({len(data)} bytes)")

    except urllib.error.HTTPError as e:
        if e.code == 404:
            return (word_id, False, "not found (404)")
        return (word_id, False, f"HTTP {e.code}")
    except urllib.error.URLError as e:
        return (word_id, False, f"connection error: {e.reason}")
    except OSError as e:
        return (word_id, False, f"I/O error: {e}")
    except Exception as e:
        return (word_id, False, f"{type(e).__name__}: {e}")


# ── Main ───────────────────────────────────────────────────────────────

def main():
    parser = argparse.ArgumentParser(
        description="Download pronunciation MP3s for words in dict.db"
    )
    parser.add_argument(
        "--db", default=DEFAULT_DB_PATH,
        help="Path to dict.db (default: %(default)s)",
    )
    parser.add_argument(
        "--audio-dir", default=DEFAULT_AUDIO_DIR,
        help="Output directory for MP3 files (default: %(default)s)",
    )
    parser.add_argument(
        "--delay", type=float, default=DEFAULT_DELAY,
        help="Global delay between requests in seconds (default: %(default)s)",
    )
    parser.add_argument(
        "--workers", type=int, default=DEFAULT_WORKERS,
        help="Number of parallel download threads (default: %(default)s)",
    )
    parser.add_argument(
        "--accent", type=int, choices=[1, 2], default=DEFAULT_ACCENT,
        help="1=British (UK), 2=American (US) (default: %(default)s)",
    )
    parser.add_argument(
        "--resume", action="store_true",
        help="Skip MP3 files that already exist and look valid",
    )
    parser.add_argument(
        "--limit", type=int, default=0,
        help="Only download first N words (for testing, default: all)",
    )
    args = parser.parse_args()

    db_path = Path(args.db)
    audio_dir = Path(args.audio_dir)

    # ── Validate DB ────────────────────────────────────────────────────
    if not db_path.exists():
        log.error("Database not found: %s", db_path.resolve())
        sys.exit(1)

    # ── Create audio directory ─────────────────────────────────────────
    audio_dir.mkdir(parents=True, exist_ok=True)
    log.info("Audio directory: %s", audio_dir.resolve())

    # ── Read words ─────────────────────────────────────────────────────
    conn = sqlite3.connect(str(db_path))
    conn.row_factory = sqlite3.Row
    c = conn.cursor()

    # Verify table exists
    tables = c.execute(
        "SELECT name FROM sqlite_master WHERE type='table' AND name='words'"
    ).fetchall()
    if not tables:
        log.error("Table 'words' not found in %s", db_path)
        sys.exit(1)

    # Get total count
    total = c.execute("SELECT COUNT(*) FROM words").fetchone()[0]
    log.info("Database: %s — %d words total", db_path.resolve(), total)

    # Fetch all (id, word)
    c.execute("SELECT id, word FROM words ORDER BY id")
    rows = c.fetchall()
    conn.close()

    # ── Resume: count existing files ───────────────────────────────────
    existing_ids: set[int] = set()
    if args.resume and audio_dir.exists():
        for f in audio_dir.iterdir():
            if f.suffix.lower() == ".mp3" and f.stem.isdigit():
                if f.stat().st_size > 500:
                    existing_ids.add(int(f.stem))
        if existing_ids:
            log.info("Resume mode: %d valid MP3s already exist, will skip", len(existing_ids))

    # ── Build work list ────────────────────────────────────────────────
    todo = [(row["id"], row["word"]) for row in rows if row["id"] not in existing_ids]

    # Apply --limit for testing
    if args.limit and args.limit < len(todo):
        todo = todo[:args.limit]
        log.info("Test mode: limited to first %d words", args.limit)

    skipped_count = len(rows) - len(todo)
    log.info("Queued %d downloads (%d already done)", len(todo), skipped_count)

    if not todo:
        log.info("Nothing to download.")
        return

    # ── Download ───────────────────────────────────────────────────────
    rate_limiter = RateLimiter(args.delay)
    success_count = 0
    failed_list: list[tuple[int, str, str]] = []  # (id, word, reason)
    completed = 0
    total_todo = len(todo)
    start_time = time.time()

    # Log header
    accent_label = "British (UK)" if args.accent == 1 else "American (US)"
    log.info(
        "Downloading %d MP3s | Accent: %s | Workers: %d | Delay: %.1fs",
        total_todo, accent_label, args.workers, args.delay,
    )
    log.info("─" * 55)

    with ThreadPoolExecutor(max_workers=args.workers) as executor:
        future_map = {
            executor.submit(
                download_mp3, wid, word, args.accent, audio_dir, rate_limiter
            ): (wid, word)
            for wid, word in todo
        }

        for future in as_completed(future_map):
            wid, word = future_map[future]
            try:
                _, ok, msg = future.result()
            except Exception as e:
                ok, msg = False, f"unhandled: {type(e).__name__}: {e}"

            completed += 1
            if ok:
                success_count += 1
            else:
                failed_list.append((wid, word, msg))
                log.warning("  [%d/%d] id=%-5d %-20s %s",
                            completed, total_todo, wid, word, msg)

            # Periodic progress
            if completed % 200 == 0 or completed == total_todo:
                elapsed = time.time() - start_time
                rate = completed / elapsed if elapsed > 0 else 0
                eta_secs = (total_todo - completed) / rate if rate > 0 else 0
                log.info(
                    "  Progress: %d/%d (%.1f%%) | OK: %d | Fail: %d | "
                    "Rate: %.1f req/s | ETA: %ds",
                    completed, total_todo,
                    100.0 * completed / total_todo,
                    success_count, len(failed_list),
                    rate, eta_secs,
                )

    # ── Summary ────────────────────────────────────────────────────────
    elapsed = time.time() - start_time
    rate = completed / elapsed if elapsed > 0 else 0
    log.info("─" * 55)
    log.info(
        "DONE  |  Total: %d  |  OK: %d  |  Failed: %d  |  Skipped: %d  |  "
        "Time: %.0fs (%.1f req/s)",
        total_todo, success_count, len(failed_list),
        skipped_count, elapsed, rate,
    )

    # Save failed list
    if failed_list:
        failed_path = audio_dir / "_failed.json"
        failed_data = [
            {"id": wid, "word": w, "reason": r}
            for wid, w, r in failed_list
        ]
        failed_path.write_text(
            json.dumps(failed_data, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
        log.warning(
            "Failed %d words — details saved to %s",
            len(failed_list), failed_path,
        )
        log.warning("You can retry later by simply re-running the script (it will skip existing files)")

    # ── Final file tree ────────────────────────────────────────────────
    mp3_count = len(list(audio_dir.glob("*.mp3")))
    dir_size = sum(f.stat().st_size for f in audio_dir.glob("*") if f.is_file())
    log.info("Audio folder: %d MP3 files, %.1f MB", mp3_count, dir_size / 1024 / 1024)


if __name__ == "__main__":
    main()
