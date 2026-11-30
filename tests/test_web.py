import json

import pytest
from fastapi.testclient import TestClient

from hindsight import config, db
from hindsight.ingest import ingest
from hindsight.web.app import create_app


@pytest.fixture
def client(tmp_path, sample_items):
    (tmp_path / "export" / "media").mkdir(parents=True)
    (tmp_path / "export" / "bookmarks.json").write_text(json.dumps(sample_items), encoding="utf-8")
    (tmp_path / "export" / "media" / "100_0.jpg").write_bytes(b"\xff\xd8\xff")
    s = config.load(tmp_path)
    with db.connection(s.db_path) as c:
        ingest(c, sample_items)
    return TestClient(create_app(s))


def test_index_lists_bookmarks(client):
    r = client.get("/")
    assert r.status_code == 200
    assert "<strong>7</strong> bookmarks" in r.text
    assert 'class="card"' in r.text and "/b/100" in r.text
    assert "Keyword" in r.text                                   # mode badge


def test_search_page_highlights_and_filters(client):
    r = client.get("/", params={"q": "garlic"})
    assert "<mark>Garlic</mark>" in r.text and "/b/100?hl=garlic" in r.text
    r = client.get("/", params=[("media", "1"), ("author", "@foodguy")])
    assert "<strong>1</strong> bookmark" in r.text
    assert 'class="chip"' in r.text and "Has images or video" in r.text


def test_partials_and_load_more(client):
    r = client.get("/partials/results", params={"q": "a"})
    assert r.status_code == 200 and "<aside" in r.text and "<html" not in r.text
    r = client.get("/partials/results", params={"page": "2", "only": "items"})
    assert r.status_code == 200 and "<aside" not in r.text


def test_grid_view(client):
    r = client.get("/", params={"view": "grid"})
    assert 'class="tile"' in r.text and "/media/100_0.jpg" in r.text


def test_bookmark_page(client):
    r = client.get("/b/100", params={"hl": "seeds"})
    assert r.status_code == 200
    assert r.text.count('class="tweet') >= 5 and "Promotional follow-up" in r.text
    assert "<mark>seeds</mark>" in r.text and 'data-lb data-src="/media/100_0.jpg"' in r.text
    r = client.get("/b/400")
    assert "Quoted tweet" in r.text and "@indian_bronson" in r.text
    assert client.get("/b/does-not-exist").status_code == 404


def test_hostile_text_never_rendered_as_html(client):
    for path in ("/?q=borax", "/b/500", "/?q=borax&view=grid"):
        body = client.get(path).text
        assert "<script>alert" not in body and "<img src=x" not in body
        assert "&lt;script&gt;" in body


def test_authors_and_status_pages(client):
    r = client.get("/authors")
    assert r.status_code == 200 and r.text.count('class="author-card"') == 7
    r = client.get("/status")
    assert r.status_code == 200 and "Keyword search only" in r.text and "Re-ingest export" in r.text


def test_json_api(client):
    r = client.get("/api/search", params={"q": "一杯"}).json()
    assert r["total"] == 1 and r["results"][0]["id"] == "200"
    assert client.get("/api/facets", params={"q": "seeds"}).json()["total"] == 1
    b = client.get("/api/bookmarks/100").json()
    assert len(b["tweets"]) == 5
    assert client.get("/api/bookmarks/nope").status_code == 404
    assert len(client.get("/api/authors").json()) == 7
    st = client.get("/api/status").json()
    assert st["mode"] == "A" and st["stats"]["bookmarks"] == 7


def test_ingest_requires_custom_header(client):
    assert client.post("/api/ingest").status_code == 403
    r = client.post("/api/ingest", headers={"X-Requested-With": "hindsight"})
    assert r.status_code == 200 and r.json()["unchanged"] == 7


@pytest.fixture
def sem_client(tmp_path, sample_items):
    (tmp_path / "export" / "media").mkdir(parents=True)
    (tmp_path / "export" / "bookmarks.json").write_text(json.dumps(sample_items), encoding="utf-8")
    (tmp_path / "config.toml").write_text('[embeddings]\nprovider = "fake"\n', encoding="utf-8")
    s = config.load(tmp_path)
    with db.connection(s.db_path) as c:
        ingest(c, sample_items)
    return TestClient(create_app(s))


def test_semantic_mode_lifecycle_in_web(sem_client):
    st = sem_client.get("/api/status").json()
    assert st["mode"] == "A" and "isn't built" in st["reason"] and st["embeddings"]["available"]
    assert sem_client.post("/api/embed").status_code == 403
    r = sem_client.post("/api/embed", headers={"X-Requested-With": "hindsight"}).json()
    assert r["ok"] and r["embedded"] > 0
    st = sem_client.get("/api/status").json()
    assert st["mode"] == "B" and st["embeddings"]["coverage"]["complete"]
    page = sem_client.get("/status").text
    assert "Meaning search on" in page and "Test connection" in page


def test_semantic_search_ui(sem_client):
    sem_client.post("/api/embed", headers={"X-Requested-With": "hindsight"})
    body = sem_client.get("/", params={"q": "deworm"}).text
    assert "Similar meaning" in body and "/b/100" in body and 'name="match"' in body
    body = sem_client.get("/", params={"q": "deworm", "match": "keyword"}).text
    assert "Nothing found" in body
    body = sem_client.get("/b/400").text
    assert "Related bookmarks" in body and 'href="/b/100"' in body
    rel = sem_client.get("/api/related/400").json()
    assert rel["results"][0]["id"] == "100"
    t = sem_client.post("/api/providers/test", headers={"X-Requested-With": "hindsight"}).json()
    assert t["embeddings"]["ok"] and t["embeddings"]["dim"] == 10


def test_ingest_also_embeds(sem_client):
    r = sem_client.post("/api/ingest", headers={"X-Requested-With": "hindsight"}).json()
    assert r["unchanged"] == 7 and r["embeddings"]["ok"] and r["embeddings"]["embedded"] > 0


def test_related_api_in_keyword_mode(client):
    r = client.get("/api/related/100")
    assert r.status_code == 409 and r.json()["results"] == []
    assert "Related bookmarks appear here" in client.get("/b/100").text


def test_media_served_and_traversal_blocked(client):
    assert client.get("/media/100_0.jpg").status_code == 200
    assert client.get("/media/..%2Fbookmarks.json").status_code == 404
