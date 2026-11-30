"""Ollama (local server) embeddings via /api/embed. Chat arrives in milestone 5."""
from __future__ import annotations

from pathlib import Path

import numpy as np

from hindsight.providers.base import BaseEmbedder, ProviderError, register_embedder
from hindsight.providers.http import http_json


@register_embedder("ollama")
class OllamaEmbedder(BaseEmbedder):
    default_model = "bge-m3"

    def __init__(self, cfg: dict, root: Path):
        super().__init__(cfg, root)
        self.base_url = (cfg.get("base_url") or "http://localhost:11434").rstrip("/")
        self.timeout = float(cfg.get("timeout", 120))

    def describe(self) -> str:
        return f"ollama · {self.model} @ {self.base_url}"

    def available(self) -> tuple[bool, str]:
        try:
            tags = http_json("GET", f"{self.base_url}/api/tags", timeout=3)
        except ProviderError as e:
            return False, f"Ollama not reachable at {self.base_url} ({e}). Is it running?"
        names = set()
        for m in tags.get("models", []):
            n = m.get("name") or m.get("model") or ""
            names.add(n)
            if n.endswith(":latest"):
                names.add(n[: -len(":latest")])
        if self.model not in names:
            return False, f"Ollama model '{self.model}' is not pulled. Run: ollama pull {self.model}"
        return True, "ok"

    def _embed(self, texts: list[str]) -> np.ndarray:
        r = http_json("POST", f"{self.base_url}/api/embed", {"model": self.model, "input": texts}, timeout=self.timeout)
        vecs = r.get("embeddings")
        if not vecs or len(vecs) != len(texts):
            raise ProviderError(f"Ollama returned {len(vecs or [])} embeddings for {len(texts)} inputs")
        return np.array(vecs, dtype=np.float32)
