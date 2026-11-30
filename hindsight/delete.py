"""Delete a bookmark from the app, everywhere.

Removes it from the database (search, meaning search, related bookmarks, authors), deletes its image
files and their image text, and removes it from every export file (bookmarks.json and the raw_*.json
files), so a re-ingest can't bring it back.

Its id goes on a small list (export/deleted.json) that "Get new bookmarks" treats as already saved,
so an update sync doesn't fetch it again. A Full sync clears the list: anything still bookmarked on X
comes back.
"""
from __future__ import annotations

import json
from pathlib import Path

from hindsight import ocr

DELETED_FILE = "deleted.json"


def deleted_ids(export_dir: Path) -> set[str]:
    p = Path(export_dir) / DELETED_FILE
    try:
        return {str(i) for i in json.loads(p.read_text(encoding="utf-8"))} if p.exists() else set()
    except (OSError, json.JSONDecodeError):
        return set()


def _write_ids(export_dir: Path, ids: set[str]) -> None:
    p = Path(export_dir) / DELETED_FILE
    if ids:
        p.write_text(json.dumps(sorted(ids)), encoding="utf-8")
    else:
        p.unlink(missing_ok=True)


def clear_deleted(export_dir: Path) -> None:
    """After a successful Full sync: forget deletions (still-bookmarked items have come back)."""
    _write_ids(export_dir, set())


def _rewrite_without(path: Path, bid: str) -> bool:
    try:
        items = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return False
    if not isinstance(items, list):
        return False
    kept = [it for it in items if str(it.get("id")) != bid]
    if len(kept) == len(items):
        return False
    tmp = path.with_suffix(path.suffix + ".tmp")
    indent = 2 if path.name == "bookmarks.json" else None
    tmp.write_text(json.dumps(kept, ensure_ascii=False, indent=indent), encoding="utf-8")
    tmp.replace(path)
    return True


def delete_bookmark(conn, bid: str, export_file: Path, media_dir: Path) -> dict | None:
    """Delete one bookmark everywhere. Returns what was removed, or None if it isn't in the app."""
    bid = str(bid)
    row = conn.execute("SELECT id, author FROM bookmarks WHERE id = ?", (bid,)).fetchone()
    if row is None:
        return None
    export_dir = Path(export_file).parent
    files = [r[0] for r in conn.execute("SELECT DISTINCT file FROM media WHERE bookmark_id = ? AND file IS NOT NULL",
                                        (bid,))]
    with conn:
        conn.execute("DELETE FROM chunks_fts WHERE bookmark_id = ?", (bid,))
        conn.execute("DELETE FROM bookmarks WHERE id = ?", (bid,))      # cascades: tweets, media, chunks, vectors
        # images another bookmark also uses (e.g. the same quoted tweet) are kept
        shared = {r[0] for r in conn.execute(
            f"SELECT DISTINCT file FROM media WHERE file IN ({','.join('?' * len(files))})", files)} if files else set()
        gone = [f for f in files if f not in shared]
        if gone:
            conn.execute(f"DELETE FROM ocr_cache WHERE file IN ({','.join('?' * len(gone))})", gone)
    removed_files = 0
    for f in gone:
        for p in (Path(media_dir) / f, (Path(media_dir) / f).with_suffix(".mp4")):
            if p.exists():
                p.unlink()
                removed_files += 1
    export_files = [p.name for p in [Path(export_file), *sorted(export_dir.glob("raw_*.json"))]
                    if p.exists() and _rewrite_without(p, bid)]
    if gone and conn.execute("SELECT 1 FROM ocr_cache LIMIT 1").fetchone() is not None:
        ocr.save_cache_file(conn, export_dir)
    elif gone:
        (export_dir / ocr.CACHE_FILE).unlink(missing_ok=True)
    _write_ids(export_dir, deleted_ids(export_dir) | {bid})
    return {"id": bid, "author": row["author"], "image_files": removed_files, "export_files": export_files}
