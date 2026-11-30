"""SQLite schema and connections."""
from __future__ import annotations

import sqlite3
from contextlib import contextmanager
from pathlib import Path

SCHEMA_VERSION = 2

SCHEMA = """
CREATE TABLE IF NOT EXISTS meta (
    key   TEXT PRIMARY KEY,
    value TEXT
);

CREATE TABLE IF NOT EXISTS bookmarks (
    id            TEXT PRIMARY KEY,          -- tweet id of the bookmarked tweet
    url           TEXT NOT NULL,
    author        TEXT NOT NULL,             -- '@handle'
    author_name   TEXT,
    created       TEXT,                      -- ISO-8601 UTC
    thread_length INTEGER NOT NULL DEFAULT 1,
    bookmark_rank INTEGER,                   -- 0 = most recently bookmarked
    lang          TEXT,
    has_media     INTEGER NOT NULL DEFAULT 0,
    has_video     INTEGER NOT NULL DEFAULT 0,
    has_quote     INTEGER NOT NULL DEFAULT 0,
    media_count   INTEGER NOT NULL DEFAULT 0,
    content_hash  TEXT,
    ingested_at   TEXT
);
CREATE INDEX IF NOT EXISTS ix_bookmarks_author ON bookmarks(author);
CREATE INDEX IF NOT EXISTS ix_bookmarks_rank   ON bookmarks(bookmark_rank);

CREATE TABLE IF NOT EXISTS tweets (
    id          TEXT NOT NULL,
    bookmark_id TEXT NOT NULL REFERENCES bookmarks(id) ON DELETE CASCADE,
    position    INTEGER NOT NULL,            -- 0-based within the chain; quote = after the chain
    url         TEXT,
    created     TEXT,
    text        TEXT,
    is_quote    INTEGER NOT NULL DEFAULT 0,
    is_promo    INTEGER NOT NULL DEFAULT 0,
    PRIMARY KEY (bookmark_id, id)
);

CREATE TABLE IF NOT EXISTS media (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    bookmark_id  TEXT NOT NULL REFERENCES bookmarks(id) ON DELETE CASCADE,
    tweet_id     TEXT,
    position     INTEGER NOT NULL,
    type         TEXT,                       -- photo | video | animated_gif
    file         TEXT,                       -- file name inside media_dir
    url          TEXT,
    video_url    TEXT,
    width        INTEGER,
    height       INTEGER,
    ocr_text     TEXT,                       -- phase 2
    caption      TEXT,                       -- phase 2
    ocr_provider TEXT
);
CREATE INDEX IF NOT EXISTS ix_media_bookmark ON media(bookmark_id);

CREATE TABLE IF NOT EXISTS chunks (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    bookmark_id TEXT NOT NULL REFERENCES bookmarks(id) ON DELETE CASCADE,
    tweet_from  INTEGER,
    tweet_to    INTEGER,
    text        TEXT NOT NULL,
    is_promo    INTEGER NOT NULL DEFAULT 0
);
CREATE INDEX IF NOT EXISTS ix_chunks_bookmark ON chunks(bookmark_id);

-- milestone 3: one row per (chunk, embedding model)
CREATE TABLE IF NOT EXISTS vectors (
    chunk_id INTEGER NOT NULL REFERENCES chunks(id) ON DELETE CASCADE,
    model    TEXT NOT NULL,
    vector   BLOB NOT NULL,
    PRIMARY KEY (chunk_id, model)
);

-- milestone 5: Ask conversations. Sources are stored as a snapshot (not a reference), so a saved
-- answer still shows what a bookmark said after a Full sync removes it.
CREATE TABLE IF NOT EXISTS conversations (
    id       INTEGER PRIMARY KEY AUTOINCREMENT,
    title    TEXT NOT NULL,
    created  TEXT NOT NULL,
    updated  TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS conv_messages (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    conversation_id INTEGER NOT NULL REFERENCES conversations(id) ON DELETE CASCADE,
    position        INTEGER NOT NULL,
    role            TEXT NOT NULL,           -- user | assistant
    content         TEXT NOT NULL,           -- the question, or the (citation-checked) answer
    sent_content    TEXT,                    -- user turns: the exact text sent (sources + question)
    interpretation  TEXT,                    -- JSON: how the question was read + the searches run
    sources         TEXT,                    -- JSON: [{n, id, author, created, url, text}] snapshot
    request         TEXT,                    -- JSON: the exact request sent to the AI provider
    provider        TEXT,
    model           TEXT,
    meta            TEXT,                    -- JSON: usage, refusal, fallback, citation check
    created         TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS ix_conv_messages ON conv_messages(conversation_id, position);

-- image text (OCR), cached per image file and engine so re-ingests and re-syncs never redo work
CREATE TABLE IF NOT EXISTS ocr_cache (
    file     TEXT NOT NULL,                  -- file name inside the media folder
    engine   TEXT NOT NULL,                  -- e.g. rapidocr:PP-OCRv5-mobile:ch
    text     TEXT NOT NULL,                  -- '' when the image has no text
    created  TEXT NOT NULL,
    PRIMARY KEY (file, engine)
);
"""

# Trigram tokenizer: substring matching that works for Chinese/Hindi/Korean as well as
# English (the default unicode61 tokenizer cannot split CJK text into words).
FTS_VARIANTS = [
    "tokenize='trigram remove_diacritics 1'",
    "tokenize='trigram'",
]


def _create_fts(conn: sqlite3.Connection) -> None:
    exists = conn.execute(
        "SELECT 1 FROM sqlite_master WHERE type='table' AND name='chunks_fts'"
    ).fetchone()
    if exists:
        return
    last_error = None
    for tok in FTS_VARIANTS:
        try:
            conn.execute(
                "CREATE VIRTUAL TABLE chunks_fts USING fts5("
                "text, author, bookmark_id UNINDEXED, chunk_id UNINDEXED, is_promo UNINDEXED, "
                f"{tok})"
            )
            return
        except sqlite3.OperationalError as e:  # older SQLite without remove_diacritics
            last_error = e
    raise RuntimeError(f"SQLite FTS5 trigram tokenizer unavailable: {last_error}")


MIGRATIONS = [
    # (table, column, definition) added after the first release
    ("tweets", "text_en", "TEXT"),      # X's English translation for non-English tweets
    ("tweets", "lang_src", "TEXT"),     # language X detected for the original
    ("chunks", "kind", "TEXT NOT NULL DEFAULT 'text'"),   # 'text' (tweets) | 'image' (text read from images)
]


def _migrate(conn: sqlite3.Connection) -> None:
    for table, column, definition in MIGRATIONS:
        cols = {r[1] for r in conn.execute(f"PRAGMA table_info({table})")}
        if column not in cols:
            conn.execute(f"ALTER TABLE {table} ADD COLUMN {column} {definition}")


def init(conn: sqlite3.Connection) -> None:
    conn.executescript(SCHEMA)
    _migrate(conn)
    _create_fts(conn)
    conn.execute(
        "INSERT INTO meta(key, value) VALUES ('schema_version', ?) "
        "ON CONFLICT(key) DO UPDATE SET value = excluded.value", (str(SCHEMA_VERSION),)
    )
    conn.commit()


def load_vec(conn: sqlite3.Connection) -> bool:
    """Load the sqlite-vec extension (vector index) if it's installed. Search falls back to numpy if not."""
    try:
        import sqlite_vec
        conn.enable_load_extension(True)
        try:
            sqlite_vec.load(conn)
        finally:
            conn.enable_load_extension(False)
        return True
    except Exception:   # not installed, or this Python can't load extensions
        return False


def has_vec(conn: sqlite3.Connection) -> bool:
    try:
        conn.execute("SELECT vec_version()")
        return True
    except sqlite3.OperationalError:
        return False


def connect(path: Path | str) -> sqlite3.Connection:
    if str(path) != ":memory:":
        Path(path).parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(path), check_same_thread=False)
    load_vec(conn)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    if str(path) != ":memory:":
        conn.execute("PRAGMA journal_mode = WAL")
    init(conn)
    return conn


@contextmanager
def connection(path: Path | str):
    conn = connect(path)
    try:
        yield conn
    finally:
        conn.close()


def get_meta(conn: sqlite3.Connection, key: str, default: str | None = None) -> str | None:
    row = conn.execute("SELECT value FROM meta WHERE key = ?", (key,)).fetchone()
    return row["value"] if row else default


def set_meta(conn: sqlite3.Connection, key: str, value: str) -> None:
    conn.execute(
        "INSERT INTO meta(key, value) VALUES (?, ?) ON CONFLICT(key) DO UPDATE SET value = excluded.value",
        (key, value),
    )
