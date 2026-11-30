"""Search (keyword + optional meaning), filters, facets, browsing and bookmark detail.

Keyword matching is per term at bookmark level: a bookmark matches when every term appears
somewhere in it (any tweet of the chain, the quote, or the author). Terms of 3+ characters
use the FTS5 trigram index (BM25 ranking); shorter terms (e.g. 2-character Chinese words)
fall back to LIKE. If no bookmark contains all terms, results are relaxed to "any term"
and flagged so the UI can say so.

Meaning matching (mode B) embeds the query and takes the most similar bookmarks above the
embedder's similarity floor. Hybrid results merge both rankings with Reciprocal Rank Fusion.
If the embedding provider fails mid-request, search falls back to keyword results and says why.
"""
from __future__ import annotations

import sqlite3
import threading
from collections import Counter, OrderedDict
from dataclasses import dataclass, field

from hindsight.providers.base import ProviderError
from hindsight.textutil import LANG_NAMES, content_terms, make_snippet, parse_terms

PAGE_SIZE = 20
SORTS = ("relevance", "bookmarked", "newest", "oldest")
MATCHES = ("hybrid", "keyword", "meaning")
PROMO_WEIGHT = 0.3        # promo chunks score 30% of a normal match
SHORT_TERM_SCORE = -0.5   # LIKE matches have no BM25; give them a modest score
SEM_TOP = 30              # meaning matches considered per query
# Fusion settings, tuned with `hindsight eval` on a test collection:
#   K=20 + PARTIAL_POWER=2 took hybrid hit@5 from 89% to 94% and MRR from 0.72 to 0.76 with MiniLM,
#   keeping exact-keyword questions at 100%. Lowering KW_WEIGHT hurt exact-term lookups.
RRF_K = 20                # Reciprocal Rank Fusion constant (smaller = top ranks count more)
KW_WEIGHT = 1.0           # keyword list weight
SEM_WEIGHT = 1.0          # meaning list weight
PARTIAL_POWER = 2.0       # partial keyword matches weighted by (words matched / words)^power
_rerank_lock = threading.Lock()


@dataclass
class Filters:
    authors: list[str] = field(default_factory=list)   # '@handle', case-insensitive
    langs: list[str] = field(default_factory=list)
    since: str | None = None                           # 'YYYY-MM-DD' inclusive (tweet date)
    until: str | None = None
    media: bool = False
    video: bool = False
    chains: bool = False
    quotes: bool = False

    def normalised(self) -> "Filters":
        authors = []
        for a in self.authors:
            a = (a or "").strip()
            if a:
                authors.append(("@" + a.lstrip("@")).casefold())
        return Filters(authors=authors, langs=[l for l in self.langs if l], since=self.since or None,
                       until=self.until or None, media=self.media, video=self.video,
                       chains=self.chains, quotes=self.quotes)

    def is_empty(self) -> bool:
        f = self.normalised()
        return not (f.authors or f.langs or f.since or f.until or f.media or f.video or f.chains or f.quotes)


def _fts_phrase(term: str) -> str:
    return '"' + term.replace('"', '""') + '"'


def _like(term: str) -> str:
    return "%" + term.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"


def _term_hits(conn: sqlite3.Connection, term: str):
    if len(term) >= 3:
        return conn.execute(
            "SELECT bookmark_id, chunk_id, text, is_promo, bm25(chunks_fts, 1.0, 0.6) AS score "
            "FROM chunks_fts WHERE chunks_fts MATCH ?",
            (_fts_phrase(term),),
        ).fetchall()
    like = _like(term)
    return conn.execute(
        "SELECT bookmark_id, chunk_id, text, is_promo, ? AS score FROM chunks_fts "
        "WHERE text LIKE ? ESCAPE '\\' OR author LIKE ? ESCAPE '\\'",
        (SHORT_TERM_SCORE, like, like),
    ).fetchall()


def _match(conn: sqlite3.Connection, terms: list[str]) -> tuple[dict, bool]:
    """Return ({bookmark_id: {'n': terms matched, 'score': float, 'text': best chunk text}}, relaxed)."""
    per: dict[str, dict] = {}
    for ti, term in enumerate(terms):
        for r in _term_hits(conn, term):
            bid = str(r["bookmark_id"])
            s = float(r["score"]) * (PROMO_WEIGHT if r["is_promo"] else 1.0)
            e = per.setdefault(bid, {"terms": set(), "best": {}, "chunks": {}})
            e["terms"].add(ti)
            if ti not in e["best"] or s < e["best"][ti]:
                e["best"][ti] = s
            c = e["chunks"].setdefault(r["chunk_id"], [set(), r["text"], r["is_promo"], 0.0])
            c[0].add(ti)
            c[3] += s

    def summarise(e):
        best_chunk = max(e["chunks"].values(), key=lambda c: (len(c[0]), not c[2], -c[3]))
        return {"n": len(e["terms"]), "score": sum(e["best"].values()), "text": best_chunk[1]}

    full = {bid: summarise(e) for bid, e in per.items() if len(e["terms"]) == len(terms)}
    if full or len(terms) <= 1:
        return full, False
    need = (len(terms) + 1) // 2          # relaxed: at least half of the words
    return {bid: summarise(e) for bid, e in per.items() if len(e["terms"]) >= need}, True


def _passes(row, f: Filters, skip: str | None = None) -> bool:
    if skip != "author" and f.authors and row["author"].casefold() not in f.authors:
        return False
    if skip != "lang" and f.langs and row["lang"] not in f.langs:
        return False
    created = (row["created"] or "")[:10]
    if f.since and created < f.since:
        return False
    if f.until and created > f.until:
        return False
    if skip != "media" and f.media and not row["has_media"]:
        return False
    if skip != "video" and f.video and not row["has_video"]:
        return False
    if skip != "chains" and f.chains and row["thread_length"] < 2:
        return False
    if skip != "quotes" and f.quotes and not row["has_quote"]:
        return False
    return True


def _facets(rows, f: Filters) -> dict:
    authors = Counter()
    names: dict[str, str] = {}
    for r in rows:
        if _passes(r, f, skip="author"):
            authors[r["author"]] += 1
            names.setdefault(r["author"], r["author_name"] or "")
    langs = Counter(r["lang"] for r in rows if _passes(r, f, skip="lang"))
    flags = {
        "media": sum(1 for r in rows if _passes(r, f, skip="media") and r["has_media"]),
        "video": sum(1 for r in rows if _passes(r, f, skip="video") and r["has_video"]),
        "chains": sum(1 for r in rows if _passes(r, f, skip="chains") and r["thread_length"] > 1),
        "quotes": sum(1 for r in rows if _passes(r, f, skip="quotes") and r["has_quote"]),
    }
    return {
        "authors": [{"author": a, "name": names[a], "count": n}
                    for a, n in sorted(authors.items(), key=lambda kv: (-kv[1], kv[0].casefold()))],
        "langs": [{"code": c, "name": LANG_NAMES.get(c, c), "count": n}
                  for c, n in sorted(langs.items(), key=lambda kv: -kv[1])],
        "flags": flags,
    }


def _in_chunks(ids: list[str], size: int = 800):
    for i in range(0, len(ids), size):
        yield ids[i:i + size]


def _thumbs(conn: sqlite3.Connection, ids: list[str], per: int = 4) -> dict[str, list[dict]]:
    out: dict[str, list[dict]] = {i: [] for i in ids}
    for part in _in_chunks(ids):
        q = ",".join("?" * len(part))
        for r in conn.execute(
            f"SELECT bookmark_id, file, type, video_url FROM media WHERE bookmark_id IN ({q}) "
            "ORDER BY bookmark_id, position", part):
            lst = out[str(r["bookmark_id"])]
            if len(lst) < per:
                lst.append({"file": r["file"], "type": r["type"], "video_url": r["video_url"]})
    return out


def _first_texts(conn: sqlite3.Connection, ids: list[str]) -> dict[str, str]:
    out: dict[str, str] = {}
    for part in _in_chunks(ids):
        q = ",".join("?" * len(part))
        for r in conn.execute(
            f"SELECT bookmark_id, COALESCE(text_en, text) AS text FROM tweets "
            f"WHERE is_quote = 0 AND position = 0 AND bookmark_id IN ({q})", part):
            out[str(r["bookmark_id"])] = r["text"] or ""
    return out


def _chunk_texts(conn: sqlite3.Connection, chunk_ids: list[int]) -> dict[int, str]:
    out: dict[int, str] = {}
    for part in _in_chunks(list(chunk_ids)):
        q = ",".join("?" * len(part))
        for r in conn.execute(f"SELECT id, text FROM chunks WHERE id IN ({q})", part):
            out[r["id"]] = r["text"] or ""
    return out


def _candidates(conn: sqlite3.Connection, q: str, terms: list[str], semantic, match: str):
    """Return (candidates {bid: {...}}, relaxed, effective match, semantic error)."""
    cand: dict[str, dict] = {}
    relaxed = False
    semantic_error = None
    sem: list[tuple[str, float, int]] = []
    if match in ("hybrid", "meaning"):
        try:
            qv = semantic.embedder.embed_query(q)
            sem = semantic.index.search(qv, top=SEM_TOP, floor=semantic.embedder.min_similarity)
        except ProviderError as e:
            semantic_error = str(e)
            match = "keyword"
    if match in ("hybrid", "keyword"):
        cterms = content_terms(terms)
        kw, relaxed = _match(conn, cterms)
        ranked = sorted(kw, key=lambda b: (-kw[b]["n"], kw[b]["score"]))
        for rank, bid in enumerate(ranked):
            w = KW_WEIGHT * ((kw[bid]["n"] / len(cterms)) ** PARTIAL_POWER if relaxed else 1.0)
            cand[bid] = {"rrf": w / (RRF_K + rank + 1), "text": kw[bid]["text"], "match": "keyword",
                         "n": kw[bid]["n"], "sim": None}
    if sem:
        texts = _chunk_texts(conn, [cid for _, _, cid in sem])
        for rank, (bid, sim, cid) in enumerate(sem):
            e = cand.get(bid)
            if e:
                e["rrf"] += SEM_WEIGHT / (RRF_K + rank + 1)
                e["match"] = "both"
                e["sim"] = sim
            else:
                cand[bid] = {"rrf": SEM_WEIGHT / (RRF_K + rank + 1), "text": texts.get(cid, ""), "match": "meaning",
                             "n": 0, "sim": sim}
    return cand, relaxed, match, semantic_error


_rerank_cache: "OrderedDict[tuple, dict[str, float]]" = OrderedDict()
RERANK_CACHE_SIZE = 64


def rerank(query: str, ids: list[str], texts: dict[str, str], reranker) -> dict[str, float]:
    """Score the given bookmarks against the query with a cross-encoder ({id: score}).

    Cached per (model, query, candidates), so "load more" and repeated questions don't pay twice.
    Raises ProviderError if the reranker fails.
    """
    key = (reranker.key, query, tuple(ids))
    with _rerank_lock:
        if key in _rerank_cache:
            _rerank_cache.move_to_end(key)
            return _rerank_cache[key]
    scores = dict(zip(ids, reranker.score(query, [texts.get(i, "") for i in ids])))
    with _rerank_lock:
        _rerank_cache[key] = scores
        while len(_rerank_cache) > RERANK_CACHE_SIZE:
            _rerank_cache.popitem(last=False)
    return scores


def rerank_texts(conn: sqlite3.Connection, ids: list[str], matches: dict | None) -> dict[str, str]:
    """Text the reranker reads per bookmark: the matched chunk, else the opening tweet (English if translated)."""
    out = {i: (matches or {}).get(i, {}).get("text") or "" for i in ids}
    missing = [i for i, t in out.items() if not t.strip()]
    if missing:
        out.update(_first_texts(conn, missing))
    return out


def search(conn: sqlite3.Connection, q: str = "", filters: Filters | None = None, sort: str | None = None,
           page: int = 1, page_size: int = PAGE_SIZE, semantic=None, match: str = "hybrid",
           reranker=None) -> dict:
    """semantic: a runtime.Semantic (embedder + vector index) or None for keyword-only (mode A).
    reranker: optional cross-encoder that re-orders the top reranker.top_n results by relevance."""
    f = (filters or Filters()).normalised()
    terms = parse_terms(q)
    if sort not in SORTS:
        sort = "relevance" if terms else "bookmarked"
    if sort == "relevance" and not terms:
        sort = "bookmarked"
    if match not in MATCHES:
        match = "hybrid"
    if semantic is None:
        match = "keyword"

    matches: dict | None = None
    relaxed = False
    semantic_error = None
    if terms:
        matches, relaxed, match, semantic_error = _candidates(conn, q, terms, semantic, match)
        ids = list(matches)
        rows = []
        for part in _in_chunks(ids):
            qm = ",".join("?" * len(part))
            rows += conn.execute(f"SELECT * FROM bookmarks WHERE id IN ({qm})", part).fetchall()
    else:
        rows = conn.execute("SELECT * FROM bookmarks").fetchall()

    facets = _facets(rows, f)
    hits = [r for r in rows if _passes(r, f)]

    reranked = False
    rerank_error = None
    rscores: dict[str, float] = {}
    if sort == "relevance":
        hits.sort(key=lambda r: (-matches[r["id"]]["rrf"], r["bookmark_rank"] or 0))
        if reranker is not None and len(hits) > 1:
            top = [r["id"] for r in hits[:reranker.top_n]]
            try:
                rscores = rerank(q, top, rerank_texts(conn, top, matches), reranker)
                head = sorted(hits[:len(top)], key=lambda r: -rscores[r["id"]])
                hits = head + hits[len(top):]
                reranked = True
            except ProviderError as e:
                rerank_error = str(e)
    elif sort == "newest":
        hits.sort(key=lambda r: r["created"] or "", reverse=True)
    elif sort == "oldest":
        hits.sort(key=lambda r: r["created"] or "")
    else:
        hits.sort(key=lambda r: r["bookmark_rank"] if r["bookmark_rank"] is not None else 1 << 30)

    page = max(1, int(page or 1))
    start = (page - 1) * page_size
    page_rows = hits[start:start + page_size]
    page_ids = [r["id"] for r in page_rows]
    thumbs = _thumbs(conn, page_ids)
    firsts = _first_texts(conn, page_ids) if not terms else {}

    results = []
    for r in page_rows:
        text = matches[r["id"]]["text"] if terms else firsts.get(r["id"], "")
        if terms and not (text or "").strip():
            text = _first_texts(conn, [r["id"]]).get(r["id"], "")
        results.append({
            "id": r["id"], "url": r["url"], "author": r["author"], "author_name": r["author_name"],
            "created": r["created"], "thread_length": r["thread_length"], "lang": r["lang"],
            "has_media": bool(r["has_media"]), "has_video": bool(r["has_video"]), "has_quote": bool(r["has_quote"]),
            "media_count": r["media_count"], "thumbs": thumbs.get(r["id"], []),
            # meaning-only matches don't contain the words, so don't pretend to highlight them
            "snippet_html": make_snippet(text, () if terms and matches[r["id"]]["match"] == "meaning"
                                         else content_terms(terms)),
            "matched_terms": matches[r["id"]]["n"] if terms else None,
            "match": matches[r["id"]]["match"] if terms else None,
            "similarity": round(matches[r["id"]]["sim"], 3) if terms and matches[r["id"]]["sim"] is not None else None,
            "rerank_score": round(rscores[r["id"]], 3) if r["id"] in rscores else None,
        })

    return {
        "q": q, "terms": terms, "sort": sort, "page": page, "page_size": page_size,
        "total": len(hits), "has_more": start + page_size < len(hits), "relaxed": relaxed,
        "match": match, "semantic_error": semantic_error, "reranked": reranked, "rerank_error": rerank_error,
        "results": results, "facets": facets,
    }


def related(conn: sqlite3.Connection, bid: str, semantic, top: int = 6) -> list[dict]:
    """Most similar other bookmarks (mode B). Empty list in mode A."""
    if semantic is None:
        return []
    hits = semantic.index.related(bid, top=top, floor=semantic.embedder.min_similarity)
    if not hits:
        return []
    ids = [h[0] for h in hits]
    qm = ",".join("?" * len(ids))
    rows = {r["id"]: r for r in conn.execute(f"SELECT * FROM bookmarks WHERE id IN ({qm})", ids)}
    firsts = _first_texts(conn, ids)
    thumbs = _thumbs(conn, ids, per=1)
    out = []
    for bid2, sim, _cid in hits:
        r = rows.get(bid2)
        if not r:
            continue
        out.append({"id": bid2, "author": r["author"], "author_name": r["author_name"], "created": r["created"],
                    "thread_length": r["thread_length"], "media_count": r["media_count"],
                    "similarity": round(sim, 3), "thumb": (thumbs.get(bid2) or [None])[0],
                    "snippet_html": make_snippet(firsts.get(bid2, ""), (), 140)})
    return out


def get_bookmark(conn: sqlite3.Connection, bid: str) -> dict | None:
    b = conn.execute("SELECT * FROM bookmarks WHERE id = ?", (bid,)).fetchone()
    if not b:
        return None
    tweets = conn.execute(
        "SELECT * FROM tweets WHERE bookmark_id = ? ORDER BY is_quote, position", (bid,)).fetchall()
    media = conn.execute("SELECT * FROM media WHERE bookmark_id = ? ORDER BY position", (bid,)).fetchall()
    by_tweet: dict[str, list[dict]] = {}
    gallery = []
    for m in media:
        item = {"file": m["file"], "type": m["type"], "url": m["url"], "video_url": m["video_url"],
                "ocr_text": m["ocr_text"], "caption": m["caption"], "index": len(gallery)}
        gallery.append(item)
        by_tweet.setdefault(str(m["tweet_id"]), []).append(item)
    chain, quote = [], None
    for t in tweets:
        d = {"id": t["id"], "url": t["url"], "created": t["created"], "text": t["text"] or "",
             "text_en": t["text_en"], "lang_src": t["lang_src"],
             "lang_src_name": LANG_NAMES.get(t["lang_src"] or "", t["lang_src"] or ""),
             "is_promo": bool(t["is_promo"]), "position": t["position"], "media": by_tweet.get(str(t["id"]), [])}
        if t["is_quote"]:
            quote = d
        else:
            chain.append(d)
    more = conn.execute(
        "SELECT b.id, b.created, b.thread_length, b.media_count, COALESCE(t.text_en, t.text) AS text FROM bookmarks b "
        "LEFT JOIN tweets t ON t.bookmark_id = b.id AND t.position = 0 AND t.is_quote = 0 "
        "WHERE b.author = ? AND b.id <> ? ORDER BY b.bookmark_rank LIMIT 6",
        (b["author"], bid)).fetchall()
    author_total = conn.execute("SELECT COUNT(*) FROM bookmarks WHERE author = ?", (b["author"],)).fetchone()[0]
    return {
        "id": b["id"], "url": b["url"], "author": b["author"], "author_name": b["author_name"],
        "created": b["created"], "thread_length": b["thread_length"], "lang": b["lang"],
        "lang_name": LANG_NAMES.get(b["lang"], b["lang"]), "bookmark_rank": b["bookmark_rank"],
        "tweets": chain, "quote": quote, "gallery": gallery,
        "more_from_author": [{"id": m["id"], "created": m["created"], "thread_length": m["thread_length"],
                              "media_count": m["media_count"], "snippet_html": make_snippet(m["text"] or "", (), 140)}
                             for m in more],
        "author_total": author_total,
    }


def authors(conn: sqlite3.Connection) -> list[dict]:
    rows = conn.execute(
        "SELECT author, MAX(author_name) AS name, COUNT(*) AS n, MAX(created) AS latest, "
        "SUM(thread_length > 1) AS chains, SUM(has_media) AS with_media "
        "FROM bookmarks GROUP BY author ORDER BY n DESC, author COLLATE NOCASE").fetchall()
    return [{"author": r["author"], "name": r["name"] or "", "count": r["n"], "latest": r["latest"],
             "chains": r["chains"], "with_media": r["with_media"]} for r in rows]


def stats(conn: sqlite3.Connection) -> dict:
    one = lambda sql: conn.execute(sql).fetchone()[0]
    langs = conn.execute("SELECT lang, COUNT(*) FROM bookmarks GROUP BY lang ORDER BY 2 DESC").fetchall()
    return {
        "bookmarks": one("SELECT COUNT(*) FROM bookmarks"),
        "chains": one("SELECT COUNT(*) FROM bookmarks WHERE thread_length > 1"),
        "tweets": one("SELECT COUNT(*) FROM tweets WHERE is_quote = 0"),
        "quotes": one("SELECT COUNT(*) FROM tweets WHERE is_quote = 1"),
        "promo_tweets": one("SELECT COUNT(*) FROM tweets WHERE is_promo = 1"),
        "media": one("SELECT COUNT(*) FROM media"),
        "photos": one("SELECT COUNT(*) FROM media WHERE type = 'photo'"),
        "videos": one("SELECT COUNT(*) FROM media WHERE type IN ('video','animated_gif')"),
        "chunks": one("SELECT COUNT(*) FROM chunks"),
        "vectors": one("SELECT COUNT(*) FROM vectors"),
        "authors": one("SELECT COUNT(DISTINCT author) FROM bookmarks"),
        "earliest": one("SELECT MIN(created) FROM bookmarks"),
        "latest": one("SELECT MAX(created) FROM bookmarks"),
        "langs": [{"code": l, "name": LANG_NAMES.get(l, l), "count": n} for l, n in langs],
        "last_ingest": (conn.execute("SELECT value FROM meta WHERE key='last_ingest'").fetchone() or [None])[0],
    }
