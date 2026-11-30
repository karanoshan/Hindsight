"""Settings (config.toml + defaults) and operating-mode detection."""
from __future__ import annotations

import os
import tomllib
from dataclasses import dataclass, field
from pathlib import Path

DEFAULT_ROOT = Path(os.environ.get("HINDSIGHT_ROOT", Path(__file__).resolve().parent.parent))

MODE_NAMES = {
    "A": "Keyword search only",
    "B": "Meaning search on",
    "C": "Meaning search + Ask on",
}


@dataclass
class Settings:
    root: Path
    export_file: Path
    media_dir: Path
    db_path: Path
    host: str = "127.0.0.1"
    port: int = 8765
    chat: dict = field(default_factory=lambda: {"provider": "none"})
    embeddings: dict = field(default_factory=lambda: {"provider": "none"})
    ocr: dict = field(default_factory=lambda: {"provider": "none"})
    rerank: dict = field(default_factory=lambda: {"provider": "none"})
    ask: dict = field(default_factory=dict)
    x: dict = field(default_factory=dict)


def load(root: Path | str | None = None) -> Settings:
    root = Path(root or DEFAULT_ROOT).resolve()
    cfg: dict = {}
    cfg_file = root / "config.toml"
    example = root / "config.example.toml"
    if not cfg_file.exists() and example.exists():
        cfg_file.write_text(example.read_text(encoding="utf-8"), encoding="utf-8")   # first run: start from the defaults
    if cfg_file.exists():
        cfg = tomllib.loads(cfg_file.read_text(encoding="utf-8"))
    paths = cfg.get("paths", {})
    server = cfg.get("server", {})

    def resolve(key: str, default: str) -> Path:
        p = Path(paths.get(key, default))
        return p if p.is_absolute() else (root / p).resolve()

    return Settings(
        root=root,
        export_file=resolve("export_file", "export/bookmarks.json"),
        media_dir=resolve("media_dir", "export/media"),
        db_path=resolve("db", "data/hindsight.db"),
        host=server.get("host", "127.0.0.1"),
        port=int(server.get("port", 8765)),
        chat=cfg.get("chat", {"provider": "none"}),
        embeddings=cfg.get("embeddings", {"provider": "none"}),
        ocr=cfg.get("ocr", {"provider": "none"}),
        rerank=cfg.get("rerank", {"provider": "none"}),
        ask=cfg.get("ask", {}),
        x=cfg.get("x", {}),
    )


# Operating-mode detection lives in hindsight.runtime (it needs the providers and the database).
