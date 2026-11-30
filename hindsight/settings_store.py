"""Editable settings: the schema the Settings page renders, validation, and writing config.toml.

API keys typed into the UI are kept in data/secrets.json (local, outside config.toml) and looked up by
the environment-variable name the provider is configured with; a real environment variable wins.
"""
from __future__ import annotations

import json
import os
import shutil
from datetime import datetime
from pathlib import Path

# field: (type, default, label, help, options)
SCHEMA: dict[str, dict[str, tuple]] = {
    "embeddings": {
        "provider": ("choice", "fastembed", "Provider", "Meaning search. 'none' = keyword only (mode A).",
                     ["none", "fastembed", "ollama", "openai_compat"]),
        "model": ("text", "sentence-transformers/paraphrase-multilingual-mpnet-base-v2", "Model",
                  "Changing the model needs a one-off re-embed (Build embeddings).", None),
        "base_url": ("text", "", "Base URL", "Ollama: http://localhost:11434 · OpenAI-compatible: https://…/v1", None),
        "api_key_env": ("text", "", "API key variable", "Name of the environment variable holding the key (OpenAI-compatible).", None),
        "min_similarity": ("float", 0.40, "Similarity floor", "Meaning matches below this are ignored (mpnet 0.40, MiniLM 0.30, e5 0.78).", None),
        "cache_dir": ("text", "data/models", "Model folder", "Where local models are downloaded.", None),
        "index": ("choice", "sqlite-vec", "Vector index",
                  "sqlite-vec: a vector index inside the database. numpy: in-memory. Same results; "
                  "falls back to numpy automatically if sqlite-vec isn't installed.", ["sqlite-vec", "numpy"]),
    },
    "rerank": {
        "provider": ("choice", "none", "Reranker",
                     "Re-orders the top results by reading your question next to each one. Local, multilingual.",
                     ["none", "fastembed"]),
        "model": ("text", "BAAI/bge-reranker-v2-m3-int8", "Model",
                  "bge-reranker-v2-m3-int8 (0.6 GB) scored best in the evaluation.", None),
        "use_for": ("choice", "ask", "Use for", "Ask only, or normal search too. On a typical laptop CPU it adds about "
                    "2.5 s per search, so search-as-you-type gets slower.", ["ask", "search_and_ask"]),
        "top_n": ("int", 15, "Results to re-order", "More = better ordering but slower (about 0.17 s each here).", None),
    },
    "chat": {
        "provider": ("choice", "none", "Provider", "Writes cited answers on the Ask page. 'none' = Ask off.",
                     ["none", "anthropic", "gemini", "openai_compat", "ollama"]),
        "model": ("text", "", "Model", "Claude: empty = claude-opus-5-5 · Gemini: required; use Load models from your "
                  "account · OpenRouter e.g. anthropic/claude-opus-5-5 · Ollama e.g. qwen2.5:14b", None),
        "base_url": ("text", "", "Base URL", "Ollama http://localhost:11434 · OpenRouter https://openrouter.ai/api/v1 · "
                     "leave empty for Claude, Gemini and OpenAI.", None),
        "api_key_env": ("text", "", "API key variable", "e.g. ANTHROPIC_API_KEY, GEMINI_API_KEY, OPENAI_API_KEY, "
                        "OPENROUTER_API_KEY", None),
        "effort": ("choice", "high", "Effort (Claude)", "How hard Claude thinks before answering: more = better, "
                   "slower and dearer.", ["low", "medium", "high", "xhigh", "max"]),
        "fallback": ("bool", True, "Fallback if Claude declines (Claude)",
                     "If Claude's safety checks decline, Anthropic re-runs the request on another Claude model, "
                     "and the answer says so.", None),
        "max_tokens": ("int", 16000, "Max answer length (tokens)", "", None),
        "temperature": ("float", 0.2, "Temperature (Gemini, OpenAI-compatible, Ollama)",
                        "Claude's current models don't take a temperature.", None),
        "num_ctx": ("int", 16384, "Context window (Ollama)", "Ollama's default is too small for several sources.", None),
    },
    "ask": {
        "system_prompt": ("longtext", "", "Instructions the AI gets with every question (system prompt)",
                          "Sent exactly as written, nothing added. Edit freely; Reset to default restores the original.", None),
        "show_disagreeing": ("bool", False, "Also mention bookmarks that disagree",
                             "Off: answers lead with what supports the view you're exploring. On: adds a short "
                             "'Other views in your bookmarks' section at the end.", None),
        "sources": ("int", 8, "Results ticked by default (and most sent per question)",
                    "On the Ask page, this many top search results start ticked, and you can tick at most this many "
                    "for one question (1–20). More = fuller answers and higher AI cost.", None),
    },
    "ocr": {
        "provider": ("choice", "rapidocr", "Read text in images (OCR)",
                     "Local RapidOCR with PP-OCRv5 models: makes text inside images searchable and gives it to Ask. "
                     "Runs on this computer; nothing is uploaded.", ["none", "rapidocr"]),
        "model_type": ("choice", "mobile", "Model size", "mobile: light (about 80 MB extra memory while running). "
                       "server: more accurate, slower and heavier.", ["mobile", "server"]),
        "threads": ("int", 2, "CPU threads", "More is faster but makes the laptop busier while reading. "
                    "About 4 s per image at 2 threads here.", None),
        "after_sync": ("bool", True, "Read new images after each sync", "", None),
        "lang_models": ("text", "hi:devanagari,ko:korean,es:latin", "Extra languages",
                        "Bookmark language : PP-OCRv5 model. Others use the default model (English, Chinese, "
                        "Japanese). See README, Image text, for adding languages.", None),
    },
    "x": {
        "browser": ("choice", "chrome", "Browser for syncing", "Installed browser the app drives for Sync from X.",
                    ["chrome", "msedge", "chromium"]),
        "headless": ("bool", False, "Hide the browser window while syncing",
                     "Leave off: X refuses hidden (headless) browsers.", None),
        "translate": ("bool", True, "Save English translations", "Keep X's English translation of non-English posts.", None),
        "limit": ("int", 0, "Max bookmarks per sync", "0 = all. Use a small number for a quick top-up.", None),
    },
    "server": {
        "host": ("text", "127.0.0.1", "Host", "Keep 127.0.0.1 so only this computer can reach the app. Restart to apply.", None),
        "port": ("int", 8765, "Port", "Restart to apply.", None),
    },
    "paths": {
        "export_file": ("text", "export/bookmarks.json", "Export file", "", None),
        "media_dir": ("text", "export/media", "Media folder", "", None),
        "db": ("text", "data/hindsight.db", "Database", "", None),
    },
}

SECTION_TITLES = {
    "embeddings": "Meaning search (embeddings)", "rerank": "Reranking", "chat": "AI answers (chat)",
    "ask": "Ask", "ocr": "Image text",
    "x": "X sync", "server": "Server", "paths": "Files",
}
RESTART_SECTIONS = {"server", "paths"}
# fields that only apply to some providers (the Settings page hides them otherwise)
ONLY_FOR = {
    ("chat", "effort"): ["anthropic"], ("chat", "fallback"): ["anthropic"],
    ("chat", "temperature"): ["openai_compat", "gemini", "ollama"], ("chat", "num_ctx"): ["ollama"],
    ("rerank", "model"): ["fastembed"], ("rerank", "use_for"): ["fastembed"], ("rerank", "top_n"): ["fastembed"],
    ("ocr", "model_type"): ["rapidocr"], ("ocr", "threads"): ["rapidocr"], ("ocr", "after_sync"): ["rapidocr"],
    ("ocr", "lang_models"): ["rapidocr"],
}


def _toml_value(v) -> str:
    if isinstance(v, bool):
        return "true" if v else "false"
    if isinstance(v, (int, float)):
        return repr(v)
    return json.dumps(str(v), ensure_ascii=False)   # JSON string escaping is valid TOML


def dump_toml(cfg: dict) -> str:
    lines = ["# Hindsight configuration. Written by the Settings page (a backup of the previous version is",
             "# kept as config.toml.bak). No secrets here: API keys live in environment variables or",
             "# data/secrets.json.", ""]
    for section in list(SCHEMA) + [s for s in cfg if s not in SCHEMA]:
        values = cfg.get(section)
        if not values:
            continue
        lines.append(f"[{section}]")
        for k, v in values.items():
            if v is None or v == "":
                continue
            lines.append(f"{k} = {_toml_value(v)}")
        lines.append("")
    return "\n".join(lines)


def current(root: Path) -> dict:
    import tomllib
    p = root / "config.toml"
    return tomllib.loads(p.read_text(encoding="utf-8")) if p.exists() else {}


def long_defaults() -> dict[tuple[str, str], str]:
    """Defaults for long text settings, shown in the editor when nothing custom is saved."""
    from hindsight.ask import DEFAULT_SYSTEM_PROMPT
    return {("ask", "system_prompt"): DEFAULT_SYSTEM_PROMPT}


def options_for(section: str, key: str) -> list | None:
    """Choice options; embedding providers come from the plugin registry so new ones appear automatically."""
    if (section, key) == ("embeddings", "provider"):
        from hindsight.providers import EMBEDDERS
        return ["none", *SCHEMA[section][key][4][1:], *sorted(set(EMBEDDERS) - set(SCHEMA[section][key][4]))]
    return SCHEMA[section][key][4]


def validate(updates: dict) -> tuple[dict, list[str]]:
    """Coerce submitted values to the schema's types. Returns (clean, errors)."""
    clean: dict[str, dict] = {}
    errors: list[str] = []
    for section, fields in (updates or {}).items():
        if section not in SCHEMA or not isinstance(fields, dict):
            errors.append(f"unknown section {section!r}")
            continue
        for key, raw in fields.items():
            if key not in SCHEMA[section]:
                errors.append(f"unknown setting {section}.{key}")
                continue
            typ, _default, label, _help, _ = SCHEMA[section][key]
            options = options_for(section, key)
            try:
                if typ == "bool":
                    val = raw if isinstance(raw, bool) else str(raw).lower() in ("1", "true", "on", "yes")
                elif typ == "int":
                    val = int(raw)
                elif typ == "float":
                    val = float(raw)
                else:
                    val = str(raw).strip()
            except (TypeError, ValueError):
                errors.append(f"{label}: not a valid {typ}")
                continue
            if typ == "choice" and val not in options:
                errors.append(f"{label}: choose one of {', '.join(options)}")
                continue
            if section == "server" and key == "port" and not (1024 <= val <= 65535):
                errors.append("Port: use 1024–65535")
                continue
            if key == "min_similarity" and not (-1.0 <= val <= 1.0):
                errors.append("Similarity floor: use a value between -1 and 1")
                continue
            if key == "limit" and val < 0:
                errors.append("Max bookmarks: 0 or more")
                continue
            if key == "top_n" and not (2 <= val <= 100):
                errors.append("Results to re-order: use 2–100")
                continue
            if (section, key) == ("ocr", "threads") and not (1 <= val <= (os.cpu_count() or 4)):
                errors.append(f"CPU threads: use 1–{os.cpu_count() or 4}")
                continue
            if (section, key) == ("ocr", "lang_models"):
                from hindsight.ocr import OcrError, parse_lang_models
                try:
                    parse_lang_models(val)
                except OcrError as e:
                    errors.append(f"Extra languages: {e}")
                    continue
            if (section, key) == ("ask", "sources") and not (1 <= val <= 20):
                errors.append("Bookmarks per question: use 1–20")
                continue
            if (section, key) in long_defaults() and val.strip() == long_defaults()[(section, key)].strip():
                val = ""        # unchanged default: store nothing, so later improvements to the default apply
            if (section, key) == ("chat", "max_tokens") and not (256 <= val <= 128000):
                errors.append("Max answer length: use 256–128000")
                continue
            clean.setdefault(section, {})[key] = val
    return clean, errors


def save(root: Path, updates: dict) -> tuple[dict, list[str], bool]:
    """Merge validated updates into config.toml. Returns (new config, errors, restart_needed)."""
    clean, errors = validate(updates)
    if errors:
        return current(root), errors, False
    cfg = current(root)
    restart = False
    for section, fields in clean.items():
        old = dict(cfg.get(section, {}))
        merged = {**old, **fields}
        merged = {k: v for k, v in merged.items() if v != ""}
        if section in RESTART_SECTIONS and merged != old:
            restart = True
        cfg[section] = merged
    path = root / "config.toml"
    if path.exists():
        shutil.copyfile(path, root / "config.toml.bak")
    path.write_text(dump_toml(cfg), encoding="utf-8")
    return cfg, [], restart


# ---------------------------------------------------------------- secrets
def _secrets_path(root: Path) -> Path:
    return root / "data" / "secrets.json"


def load_secrets(root: Path) -> dict:
    p = _secrets_path(root)
    try:
        return json.loads(p.read_text(encoding="utf-8")) if p.exists() else {}
    except (OSError, json.JSONDecodeError):
        return {}


def set_secret(root: Path, name: str, value: str | None) -> None:
    name = (name or "").strip()
    if not name or not name.replace("_", "").isalnum():
        raise ValueError("Key variable name must be letters, digits and underscores, e.g. OPENAI_API_KEY")
    data = load_secrets(root)
    if value:
        data[name] = value
    else:
        data.pop(name, None)
    p = _secrets_path(root)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(data, indent=1), encoding="utf-8")


def get_secret(root: Path, name: str | None) -> str | None:
    """Environment variable first, then data/secrets.json."""
    if not name:
        return None
    return os.environ.get(name) or load_secrets(root).get(name) or None


def secret_status(root: Path, name: str | None) -> str:
    if not name:
        return "none"
    if os.environ.get(name):
        return "environment"
    if load_secrets(root).get(name):
        return "saved"
    return "missing"


def describe_time() -> str:
    return datetime.now().isoformat(timespec="seconds")
