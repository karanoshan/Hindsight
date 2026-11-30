"""Pluggable AI providers. Importing this package registers the built-in implementations."""
from hindsight.providers.base import (EMBEDDERS, BaseEmbedder, ChatProvider, ProviderError, create_embedder,
                               normalise, register_embedder)
from hindsight.providers import fastembed_embed, ollama, openai_compat  # noqa: F401  (registration)
from hindsight.providers.rerank import RERANKERS, BaseReranker, create_reranker, register_reranker
from hindsight.providers.chat import CHATS, BaseChat, create_chat, register_chat

__all__ = ["EMBEDDERS", "BaseEmbedder", "ChatProvider", "ProviderError", "create_embedder", "normalise",
           "register_embedder", "RERANKERS", "BaseReranker", "create_reranker", "register_reranker",
           "CHATS", "BaseChat", "create_chat", "register_chat"]
