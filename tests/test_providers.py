"""HTTP providers tested against small local stand-ins for Ollama and an OpenAI-compatible server."""
import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import numpy as np
import pytest

from hindsight.providers import ProviderError, create_embedder

SEEN = {}


class Handler(BaseHTTPRequestHandler):
    def _send(self, code, obj):
        body = json.dumps(obj).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        if self.path == "/api/tags":
            return self._send(200, {"models": [{"name": "bge-m3:latest"}, {"name": "nomic-embed-text:latest"}]})
        self._send(404, {"error": "not found"})

    def do_POST(self):
        payload = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        SEEN["auth"] = self.headers.get("Authorization")
        SEEN["input"] = payload.get("input")
        if self.path == "/api/embed":
            return self._send(200, {"embeddings": [[3.0, 4.0, 0.0] for _ in payload["input"]]})
        if self.path == "/v1/embeddings":
            if self.headers.get("Authorization") not in (None, "Bearer sk-test"):
                return self._send(401, {"error": "bad key"})
            data = [{"index": i, "embedding": [float(i), 1.0, 0.0]} for i in range(len(payload["input"]))]
            return self._send(200, {"data": list(reversed(data))})      # out of order on purpose
        self._send(404, {"error": "not found"})

    def log_message(self, *a):
        pass


@pytest.fixture(scope="module")
def server():
    srv = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    t = threading.Thread(target=srv.serve_forever, daemon=True)
    t.start()
    yield f"http://127.0.0.1:{srv.server_address[1]}"
    srv.shutdown()


def test_ollama_available_and_embed(server, tmp_path):
    e = create_embedder({"provider": "ollama", "model": "bge-m3", "base_url": server}, tmp_path)
    assert e.available() == (True, "ok")                         # ':latest' suffix handled
    v = e.embed_documents(["a", "b"])
    assert v.shape == (2, 3) and np.allclose(np.linalg.norm(v, axis=1), 1.0)
    assert np.allclose(e.embed_query("q"), [0.6, 0.8, 0.0])


def test_ollama_nomic_prefixes(server, tmp_path):
    e = create_embedder({"provider": "ollama", "model": "nomic-embed-text", "base_url": server}, tmp_path)
    e.embed_query("garlic")
    assert SEEN["input"] == ["search_query: garlic"]
    e.embed_documents(["doc"])
    assert SEEN["input"] == ["search_document: doc"]


def test_ollama_missing_model_and_unreachable(server, tmp_path):
    e = create_embedder({"provider": "ollama", "model": "mxbai-embed-large", "base_url": server}, tmp_path)
    ok, why = e.available()
    assert not ok and "ollama pull mxbai-embed-large" in why
    down = create_embedder({"provider": "ollama", "base_url": "http://127.0.0.1:9"}, tmp_path)
    ok, why = down.available()
    assert not ok and "not reachable" in why
    with pytest.raises(ProviderError):
        down.embed_query("x")
    assert down.test()["ok"] is False


def test_openai_compat_key_handling(server, tmp_path, monkeypatch):
    monkeypatch.delenv("MY_KEY", raising=False)
    remote = create_embedder({"provider": "openai_compat", "base_url": "https://api.example.com/v1",
                              "api_key_env": "MY_KEY"}, tmp_path)
    ok, why = remote.available()
    assert not ok and "MY_KEY" in why
    local = create_embedder({"provider": "openai_compat", "base_url": f"{server}/v1", "model": "m",
                             "api_key_env": "MY_KEY"}, tmp_path)
    assert local.available() == (True, "ok")                     # local servers need no key
    local.embed_documents(["x"])
    assert SEEN["auth"] is None


def test_openai_compat_sends_key_and_orders_results(server, tmp_path, monkeypatch):
    monkeypatch.setenv("MY_KEY", "sk-test")
    e = create_embedder({"provider": "openai_compat", "base_url": f"{server}/v1", "model": "m",
                         "api_key_env": "MY_KEY"}, tmp_path)
    v = e.embed_documents(["first", "second", "third"])
    assert SEEN["auth"] == "Bearer sk-test"
    assert np.allclose(v[0], [0.0, 1.0, 0.0])                    # index 0 first despite reversed response
    monkeypatch.setenv("MY_KEY", "wrong")
    with pytest.raises(ProviderError, match="HTTP 401"):
        e.embed_query("x")
    r = e.test()
    assert r["ok"] is False and "401" in r["reason"]
