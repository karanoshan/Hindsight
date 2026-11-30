# Contributing

Thanks for helping. Hindsight is small and plain on purpose: Python, SQLite, FastAPI, server-rendered
pages and one JavaScript file, with no build step.

## Set up

```bash
python -m venv .venv
source .venv/bin/activate              # Windows: .venv\Scripts\Activate.ps1
python -m pip install -e ".[all,dev]"
python -m pytest -q
```

The tests need no network, API key or model download: AI providers are replaced by local stand-ins
(a fake embedder, reranker, chat model and OCR engine, plus small local HTTP servers for the
Ollama, OpenAI-compatible, Gemini and Claude APIs).

## Where things are

See [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md). In short:
- `hindsight/` is the core library;
- `hindsight/web/` is the web app;
- `hindsight/providers/` holds the pluggable AI providers;
- `scripts/export_inpage.js` is the X export;
- `tests/` holds the tests.

## Adding a provider

Each kind of provider has a registry:
- embedders: `@register_embedder("name")` in `hindsight/providers/base.py`;
- rerankers: `@register_reranker` in `providers/rerank.py`;
- chat: `@register_chat` in `providers/chat.py`.

Implement the small interface the others use (`available()` and `_embed` / `_score` / `stream`), add
it to the provider choices in `settings_store.py` if it's a chat provider, and add a test with a
local stand-in server like those in `tests/test_chat.py` and `tests/test_providers.py`.

## When X changes its website

Only the field helpers near the top of `scripts/export_inpage.js` should need updating. Test by
running the script by hand in a logged-in x.com tab (see the comment at the top) with
`window.__HINDSIGHT_LIMIT = 5` set first, to export just 5 bookmarks.

## Guidelines

- Keep everything local by default; anything that sends data off the computer must be opt-in and
  stated in the UI and docs.
- Never add hidden instructions to AI requests. What's sent must match the "Show exactly what was
  sent" panel.
- Escape all tweet text before display (it's other people's content).
- Add or update tests with every change; `python -m pytest -q` must pass.
