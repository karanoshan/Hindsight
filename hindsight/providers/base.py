"""Provider interfaces and registry.

Embedding providers turn text into L2-normalised float32 vectors. Chat providers (milestone 5)
stream answer text. Adding a provider = one module that subclasses BaseEmbedder (or implements
ChatProvider) and registers itself with @register_embedder("name").
"""
from __future__ import annotations

import time
from pathlib import Path
from typing import Iterator, Protocol, runtime_checkable

import numpy as np


class ProviderError(Exception):
    """A provider is misconfigured, unreachable or returned an error."""


def normalise(v: np.ndarray) -> np.ndarray:
    v = np.asarray(v, dtype=np.float32)
    if v.ndim == 1:
        n = np.linalg.norm(v)
        return v / n if n else v
    n = np.linalg.norm(v, axis=1, keepdims=True)
    n[n == 0] = 1.0
    return v / n


def default_prefixes(model: str) -> tuple[str, str]:
    """(query prefix, document prefix) that some model families are trained with."""
    m = (model or "").lower()
    if "e5" in m:
        return "query: ", "passage: "
    if "nomic-embed" in m:
        return "search_query: ", "search_document: "
    return "", ""


class BaseEmbedder:
    name = "base"
    default_model = ""
    default_min_similarity = 0.3

    def __init__(self, cfg: dict, root: Path):
        self.cfg = dict(cfg)
        self.root = Path(root)
        self.model = cfg.get("model") or self.default_model
        qp, dp = default_prefixes(self.model)
        self.query_prefix = cfg.get("query_prefix", qp)
        self.document_prefix = cfg.get("document_prefix", dp)
        self.batch_size = int(cfg.get("batch_size", 32))
        m = self.model.lower()
        default_floor = 0.78 if "e5" in m else 0.30 if "minilm" in m else self.default_min_similarity
        self.min_similarity = float(cfg.get("min_similarity", default_floor))

    @property
    def key(self) -> str:
        """Identifies stored vectors; changing provider or model means a re-embed."""
        return f"{self.name}:{self.model}"

    def describe(self) -> str:
        return f"{self.name} · {self.model}"

    # -- to implement -----------------------------------------------------------------
    def available(self) -> tuple[bool, str]:
        raise NotImplementedError

    def _embed(self, texts: list[str]) -> np.ndarray:
        raise NotImplementedError

    # -- shared -----------------------------------------------------------------------
    def embed_documents(self, texts: list[str]) -> np.ndarray:
        out = []
        for i in range(0, len(texts), self.batch_size):
            batch = [self.document_prefix + t for t in texts[i:i + self.batch_size]]
            out.append(np.asarray(self._embed(batch), dtype=np.float32))
        if not out:
            return np.zeros((0, 0), dtype=np.float32)
        return normalise(np.vstack(out))

    def embed_query(self, text: str) -> np.ndarray:
        return normalise(np.asarray(self._embed([self.query_prefix + text]), dtype=np.float32))[0]

    def test(self) -> dict:
        ok, reason = self.available()
        if not ok:
            return {"ok": False, "reason": reason}
        t = time.perf_counter()
        try:
            v = self.embed_query("connection test")
        except ProviderError as e:
            return {"ok": False, "reason": str(e)}
        return {"ok": True, "reason": "ok", "dim": int(v.shape[0]), "ms": round((time.perf_counter() - t) * 1000)}


@runtime_checkable
class ChatProvider(Protocol):
    """Streams answer events for a system prompt + messages (implementations: hindsight.providers.chat)."""
    name: str
    model: str

    def available(self) -> tuple[bool, str]: ...

    def stream(self, system: str, messages: list[dict]) -> Iterator[dict]: ...


EMBEDDERS: dict[str, type[BaseEmbedder]] = {}


def register_embedder(name: str):
    def deco(cls):
        cls.name = name
        EMBEDDERS[name] = cls
        return cls
    return deco


def create_embedder(cfg: dict, root: Path) -> BaseEmbedder | None:
    provider = (cfg or {}).get("provider", "none") or "none"
    if provider == "none":
        return None
    if provider not in EMBEDDERS:
        options = ", ".join(["none", *sorted(EMBEDDERS)])
        raise ProviderError(f"Unknown embeddings provider '{provider}'. Options: {options}.")
    return EMBEDDERS[provider](cfg, root)
