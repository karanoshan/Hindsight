import copy
from pathlib import Path

import pytest

from hindsight import config, db, vectors
from hindsight.ingest import ingest
from hindsight.providers import ProviderError, create_embedder
from hindsight.runtime import Runtime, Semantic
from hindsight.search import related, search
from conftest import FakeEmbedder  # the instance pytest loaded (and registered as "fake")


def ids(r):
    return [x["id"] for x in r["results"]]


@pytest.fixture
def emb(tmp_path):
    return create_embedder({"provider": "fake"}, tmp_path)


@pytest.fixture
def sem(conn, emb):
    vectors.embed_missing(conn, emb)
    return Semantic(emb, vectors.get_index(conn, f"mem-{id(conn)}", emb.key))


def test_embed_missing_is_incremental_and_skips_empty(conn, emb):
    r = vectors.embed_missing(conn, emb)
    chunk_count = conn.execute("SELECT COUNT(*) FROM chunks").fetchone()[0]
    assert r["embedded"] == chunk_count - 1          # the image-only bookmark has an empty chunk
    assert vectors.embed_missing(conn, emb)["embedded"] == 0
    assert vectors.coverage(conn, emb.key)["complete"]
    assert vectors.embed_missing(conn, emb, rebuild=True)["embedded"] == r["embedded"]


def test_changed_bookmark_reembeds_only_its_chunks(conn, emb, sample_items):
    vectors.embed_missing(conn, emb)
    changed = copy.deepcopy(sample_items)
    changed[4]["tweets"][0]["text"] = "borax and garlic now"
    ingest(conn, changed)
    r = vectors.embed_missing(conn, emb)
    assert r["embedded"] == 1                          # only bookmark 500's single chunk
    orphans = conn.execute("SELECT COUNT(*) FROM vectors WHERE chunk_id NOT IN (SELECT id FROM chunks)").fetchone()[0]
    assert orphans == 0


def test_meaning_match_without_shared_words(conn, sem):
    r = search(conn, "deworm", semantic=sem)          # 'deworm' appears in no bookmark
    assert r["match"] == "hybrid" and ids(r) == ["100"]
    assert r["results"][0]["match"] == "meaning" and "<mark>" not in r["results"][0]["snippet_html"]
    assert search(conn, "deworm", semantic=sem, match="keyword")["total"] == 0


def test_cross_language_meaning(conn, sem):
    r = search(conn, "大蒜", semantic=sem)              # Chinese 'garlic'
    assert set(ids(r)) == {"100", "600"}             # English 'Garlic' thread + Spanish 'Ajo'
    assert all(x["match"] == "meaning" for x in r["results"])


def test_hybrid_marks_both_and_ranks_them_first(conn, sem):
    r = search(conn, "bromelain", semantic=sem)
    assert set(ids(r)) == {"100", "400"}
    assert {x["match"] for x in r["results"]} == {"both"}
    r = search(conn, "garlic", semantic=sem)
    assert r["results"][0]["id"] == "100" and r["results"][0]["match"] == "both"
    assert "600" in ids(r) and r["results"][-1]["match"] == "meaning"


def test_meaning_only_and_floor(conn, sem):
    r = search(conn, "pineapple", semantic=sem, match="meaning")
    assert set(ids(r)) == {"100", "400"}
    assert all(x["similarity"] >= sem.embedder.min_similarity for x in r["results"])


def test_provider_failure_falls_back_to_keyword(conn, sem):
    FakeEmbedder.fail = True
    r = search(conn, "garlic", semantic=sem)
    assert r["match"] == "keyword" and "exploded" in r["semantic_error"]
    assert ids(r) == ["100"]


def test_filters_apply_to_meaning_results(conn, sem):
    from hindsight.search import Filters
    r = search(conn, "大蒜", Filters(langs=["es"]), semantic=sem)
    assert ids(r) == ["600"]


def test_related_bookmarks(conn, sem):
    rel = related(conn, "400", sem)
    assert [x["id"] for x in rel][:1] == ["100"]       # shares pineapple/bromelain
    assert "400" not in [x["id"] for x in rel]
    assert related(conn, "400", None) == []


def test_index_cache_reloads_after_change(conn, emb):
    vectors.embed_missing(conn, emb)
    key = f"mem-{id(conn)}"
    a = vectors.get_index(conn, key, emb.key, "numpy")
    assert vectors.get_index(conn, key, emb.key, "numpy") is a
    conn.execute("DELETE FROM vectors WHERE chunk_id = (SELECT MIN(chunk_id) FROM vectors)")
    b = vectors.get_index(conn, key, emb.key, "numpy")
    assert b is not a and b.size == a.size - 1


def test_sqlite_vec_matches_numpy_and_follows_changes(conn, emb):
    if not db.has_vec(conn):
        pytest.skip("sqlite-vec not installed")
    vectors.embed_missing(conn, emb)
    vi = vectors.get_index(conn, "k", emb.key, "sqlite-vec")
    ni = vectors.get_index(conn, "k", emb.key, "numpy")
    assert vi.backend == "sqlite-vec" and ni.backend == "numpy" and vi.size == ni.size
    # the fake embedder gives several bookmarks identical vectors, so compare scores (tied ids may swap)
    sims = lambda hits: [round(x[1], 4) for x in hits]
    for q in ("garlic", "parasite worm", "水"):
        qv = emb.embed_query(q)
        a, b = vi.search(qv, 5, 0.3), ni.search(qv, 5, 0.3)
        assert sims(a) == sims(b) and a[0][0] == b[0][0]
    assert sims(vi.related("100")) == sims(ni.related("100"))
    # pruning a bookmark (cascade) and rebuilding are picked up on the next search
    with conn:
        conn.execute("DELETE FROM bookmarks WHERE id = '100'")
    vi2 = vectors.get_index(conn, "k", emb.key, "sqlite-vec")
    assert vi2.size < vi.size
    assert all(h[0] != "100" for h in vi2.search(emb.embed_query("garlic"), 10, -1.0))
    table = vectors.vec_table(emb.key)
    assert conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0] == vi2.size
    vectors.embed_missing(conn, emb, rebuild=True)
    vi3 = vectors.get_index(conn, "k", emb.key, "sqlite-vec")
    assert conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0] == vi3.size


def test_reranker_reorders_top_results_caches_and_falls_back(conn, tmp_path):
    from hindsight.providers import create_reranker
    from conftest import FakeReranker
    rr = create_reranker({"provider": "fake", "top_n": 5}, tmp_path)
    q = "bromelain pineapple pineapple"
    plain = search(conn, q, sort="relevance")
    r = search(conn, q, sort="relevance", reranker=rr)
    assert r["reranked"] and r["rerank_error"] is None
    assert {x["id"] for x in r["results"]} == {x["id"] for x in plain["results"]}
    scores = [x["rerank_score"] for x in r["results"] if x["rerank_score"] is not None]
    assert scores == sorted(scores, reverse=True)
    calls = FakeReranker.calls
    search(conn, q, sort="relevance", reranker=rr)
    assert FakeReranker.calls == calls                   # cached
    FakeReranker.fail = True
    bad = search(conn, "bromelain", sort="relevance", reranker=rr)
    assert not bad["reranked"] and "exploded" in bad["rerank_error"] and bad["results"]
    assert not search(conn, q, sort="newest", reranker=rr)["reranked"]   # only relevance order is reranked
    assert rr.use_for == "ask" and not rr.for_search()


def test_embedding_text_adds_thread_context():
    assert vectors.embedding_text("2. Papaya", 1, "7 FOODS\n1. Pumpkin") == "7 FOODS\n2. Papaya"
    assert vectors.embedding_text("7 FOODS more", 0, "7 FOODS") == "7 FOODS more"


def test_model_family_prefixes(tmp_path):
    e5 = create_embedder({"provider": "fastembed", "model": "intfloat/multilingual-e5-large"}, tmp_path)
    assert e5.query_prefix == "query: " and e5.document_prefix == "passage: " and e5.min_similarity == 0.78
    mini = create_embedder({"provider": "fastembed"}, tmp_path)
    assert mini.query_prefix == "" and mini.key.startswith("fastembed:sentence-transformers/")
    with pytest.raises(ProviderError, match="Unknown embeddings provider 'nope'"):
        create_embedder({"provider": "nope"}, tmp_path)


# ---------------------------------------------------------------- runtime modes
def _settings(tmp_path: Path, embeddings: str) -> config.Settings:
    (tmp_path / "config.toml").write_text(embeddings, encoding="utf-8")
    return config.load(tmp_path)


def test_runtime_modes(tmp_path, sample_items):
    s = _settings(tmp_path, '[embeddings]\nprovider = "none"\n')
    with db.connection(s.db_path) as c:
        ingest(c, sample_items)
        assert Runtime(s).mode(c)[0] == "A"

        s2 = _settings(tmp_path, '[embeddings]\nprovider = "fake"\n')
        rt = Runtime(s2)
        mode, why = rt.mode(c)
        assert mode == "A" and "isn't built" in why
        vectors.embed_missing(c, rt.embedder)
        assert rt.mode(c)[0] == "B"

        down = Runtime(_settings(tmp_path, '[embeddings]\nprovider = "fake"\ndown = true\n'))
        mode, why = down.mode(c)
        assert mode == "A" and "fake provider is down" in why

        bad = Runtime(_settings(tmp_path, '[embeddings]\nprovider = "nope"\n'))
        mode, why = bad.mode(c)
        assert mode == "A" and "Unknown embeddings provider" in why
