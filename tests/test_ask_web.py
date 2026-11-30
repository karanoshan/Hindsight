"""Ask in the web app: search step, streamed answer, follow-ups, saved history, settings, chat test."""
import json

import pytest
from fastapi.testclient import TestClient

from hindsight import ask, config, db, settings_store as ss
from hindsight.ingest import ingest
from hindsight.textutil import render_answer
from hindsight.web.app import create_app
from conftest import FakeChat

H = {"X-Requested-With": "hindsight"}


@pytest.fixture
def client(tmp_path, sample_items):
    (tmp_path / "export" / "media").mkdir(parents=True)
    (tmp_path / "export" / "bookmarks.json").write_text(json.dumps(sample_items), encoding="utf-8")
    (tmp_path / "config.toml").write_text('[embeddings]\nprovider = "none"\n[chat]\nprovider = "fake"\n'
                                          '[ask]\nsources = 2\n', encoding="utf-8")
    s = config.load(tmp_path)
    with db.connection(s.db_path) as c:
        ingest(c, sample_items)
    return TestClient(create_app(s)), tmp_path


def _search(client, query, **kw):
    r = client.post("/api/ask/search", headers=H, json={"query": query, **kw})
    assert r.status_code == 200
    return r.json()


def _answer(client, question, ids, conv=None, query=""):
    r = client.post("/api/ask/answer", headers=H, json={
        "question": question, "source_ids": ids, "conversation_id": conv, "query": query, "filters": {}})
    assert r.status_code == 200 and r.headers["content-type"].startswith("application/x-ndjson")
    return [json.loads(l) for l in r.text.splitlines() if l.strip()]


def test_ask_flow_end_to_end(client):
    c, _ = client
    page = c.get("/ask").text
    assert "Ask your bookmarks" in page and 'id="ask-query"' in page and 'href="/ask"' in page
    assert "Interpret my question" not in page and "this question)" not in page     # no per-question AI options
    assert c.get("/api/status").json()["mode"] == "C"
    assert c.post("/api/ask/search", json={"query": "garlic"}).status_code == 403
    r = _search(c, "bromelain")
    assert {x["id"] for x in r["results"]} == {"100", "400"} and r["results"][0]["snippet_html"]
    assert FakeChat.requests == []                                                   # search never calls the AI
    ids = [x["id"] for x in r["results"]]
    # at most "Results ticked by default" (2 here) per question
    assert c.post("/api/ask/answer", headers=H, json={"question": "q", "source_ids": ids + ["600"]}).status_code == 400
    assert c.post("/api/ask/answer", headers=H, json={"question": "q", "source_ids": []}).status_code == 400
    events = _answer(c, "Tell me about bromelain", ids, query="bromelain")
    assert events[0]["type"] == "start" and events[-1]["type"] == "done"
    assert events[0]["request"]["messages"][-1]["content"].endswith("Question: Tell me about bromelain")
    done = events[-1]
    assert 'class="cite"' in done["html"] and "[99]" not in done["html"]
    cid = done["conversation_id"]
    saved = c.get(f"/ask?c={cid}").text
    assert "Tell me about bromelain" in saved and 'class="cite"' in saved and "Show exactly what was sent" in saved
    assert "Sources from the search “bromelain”" in saved and "Search again to add sources" in saved
    # follow-up: no new sources needed
    e2 = _answer(c, "Which is a thread?", [], conv=cid)
    assert e2[-1]["conversation_id"] == cid and e2[0]["sources"] == []
    assert "Follow-up, using the sources above" in c.get(f"/ask?c={cid}").text
    assert len(c.get(f"/api/ask/conversations/{cid}").json()["messages"]) == 4
    assert c.get("/api/ask/conversations").json()[0]["turns"] == 2
    assert c.delete(f"/api/ask/conversations/{cid}").status_code == 403
    assert c.delete(f"/api/ask/conversations/{cid}", headers=H).json() == {"ok": True}
    assert c.get(f"/ask?c={cid}").status_code == 404


def test_search_works_without_a_chat_provider(client):
    c, root = client
    c.post("/api/settings", headers=H, json={"chat": {"provider": "none"}})
    page = c.get("/ask").text
    assert "AI answers are off" in page and "Searching still works" in page
    assert _search(c, "garlic")["results"]
    r = c.post("/api/ask/answer", headers=H, json={"question": "garlic", "source_ids": ["100"]})
    assert r.status_code == 409


def test_ask_uses_the_settings_provider_only(client):
    c, _ = client
    # a provider/model sent with the request is ignored: Ask always uses Settings → AI answers
    events = _answer(c, "garlic?", ["100"])
    assert events[0]["provider"] == "fake" and events[0]["model"] == "fake-chat"
    r = c.post("/api/ask/answer", headers=H, json={"question": "x", "source_ids": ["100"], "provider": "ollama",
                                                    "model": "llama9"})
    assert [json.loads(l) for l in r.text.splitlines() if l.strip()][0]["provider"] == "fake"


def test_ask_settings_prompt_default_and_custom(client):
    c, root = client
    page = c.get("/settings").text
    assert 'data-type="longtext"' in page and "Reset to default" in page and "research assistant" in page
    assert "Results ticked by default" in page and "Interpret my question" not in page
    # saving the unchanged default stores nothing (so improvements to the default still apply)
    ok = c.post("/api/settings", headers=H, json={"ask": {"system_prompt": ask.DEFAULT_SYSTEM_PROMPT, "sources": 6}})
    assert ok.status_code == 200
    cfg = ss.current(root)
    assert "system_prompt" not in cfg.get("ask", {}) and cfg["ask"]["sources"] == 6
    c.post("/api/settings", headers=H, json={"ask": {"system_prompt": "Line one\nLine \"two\""}})
    assert ss.current(root)["ask"]["system_prompt"] == 'Line one\nLine "two"'          # round-trips through TOML
    bad = c.post("/api/settings", headers=H, json={"ask": {"sources": 50}})
    assert bad.status_code == 400
    _answer(c, "garlic?", ["100"])
    assert FakeChat.requests[-1]["system"] == 'Line one\nLine "two"'


def test_chat_test_endpoint_and_status(client):
    c, _ = client
    r = c.post("/api/chat/test", headers=H).json()
    assert r["chat"]["ok"] and r["chat"]["model"] == "fake-chat"
    status = c.get("/status").text
    assert "Test chat connection" in status and "Reranker" in status and "Vector index" not in status  # no embeddings here


def test_render_answer_is_safe_and_links_citations():
    srcs = {1: {"id": "100", "author": "@a", "created": "2026-01-02"}}
    h = render_answer("## Title\n\n<script>x</script> **bold** [1] [7]\n\n- one [1]\n- two", srcs)
    assert "<script>" not in h and "&lt;script&gt;" in h
    assert '<a class="cite" href="/b/100"' in h and "[7]" in h and "<h4>Title</h4>" in h
    assert "<ul><li>one" in h and "<strong>bold</strong>" in h
