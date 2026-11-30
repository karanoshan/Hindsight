import json
import os
import sqlite3
import time

from conftest import item, tw

from hindsight import db
from hindsight.finalise import finalise
from hindsight.ingest import ingest
from hindsight.search import get_bookmark, search


def spanish_item():
    it = item("900", "@nox", [tw("900", "8 alimentos para hombres. 1. Ajo crudo"),
                              tw("901", "2. Ostras frescas")])
    it["quoted"] = {"id": "950", "url": "https://x.com/es_q/status/950", "created": "2026-01-01T00:00:00.000Z",
                    "text": "Hola mundo", "media": []}
    return it


def test_finalise_merges_translation_file_and_script_output(tmp_path):
    exp = tmp_path / "export"
    exp.mkdir()
    raw = [spanish_item()]
    raw[0]["tweets"][1]["text_en"] = "2. Fresh oysters"          # from the export script
    raw[0]["tweets"][1]["lang_src"] = "es"
    (exp / "raw_all.json").write_text(json.dumps(raw), encoding="utf-8")
    (exp / "translations.json").write_text(json.dumps({
        "900": {"text": "8 foods for men. 1. Raw garlic", "from": "es"},
        "950": {"text": "Hello world", "from": "es"}}), encoding="utf-8")
    stats = finalise(exp, download_media=False, log=lambda *_: None)
    assert stats["translated_tweets"] == 3
    out = json.loads((exp / "bookmarks.json").read_text(encoding="utf-8"))[0]
    assert out["tweets"][0]["text_en"].startswith("8 foods") and out["tweets"][0]["lang_src"] == "es"
    assert out["quoted"]["text_en"] == "Hello world"
    assert "Raw garlic" in out["text_en"] and "Ajo crudo" in out["text"]
    saved = json.loads((exp / "translations.json").read_text(encoding="utf-8"))
    assert saved["901"]["text"] == "2. Fresh oysters"            # script translations persist for later runs


def test_finalise_prefers_newest_raw_file(tmp_path):
    exp = tmp_path / "export"
    exp.mkdir()
    old = [item("1", "@a", [tw("1", "old text")])]
    new = [item("1", "@a", [tw("1", "new text")]), item("2", "@b", [tw("2", "brand new")])]
    (exp / "raw_all.json").write_text(json.dumps(old), encoding="utf-8")
    time.sleep(0.05)
    (exp / "raw_sync.json").write_text(json.dumps(new), encoding="utf-8")
    os.utime(exp / "raw_all.json", (time.time() - 100, time.time() - 100))
    finalise(exp, download_media=False, log=lambda *_: None)
    out = json.loads((exp / "bookmarks.json").read_text(encoding="utf-8"))
    assert [o["id"] for o in out] == ["1", "2"] and out[0]["tweets"][0]["text"] == "new text"


def test_translations_are_searchable_and_shown(tmp_path):
    it = spanish_item()
    it["tweets"][0]["text_en"] = "8 foods for men. 1. Raw garlic"
    it["tweets"][0]["lang_src"] = "es"
    c = db.connect(":memory:")
    ingest(c, [it])
    r = search(c, "raw garlic")                                   # English words find the Spanish post
    assert [x["id"] for x in r["results"]] == ["900"]
    assert search(c, "Ajo crudo")["total"] == 1                   # original still searchable
    b = get_bookmark(c, "900")
    assert b["lang"] == "es"                                      # language reflects the original
    assert b["tweets"][0]["text_en"].startswith("8 foods") and b["tweets"][0]["lang_src_name"] == "Spanish"
    assert b["tweets"][1]["text_en"] is None


def test_old_database_is_migrated(tmp_path):
    p = tmp_path / "old.db"
    raw = sqlite3.connect(p)
    raw.execute("CREATE TABLE tweets (id TEXT NOT NULL, bookmark_id TEXT NOT NULL, position INTEGER NOT NULL, "
                "url TEXT, created TEXT, text TEXT, is_quote INTEGER NOT NULL DEFAULT 0, "
                "is_promo INTEGER NOT NULL DEFAULT 0, PRIMARY KEY (bookmark_id, id))")
    raw.commit()
    raw.close()
    c = db.connect(p)
    cols = {r[1] for r in c.execute("PRAGMA table_info(tweets)")}
    assert {"text_en", "lang_src"} <= cols
    assert db.get_meta(c, "schema_version") == str(db.SCHEMA_VERSION)
