# How-to recipes

Short answers to common tasks. Commands use `hindsight …`; if that isn't found, use
`python -m hindsight …` (Windows: `py -m hindsight …`).

- [Use Claude for answers](#use-claude-for-answers)
- [Use Gemini for answers](#use-gemini-for-answers)
- [Use OpenAI, OpenRouter or another OpenAI-compatible service](#use-openai-openrouter-or-another-openai-compatible-service)
- [Use a local model with Ollama (nothing leaves your computer)](#use-a-local-model-with-ollama)
- [Change the instructions the AI gets](#change-the-instructions-the-ai-gets)
- [Switch the meaning-search model](#switch-the-meaning-search-model)
- [Make search faster or lighter](#make-search-faster-or-lighter)
- [Keep up to date with new bookmarks](#keep-up-to-date-with-new-bookmarks)
- [Stop a long sync and continue later](#stop-a-long-sync-and-continue-later)
- [Read text in images, or in another language](#read-text-in-images-or-in-another-language)
- [Back up, or move to another computer](#back-up-or-move-to-another-computer)
- [Export bookmarks by hand (without the app's sync)](#export-bookmarks-by-hand)
- [Measure search quality on your own bookmarks](#measure-search-quality-on-your-own-bookmarks)
- [Compare AI providers](#compare-ai-providers)
- [Use the command line instead of the web app](#use-the-command-line)

---

## Use Claude for answers

1. Get an API key at **platform.claude.com**: sign in, add credit under *Billing*, then
   *API keys → Create key*. A Claude chat subscription doesn't include API use.
2. In Hindsight: **Settings → AI answers**:
   - set **Provider** to `anthropic`;
   - leave **Model** empty for the default, Claude Opus 5.5, or choose another Claude model;
   - set **API key variable** to `ANTHROPIC_API_KEY`;
   - paste the key into **API key**.
3. Press **Save settings**, then **Status → Test chat connection**.

**Effort** sets how hard Claude thinks (more is better, slower and dearer). **Fallback** lets
Anthropic re-run a declined request on another Claude model; the answer says when that happened.

## Use Gemini for answers

1. Get an API key from **Google AI Studio**.
2. In **Settings → AI answers**:
   - set **Provider** to `gemini`;
   - set **API key variable** to `GEMINI_API_KEY`;
   - paste the key into **API key**.
3. Press **Load models from your account**, click the **Model** box and pick a model. This lists the
   models your key can actually use, so names are never out of date.
4. **Save settings**, then **Status → Test chat connection**.

## Use OpenAI, OpenRouter or another OpenAI-compatible service

In **Settings → AI answers**:
- set **Provider** to `openai_compat`;
- set **Base URL**: leave empty for OpenAI, `https://openrouter.ai/api/v1` for OpenRouter, or your
  server's `/v1` address for LM Studio or vLLM;
- set **API key variable** (e.g. `OPENAI_API_KEY`, `OPENROUTER_API_KEY`) and paste the key.

Then **Load models from your account**, pick a model and save. OpenRouter gives access to many
providers' models with one key.

## Use a local model with Ollama

1. Install Ollama from [ollama.com](https://ollama.com), then download a model, e.g. `ollama pull qwen2.5:14b`.
2. In **Settings → AI answers**, set **Provider** to `ollama` and **Model** to `qwen2.5:14b`. Leave
   Base URL empty for `http://localhost:11434`.

Nothing leaves your computer. Larger models answer better but need more memory. The app raises
Ollama's context window to 16k so all the sources fit.

## Change the instructions the AI gets

**Settings → Ask → Instructions the AI gets with every question.** They're sent exactly as written.
**Reset to default** restores the original. **Also mention bookmarks that disagree** adds a short
"other views" section at the end of answers.

## Switch the meaning-search model

1. **Settings → Meaning search → Model**: pick another model, e.g. the lighter
   `paraphrase-multilingual-MiniLM-L12-v2`. Then save.
2. **Status → Build embeddings** (or `hindsight embed`) builds the index for that model once.

Meaning search uses keywords only until the build finishes. Vectors are kept per model, so switching
back is instant. To use Gemini or OpenAI embeddings instead, set **Provider** to `gemini` or
`openai_compat` and add the key. Your bookmark text is then sent to that provider.

## Make search faster or lighter

- **Reranking → Use for: `ask`** keeps typing fast; the reranker then only applies to Ask.
- **Reranking → Results to re-order:** fewer is faster.
- **Reranking → Reranker: `none`** turns it off and frees about 0.7 GB of memory.
- **Image text → CPU threads:** fewer makes image reading slower but the computer less busy.

## Keep up to date with new bookmarks

**Settings → Get new bookmarks** after you've saved more on X. It stops as soon as it reaches
bookmarks you already have. Run **Full sync** now and then to remove ones you've un-bookmarked on X.

## Stop a long sync and continue later

Press **Stop sync**. Every bookmark finished so far is saved, including its images, search entries,
meaning search and image text. The one in progress is left for next time. Later, press
**Get new bookmarks** to carry on. For a stopped **Full sync**, run **Full sync** again; nothing was
removed in the meantime.

## Read text in images, or in another language

- **Status → Image text → Read text in images** reads every image once, about 4 seconds each on a
  laptop CPU. **Stop** at any time; **Continue** later picks up where it left off.
- New images are read after each sync automatically (Settings → Image text → *Read new images after
  each sync*).
- **Other languages:** the default model reads English, Chinese and Japanese. Add a language in
  **Settings → Image text → Extra languages** as `language:model`, e.g. `ru:cyrillic`. The available
  models are listed in [CONFIGURATION.md](CONFIGURATION.md#image-text-ocr).

## Back up, or move to another computer

Copy these folders and files; they're everything that's yours:

| | |
|---|---|
| `export/` | Your bookmarks, images, translations and image text. Hindsight can rebuild everything else from this. |
| `data/hindsight.db` | The search index, saved conversations and image text. Rebuildable from `export/`, but faster to copy. |
| `config.toml` | Your settings. |
| `data/secrets.json` | API keys saved from Settings. Keep it private. |

On the new computer, install Hindsight ([INSTALL.md](INSTALL.md)), put the copied items in the same
places, and run `hindsight setup`. If you only copied `export/`, run `hindsight ingest` to rebuild the
index; image text is restored from `export/image_text.json` without re-reading.

The app's X login (`data/x-profile`) is tied to one computer: press **Connect X account** again on the new one.

## Export bookmarks by hand

If the in-app sync can't run, open x.com/home in Chrome while signed in, open DevTools (F12) →
Console, paste the contents of `scripts/export_inpage.js` and press Enter. The comment at the top of
the script explains how to watch progress and copy the result. Save it as `export/raw_manual.json`, then:

```bash
python finalise.py          # downloads images, applies translations, writes export/bookmarks.json
hindsight ingest            # adds them to the search index and builds meaning search
hindsight ocr               # reads the text in the new images
```

## Measure search quality on your own bookmarks

Copy `eval/questions.example.toml` to `eval/questions.toml` and write 20–40 questions about your own
bookmarks, each with the bookmark IDs that should come back. Then:

```bash
hindsight eval                         # keyword vs meaning vs hybrid with your settings
hindsight eval --models all            # also compare other meaning-search models
hindsight eval --rerankers all         # and rerankers
```

The results are written to `eval/report.md`. Use them to choose models and the similarity floor.

## Compare AI providers

Copy `eval/answer_questions.example.toml` to `eval/answer_questions.toml`, write questions, then:

```bash
hindsight eval-answers --providers anthropic:claude-opus-5-5,gemini:<model>,ollama:qwen2.5:14b
```

`eval/answers-report.md` compares them side by side: answered or declined, citations, removed
citations, and phrases that judge or hedge rather than inform. `--judge anthropic:claude-opus-5-5`
also checks that each citation supports its sentence, at one extra request per answer.

## Use the command line

```bash
hindsight search sourdough starter                     # keyword + meaning
hindsight search "exact phrase" --match keyword
hindsight search travel --author @someone --since 2026-01-01 --media
hindsight ask --search "index funds" what do my bookmarks say about index funds?
hindsight ask --conversation 3 and what about bonds?   # follow-up in a saved conversation
hindsight related <bookmark id>
hindsight stats                                        # what's on and the index size
hindsight test-providers                               # check every provider responds
hindsight ocr --status
hindsight serve --port 8766 --no-browser
```

`hindsight <command> --help` lists every option.
