# How Hindsight works

Hindsight is one Python package (`hindsight/`) with a web app and a command line on the same core, so
both behave identically. Everything runs on one computer; AI providers are optional plug-ins.

```
 X (your browser session)
   │  scripts/export_inpage.js runs inside a logged-in x.com page and reads the same data the X app
   │  receives: bookmarks, whole author threads, quoted posts, media, X's English translations
   ▼
 export/raw_*.json ──► finalise ──► export/bookmarks.json + export/media/ (images downloaded)
   ▼
 ingest ──► data/hindsight.db (SQLite, one file)
   │          bookmarks · tweets · media · chunks · keyword index (FTS5) · vectors (sqlite-vec)
   │          image text · conversations
   ├─► embeddings (meaning search)      local fastembed │ Ollama │ OpenAI-compatible │ Gemini
   ├─► OCR (image text, background)     local RapidOCR PP-OCRv5
   ▼
 search: keyword (BM25) + meaning (vectors) ──► reciprocal rank fusion ──► optional reranker
   ▼
 web app (FastAPI, 127.0.0.1) and CLI ──► Ask: ticked results + question ──► chat provider
                                                 Claude │ Gemini │ OpenAI-compatible │ Ollama
```

## Modules

| Module | Does |
|---|---|
| `xsync.py` | In-app sync: drives your installed Chrome via Playwright with the app's own browser profile; *Get new*, *Full sync*, *Stop* |
| `finalise.py` | Merges raw exports (newest first), applies translations, downloads images |
| `ingest.py` | Loads bookmarks into SQLite; unchanged bookmarks are skipped by content hash |
| `chunk.py` | Splits threads into search chunks (about 600 characters); promotional last tweets get their own chunk |
| `search.py` | Keyword and meaning search, fusion, filters, facets, reranking, bookmark detail |
| `vectors.py` | Builds embeddings and the sqlite-vec index (numpy fallback) |
| `ocr.py` | Image text: cache per image file, search chunks, background job |
| `ask.py` | Ask: search → sources → the exact request → citation check → saved conversations |
| `providers/` | Pluggable embedders, rerankers and chat providers, each behind one small interface and a registry |
| `runtime.py` | Builds providers from settings, decides the mode, falls back when a provider is unreachable |
| `delete.py` | Removes a bookmark everywhere and remembers it so update syncs don't bring it back |
| `setup.py` | Downloads and checks local models (`hindsight setup`) |
| `evaluate.py`, `eval_answers.py` | Measure search quality and compare AI providers on your own questions |
| `web/` | FastAPI app, Jinja templates, one stylesheet and one script, with no build step |

## Key decisions

| Decision | Why |
|---|---|
| Read X's own data from a logged-in page, not scrape HTML | X's page markup changes often. The data the X app receives includes full threads and translations, and proved more robust. |
| One SQLite file | No server to run, easy backup, and changes (including removals) are all-or-nothing in one transaction. |
| Trigram keyword index | Works for Chinese, Hindi and Korean, which word-based indexes can't split. |
| Hybrid ranking (reciprocal rank fusion) | Keywords miss paraphrases; meaning misses exact terms. Fusion settings were tuned on a test set. |
| sqlite-vec inside the same file | A real vector index, identical results to in-memory search, no extra service. Derived from stored vectors, so it can always be rebuilt. |
| Local multilingual models chosen by measurement | Picked with `hindsight eval` on real questions, including cross-language ones. |
| Reranker on Ask by default | Better ordering, at 2–3 s per query on a CPU: fine for questions, slow for typing. |
| Local OCR with a cache per image, mirrored to `export/image_text.json` | No upload, about 80 MB of memory, and never redone, even after a database rebuild. |
| Ask: search first, the user chooses, then the AI answers | The user sees and controls the sources; the AI never searches on its own. |
| Visible, editable instructions; "show exactly what was sent" | No hidden behaviour. The request is stored with each answer. |
| Citations checked after every answer | References that match no source are removed, so every link points at a real bookmark. |
| Graceful fallback (modes A, B and C) | Search never depends on an AI provider being reachable. |

## Data on disk

| Path | Contains | In git? |
|---|---|---|
| `export/raw_*.json` | Raw exports (each sync adds one) | No |
| `export/bookmarks.json` | The merged export Hindsight indexes | No |
| `export/media/` | Downloaded images and video thumbnails | No |
| `export/translations.json`, `export/image_text.json` | Translations and image text, kept across rebuilds | No |
| `export/deleted.json` | Bookmarks deleted in the app (cleared by a Full sync) | No |
| `export/backup/` | Earlier export files, copied before each Full sync | No |
| `data/hindsight.db` | The database | No |
| `data/models/` | Downloaded local models | No |
| `data/x-profile/` | The app's own browser profile with your X login | No |
| `data/secrets.json` | API keys saved from Settings | No |
| `config.toml` | Your settings | No |

## Sync, in more detail

- **Get new bookmarks** passes the IDs you already have to the export script, which stops listing
  after 5 known bookmarks in a row and exports only new ones. They're saved as `raw_new_<time>.json`
  and merged; nothing is removed.
- **Full sync** exports the whole list. Before anything changes, the previous files are copied to
  `export/backup/`. If the new list is under half your current bookmarks, it's treated as a failed
  listing. Removal of un-bookmarked items happens in the same database transaction as the import,
  and only after the whole sync succeeds.
- **Stop sync** sets a flag the export script checks between bookmarks and during waits. It finishes
  with the bookmarks completed so far, which are saved through the same path as *Get new* (never
  removing anything). Their IDs are remembered so the next *Get new* doesn't mistake them for the
  point where it caught up.
- Progress inside the X page is kept in the page's IndexedDB, so a re-run skips bookmarks already built.
- Image text is read after the sync has finished, as its own background job, so search and meaning
  search are ready first.
