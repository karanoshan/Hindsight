"""Local embeddings with fastembed (ONNX, CPU). No server, works offline after the first download."""
from __future__ import annotations

import threading
from pathlib import Path

import numpy as np

from hindsight.providers.base import BaseEmbedder, ProviderError, register_embedder


@register_embedder("fastembed")
class FastEmbedEmbedder(BaseEmbedder):
    # chosen with `hindsight eval`: best hybrid and cross-language results of the models tested
    default_model = "sentence-transformers/paraphrase-multilingual-mpnet-base-v2"
    default_min_similarity = 0.40

    def __init__(self, cfg: dict, root: Path):
        super().__init__(cfg, root)
        cache = cfg.get("cache_dir") or "data/models"
        self.cache_dir = Path(cache) if Path(cache).is_absolute() else self.root / cache
        self._model = None
        self._lock = threading.Lock()

    def available(self) -> tuple[bool, str]:
        try:
            from fastembed import TextEmbedding
        except ImportError:
            return False, "fastembed is not installed (py -m pip install fastembed)."
        supported = {m["model"] for m in TextEmbedding.list_supported_models()}
        if self.model not in supported:
            return False, f"fastembed does not support model '{self.model}'."
        return True, "ok"

    def _get(self):
        with self._lock:
            if self._model is None:
                try:
                    from fastembed import TextEmbedding
                    self.cache_dir.mkdir(parents=True, exist_ok=True)
                    self._model = TextEmbedding(self.model, cache_dir=str(self.cache_dir))
                except Exception as e:  # download/ONNX errors
                    raise ProviderError(f"could not load fastembed model '{self.model}': {e}") from None
            return self._model

    def _embed(self, texts: list[str]) -> np.ndarray:
        model = self._get()
        try:
            return np.array(list(model.embed(texts, batch_size=self.batch_size)), dtype=np.float32)
        except Exception as e:
            raise ProviderError(f"fastembed failed: {e}") from None
