"""Any OpenAI-compatible /v1/embeddings endpoint: OpenAI, OpenRouter, LM Studio, vLLM, Together, ...

The API key is read from the environment variable named by `api_key_env` (never from config.toml).
"""
from __future__ import annotations

import os
from pathlib import Path
from urllib.parse import urlparse

import numpy as np

from hindsight.providers.base import BaseEmbedder, ProviderError, register_embedder
from hindsight.providers.http import http_json

LOCAL_HOSTS = {"localhost", "127.0.0.1", "::1"}


@register_embedder("openai_compat")
class OpenAICompatEmbedder(BaseEmbedder):
    default_model = "text-embedding-3-small"

    def __init__(self, cfg: dict, root: Path):
        super().__init__(cfg, root)
        self.base_url = (cfg.get("base_url") or "https://api.openai.com/v1").rstrip("/")
        self.api_key_env = cfg.get("api_key_env") or "OPENAI_API_KEY"
        self.timeout = float(cfg.get("timeout", 60))
        self.batch_size = int(cfg.get("batch_size", 64))

    def describe(self) -> str:
        return f"openai_compat · {self.model} @ {self.base_url}"

    def _key(self) -> str | None:
        # environment variable first, then a key saved from the Settings page (data/secrets.json)
        from hindsight.settings_store import get_secret
        return os.environ.get(self.api_key_env) or get_secret(self.root, self.api_key_env)

    def available(self) -> tuple[bool, str]:
        host = urlparse(self.base_url).hostname or ""
        if not self._key() and host not in LOCAL_HOSTS:
            return False, f"Environment variable {self.api_key_env} is not set (needed for {host})."
        return True, "ok"

    def list_models(self) -> list[str]:
        from hindsight.providers.chat import list_models
        return list_models(self.base_url, self._key())

    def _embed(self, texts: list[str]) -> np.ndarray:
        headers = {"Authorization": f"Bearer {self._key()}"} if self._key() else {}
        r = http_json("POST", f"{self.base_url}/embeddings", {"model": self.model, "input": texts},
                      headers=headers, timeout=self.timeout)
        data = sorted(r.get("data") or [], key=lambda d: d.get("index", 0))
        if len(data) != len(texts):
            raise ProviderError(f"embeddings endpoint returned {len(data)} vectors for {len(texts)} inputs")
        return np.array([d["embedding"] for d in data], dtype=np.float32)


@register_embedder("gemini")
class GeminiEmbedder(OpenAICompatEmbedder):
    """Gemini embeddings through Google's OpenAI-compatible endpoint (key: GEMINI_API_KEY).
    Your bookmark text is sent to Google when the index is built, and each search when you search."""
    default_model = "gemini-embedding-001"
    default_min_similarity = 0.55     # a starting point; `py -m hindsight eval` suggests a tuned floor

    def __init__(self, cfg: dict, root: Path):
        from hindsight.providers.chat import GEMINI_BASE_URL
        super().__init__({**cfg, "base_url": cfg.get("base_url") or GEMINI_BASE_URL,
                          "api_key_env": cfg.get("api_key_env") or "GEMINI_API_KEY"}, root)
        self.batch_size = int(cfg.get("batch_size", 50))

    def describe(self) -> str:
        return f"gemini · {self.model}"

    def available(self) -> tuple[bool, str]:
        if not self._key():
            return False, f"No API key: set {self.api_key_env} (environment variable, or save it in Settings)."
        return True, "ok"

    def list_models(self) -> list[str]:
        return [m for m in super().list_models() if "embedding" in m]
