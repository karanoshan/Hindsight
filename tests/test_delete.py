"""Deleting a bookmark: gone everywhere, stays gone on update syncs and re-ingests, back after a Full sync."""
import copy
import json

import pytest
from fastapi.testclient import TestClient

from hindsight import config, db, ocr, xsync
from hindsight.delete import DELETED_FILE, clear_deleted, delete_bookmark, deleted_ids
from hindsight.ingest import ingest_file
from hindsight.search import search
from test_ocr import FakeOcr, TEXTS

H = {"X-Requested-With": "hindsight"}


@pytest.fixture
def site(tmp_path, sample_items):
    exp = tmp_path / "export"
    media = exp / "media"
    media.mkdir(parents=True)
    for f in TEXTS:
        (media / f).write_bytes(b"x")
    items = copy.deepcopy(sample_items)
    # bookmark 600 quotes the same image as 100, so that file must survive deleting 100
    items[5]["images"] = [dict(items[0]["images"][0])]
    (exp / "bookmarks.json").write_text(json.dumps(items), encoding="utf-8")
    (exp / "raw_sync.json").write_text(json.dumps(items), encoding="utf-8")
    (exp / "raw_new_1.json").write_text(json.dumps(items[6:]), encoding="utf-8")
    (tmp_path / "config.toml").write_text('[embeddings]\nprovider = "none"\n', encoding="utf-8")
    s = config.load(tmp_path)
    with db.connection(s.db_path) as c:
        ingest_file(c, s.export_file)
        ocr.run(c, FakeOcr(), media)
    return s


def _ids_in(path):
    return {str(i["id"]) for i in json.loads(path.read_text(encoding="utf-8"))}


def test_delete_removes_it_everywhere(site):
    exp, media = site.export_file.parent, site.media_dir
    with db.connection(site.db_path) as c:
        assert [x["id"] for x in search(c, "tomatoes")["results"]] == ["700"]
        r = delete_bookmark(c, "700", site.export_file, media)
        assert r["image_files"] == 1 and set(r["export_files"]) == {"bookmarks.json", "raw_sync.json", "raw_new_1.json"}
        assert search(c, "tomatoes")["results"] == []
        assert c.execute("SELECT COUNT(*) FROM bookmarks WHERE id = '700'").fetchone()[0] == 0
        assert c.execute("SELECT COUNT(*) FROM chunks_fts WHERE bookmark_id = '700'").fetchone()[0] == 0
        assert c.execute("SELECT COUNT(*) FROM ocr_cache WHERE file = '700_0.jpg'").fetchone()[0] == 0
        assert delete_bookmark(c, "700", site.export_file, media) is None          # already gone
    assert not (media / "700_0.jpg").exists()
    for f in ("bookmarks.json", "raw_sync.json", "raw_new_1.json"):
        assert "700" not in _ids_in(exp / f)
    assert "700_0.jpg" not in {r["file"] for r in json.loads((exp / ocr.CACHE_FILE).read_text(encoding="utf-8"))}
    assert deleted_ids(exp) == {"700"}


def test_shared_image_is_kept(site):
    with db.connection(site.db_path) as c:
        r = delete_bookmark(c, "100", site.export_file, site.media_dir)
    assert r["image_files"] == 0 and (site.media_dir / "100_0.jpg").exists()


def test_stays_deleted_on_reingest_and_update_sync_but_full_sync_restores(site, sample_items, monkeypatch):
    exp = site.export_file.parent
    with db.connection(site.db_path) as c:
        delete_bookmark(c, "500", site.export_file, site.media_dir)
        # even if an export file still had it, a normal ingest leaves it out
        (exp / "raw_old.json").write_text(json.dumps(sample_items), encoding="utf-8")
        ingest_file(c, exp / "raw_old.json")
        assert c.execute("SELECT COUNT(*) FROM bookmarks WHERE id = '500'").fetchone()[0] == 0
    # "Get new bookmarks" treats it as already saved, so it isn't fetched again
    seen = {}
    monkeypatch.setattr(xsync, "_export", lambda s, mode, known: (seen.setdefault("known", known) and [], False))
    monkeypatch.setattr(xsync, "apply_new", lambda *a, **k: {"exported": 0})
    monkeypatch.setattr(xsync, "_read_images_later", lambda *a: None)
    xsync._sync(site, None, "new")
    assert "500" in seen["known"]
    # a Full sync (still bookmarked on X) brings it back and clears the list
    xsync.apply_full(site, json.loads(json.dumps(sample_items)))
    with db.connection(site.db_path) as c:
        assert c.execute("SELECT COUNT(*) FROM bookmarks WHERE id = '500'").fetchone()[0] == 1
    assert deleted_ids(exp) == set() and not (exp / DELETED_FILE).exists()


def test_delete_button_and_api(site, monkeypatch):
    from hindsight.web.app import create_app
    client = TestClient(create_app(site))
    page = client.get("/b/400").text
    assert 'data-delete-bookmark="400"' in page and ">Delete</button>" in page
    assert client.post("/api/bookmarks/400/delete").status_code == 403
    monkeypatch.setattr(xsync, "job", lambda: {"state": "running"})
    assert client.post("/api/bookmarks/400/delete", headers=H).status_code == 409
    monkeypatch.undo()
    r = client.post("/api/bookmarks/400/delete", headers=H).json()
    assert r["ok"] and r["author"] == "@peyton"
    gone = client.get("/b/400")
    assert gone.status_code == 404 and "deleted from the app" in gone.text
    assert client.post("/api/bookmarks/400/delete", headers=H).status_code == 404
    clear_deleted(site.export_file.parent)
