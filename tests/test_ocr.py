"""Image text (OCR): cache, search chunks, re-ingest survival, Ask, bookmark page, resumable runs."""
import copy
import json
import threading

import pytest

from hindsight import ask, config, db, ocr
from hindsight.ingest import ingest
from hindsight.search import search

TEXTS = {"100_0.jpg": "PUMPKIN SEEDS CHART\nzinc and cucurbitacin", "700_0.jpg": "Soil pH guide for tomatoes",
         "300_0.jpg": ""}


class FakeOcr:
    model_type = "mobile"
    name = "rapidocr"

    def __init__(self):
        self.calls = []
        self.closed = False

    def engine_key(self, lang_model):
        return f"rapidocr:PP-OCRv5-mobile:{lang_model}"

    def read(self, path, lang_model="ch"):
        self.calls.append((path.name, lang_model))
        return TEXTS.get(path.name, "")

    def close(self):
        self.closed = True


@pytest.fixture
def media_dir(tmp_path):
    d = tmp_path / "media"
    d.mkdir()
    for f in TEXTS:
        (d / f).write_bytes(b"x")
    return d


def test_run_caches_indexes_and_is_resumable(conn, media_dir):
    eng = FakeOcr()
    assert len(ocr.pending(conn, eng)) == 3
    r = ocr.run(conn, eng, media_dir)
    assert r["read"] == 3 and r["with_text"] == 2 and eng.closed
    assert ("300_0.jpg", "devanagari") in eng.calls          # Hindi bookmark -> Devanagari model
    assert ocr.pending(conn, eng) == [] and ocr.coverage(conn)["complete"]
    kinds = conn.execute("SELECT kind, text FROM chunks WHERE bookmark_id = '700'").fetchall()
    assert [k["kind"] for k in kinds].count("image") == 1 and kinds[-1]["text"].startswith("[Image text] Soil pH")
    assert conn.execute("SELECT ocr_text FROM media WHERE file = '700_0.jpg'").fetchone()[0] == TEXTS["700_0.jpg"]
    # keyword search now finds the image-only bookmark by the text in its image
    assert [x["id"] for x in search(conn, "tomatoes")["results"]] == ["700"]
    # a second run does nothing (cached)
    eng2 = FakeOcr()
    assert ocr.run(conn, eng2, media_dir)["images"] == 0 and eng2.calls == []


def test_image_text_survives_reingest_and_goes_to_ask(conn, media_dir, sample_items):
    ocr.run(conn, FakeOcr(), media_dir)
    changed = copy.deepcopy(sample_items)
    changed[0]["tweets"][1]["text"] = "2. Papaya seeds, updated"            # forces bookmark 100 to re-ingest
    assert ingest(conn, changed)["updated"] == 1
    assert [x["id"] for x in search(conn, "cucurbitacin")["results"]] == ["100"]
    assert "[Text in the images]: PUMPKIN SEEDS CHART" in ask.thread_text(conn, "100")
    with conn:
        conn.execute("DELETE FROM bookmarks WHERE id = '700'")                # prune: chunks go with it
    assert conn.execute("SELECT COUNT(*) FROM chunks WHERE bookmark_id = '700'").fetchone()[0] == 0
    assert conn.execute("SELECT COUNT(*) FROM ocr_cache WHERE file = '700_0.jpg'").fetchone()[0] == 1   # cache kept


def test_stop_and_missing_files(conn, media_dir):
    (media_dir / "700_0.jpg").unlink()
    stop = threading.Event()
    eng = FakeOcr()
    orig = eng.read

    def read_then_stop(path, lang_model="ch"):
        stop.set()
        return orig(path, lang_model)
    eng.read = read_then_stop
    r = ocr.run(conn, eng, media_dir, stop=stop)
    assert r["read"] == 1 and r["stopped"]
    r2 = ocr.run(conn, FakeOcr(), media_dir)
    assert r2["missing_files"] == 1                                         # 700_0.jpg isn't on disk


def test_cache_file_survives_a_database_rebuild(tmp_path, sample_items, media_dir):
    from hindsight.ingest import ingest_file
    export = media_dir.parent
    (export / "bookmarks.json").write_text(json.dumps(sample_items), encoding="utf-8")
    with db.connection(tmp_path / "one.db") as c:
        ingest_file(c, export / "bookmarks.json")
        ocr.run(c, FakeOcr(), media_dir)
    saved = json.loads((export / ocr.CACHE_FILE).read_text(encoding="utf-8"))
    assert {r["file"] for r in saved} == set(TEXTS)
    # brand-new database: ingest picks the image text back up, nothing is read again
    with db.connection(tmp_path / "two.db") as c:
        ingest_file(c, export / "bookmarks.json")
        assert [x["id"] for x in search(c, "tomatoes")["results"]] == ["700"]
        eng = FakeOcr()
        assert ocr.run(c, eng, media_dir)["images"] == 0 and eng.calls == []


def test_language_setting(tmp_path):
    assert ocr.parse_lang_models("hi:devanagari, RU:Cyrillic") == {"hi": "devanagari", "ru": "cyrillic"}
    assert ocr.parse_lang_models("") == {}
    assert "ar" not in ocr.parse_lang_models(None)                       # Arabic off by default
    with pytest.raises(ocr.OcrError):
        ocr.parse_lang_models("hi:klingon")
    assert ocr.lang_model("ar") == "ch" and ocr.lang_model("ru", {"ru": "cyrillic"}) == "cyrillic"
    from hindsight import settings_store as ss
    _, errors = ss.validate({"ocr": {"lang_models": "xx"}})
    assert errors and "Extra languages" in errors[0]
    assert ss.validate({"ocr": {"lang_models": "ru:cyrillic"}})[1] == []


def test_sync_reads_images_after_finishing(monkeypatch, tmp_path):
    from hindsight import xsync
    calls = []
    monkeypatch.setattr(xsync, "_export", lambda *a: ([], False))
    monkeypatch.setattr(xsync, "apply_new", lambda *a, **k: calls.append("apply") or {"exported": 0})
    monkeypatch.setattr(xsync, "_read_images_later", lambda *a: calls.append("ocr"))
    (tmp_path / "config.toml").write_text('[embeddings]\nprovider = "none"\n', encoding="utf-8")
    xsync._sync(config.load(tmp_path), None, "new")
    assert calls == ["apply", "ocr"]          # bookmarks + meaning search first, image text afterwards


def test_lang_models_and_create():
    assert ocr.lang_model("hi") == "devanagari" and ocr.lang_model("en") == "ch" and ocr.lang_model(None) == "ch"
    assert ocr.create({"provider": "none"}) is None
    e = ocr.create({"provider": "rapidocr", "threads": 3, "model_type": "server"})
    assert e.threads == 3 and e.engine_key("ch") == "rapidocr:PP-OCRv5-server:ch"
    with pytest.raises(ocr.OcrError):
        ocr.create({"provider": "magic"})


def test_bookmark_page_shows_image_text_and_status_panel(tmp_path, sample_items, media_dir):
    from fastapi.testclient import TestClient
    from hindsight.web.app import create_app
    (tmp_path / "export").mkdir()
    (tmp_path / "export" / "bookmarks.json").write_text(json.dumps(sample_items), encoding="utf-8")
    (tmp_path / "config.toml").write_text('[embeddings]\nprovider = "none"\n[ocr]\nprovider = "rapidocr"\n'
                                          f'[paths]\nmedia_dir = "{media_dir.as_posix()}"\n', encoding="utf-8")
    s = config.load(tmp_path)
    with db.connection(s.db_path) as c:
        ingest(c, sample_items)
        ocr.run(c, FakeOcr(), media_dir)
    client = TestClient(create_app(s))
    page = client.get("/b/700?hl=tomatoes").text
    assert "Text in the image" in page and "<mark>tomatoes</mark>" in page and "Image 1 of 1: Soil pH" in page
    status = client.get("/status").text
    assert 'id="ocr-panel"' in status and "2 with text" in status
    assert client.get("/api/ocr").json()["coverage"]["complete"] is True
    assert client.post("/api/ocr/start").status_code == 403
