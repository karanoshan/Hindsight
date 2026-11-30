"""Embedding index: build (embed missing chunks), store in SQLite, and search.

Vectors are stored per (chunk, model key) in the `vectors` table, the source of truth: rows go
away with their bookmark (ON DELETE CASCADE), so prunes stay all-or-nothing. Switching
provider/model keeps old vectors until `hindsight embed --rebuild` or a prune.

Two search back ends, chosen by [embeddings] index in config.toml:
  sqlite-vec (default) - a vec0 index inside the database, one table per model. It's derived data:
                         brought up to date from `vectors` on first use after any change, so no
                         write path depends on the extension.
  numpy                - an in-memory matrix. Used automatically if sqlite-vec isn't installed.
"""
from __future__ import annotations

import hashlib
import sqlite3
import threading
import time
from dataclasses import dataclass

import numpy as np

from hindsight import db
from hindsight.textutil import URL_RE, meaningful_chars

MAX_EMBED_CHARS = 1500
MIN_MEANINGFUL_CHARS = 12
BACKENDS = ("sqlite-vec", "numpy")
VEC_MAX_K = 4096             # sqlite-vec's limit on k per query
_cache: dict[tuple[str, str], tuple[tuple, "VectorIndex"]] = {}
_cache_lock = threading.Lock()
_sync_lock = threading.Lock()


def embedding_text(chunk_text: str, tweet_from: int, first_line: str) -> str:
    """Chunk text, with the thread's opening line as context for later chunks of a thread."""
    text = (chunk_text or "").strip()
    first_line = (first_line or "").strip().split("\n")[0][:140]
    if first_line and (tweet_from is None or tweet_from != 0) and not text.startswith(first_line):
        text = f"{first_line}\n{text}"
    return text[:MAX_EMBED_CHARS]


def _eligible(text: str) -> bool:
    # near-empty chunks ("🤫🤫👀👀", a bare link) give generic vectors that match everything
    return meaningful_chars(URL_RE.sub(" ", text or "")) >= MIN_MEANINGFUL_CHARS


def embed_missing(conn: sqlite3.Connection, embedder, rebuild: bool = False, batch: int = 64,
                  progress=None) -> dict:
    """Embed every chunk with real text that has no vector for this embedder's model key."""
    key = embedder.key
    t0 = time.perf_counter()
    if rebuild:
        conn.execute("DELETE FROM vectors WHERE model = ?", (key,))
        # same chunk ids come back with new values, so the change signature alone wouldn't notice
        db.set_meta(conn, f"vec_sig:{vec_table(key)}", "")
        with _cache_lock:
            for k in [k for k in _cache if k[1] == key]:
                del _cache[k]
        conn.commit()
    rows = conn.execute(
        """SELECT c.id, c.text, c.tweet_from, v.chunk_id IS NOT NULL AS has_vec,
                  (SELECT t.text FROM tweets t WHERE t.bookmark_id = c.bookmark_id AND t.position = 0 AND t.is_quote = 0) AS first
           FROM chunks c
           LEFT JOIN vectors v ON v.chunk_id = c.id AND v.model = ?
           ORDER BY c.id""", (key,)).fetchall()
    stale = [r["id"] for r in rows if r["has_vec"] and not _eligible(r["text"])]
    if stale:
        with conn:
            conn.executemany("DELETE FROM vectors WHERE chunk_id = ? AND model = ?", [(i, key) for i in stale])
    rows = [r for r in rows if not r["has_vec"] and _eligible(r["text"])]
    total = len(rows)
    done = 0
    dim = None
    for i in range(0, total, batch):
        part = rows[i:i + batch]
        vecs = embedder.embed_documents([embedding_text(r["text"], r["tweet_from"], r["first"]) for r in part])
        dim = vecs.shape[1]
        with conn:
            conn.executemany("INSERT OR REPLACE INTO vectors (chunk_id, model, vector) VALUES (?, ?, ?)",
                             [(r["id"], key, v.astype(np.float32).tobytes()) for r, v in zip(part, vecs)])
        done += len(part)
        if progress:
            progress(done, total)
    with conn:
        db.set_meta(conn, "embeddings_model", key)
    have = conn.execute("SELECT COUNT(*) FROM vectors WHERE model = ?", (key,)).fetchone()[0]
    return {"embedded": done, "total_vectors": have, "dim": dim, "seconds": round(time.perf_counter() - t0, 1),
            "model": key}


def coverage(conn: sqlite3.Connection, key: str) -> dict:
    have = conn.execute("SELECT COUNT(*) FROM vectors WHERE model = ?", (key,)).fetchone()[0]
    want = sum(1 for (t,) in conn.execute("SELECT text FROM chunks") if _eligible(t))
    return {"vectors": have, "chunks": want, "complete": have >= want and want > 0}


def _best_per_bookmark(hits, exclude: str | None, top: int, floor: float) -> list[tuple[str, float, int]]:
    """hits: (bookmark_id, similarity, chunk_id) best-first -> one entry per bookmark."""
    seen: dict[str, tuple[float, int]] = {}
    for bid, s, cid in hits:
        if s < floor:
            break
        if bid == exclude or bid in seen:
            continue
        seen[bid] = (s, cid)
        if len(seen) >= top:
            break
    return [(bid, s, cid) for bid, (s, cid) in seen.items()]


@dataclass
class VectorIndex:
    key: str
    chunk_ids: np.ndarray        # (N,)
    bookmark_ids: list[str]      # (N,)
    matrix: np.ndarray           # (N, d), rows L2-normalised
    backend = "numpy"

    @property
    def size(self) -> int:
        return len(self.bookmark_ids)

    def _best_per_bookmark(self, sims: np.ndarray, exclude: str | None, top: int, floor: float):
        order = np.argsort(-sims)
        return _best_per_bookmark(((self.bookmark_ids[i], float(sims[i]), int(self.chunk_ids[i])) for i in order),
                                  exclude, top, floor)

    def search(self, qvec: np.ndarray, top: int = 30, floor: float = -1.0) -> list[tuple[str, float, int]]:
        """[(bookmark_id, similarity, best chunk_id)] best-first, one entry per bookmark."""
        if self.size == 0:
            return []
        return self._best_per_bookmark(self.matrix @ qvec.astype(np.float32), None, top, floor)

    def related(self, bookmark_id: str, top: int = 6, floor: float = -1.0) -> list[tuple[str, float, int]]:
        mask = np.array([b == bookmark_id for b in self.bookmark_ids])
        if not mask.any():
            return []
        centre = self.matrix[mask].mean(axis=0)
        n = np.linalg.norm(centre)
        if not n:
            return []
        return self._best_per_bookmark(self.matrix @ (centre / n), bookmark_id, top, floor)


def _signature(conn: sqlite3.Connection, key: str) -> tuple:
    r = conn.execute("SELECT COUNT(*), COALESCE(MAX(chunk_id), 0), COALESCE(SUM(chunk_id), 0) FROM vectors WHERE model = ?",
                     (key,)).fetchone()
    return tuple(r)


def vec_table(key: str) -> str:
    return "vec_" + hashlib.sha1(key.encode("utf-8")).hexdigest()[:12]


def _table_exists(conn: sqlite3.Connection, name: str) -> bool:
    return conn.execute("SELECT 1 FROM sqlite_master WHERE name = ?", (name,)).fetchone() is not None


def sync_vec(conn: sqlite3.Connection, key: str) -> str | None:
    """Bring the sqlite-vec table for this model in line with `vectors`. Returns the table name."""
    sig = _signature(conn, key)
    if sig[0] == 0:
        return None
    table = vec_table(key)
    sig_key = f"vec_sig:{table}"
    if db.get_meta(conn, sig_key) == repr(sig) and _table_exists(conn, table):
        return table
    with _sync_lock:
        one = conn.execute("SELECT vector FROM vectors WHERE model = ? LIMIT 1", (key,)).fetchone()
        dim = len(one[0]) // 4
        with conn:
            if _table_exists(conn, table) and db.get_meta(conn, f"vec_dim:{table}") != str(dim):
                conn.execute(f"DROP TABLE {table}")
            if not _table_exists(conn, table):
                conn.execute(f"CREATE VIRTUAL TABLE {table} USING vec0("
                             f"chunk_id INTEGER PRIMARY KEY, embedding float[{dim}] distance_metric=cosine)")
                db.set_meta(conn, f"vec_dim:{table}", str(dim))
                db.set_meta(conn, f"vec_model:{table}", key)
            have = {r[0] for r in conn.execute(f"SELECT chunk_id FROM {table}")}
            want = {r[0] for r in conn.execute("SELECT chunk_id FROM vectors WHERE model = ?", (key,))}
            gone = have - want
            if gone:
                conn.executemany(f"DELETE FROM {table} WHERE chunk_id = ?", [(i,) for i in gone])
            new = sorted(want - have)
            for i in range(0, len(new), 500):
                part = new[i:i + 500]
                q = ",".join("?" * len(part))
                conn.executemany(f"INSERT INTO {table}(chunk_id, embedding) VALUES (?, ?)",
                                 conn.execute(f"SELECT chunk_id, vector FROM vectors WHERE model = ? AND chunk_id IN ({q})",
                                              (key, *part)).fetchall())
            db.set_meta(conn, sig_key, repr(sig))
    return table


class SqliteVecIndex:
    """Nearest-neighbour search in a sqlite-vec table (same interface as VectorIndex)."""
    backend = "sqlite-vec"

    def __init__(self, conn: sqlite3.Connection, key: str, table: str):
        self.conn, self.key, self.table = conn, key, table
        self.size = conn.execute("SELECT COUNT(*) FROM vectors WHERE model = ?", (key,)).fetchone()[0]

    def _knn(self, qvec: np.ndarray, exclude: str | None, top: int, floor: float):
        k = min(VEC_MAX_K, self.size, max(top * 5, 50))
        while True:
            rows = self.conn.execute(
                f"WITH knn AS (SELECT chunk_id, distance FROM {self.table} WHERE embedding MATCH ? AND k = ?) "
                "SELECT knn.chunk_id, knn.distance, c.bookmark_id FROM knn JOIN chunks c ON c.id = knn.chunk_id "
                "ORDER BY knn.distance", (qvec.astype(np.float32).tobytes(), k)).fetchall()
            out = _best_per_bookmark(((str(r[2]), 1.0 - float(r[1]), int(r[0])) for r in rows), exclude, top, floor)
            # one long thread can fill k with its own chunks: widen until we have enough bookmarks
            if len(out) >= top or k >= min(VEC_MAX_K, self.size) or (rows and 1.0 - float(rows[-1][1]) < floor):
                return out
            k = min(VEC_MAX_K, self.size, k * 4)

    def search(self, qvec: np.ndarray, top: int = 30, floor: float = -1.0) -> list[tuple[str, float, int]]:
        if self.size == 0:
            return []
        return self._knn(qvec, None, top, floor)

    def related(self, bookmark_id: str, top: int = 6, floor: float = -1.0) -> list[tuple[str, float, int]]:
        rows = self.conn.execute(
            "SELECT v.vector FROM vectors v JOIN chunks c ON c.id = v.chunk_id WHERE c.bookmark_id = ? AND v.model = ?",
            (bookmark_id, self.key)).fetchall()
        if not rows:
            return []
        centre = np.vstack([np.frombuffer(r[0], dtype=np.float32) for r in rows]).mean(axis=0)
        n = np.linalg.norm(centre)
        if not n:
            return []
        return self._knn(centre / n, bookmark_id, top, floor)


def get_index(conn: sqlite3.Connection, db_key: str, key: str, backend: str = "sqlite-vec"):
    """The search index for this model: sqlite-vec if available (and chosen), else numpy."""
    if backend == "sqlite-vec" and db.has_vec(conn):
        table = sync_vec(conn, key)
        return SqliteVecIndex(conn, key, table) if table else None
    return _numpy_index(conn, db_key, key)


def _numpy_index(conn: sqlite3.Connection, db_key: str, key: str) -> VectorIndex | None:
    """Cached in-memory index; reloaded automatically when the stored vectors change."""
    sig = _signature(conn, key)
    if sig[0] == 0:
        return None
    with _cache_lock:
        hit = _cache.get((db_key, key))
        if hit and hit[0] == sig:
            return hit[1]
    rows = conn.execute(
        "SELECT v.chunk_id, c.bookmark_id, v.vector FROM vectors v JOIN chunks c ON c.id = v.chunk_id "
        "WHERE v.model = ? ORDER BY v.chunk_id", (key,)).fetchall()
    if not rows:
        return None
    matrix = np.vstack([np.frombuffer(r["vector"], dtype=np.float32) for r in rows])
    idx = VectorIndex(key=key, chunk_ids=np.array([r["chunk_id"] for r in rows]),
                      bookmark_ids=[str(r["bookmark_id"]) for r in rows], matrix=matrix)
    with _cache_lock:
        _cache[(db_key, key)] = (sig, idx)
    return idx
