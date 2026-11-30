"""Sync modes: 'new' adds without removing; 'full' replaces and prunes, but only when everything succeeds."""
import json
import os
import time

import pytest
from conftest import item, tw

from hindsight import config, db, xsync
from hindsight.finalise import finalise


def _b(id, text="hello"):
    return item(id, "@u", [tw(id, text)])


def _raw(items):
    """Raw export shape (what the in-page script produces): no combined text/images yet."""
    return [{k: v for k, v in it.items() if k not in ("text", "images")} for it in items]


def _write(path, items, age=0):
    path.write_text(json.dumps(_raw(items)), encoding="utf-8")
    t = time.time() - age
    os.utime(path, (t, t))


@pytest.fixture
def site(tmp_path):
    exp = tmp_path / "export"
    exp.mkdir()
    (tmp_path / "config.toml").write_text('[embeddings]\nprovider = "none"\n', encoding="utf-8")
    s = config.load(tmp_path)
    _write(exp / "raw_sync.json", [_b("1"), _b("2"), _b("3"), _b("4")], age=100)
    finalise(exp, download_media=False, log=lambda *_: None)
    with db.connection(s.db_path) as c:
        from hindsight.ingest import ingest_file
        ingest_file(c, s.export_file)
    return s


def _ids(s):
    with db.connection(s.db_path) as c:
        return {r[0] for r in c.execute("SELECT id FROM bookmarks")}


def test_finalise_merges_newest_first_and_honours_parts(tmp_path):
    _write(tmp_path / "raw_old.json", [_b("1", "old text"), _b("2")], age=100)
    _write(tmp_path / "raw_new_x.json", [_b("9"), _b("1", "new text")])
    finalise(tmp_path, download_media=False, log=lambda *_: None)
    out = json.loads((tmp_path / "bookmarks.json").read_text(encoding="utf-8"))
    assert [i["id"] for i in out] == ["9", "1", "2"]          # newest file first, no duplicates
    assert out[1]["tweets"][0]["text"] == "new text"            # newer copy wins
    finalise(tmp_path, download_media=False, log=lambda *_: None, parts=[tmp_path / "raw_old.json"])
    assert [i["id"] for i in json.loads((tmp_path / "bookmarks.json").read_text(encoding="utf-8"))] == ["1", "2"]


def test_new_mode_adds_without_removing(site):
    res = xsync.apply_new(site, _raw([_b("5")]))
    assert _ids(site) == {"1", "2", "3", "4", "5"} and res["ingest"]["added"] == 1
    assert list(site.export_file.parent.glob("raw_new_*.json"))
    with db.connection(site.db_path) as c:
        last = xsync.last_sync(c)
    assert last["mode"] == "new" and last["added"] == 1 and last["removed"] == 0


def test_new_mode_with_nothing_new_changes_nothing(site):
    res = xsync.apply_new(site, [])
    assert res["exported"] == 0 and _ids(site) == {"1", "2", "3", "4"}
    assert not list(site.export_file.parent.glob("raw_new_*.json"))


def test_full_mode_prunes_after_success_and_backs_up(site):
    exp = site.export_file.parent
    _write(exp / "raw_new_1.json", [_b("5")])
    res = xsync.apply_full(site, _raw([_b("6"), _b("1"), _b("2"), _b("3")]))
    assert _ids(site) == {"6", "1", "2", "3"}       # 4 removed; 5 (older raw file only) not merged back in
    assert res["ingest"]["removed"] == 1 and res["ingest"]["added"] == 1
    assert [p.name for p in exp.glob("raw_*.json")] == ["raw_sync.json"]
    assert not (exp / xsync.PENDING).exists()
    backup = next((exp / "backup").iterdir())
    assert {p.name for p in backup.iterdir()} == {"raw_sync.json", "raw_new_1.json", "bookmarks.json"}
    with db.connection(site.db_path) as c:
        assert xsync.last_sync(c)["mode"] == "full" and xsync.last_sync(c)["removed"] == 1


def test_full_mode_failure_keeps_everything(site, monkeypatch):
    exp = site.export_file.parent
    before = site.export_file.read_text(encoding="utf-8")

    def boom(*a, **k):
        raise RuntimeError("disk on fire")
    monkeypatch.setattr(xsync, "ingest_file", boom)
    with pytest.raises(RuntimeError, match="disk on fire"):
        xsync.apply_full(site, _raw([_b("1"), _b("2"), _b("3")]))
    assert _ids(site) == {"1", "2", "3", "4"}
    assert site.export_file.read_text(encoding="utf-8") == before
    assert (exp / "raw_sync.json").exists() and not (exp / xsync.PENDING).exists()
    with db.connection(site.db_path) as c:
        assert xsync.last_sync(c) is None


@pytest.mark.parametrize("items", [[], [_b("1")]])
def test_full_mode_refuses_empty_or_truncated_listing(site, items):
    with pytest.raises(RuntimeError, match="Nothing was|nothing was"):
        xsync.apply_full(site, _raw(items))
    assert _ids(site) == {"1", "2", "3", "4"}
    assert not (site.export_file.parent / "backup").exists()


# ---------------------------------------------------------------- stopping a sync early
def _fake_export(monkeypatch, items, stopped, seen=None):
    def fake(s, mode, known):
        if seen is not None:
            seen["known"] = list(known)
        return _raw(items), stopped
    monkeypatch.setattr(xsync, "_export", fake)
    monkeypatch.setattr(xsync, "_read_images_later", lambda *a: None)


def test_stop_needs_a_running_sync():
    assert xsync.request_stop()[0] is False


def test_stopped_get_new_saves_what_is_done_and_next_run_carries_on(site, monkeypatch):
    _fake_export(monkeypatch, [_b("9"), _b("8")], stopped=True)
    r = xsync._sync(site, None, "new")
    assert r["stopped"] and _ids(site) == {"1", "2", "3", "4", "8", "9"}          # saved end to end
    with db.connection(site.db_path) as c:
        assert xsync.last_sync(c)["stopped"] is True
        # the next Get new must not stop early at the bookmarks this run saved
        known = xsync.known_for_new(c, site.export_file.parent)
    assert "9" not in known and "8" not in known and "1" in known
    seen = {}
    _fake_export(monkeypatch, [_b("7")], stopped=False, seen=seen)
    xsync._sync(site, None, "new")
    assert "9" not in seen["known"] and _ids(site) >= {"7", "8", "9"}
    with db.connection(site.db_path) as c:
        assert "9" in xsync.known_for_new(c, site.export_file.parent)          # caught up: back to normal
        assert xsync.last_sync(c)["stopped"] is False


def test_stopped_full_sync_removes_nothing(site, monkeypatch):
    _fake_export(monkeypatch, [_b("1"), _b("5")], stopped=True)                # only 2 of the list reached
    r = xsync._sync(site, None, "full")
    assert r["stopped"] and _ids(site) == {"1", "2", "3", "4", "5"}             # nothing pruned, 5 added
    assert not (site.export_file.parent / "backup").exists()
    with db.connection(site.db_path) as c:
        assert xsync.last_sync(c)["mode"] == "full" and xsync.last_sync(c)["stopped"] is True


def test_stop_request_while_running(monkeypatch):
    monkeypatch.setitem(xsync._job, "state", "running")
    monkeypatch.setitem(xsync._job, "kind", "sync-new")
    monkeypatch.setitem(xsync._job, "phase", "save")
    assert xsync.request_stop()[0] is False                                     # saving already: let it finish
    monkeypatch.setitem(xsync._job, "phase", "export")
    assert xsync.request_stop() == (True, "Stopping") and xsync._stop.is_set() and xsync.job()["stopping"]
    xsync._stop.clear()
