"""Load export/bookmarks.json into the database (incremental)."""
from __future__ import annotations

import hashlib
import json
import sqlite3
from datetime import datetime, timezone
from pathlib import Path

from hindsight import db
from hindsight.chunk import CHUNKER_VERSION, build_chunks
from hindsight.ocr import apply_to_bookmark as apply_image_text
from hindsight.textutil import detect_lang, is_promo


def load_export(path: Path) -> list[dict]:
    if not path.exists():
        raise FileNotFoundError(f"Export not found: {path}. Run the export and finalise.py first.")
    data = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(data, list):
        raise ValueError(f"{path} should contain a JSON list of bookmarks")
    return data


def _hash(item: dict) -> str:
    # includes the chunker version so a chunking change re-processes every bookmark
    payload = f"v{CHUNKER_VERSION}:" + json.dumps(item, sort_keys=True, ensure_ascii=False)
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def _delete(conn: sqlite3.Connection, bid: str) -> None:
    conn.execute("DELETE FROM chunks_fts WHERE bookmark_id = ?", (bid,))
    conn.execute("DELETE FROM bookmarks WHERE id = ?", (bid,))   # cascades to tweets/media/chunks/vectors


def _quote_author(item: dict) -> str:
    q = item.get("quoted") or {}
    url = q.get("url") or ""
    parts = url.split("/")
    return "@" + parts[3] if len(parts) > 3 and parts[3] else ""


def _with_english(text: str, text_en: str | None) -> str:
    text = text or ""
    if text_en and text_en.strip() and text_en.strip() != text.strip():
        return f"{text}\n\n[English] {text_en.strip()}" if text.strip() else text_en.strip()
    return text


def _insert(conn: sqlite3.Connection, item: dict, rank: int, content_hash: str, now: str) -> None:
    bid = str(item["id"])
    author = item.get("author") or "@unknown"
    tweets = item.get("tweets") or []
    total = len(tweets)
    quoted = item.get("quoted")
    images = item.get("images") or []

    chain = []
    for i, t in enumerate(tweets):
        chain.append({"id": str(t.get("id")), "url": t.get("url"), "created": t.get("created"),
                      "text": t.get("text") or "", "text_en": t.get("text_en") or None,
                      "lang_src": t.get("lang_src") or None,
                      "is_promo": is_promo(t.get("text") or "", i, total)})

    all_text = "\n".join(t["text"] for t in chain) or item.get("text") or ""   # language = original's
    has_video = any((m.get("type") in ("video", "animated_gif")) for m in images)

    conn.execute(
        """INSERT INTO bookmarks (id, url, author, author_name, created, thread_length, bookmark_rank,
               lang, has_media, has_video, has_quote, media_count, content_hash, ingested_at)
           VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
        (bid, item.get("url"), author, item.get("author_name"), item.get("created"),
         int(item.get("thread_length") or total or 1), rank, detect_lang(all_text),
         int(bool(images)), int(has_video), int(bool(quoted)), len(images), content_hash, now),
    )
    for i, t in enumerate(chain):
        conn.execute(
            "INSERT OR REPLACE INTO tweets (id, bookmark_id, position, url, created, text, text_en, lang_src, "
            "is_quote, is_promo) VALUES (?,?,?,?,?,?,?,?,0,?)",
            (t["id"], bid, i, t["url"], t["created"], t["text"], t["text_en"], t["lang_src"], int(t["is_promo"])),
        )
    if quoted:
        conn.execute(
            "INSERT OR REPLACE INTO tweets (id, bookmark_id, position, url, created, text, text_en, lang_src, "
            "is_quote, is_promo) VALUES (?,?,?,?,?,?,?,?,1,0)",
            (str(quoted.get("id")), bid, total, quoted.get("url"), quoted.get("created"), quoted.get("text") or "",
             quoted.get("text_en") or None, quoted.get("lang_src") or None),
        )
    for pos, m in enumerate(images):
        conn.execute(
            "INSERT INTO media (bookmark_id, tweet_id, position, type, file, url, video_url) VALUES (?,?,?,?,?,?,?)",
            (bid, str(m.get("tweet")), pos, m.get("type"), Path(m.get("file") or "").name or None,
             m.get("url"), m.get("video_url")),
        )
    author_field = f"{author} {item.get('author_name') or ''}".strip()
    # Search text = original + English translation, so English words find non-English posts by keyword too
    searchable = [{**t, "text": _with_english(t["text"], t["text_en"])} for t in chain]
    quote_for_chunks = ({"text": _with_english(quoted.get("text") or "", quoted.get("text_en")),
                         "author": _quote_author(item)} if quoted else None)
    for c in build_chunks(searchable, quote_for_chunks):
        cur = conn.execute(
            "INSERT INTO chunks (bookmark_id, tweet_from, tweet_to, text, is_promo) VALUES (?,?,?,?,?)",
            (bid, c["tweet_from"], c["tweet_to"], c["text"], c["is_promo"]),
        )
        conn.execute(
            "INSERT INTO chunks_fts (text, author, bookmark_id, chunk_id, is_promo) VALUES (?,?,?,?,?)",
            (c["text"], author_field, bid, cur.lastrowid, c["is_promo"]),
        )


def ingest(conn: sqlite3.Connection, items: list[dict], prune: bool = False, source: str = "") -> dict:
    """Upsert bookmarks. Unchanged items (same content hash) are skipped; their rank is refreshed.

    prune=True removes bookmarks that are no longer in the export (e.g. you un-bookmarked them).
    """
    now = datetime.now(timezone.utc).isoformat(timespec="seconds")
    existing = {r["id"]: r["content_hash"] for r in conn.execute("SELECT id, content_hash FROM bookmarks")}
    stats = {"added": 0, "updated": 0, "unchanged": 0, "removed": 0, "skipped": 0}
    seen: set[str] = set()
    with conn:
        for rank, item in enumerate(items):
            if not item.get("id"):
                stats["skipped"] += 1
                continue
            bid = str(item["id"])
            if bid in seen:
                stats["skipped"] += 1
                continue
            seen.add(bid)
            h = _hash(item)
            if existing.get(bid) == h:
                conn.execute("UPDATE bookmarks SET bookmark_rank = ? WHERE id = ?", (rank, bid))
                stats["unchanged"] += 1
                continue
            if bid in existing:
                _delete(conn, bid)
                stats["updated"] += 1
            else:
                stats["added"] += 1
            _insert(conn, item, rank, h, now)
            apply_image_text(conn, bid)     # re-attach any image text already read (cached by file)
        if prune:
            for bid in existing:
                if bid not in seen:
                    _delete(conn, bid)
                    stats["removed"] += 1
        db.set_meta(conn, "last_ingest", now)
        if source:
            db.set_meta(conn, "last_source", source)
    stats["total"] = conn.execute("SELECT COUNT(*) FROM bookmarks").fetchone()[0]
    return stats


def ingest_file(conn: sqlite3.Connection, path: Path, prune: bool = False, skip_deleted: bool = True) -> dict:
    """skip_deleted: leave out bookmarks deleted in the app (export/deleted.json). A Full sync passes
    False, because it restores them."""
    from hindsight.delete import deleted_ids
    from hindsight.ocr import load_cache_file
    items = load_export(path)
    if skip_deleted:
        gone = deleted_ids(Path(path).parent)
        items = [it for it in items if str(it.get("id")) not in gone]
    load_cache_file(conn, Path(path).parent)     # image text read earlier (survives a database rebuild)
    return ingest(conn, items, prune=prune, source=str(path))
