"""Chat providers for Ask (milestone 5): Claude, any OpenAI-compatible endpoint, and Ollama.

Every provider takes the same input - a system prompt plus a list of {"role": "user"|"assistant",
"content": str} messages - and streams events:
    {"type": "text", "text": "..."}                      answer text as it's written
    {"type": "done", "stop_reason", "model", "usage", "refusal", "fallback"}
`refusal` is set when the model or its provider declined ({"category", "explanation"}); `fallback`
names the model that took over when Claude's server-side fallback was used.

No provider adds anything to what it's given: the request is exactly the system prompt and messages
the caller built, so the "Show exactly what was sent" panel is the whole truth.
Providers register with @register_chat("name").
"""
from __future__ import annotations

import json
import os
import time
from pathlib import Path
from typing import Iterator
from urllib.parse import urlparse

from hindsight.providers.base import ProviderError
from hindsight.providers.http import http_json, http_lines

CHATS: dict[str, type] = {}
LOCAL_HOSTS = {"localhost", "127.0.0.1", "::1"}


def register_chat(name: str):
    def deco(cls):
        cls.name = name
        CHATS[name] = cls
        return cls
    return deco


class BaseChat:
    name = "base"
    default_model = ""
    default_key_env = ""
    default_max_tokens = 8000

    def __init__(self, cfg: dict, root: Path):
        self.cfg = dict(cfg)
        self.root = Path(root)
        self.model = cfg.get("model") or self.default_model
        self.max_tokens = int(cfg.get("max_tokens") or self.default_max_tokens)
        self.temperature = float(cfg["temperature"]) if cfg.get("temperature") not in (None, "") else None
        self.api_key_env = cfg.get("api_key_env") or self.default_key_env
        self.base_url = (cfg.get("base_url") or "").rstrip("/")

    @property
    def key(self) -> str:
        return f"{self.name}:{self.model}"

    def describe(self) -> str:
        return f"{self.name} · {self.model}"

    def _key(self) -> str | None:
        if not self.api_key_env:
            return None
        from hindsight.settings_store import get_secret      # env var first, then data/secrets.json
        return os.environ.get(self.api_key_env) or get_secret(self.root, self.api_key_env)

    def available(self) -> tuple[bool, str]:
        return True, "ok"

    def stream(self, system: str, messages: list[dict]) -> Iterator[dict]:
        raise NotImplementedError

    def complete(self, system: str, messages: list[dict]) -> tuple[str, dict]:
        """Whole answer at once (connection tests and the citation judge in eval-answers)."""
        parts, done = [], {}
        for ev in self.stream(system, messages):
            if ev["type"] == "text":
                parts.append(ev["text"])
            elif ev["type"] == "done":
                done = ev
        return "".join(parts), done

    def test(self) -> dict:
        t = time.perf_counter()
        try:
            text, done = self.complete("Reply with the single word OK.", [{"role": "user", "content": "Connection test."}])
        except ProviderError as e:
            return {"ok": False, "reason": str(e)}
        if done.get("refusal"):
            return {"ok": False, "reason": f"declined: {done['refusal']}"}
        return {"ok": True, "reason": "ok", "ms": round((time.perf_counter() - t) * 1000), "reply": text.strip()[:40],
                "model": done.get("model") or self.model}


# ---------------------------------------------------------------- Claude
CLAUDE_FALLBACK_BETA = "server-side-fallback-2026-07-01"
# models that accept the server-side `fallbacks` parameter (re-runs a declined request on another model)
CLAUDE_FALLBACK_MODELS = ("claude-opus-5-5", "claude-opus-5", "claude-sonnet-5-5", "claude-fable-5")
EFFORTS = ("low", "medium", "high", "xhigh", "max")


@register_chat("anthropic")
class AnthropicChat(BaseChat):
    """Claude via Anthropic's official SDK. Streams; thinking stays on (current models don't allow it off)
    with depth set by `effort`. If Claude's safety checks decline, the request is re-run on the fallback
    model Anthropic picks (fallbacks="default"), and the answer says so."""
    default_model = "claude-opus-5-5"
    default_key_env = "ANTHROPIC_API_KEY"
    default_max_tokens = 16000

    def __init__(self, cfg: dict, root: Path):
        super().__init__(cfg, root)
        self.effort = cfg.get("effort") if cfg.get("effort") in EFFORTS else "high"
        self.fallback = bool(cfg.get("fallback", True)) and self.model.startswith(CLAUDE_FALLBACK_MODELS)
        self._client = None

    def available(self) -> tuple[bool, str]:
        try:
            import anthropic  # noqa: F401
        except ImportError:
            return False, "The anthropic package isn't installed (py -m pip install anthropic)."
        if not self._key() and not os.environ.get("ANTHROPIC_AUTH_TOKEN"):
            return False, f"No API key: set {self.api_key_env} (environment variable, or save it in Settings)."
        return True, "ok"

    def _get(self):
        if self._client is None:
            import anthropic
            kw = {"api_key": self._key()} if self._key() else {}
            if self.base_url:
                kw["base_url"] = self.base_url
            self._client = anthropic.Anthropic(**kw)
        return self._client

    def request(self, system: str, messages: list[dict]) -> dict:
        """The exact request body (shown in the UI's 'what was sent' panel)."""
        req = {"model": self.model, "max_tokens": self.max_tokens,
               "system": [{"type": "text", "text": system, "cache_control": {"type": "ephemeral"}}],
               "messages": messages, "output_config": {"effort": self.effort}}
        if self.fallback:
            req["betas"] = [CLAUDE_FALLBACK_BETA]
            req["fallbacks"] = "default"
        return req

    def stream(self, system: str, messages: list[dict]) -> Iterator[dict]:
        import anthropic
        req = self.request(system, messages)
        try:
            api = self._get().beta.messages if self.fallback else self._get().messages
            if not self.fallback:
                req.pop("betas", None)
            with api.stream(**req) as s:
                for text in s.text_stream:
                    yield {"type": "text", "text": text}
                final = s.get_final_message()
        except anthropic.AuthenticationError:
            raise ProviderError(f"Claude rejected the API key ({self.api_key_env}).") from None
        except anthropic.PermissionDeniedError as e:
            raise ProviderError(f"Claude: permission denied ({e.message}).") from None
        except anthropic.NotFoundError:
            raise ProviderError(f"Claude: unknown model '{self.model}'.") from None
        except anthropic.RateLimitError:
            raise ProviderError("Claude: rate limited; try again in a minute.") from None
        except anthropic.BadRequestError as e:
            raise ProviderError(f"Claude rejected the request: {e.message}") from None
        except anthropic.APIStatusError as e:
            raise ProviderError(f"Claude error {e.status_code}: {e.message}") from None
        except anthropic.APIConnectionError:
            raise ProviderError("Can't reach the Claude API (network).") from None
        refusal = None
        if final.stop_reason == "refusal":
            sd = getattr(final, "stop_details", None)
            refusal = {"category": getattr(sd, "category", None), "explanation": getattr(sd, "explanation", None)}
        fallback = None
        for b in final.content:
            if getattr(b, "type", "") == "fallback":
                fallback = {"from": b.from_.model, "to": b.to.model}
        u = final.usage
        yield {"type": "done", "stop_reason": final.stop_reason, "model": final.model, "refusal": refusal,
               "fallback": fallback, "usage": {"input": u.input_tokens, "output": u.output_tokens,
                                              "cache_read": getattr(u, "cache_read_input_tokens", None) or 0}}


# ---------------------------------------------------------------- OpenAI-compatible
@register_chat("openai_compat")
class OpenAICompatChat(BaseChat):
    """Any /v1/chat/completions endpoint: OpenAI, OpenRouter, LM Studio, vLLM, Groq, Together…"""
    default_model = "gpt-4o"
    default_key_env = "OPENAI_API_KEY"

    def __init__(self, cfg: dict, root: Path):
        super().__init__(cfg, root)
        self.base_url = self.base_url or "https://api.openai.com/v1"

    def describe(self) -> str:
        return f"openai_compat · {self.model} @ {self.base_url}"

    def available(self) -> tuple[bool, str]:
        host = urlparse(self.base_url).hostname or ""
        if not self._key() and host not in LOCAL_HOSTS:
            return False, f"No API key: set {self.api_key_env} (environment variable, or save it in Settings)."
        return True, "ok"

    def request(self, system: str, messages: list[dict]) -> dict:
        req = {"model": self.model, "stream": True, "max_tokens": self.max_tokens,
               "messages": [{"role": "system", "content": system}, *messages]}
        if self.temperature is not None:
            req["temperature"] = self.temperature
        return req

    def list_models(self) -> list[str]:
        """Model ids this key can use (GET /models), for the Settings drop-down."""
        return list_models(self.base_url, self._key())

    def stream(self, system: str, messages: list[dict]) -> Iterator[dict]:
        headers = {"Authorization": f"Bearer {self._key()}"} if self._key() else {}
        finish, model, usage = None, self.model, {}
        for line in http_lines(f"{self.base_url}/chat/completions", self.request(system, messages), headers):
            if not line.startswith("data:"):
                continue
            data = line[5:].strip()
            if data == "[DONE]":
                break
            try:
                ev = json.loads(data)
            except json.JSONDecodeError:
                continue
            if ev.get("error"):
                raise ProviderError(f"{self.base_url}: {ev['error'].get('message', ev['error'])}")
            model = ev.get("model") or model
            if ev.get("usage"):
                usage = {"input": ev["usage"].get("prompt_tokens"), "output": ev["usage"].get("completion_tokens")}
            for ch in ev.get("choices") or []:
                text = (ch.get("delta") or {}).get("content")
                if text:
                    yield {"type": "text", "text": text}
                finish = ch.get("finish_reason") or finish
        refusal = {"category": "content_filter", "explanation": None} if finish == "content_filter" else None
        yield {"type": "done", "stop_reason": finish, "model": model, "usage": usage, "refusal": refusal,
               "fallback": None}


def list_models(base_url: str, key: str | None) -> list[str]:
    """GET {base_url}/models on an OpenAI-compatible endpoint; ids sorted, without a 'models/' prefix."""
    headers = {"Authorization": f"Bearer {key}"} if key else {}
    data = http_json("GET", f"{base_url.rstrip('/')}/models", headers=headers, timeout=20)
    ids = {str(m.get("id", "")).removeprefix("models/") for m in data.get("data") or [] if m.get("id")}
    return sorted(i for i in ids if i)


# ---------------------------------------------------------------- Gemini
GEMINI_BASE_URL = "https://generativelanguage.googleapis.com/v1beta/openai"


@register_chat("gemini")
class GeminiChat(OpenAICompatChat):
    """Google Gemini through Google's OpenAI-compatible endpoint. Needs a Gemini API key (Google AI
    Studio). Model names change often, so there's no default: pick one in Settings ('Load models from
    your account' lists the ones your key can use)."""
    default_model = ""
    default_key_env = "GEMINI_API_KEY"

    def __init__(self, cfg: dict, root: Path):
        super().__init__({**cfg, "base_url": cfg.get("base_url") or GEMINI_BASE_URL}, root)

    def describe(self) -> str:
        return f"gemini · {self.model or '(no model chosen)'}"

    def available(self) -> tuple[bool, str]:
        if not self._key():
            return False, f"No API key: set {self.api_key_env} (environment variable, or save it in Settings)."
        if not self.model:
            return False, "Choose a Gemini model in Settings → AI answers (Load models from your account lists them)."
        return True, "ok"

    def list_models(self) -> list[str]:
        return [m for m in super().list_models() if "gemini" in m and "embedding" not in m]


# ---------------------------------------------------------------- Ollama
@register_chat("ollama")
class OllamaChat(BaseChat):
    """Local models through Ollama's /api/chat. Runs on your machine; nothing leaves it."""
    default_model = "qwen2.5:14b"

    def __init__(self, cfg: dict, root: Path):
        super().__init__(cfg, root)
        self.base_url = self.base_url or "http://localhost:11434"
        # Ollama's default context window is too small for several bookmark sources plus history
        self.num_ctx = int(cfg.get("num_ctx") or 16384)

    def describe(self) -> str:
        return f"ollama · {self.model} @ {self.base_url}"

    def available(self) -> tuple[bool, str]:
        try:
            tags = http_json("GET", f"{self.base_url}/api/tags", timeout=5)
        except ProviderError as e:
            return False, f"Ollama isn't reachable at {self.base_url} ({e})."
        names = {m.get("name") for m in tags.get("models", [])} | {m.get("model") for m in tags.get("models", [])}
        if self.model not in names and f"{self.model}:latest" not in names:
            return False, f"Ollama doesn't have '{self.model}'. Run: ollama pull {self.model}"
        return True, "ok"

    def request(self, system: str, messages: list[dict]) -> dict:
        opts = {"num_ctx": self.num_ctx, "num_predict": self.max_tokens}
        if self.temperature is not None:
            opts["temperature"] = self.temperature
        return {"model": self.model, "stream": True, "options": opts,
                "messages": [{"role": "system", "content": system}, *messages]}

    def stream(self, system: str, messages: list[dict]) -> Iterator[dict]:
        done = {}
        for line in http_lines(f"{self.base_url}/api/chat", self.request(system, messages), timeout=600):
            try:
                ev = json.loads(line)
            except json.JSONDecodeError:
                continue
            if ev.get("error"):
                raise ProviderError(f"Ollama: {ev['error']}")
            text = (ev.get("message") or {}).get("content")
            if text:
                yield {"type": "text", "text": text}
            if ev.get("done"):
                done = ev
        yield {"type": "done", "stop_reason": done.get("done_reason"), "model": done.get("model", self.model),
               "usage": {"input": done.get("prompt_eval_count"), "output": done.get("eval_count")},
               "refusal": None, "fallback": None}


def create_chat(cfg: dict | None, root: Path) -> BaseChat | None:
    cfg = cfg or {}
    name = cfg.get("provider", "none") or "none"
    if name == "none":
        return None
    if name not in CHATS:
        raise ProviderError(f"Unknown chat provider '{name}'. Options: none, {', '.join(sorted(CHATS))}.")
    return CHATS[name](cfg, root)
