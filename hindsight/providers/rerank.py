"""Rerankers: re-order the top search results by reading the question next to each candidate.

A cross-encoder scores (question, text) pairs together, which is usually more accurate than comparing
two separately made vectors. It's slower, so it only re-orders the top `top_n` candidates.
Configured in [rerank]; providers register with @register_reranker("name").
"""
from __future__ import annotations

import os
import threading
from pathlib import Path

from hindsight.providers.base import ProviderError

RERANKERS: dict[str, type] = {}
USES = ("ask", "search_and_ask")


def register_reranker(name: str):
    def deco(cls):
        cls.name = name
        RERANKERS[name] = cls
        return cls
    return deco


class BaseReranker:
    name = "base"
    default_model = ""
    default_top_n = 15
    max_chars = 400          # per candidate; reranking time on a CPU grows with text length

    def __init__(self, cfg: dict, root: Path):
        self.cfg = dict(cfg)
        self.root = Path(root)
        self.model = cfg.get("model") or self.default_model
        self.top_n = int(cfg.get("top_n") or self.default_top_n)
        self.use_for = cfg.get("use_for") if cfg.get("use_for") in USES else "ask"

    @property
    def key(self) -> str:
        return f"{self.name}:{self.model}"

    def describe(self) -> str:
        return f"{self.name} · {self.model}"

    def for_search(self) -> bool:
        return self.use_for == "search_and_ask"

    def available(self) -> tuple[bool, str]:
        return True, "ok"

    def _score(self, query: str, docs: list[str]) -> list[float]:
        raise NotImplementedError

    def score(self, query: str, docs: list[str]) -> list[float]:
        """Relevance score per doc (higher = more relevant). Raises ProviderError."""
        if not docs:
            return []
        return [float(s) for s in self._score(query, [(d or "")[:self.max_chars] for d in docs])]


@register_reranker("fastembed")
class FastembedReranker(BaseReranker):
    # chosen with `hindsight eval`: best MRR and hit@10 of the multilingual rerankers tested
    default_model = "BAAI/bge-reranker-v2-m3-int8"

    def __init__(self, cfg: dict, root: Path):
        super().__init__(cfg, root)
        cache = cfg.get("cache_dir") or "data/models"
        self.cache_dir = Path(cache) if Path(cache).is_absolute() else self.root / cache
        # 6 threads measured fastest on a 14-core laptop CPU (more threads land on slow efficiency cores)
        self.threads = int(cfg.get("threads") or min(6, os.cpu_count() or 1))
        self._model = None
        self._lock = threading.Lock()

    def available(self) -> tuple[bool, str]:
        try:
            from fastembed.rerank.cross_encoder import TextCrossEncoder
        except ImportError:
            return False, "fastembed is not installed (py -m pip install fastembed)."
        if self.model not in {m["model"] for m in TextCrossEncoder.list_supported_models()}:
            return False, f"fastembed does not support reranker '{self.model}'."
        return True, "ok"

    def _get(self):
        with self._lock:
            if self._model is None:
                try:
                    from fastembed.rerank.cross_encoder import TextCrossEncoder
                    self.cache_dir.mkdir(parents=True, exist_ok=True)
                    self._model = TextCrossEncoder(self.model, cache_dir=str(self.cache_dir), threads=self.threads)
                except Exception as e:
                    raise ProviderError(f"could not load reranker '{self.model}': {e}") from None
            return self._model

    def _score(self, query: str, docs: list[str]) -> list[float]:
        model = self._get()
        try:
            return list(model.rerank(query, docs, batch_size=16))
        except Exception as e:
            raise ProviderError(f"reranker failed: {e}") from None


def create_reranker(cfg: dict | None, root: Path) -> BaseReranker | None:
    cfg = cfg or {}
    name = cfg.get("provider", "none") or "none"
    if name == "none":
        return None
    if name not in RERANKERS:
        raise ProviderError(f"unknown reranker '{name}' (known: {', '.join(sorted(RERANKERS))})")
    return RERANKERS[name](cfg, root)
