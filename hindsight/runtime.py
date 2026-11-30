"""Runtime: builds providers from settings and decides the operating mode, with graceful fallback.

Mode A: keyword only. Mode B: + meaning search (an embedder is configured, reachable, and the index
is built). Mode C (milestone 5): + cited answers from a chat provider.
"""
from __future__ import annotations

import sqlite3
import threading
import time
from dataclasses import dataclass

from hindsight import config, providers, vectors
from hindsight.providers import ProviderError


@dataclass
class Semantic:
    embedder: providers.BaseEmbedder
    index: vectors.VectorIndex


class Runtime:
    AVAILABILITY_TTL = 30.0   # seconds to cache provider reachability checks

    def __init__(self, settings: config.Settings):
        self.settings = settings
        self.embedder: providers.BaseEmbedder | None = None
        self.embed_config_error: str | None = None
        try:
            self.embedder = providers.create_embedder(settings.embeddings, settings.root)
        except ProviderError as e:
            self.embed_config_error = str(e)
        self._avail: tuple[float, tuple[bool, str]] | None = None
        self._lock = threading.Lock()
        self.reranker: providers.BaseReranker | None = None
        self.rerank_error: str | None = None
        try:
            self.reranker = providers.create_reranker(settings.rerank, settings.root)
            if self.reranker is not None:
                ok, why = self.reranker.available()
                if not ok:
                    self.reranker, self.rerank_error = None, why
        except ProviderError as e:
            self.rerank_error = str(e)

        self.chat: providers.BaseChat | None = None
        self.chat_config_error: str | None = None
        try:
            self.chat = providers.create_chat(settings.chat, settings.root)
        except ProviderError as e:
            self.chat_config_error = str(e)
        self._chat_avail: tuple[float, tuple[bool, str]] | None = None

    def chat_status(self, refresh: bool = False) -> tuple[bool, str]:
        if self.chat is None:
            return False, self.chat_config_error or "No chat provider configured (Settings → AI answers)."
        with self._lock:
            if not refresh and self._chat_avail and time.monotonic() - self._chat_avail[0] < self.AVAILABILITY_TTL:
                return self._chat_avail[1]
        status = self.chat.available()
        with self._lock:
            self._chat_avail = (time.monotonic(), status)
        return status

    def chat_for(self, provider: str | None = None, model: str | None = None):
        """The configured chat provider, or a one-off variant for a single question (provider/model picker)."""
        if not provider and not model:
            return self.chat
        cfg = dict(self.settings.chat)
        if provider and provider != cfg.get("provider"):
            # switching provider: keep only settings that aren't provider-specific
            cfg = {k: v for k, v in cfg.items() if k in ("max_tokens", "temperature", "effort", "fallback")}
            cfg["provider"] = provider
        if model:
            cfg["model"] = model
        return providers.create_chat(cfg, self.settings.root)

    def search_reranker(self):
        """The reranker if it's set to apply to normal search too (it always applies to Ask)."""
        return self.reranker if self.reranker is not None and self.reranker.for_search() else None

    @property
    def db_key(self) -> str:
        return str(self.settings.db_path)

    @property
    def index_backend(self) -> str:
        return self.settings.embeddings.get("index", "sqlite-vec")

    def embedder_status(self, refresh: bool = False) -> tuple[bool, str]:
        if self.embedder is None:
            return False, self.embed_config_error or "No embeddings provider configured."
        with self._lock:
            if not refresh and self._avail and time.monotonic() - self._avail[0] < self.AVAILABILITY_TTL:
                return self._avail[1]
        status = self.embedder.available()
        with self._lock:
            self._avail = (time.monotonic(), status)
        return status

    def mark_unavailable(self, reason: str) -> None:
        with self._lock:
            self._avail = (time.monotonic(), (False, reason))

    def semantic(self, conn: sqlite3.Connection) -> tuple[Semantic | None, str]:
        ok, reason = self.embedder_status()
        if not ok:
            return None, reason
        idx = vectors.get_index(conn, self.db_key, self.embedder.key, self.index_backend)
        if idx is None:
            return None, (f"Embeddings provider {self.embedder.describe()} is ready but the index isn't built yet. "
                          "Run `py -m hindsight embed` or use Status → Build embeddings.")
        return Semantic(self.embedder, idx), "ok"

    def mode(self, conn: sqlite3.Connection) -> tuple[str, str]:
        """A = keyword, B = + meaning, C = + Ask. Ask works on top of either A or B: without meaning search
        it finds sources by keyword, so C only needs a reachable chat provider."""
        if conn.execute("SELECT COUNT(*) FROM bookmarks").fetchone()[0] == 0:
            return "A", ("No bookmarks yet: Settings → Connect X account, then Full sync. Meaning search and Ask "
                         "switch on once there's something to search.")
        sem, reason = self.semantic(conn)
        chat_ok, chat_reason = self.chat_status()
        chat_note = ""
        if chat_ok:
            chat_note = f" Ask on with {self.chat.describe()}."
        elif self.chat is not None or self.chat_config_error:
            chat_note = f" Ask is off: {chat_reason}"
        if sem:
            cov = vectors.coverage(conn, sem.embedder.key)
            note = "" if cov["complete"] else f" ({cov['vectors']}/{cov['chunks']} chunks embedded; run `py -m hindsight embed` to finish)"
            return ("C" if chat_ok else "B"), f"Meaning search on with {sem.embedder.describe()}{note}.{chat_note}"
        if self.embedder is None and not self.embed_config_error:
            base = "No meaning search configured. Keyword search, filters and browsing are fully available."
        else:
            base = f"Keyword search only. {reason}"
        if chat_ok:
            return "C", f"{base}{chat_note} Sources are found by keyword."
        return "A", f"{base}{chat_note}"

    def warm_up(self) -> None:
        """Load the local models in the background so the first search isn't slow."""
        if self.embedder is None and self.reranker is None:
            return

        def run():
            try:
                if self.embedder is not None and self.embedder_status()[0]:
                    self.embedder.embed_query("warm up")
            except ProviderError as e:
                self.mark_unavailable(str(e))
            if self.reranker is not None:
                try:
                    self.reranker.score("warm up", ["warm up"])
                except ProviderError as e:
                    self.reranker, self.rerank_error = None, str(e)
        threading.Thread(target=run, daemon=True).start()
