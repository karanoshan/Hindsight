# Configuration

Hindsight's settings live in `config.toml`, created from `config.example.toml` the first time the app
starts. The easiest way to change them is the **Settings** page: it validates each value, saves the
previous file as `config.toml.bak`, and applies changes straight away (except **Server** and **Files**,
which need a restart).

**API keys never go in `config.toml`.** Each provider names an environment variable (e.g.
`ANTHROPIC_API_KEY`); Hindsight reads that variable, or a key you saved on the Settings page, which
is stored in `data/secrets.json` on this computer only. A real environment variable wins.

## Install options

| Install | Gives you |
|---|---|
| `pip install -e .` | The app and keyword search only. No AI packages. |
| `pip install -e ".[local-embed]"` | + local meaning search and the reranker (fastembed) |
| `pip install -e ".[ocr]"` | + text in images (RapidOCR) |
| `pip install -e ".[sync]"` | + syncing from X inside the app (Playwright, which drives your installed Chrome or Edge) |
| `pip install -e ".[anthropic]"` | + Claude for answers (Gemini, OpenAI-compatible services and Ollama need nothing extra) |
| `pip install -e ".[all]"` | All of the above (recommended) |
| `pip install -e ".[all,dev]"` | + test tools |

## `[embeddings]`: meaning search

| Setting | Default | Meaning |
|---|---|---|
| `provider` | `fastembed` | `none` (keyword search only), `fastembed` (local), `ollama` (local, via Ollama), `openai_compat`, `gemini` |
| `model` | `sentence-transformers/paraphrase-multilingual-mpnet-base-v2` | Changing it needs a one-off **Build embeddings**. Local multilingual options: the default (1 GB, best in testing), `…MiniLM-L12-v2` (0.2 GB, faster), `intfloat/multilingual-e5-large` (2.2 GB). Gemini default: `gemini-embedding-001`. |
| `min_similarity` | `0.40` | Meaning matches below this are ignored. Each model needs its own value; `hindsight eval` suggests one. |
| `index` | `sqlite-vec` | `sqlite-vec` (a vector index inside the database) or `numpy` (in memory). Same results. Falls back to numpy if sqlite-vec can't load. |
| `cache_dir` | `data/models` | Where local models are downloaded. |
| `base_url`, `api_key_env` | | For `ollama`, `openai_compat` and `gemini`. |

## `[rerank]`: reranking

A second local model reads your question next to each of the top results and re-orders them by
relevance. It improves the order, at a cost of about 2–3 s per query on a laptop CPU.

| Setting | Default | Meaning |
|---|---|---|
| `provider` | `fastembed` | `none` or `fastembed` |
| `model` | `BAAI/bge-reranker-v2-m3-int8` | Multilingual, 0.6 GB. `jinaai/jina-reranker-v2-base-multilingual` is another multilingual option; `Xenova/ms-marco-MiniLM-L-12-v2` is fast but English-only. |
| `use_for` | `ask` | `ask` = the Ask page's search only; `search_and_ask` = normal search as well (slower typing). |
| `top_n` | `15` | How many top results are re-ordered (2–100). |

## `[chat]`: AI answers

| Setting | Default | Meaning |
|---|---|---|
| `provider` | `none` | `none`, `anthropic` (Claude), `gemini`, `openai_compat`, `ollama` |
| `model` | | Claude: empty = `claude-opus-5-5`. Gemini and OpenAI-compatible: use **Load models from your account**. Ollama: a model you've pulled, e.g. `qwen2.5:14b`. |
| `base_url` | | Empty for Claude, Gemini and OpenAI. OpenRouter `https://openrouter.ai/api/v1`; Ollama `http://localhost:11434`. |
| `api_key_env` | | e.g. `ANTHROPIC_API_KEY`, `GEMINI_API_KEY`, `OPENAI_API_KEY`, `OPENROUTER_API_KEY` |
| `effort` | `high` | Claude only: `low` … `max`. More = better, slower and dearer. |
| `fallback` | `true` | Claude only: if Claude's safety checks decline, Anthropic re-runs the request on another Claude model, and the answer says so. |
| `max_tokens` | `16000` | Upper limit on answer length. |
| `temperature` | | Gemini, OpenAI-compatible and Ollama only. |
| `num_ctx` | `16384` | Ollama only: its context window. Ollama's own default is too small for several sources. |

## `[ask]`

| Setting | Default | Meaning |
|---|---|---|
| `system_prompt` | (built in) | The instructions sent with every question. Empty = the built-in default, shown and editable on the Settings page. |
| `show_disagreeing` | `false` | Also mention bookmarks that disagree with the view you're exploring. |
| `sources` | `8` | Results ticked by default on the Ask page, and the most sent with one question (1–20). |

## `[ocr]`: image text

| Setting | Default | Meaning |
|---|---|---|
| `provider` | `rapidocr` | `none` or `rapidocr` (local PP-OCRv5 models) |
| `model_type` | `mobile` | `mobile` (light, about 80 MB of memory while reading) or `server` (more accurate, slower). Changing it re-reads all images. |
| `threads` | `2` | CPU threads while reading images. |
| `after_sync` | `true` | Read new images after each sync. |
| `lang_models` | `hi:devanagari,ko:korean,es:latin` | Extra languages as `bookmark language:model`, comma-separated. Others use the default model (English, Chinese, Japanese). |

Models available for `lang_models`:

| Model | Covers |
|---|---|
| `latin` | Spanish, French, German, Portuguese, Italian and other Latin-script languages |
| `cyrillic`, `eslav` | Russian, Ukrainian, Bulgarian… |
| `devanagari` | Hindi, Marathi, Nepali |
| `korean`, `japan`, `chinese_cht` | Korean, Japanese, Traditional Chinese |
| `ta`, `te`, `ka`, `th`, `el` | Tamil, Telugu, Kannada, Thai, Greek |
| `arabic` | Arabic, Persian, Urdu. Needs `pip install "rapidocr[rtl]"` first. |

The language code is the bookmark's detected language (shown in the Search language filter).
Hindsight currently detects `en`, `es`, `zh`, `ja`, `ko`, `hi`, `ar` and `ru`.

## `[x]`: syncing

| Setting | Default | Meaning |
|---|---|---|
| `browser` | `chrome` | `chrome`, `msedge` or `chromium` (an installed browser Hindsight drives) |
| `translate` | `true` | Save X's English translation of non-English posts |
| `limit` | `0` | Most bookmarks per *Get new bookmarks* (0 = no limit). Full sync ignores it. |
| `headless` | `false` | Leave off: X refuses hidden browsers. |

## `[server]` and `[paths]`

| Setting | Default | Meaning |
|---|---|---|
| `server.host` | `127.0.0.1` | Keep this, so only your computer can reach the app. |
| `server.port` | `8765` | |
| `paths.export_file` | `export/bookmarks.json` | |
| `paths.media_dir` | `export/media` | |
| `paths.db` | `data/hindsight.db` | |

`HINDSIGHT_ROOT` (an environment variable) points Hindsight at another project folder;
`hindsight --root <folder>` does the same for one command.
