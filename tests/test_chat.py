"""Chat providers tested against local stand-ins: an OpenAI-compatible server (SSE), Ollama (NDJSON) and
the Anthropic Messages API (SSE, through the official SDK). No network or API key needed."""
import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from hindsight.providers import ProviderError, create_chat

SEEN = {}


def _sse(event, data):
    return f"event: {event}\ndata: {json.dumps(data)}\n\n".encode()


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def _json(self, code, obj):
        body = json.dumps(obj).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _stream(self, chunks, ctype):
        body = b"".join(chunks)
        self.send_response(200)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        if self.path == "/api/tags":
            return self._json(200, {"models": [{"name": "qwen2.5:14b"}]})
        if self.path == "/v1/models":
            if self.headers.get("Authorization") != "Bearer sk-test":
                return self._json(401, {"error": {"message": "bad key"}})
            return self._json(200, {"object": "list", "data": [
                {"id": "models/gemini-zeta-pro"}, {"id": "models/gemini-zeta-flash"},
                {"id": "models/gemini-embedding-009"}, {"id": "models/imagen-9"}]})
        self._json(404, {"error": "not found"})

    def do_POST(self):
        payload = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        SEEN["path"], SEEN["payload"], SEEN["headers"] = self.path, payload, dict(self.headers)
        if self.path == "/v1/chat/completions":
            if self.headers.get("Authorization") != "Bearer sk-test":
                return self._json(401, {"error": {"message": "bad key"}})
            filt = "filter me" in payload["messages"][-1]["content"]
            parts = [b'data: {"model":"m-1","choices":[{"delta":{"content":"Hel"}}]}\n\n',
                     b'data: {"choices":[{"delta":{"content":"lo [1]"}}]}\n\n',
                     ('data: {"choices":[{"delta":{},"finish_reason":"%s"}],'
                      '"usage":{"prompt_tokens":5,"completion_tokens":2}}\n\n' % ("content_filter" if filt else "stop")).encode(),
                     b"data: [DONE]\n\n"]
            return self._stream(parts, "text/event-stream")
        if self.path == "/v1/embeddings":
            data = [{"index": i, "embedding": [1.0, float(i), 0.0]} for i in range(len(payload["input"]))]
            return self._json(200, {"data": data})
        if self.path == "/api/chat":
            lines = [{"message": {"content": "Local "}, "done": False},
                     {"message": {"content": "answer"}, "done": True, "done_reason": "stop", "model": "qwen2.5:14b",
                      "prompt_eval_count": 7, "eval_count": 2}]
            return self._stream([(json.dumps(x) + "\n").encode() for x in lines], "application/x-ndjson")
        if self.path.startswith("/v1/messages"):
            if "sk-ant-test" not in (self.headers.get("x-api-key"), self.headers.get("Authorization", "")[7:]):
                return self._json(401, {"type": "error", "error": {"type": "authentication_error", "message": "bad"}})
            refuse = "refuse me" in json.dumps(payload["messages"])
            msg = {"id": "msg_1", "type": "message", "role": "assistant", "model": payload["model"], "content": [],
                   "stop_reason": None, "stop_sequence": None,
                   "usage": {"input_tokens": 11, "output_tokens": 0, "cache_read_input_tokens": 0}}
            ev = [_sse("message_start", {"type": "message_start", "message": msg}),
                  _sse("content_block_start", {"type": "content_block_start", "index": 0,
                                               "content_block": {"type": "text", "text": ""}}),
                  _sse("content_block_delta", {"type": "content_block_delta", "index": 0,
                                               "delta": {"type": "text_delta", "text": "Claude says"}}),
                  _sse("content_block_delta", {"type": "content_block_delta", "index": 0,
                                               "delta": {"type": "text_delta", "text": " hi [1]"}}),
                  _sse("content_block_stop", {"type": "content_block_stop", "index": 0}),
                  _sse("message_delta", {"type": "message_delta",
                                         "delta": {"stop_reason": "refusal" if refuse else "end_turn", "stop_sequence": None},
                                         "usage": {"output_tokens": 4}}),
                  _sse("message_stop", {"type": "message_stop"})]
            return self._stream(ev, "text/event-stream")
        self._json(404, {"error": "not found"})

    def log_message(self, *a):
        pass


@pytest.fixture(scope="module")
def server():
    srv = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{srv.server_address[1]}"
    srv.shutdown()


MSGS = [{"role": "user", "content": "question"}]


def _events(chat, system="SYS", msgs=MSGS):
    evs = list(chat.stream(system, msgs))
    return "".join(e["text"] for e in evs if e["type"] == "text"), evs[-1]


def test_openai_compat_streams_and_sends_exactly_what_it_was_given(server, tmp_path, monkeypatch):
    monkeypatch.setenv("TEST_KEY", "sk-test")
    c = create_chat({"provider": "openai_compat", "model": "m-1", "base_url": f"{server}/v1",
                     "api_key_env": "TEST_KEY", "temperature": 0.3}, tmp_path)
    assert c.available() == (True, "ok")
    text, done = _events(c)
    assert text == "Hello [1]" and done["stop_reason"] == "stop" and done["usage"] == {"input": 5, "output": 2}
    assert SEEN["payload"]["messages"] == [{"role": "system", "content": "SYS"}, *MSGS]
    assert SEEN["payload"]["temperature"] == 0.3 and SEEN["payload"]["stream"] is True
    _, done = _events(c, msgs=[{"role": "user", "content": "filter me"}])
    assert done["refusal"]["category"] == "content_filter"


def test_openai_compat_key_errors(server, tmp_path, monkeypatch):
    monkeypatch.delenv("NOPE_KEY", raising=False)
    c = create_chat({"provider": "openai_compat", "base_url": "https://api.example.com/v1",
                     "api_key_env": "NOPE_KEY"}, tmp_path)
    assert c.available()[0] is False and "NOPE_KEY" in c.available()[1]
    monkeypatch.setenv("BAD_KEY", "sk-wrong")
    bad = create_chat({"provider": "openai_compat", "base_url": f"{server}/v1", "api_key_env": "BAD_KEY"}, tmp_path)
    with pytest.raises(ProviderError, match="401"):
        _events(bad)


def test_ollama_streams_with_large_context(server, tmp_path):
    c = create_chat({"provider": "ollama", "model": "qwen2.5:14b", "base_url": server}, tmp_path)
    assert c.available() == (True, "ok")
    text, done = _events(c)
    assert text == "Local answer" and done["usage"] == {"input": 7, "output": 2}
    assert SEEN["payload"]["options"]["num_ctx"] >= 8192
    assert SEEN["payload"]["messages"][0] == {"role": "system", "content": "SYS"}
    missing = create_chat({"provider": "ollama", "model": "llama9", "base_url": server}, tmp_path)
    assert "ollama pull llama9" in missing.available()[1]
    down = create_chat({"provider": "ollama", "base_url": "http://127.0.0.1:9"}, tmp_path)
    assert down.available()[0] is False


def test_anthropic_request_shape(tmp_path, monkeypatch):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-ant-test")
    c = create_chat({"provider": "anthropic"}, tmp_path)
    req = c.request("SYS", MSGS)
    assert req["model"] == "claude-opus-5-5" and req["output_config"] == {"effort": "high"}
    assert req["fallbacks"] == "default" and req["betas"] == ["server-side-fallback-2026-07-01"]
    assert req["system"][0]["text"] == "SYS" and req["messages"] == MSGS
    assert "temperature" not in req and "thinking" not in req          # current Claude models reject both
    off = create_chat({"provider": "anthropic", "fallback": False, "effort": "max"}, tmp_path).request("S", MSGS)
    assert "fallbacks" not in off and off["output_config"]["effort"] == "max"
    haiku = create_chat({"provider": "anthropic", "model": "claude-haiku-5-5"}, tmp_path).request("S", MSGS)
    assert "fallbacks" not in haiku                                      # no server-side fallback for Haiku
    monkeypatch.delenv("ANTHROPIC_API_KEY")
    monkeypatch.delenv("ANTHROPIC_AUTH_TOKEN", raising=False)
    assert create_chat({"provider": "anthropic"}, tmp_path).available()[0] is False


def test_anthropic_streams_through_the_sdk(server, tmp_path, monkeypatch):
    pytest.importorskip("anthropic")
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-ant-test")
    c = create_chat({"provider": "anthropic", "base_url": server}, tmp_path)
    text, done = _events(c)
    assert text == "Claude says hi [1]" and done["stop_reason"] == "end_turn" and done["refusal"] is None
    assert SEEN["payload"]["fallbacks"] == "default" and "server-side-fallback" in SEEN["headers"].get("anthropic-beta", "")
    _, done = _events(c, msgs=[{"role": "user", "content": "refuse me"}])
    assert done["stop_reason"] == "refusal" and done["refusal"] is not None
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-wrong")
    with pytest.raises(ProviderError, match="API key"):
        _events(create_chat({"provider": "anthropic", "base_url": server}, tmp_path))


def test_gemini_answers_lists_models_and_embeds(server, tmp_path, monkeypatch):
    from hindsight.providers import create_embedder
    from hindsight.providers.chat import GEMINI_BASE_URL
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    plain = create_chat({"provider": "gemini"}, tmp_path)
    assert plain.base_url == GEMINI_BASE_URL and plain.api_key_env == "GEMINI_API_KEY"
    assert "GEMINI_API_KEY" in plain.available()[1]
    monkeypatch.setenv("GEMINI_API_KEY", "sk-test")
    assert "Choose a Gemini model" in create_chat({"provider": "gemini"}, tmp_path).available()[1]
    g = create_chat({"provider": "gemini", "model": "gemini-zeta-flash", "base_url": f"{server}/v1"}, tmp_path)
    assert g.available() == (True, "ok")
    assert g.list_models() == ["gemini-zeta-flash", "gemini-zeta-pro"]          # chat models only, no prefix
    text, done = _events(g)
    assert text == "Hello [1]" and SEEN["payload"]["model"] == "gemini-zeta-flash"
    assert SEEN["payload"]["messages"][0] == {"role": "system", "content": "SYS"}
    e = create_embedder({"provider": "gemini", "base_url": f"{server}/v1"}, tmp_path)
    assert e.model == "gemini-embedding-001" and e.available() == (True, "ok")
    assert e.list_models() == ["gemini-embedding-009"]
    assert e.embed_documents(["a", "b"]).shape == (2, 3)


def test_settings_load_models_button(server, tmp_path, monkeypatch):
    from fastapi.testclient import TestClient
    from hindsight import config
    from hindsight.web.app import create_app
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    (tmp_path / "config.toml").write_text('[embeddings]\nprovider = "none"\n', encoding="utf-8")
    c = TestClient(create_app(config.load(tmp_path)))
    H = {"X-Requested-With": "hindsight"}
    body = {"section": "chat", "provider": "gemini", "base_url": f"{server}/v1", "api_key_env": "GEMINI_API_KEY"}
    assert c.post("/api/models", json=body).status_code == 403
    assert c.post("/api/models", headers=H, json=body).status_code == 502                # no key yet
    r = c.post("/api/models", headers=H, json={**body, "api_key": "sk-test"})           # key typed, not saved
    assert r.json() == {"models": ["gemini-zeta-flash", "gemini-zeta-pro"]}
    r = c.post("/api/models", headers=H, json={**body, "section": "embeddings", "api_key": "sk-test"})
    assert r.json() == {"models": ["gemini-embedding-009"]}
    page = c.get("/settings").text
    assert 'value="gemini"' in page and "Load models from your account" in page


def test_unknown_provider(tmp_path):
    with pytest.raises(ProviderError, match="Unknown chat provider"):
        create_chat({"provider": "magic"}, tmp_path)
    assert create_chat({"provider": "none"}, tmp_path) is None
