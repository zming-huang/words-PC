#!/usr/bin/env python3
"""
build_dict.py - English Dictionary Builder for ESP32-S3
======================================================
Downloads CET4/CET6 word data from KyleBing/english-vocabulary (GitHub),
creates a SQLite3 database (dict.db) with words, phonetics, and Chinese
translations.

Usage:
    python build_dict.py

Output:
    dict.db
"""

import sqlite3
import json
import gzip
import urllib.request
import urllib.error
import os
import sys
import time
import re

# -- File path --
DB_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "dict.db")

# -- Data sources --
# 1) JSON format (has phonetics + Chinese) - primary
BASE_JSON = "https://raw.githubusercontent.com/KyleBing/english-vocabulary/master/json_original/json-sentence"

CET_JSON_FILES = [
    f"{BASE_JSON}/CET4_1.json",
    f"{BASE_JSON}/CET4_2.json",
    f"{BASE_JSON}/CET4_3.json",
    f"{BASE_JSON}/CET6_1.json",
    f"{BASE_JSON}/CET6_2.json",
    f"{BASE_JSON}/CET6_3.json",
]

# 2) Plain text format (small, reliable) - fallback
BASE_TXT = "https://raw.githubusercontent.com/KyleBing/english-vocabulary/master"
CET_TXT_FILES = {
    "cet4": f"{BASE_TXT}/3%20%E5%9B%9B%E7%BA%A7-%E4%B9%B1%E5%BA%8F.txt",
    "cet6": f"{BASE_TXT}/4%20%E5%85%AD%E7%BA%A7-%E4%B9%B1%E5%BA%8F.txt",
}




# -- Helper functions --


def sizeof_fmt(num: int) -> str:
    for unit in ("B", "KB", "MB"):
        if num < 1024:
            return f"{num:.0f} {unit}"
        num /= 1024
    return f"{num:.1f} GB"


def http_get(url: str, timeout: int = 30) -> bytes:
    """HTTP GET with retry"""
    req = urllib.request.Request(
        url,
        headers={
            "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36",
        },
    )
    last_err = None
    for attempt in range(3):
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                raw = resp.read()
                # Handle gzip-compressed response
                if raw[:2] == b'\x1f\x8b':
                    raw = gzip.decompress(raw)
                return raw
        except (urllib.error.URLError, TimeoutError, OSError) as e:
            last_err = e
            print(f"    [retry {attempt + 1}/3] {e}")
            time.sleep(2 * (attempt + 1))
    raise last_err


def download_json(url: str, timeout: int = 60) -> list:
    """Download and parse JSON file"""
    filename = url.rstrip("/").split("/")[-1]
    print(f"  -> Downloading {filename} ...", end=" ", flush=True)

    t0 = time.time()
    raw = http_get(url, timeout=timeout)
    elapsed = time.time() - t0
    size_str = sizeof_fmt(len(raw))
    data = json.loads(raw.decode("utf-8"))
    print(f"OK  ({size_str}, {len(data)} words, {elapsed:.1f}s)")
    return data


def download_text(url: str, timeout: int = 30) -> str:
    """Download text file"""
    filename = url.rstrip("/").split("/")[-1]
    print(f"  -> Downloading {filename} ...", end=" ", flush=True)

    t0 = time.time()
    raw = http_get(url, timeout=timeout)
    elapsed = time.time() - t0
    size_str = sizeof_fmt(len(raw))
    text = raw.decode("utf-8")
    print(f"OK  ({size_str}, {elapsed:.1f}s)")
    return text


def extract_json_item(item: dict):
    """
    Extract (word, phonetic, trans) from a JSON-sentence item.

    Item structure:
    {
        "word": "access",
        "uk": "'aekses",
        "us": "'aeksEs",
        "translations": [
            {"translation": "Chinese def 1", "type": "v"},
            {"translation": "Chinese def 2", "type": "n"}
        ],
        ...
    }
    """
    word = item.get("word", "").strip()
    if not word:
        return None

    # combine UK + US phonetics
    uk = (item.get("uk") or "").strip()
    us = (item.get("us") or "").strip()
    parts = []
    if uk:
        parts.append(f"UK: {uk}")
    if us:
        parts.append(f"US: {us}")
    phonetic = "  ".join(parts)

    # merge Chinese translations
    translations = item.get("translations") or []
    trans_list = []
    for t in translations:
        txt = (t.get("translation") or "").strip()
        if txt:
            trans_list.append(txt)

    if not trans_list:
        return None

    trans = "; ".join(trans_list)
    return word, phonetic, trans


def parse_kylebing_line(line: str):
    """
    Parse one line from KyleBing plain text format.
    Format: "word\\tpos. Chinese definition"
    Returns (word, trans) or None.
    """
    line = line.strip()
    if not line or "\t" not in line:
        return None
    parts = line.split("\t", 1)
    word = parts[0].strip()
    if not word or not word.isascii():
        return None
    def_text = parts[1].strip()
    # Remove POS markers like "v. ", "n. ", "adj. " etc.
    trans = re.sub(r"\b[a-z]+\.\s*", "", def_text).strip()
    # Collapse whitespace
    trans = re.sub(r"\s+", " ", trans)
    return word, trans


# -- Database operations --


def create_db(db_path: str) -> sqlite3.Connection:
    """Create/open database with the words table"""
    conn = sqlite3.connect(db_path)
    c = conn.cursor()
    c.execute("""
        CREATE TABLE IF NOT EXISTS words (
            id          INTEGER PRIMARY KEY AUTOINCREMENT,
            word        TEXT    NOT NULL UNIQUE,
            phonetic    TEXT,
            trans       TEXT    NOT NULL,
            box_id      INTEGER DEFAULT 0,
            next_review INTEGER DEFAULT 0
        )
    """)
    c.execute("CREATE INDEX IF NOT EXISTS idx_word    ON words (word)")
    c.execute("CREATE INDEX IF NOT EXISTS idx_box_id  ON words (box_id)")
    conn.commit()
    return conn


def batch_insert(conn: sqlite3.Connection, word_dict: dict) -> int:
    """
    Batch insert words.
    word_dict: { word: (phonetic, trans) }
    Uses INSERT OR IGNORE to skip duplicates.
    Returns count of newly inserted rows.
    """
    c = conn.cursor()
    inserted = 0
    batch = []
    BATCH_SIZE = 500

    for word, (phonetic, trans) in word_dict.items():
        batch.append((word, phonetic, trans))
        if len(batch) >= BATCH_SIZE:
            before = c.execute("SELECT COUNT(*) FROM words").fetchone()[0]
            c.executemany(
                "INSERT OR IGNORE INTO words (word, phonetic, trans, box_id, next_review) "
                "VALUES (?, ?, ?, 0, 0)",
                batch,
            )
            conn.commit()
            after = c.execute("SELECT COUNT(*) FROM words").fetchone()[0]
            inserted += after - before
            batch = []

    if batch:
        before = c.execute("SELECT COUNT(*) FROM words").fetchone()[0]
        c.executemany(
            "INSERT OR IGNORE INTO words (word, phonetic, trans, box_id, next_review) "
            "VALUES (?, ?, ?, 0, 0)",
            batch,
        )
        conn.commit()
        after = c.execute("SELECT COUNT(*) FROM words").fetchone()[0]
        inserted += after - before

    return inserted


# -- Main --


def main():
    # Force UTF-8 for stdout
    sys.stdout.reconfigure(encoding="utf-8")

    print("=" * 55)
    print("   ESP32-S3 Word Dictionary Builder - CET4/CET6")
    print("   Source: KyleBing/english-vocabulary (GitHub)")
    print("=" * 55)
    print()

    all_words = {}  # { word: (phonetic, trans) }

    # -------------------------------------------------------
    # Step 1: Download plain text files (small, fast, reliable)
    # -------------------------------------------------------
    print("[1/3] Downloading CET4/CET6 word lists (plain text)...")
    for level, url in CET_TXT_FILES.items():
        try:
            text = download_text(url, timeout=60)
        except Exception as exc:
            print(f"    [ERROR] {exc}")
            print("    Please check your network connection and try again.")
            return

        parsed = 0
        for line in text.split("\n"):
            result = parse_kylebing_line(line)
            if result is None:
                continue
            word, trans = result
            parsed += 1
            if word not in all_words:
                all_words[word] = ("", trans)

        print(f"    -> {parsed} words loaded from {level}")

    print(f"\n  Base word list: {len(all_words)} unique words")
    print()

    # -------------------------------------------------------
    # Write base data to DB immediately
    # -------------------------------------------------------
    print("[2/3] Writing base word data to SQLite ...")
    conn = create_db(DB_PATH)
    inserted = batch_insert(conn, all_words)

    # Count total
    c = conn.cursor()
    c.execute("SELECT COUNT(*) FROM words")
    base_total = c.fetchone()[0]
    print(f"  Database now has {base_total} words")
    print()

    # -------------------------------------------------------
    # Step 3: Try to get phonetics from JSON files (optional)
    # -------------------------------------------------------
    print("[3/3] Attempting to download phonetics (JSON format)...")
    print("    (optional step; will skip if network is slow)")
    phonetic_count = 0

    for url in CET_JSON_FILES:
        try:
            data = download_json(url, timeout=15)
        except Exception as exc:
            print(f"    [SKIP] {type(exc).__name__}")
            continue

        file_matched = 0
        for item in data:
            result = extract_json_item(item)
            if result is None:
                continue
            word, phonetic, trans = result
            if word in all_words and phonetic:
                old_phonetic, old_trans = all_words[word]
                if not old_phonetic:
                    all_words[word] = (phonetic, old_trans)
                    # Update phonetic in DB
                    c.execute(
                        "UPDATE words SET phonetic = ? WHERE word = ? AND (phonetic IS NULL OR phonetic = '')",
                        (phonetic, word),
                    )
                    file_matched += 1
                    phonetic_count += 1

        conn.commit()
        print(f"    -> added phonetics for {file_matched} words from this file")

    conn.close()

    if phonetic_count > 0:
        print(f"\n  Phonetics added for {phonetic_count} words")
    else:
        print(f"  (proceeding without phonetics)")

    # -------------------------------------------------------
    # Report
    # -------------------------------------------------------
    print()
    print("=" * 55)
    print(f"  Database:  {DB_PATH}")
    print(f"  Words:     {total}")
    print(f"  New:       {inserted}")
    with_phonetic = sum(1 for _, (p, _) in all_words.items() if p)
    print(f"  Phonetic:  {with_phonetic} / {total}")
    print("=" * 55)
    print()

    # Preview
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    rows = conn.execute("SELECT word, phonetic, trans FROM words LIMIT 5").fetchall()
    print("Preview (first 5 rows):")
    for row in rows:
        ph = row["phonetic"] or "(no phonetic)"
        print(f"  {row['word']:15s}  {ph:35s}  {row['trans']}")
    conn.close()
    print()


if __name__ == "__main__":
    main()
