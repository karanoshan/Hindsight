import json
import tomllib

import pytest
from fastapi.testclient import TestClient

from hindsight import config, db, settings_store as ss
from hindsight.ingest import ingest
from hindsight.web.app import create_app

H = {"X-Requested-With": "hindsight"}


def test_validate_coerces_and_rejects():
    clean, errors = ss.validate({"embeddings": {"provider": "ollama", "min_similarity": "0.5"},
                                 "x": {"headless": "on", "limit": "25"}})
    assert not errors and clean["embeddings"]["min_similarity"] == 0.5 and clean["x"] == {"headless": True, "limit": 25}
    _, errors = ss.validate({"embeddings": {"provider": "magic"}, "server": {"port": "80"}, "nope": {}})
    assert any("choose one of" in e for e in errors) and any("Port" in e for e in errors)
    assert any("unknown section" in e for e in errors)


def test_save_writes_backup_and_round_trips(tmp_path):
    (tmp_path / "config.toml").write_text('[embeddings]\nprovider = "fastembed"\nmodel = "m"\n', encoding="utf-8")
    cfg, errors, restart = ss.save(tmp_path, {"embeddings": {"provider": "ollama", "base_url": "http://h:1"},
                                              "chat": {"model": 'quote " test'}})
    assert not errors and not restart
    assert (tmp_path / "config.toml.bak").exists()
    loaded = tomllib.loads((tmp_path / "config.toml").read_text(encoding="utf-8"))
    assert loaded["embeddings"] == {"provider": "ollama", "model": "m", "base_url": "http://h:1"}
    assert loaded["chat"]["model"] == 'quote " test'
    _, _, restart = ss.save(tmp_path, {"server": {"port": 9000}})
    assert restart


def test_secrets_storage_and_env_precedence(tmp_path, monkeypatch):
    monkeypatch.delenv("MY_KEY", raising=False)
    assert ss.secret_status(tmp_path, "MY_KEY") == "missing"
    ss.set_secret(tmp_path, "MY_KEY", "sk-saved")
    assert ss.get_secret(tmp_path, "MY_KEY") == "sk-saved" and ss.secret_status(tmp_path, "MY_KEY") == "saved"
    monkeypatch.setenv("MY_KEY", "sk-env")
    assert ss.get_secret(tmp_path, "MY_KEY") == "sk-env" and ss.secret_status(tmp_path, "MY_KEY") == "environment"
    ss.set_secret(tmp_path, "MY_KEY", "")
    assert "MY_KEY" not in ss.load_secrets(tmp_path)
    with pytest.raises(ValueError):
        ss.set_secret(tmp_path, "bad name!", "x")


@pytest.fixture
def app_client(tmp_path, sample_items):
    (tmp_path / "export" / "media").mkdir(parents=True)
    (tmp_path / "export" / "bookmarks.json").write_text(json.dumps(sample_items), encoding="utf-8")
    (tmp_path / "config.toml").write_text('[embeddings]\nprovider = "none"\n', encoding="utf-8")
    s = config.load(tmp_path)
    with db.connection(s.db_path) as c:
        ingest(c, sample_items)
    return TestClient(create_app(s)), tmp_path


def test_settings_page_and_save_switches_mode(app_client):
    client, root = app_client
    page = client.get("/settings").text
    assert "Your X bookmarks" in page and "Meaning search (embeddings)" in page and 'data-key="provider"' in page
    assert client.get("/api/status").json()["mode"] == "A"
    assert client.post("/api/settings", json={"embeddings": {"provider": "fake"}}).status_code == 403
    bad = client.post("/api/settings", headers=H, json={"embeddings": {"provider": "nope"}})
    assert bad.status_code == 400
    ok = client.post("/api/settings", headers=H, json={"embeddings": {"provider": "fake"},
                                                       "_secrets": {"OPENAI_API_KEY": "sk-test"}}).json()
    assert ok["ok"] and ok["mode"] == "A" and "isn't built" in ok["reason"]   # reloaded live, needs embedding
    client.post("/api/embed", headers=H)
    assert client.get("/api/status").json()["mode"] == "B"
    assert "sk-test" not in (root / "config.toml").read_text(encoding="utf-8")
    assert ss.load_secrets(root)["OPENAI_API_KEY"] == "sk-test"


def test_sync_endpoints_without_login(app_client):
    client, _ = app_client
    st = client.get("/api/sync").json()
    assert st["connected"] is False and st["job"]["state"] in ("idle", "done", "error")
    for mode in ("new", "full"):
        r = client.post(f"/api/sync/{mode}", headers=H)
        assert r.status_code == 409 and ("Connect" in r.json()["message"] or "Playwright" in r.json()["message"])
    assert client.post("/api/sync/new").status_code == 403
    assert client.post("/api/sync/start", headers=H).status_code == 404
    assert client.post("/api/sync/explode", headers=H).status_code == 404
    page = client.get("/settings").text
    assert "Get new bookmarks" in page and "Full sync" in page and "Last synced" in page
