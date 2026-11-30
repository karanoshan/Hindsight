# Installing Hindsight

This takes about 15 minutes, most of it downloads.

## 1. What you need

| | |
|---|---|
| **Python 3.11 or newer** | [python.org/downloads](https://www.python.org/downloads/). On Windows, tick "Add python.exe to PATH" in the installer. |
| **Google Chrome** (or Microsoft Edge) | Used only for syncing from X. Hindsight drives your installed browser; it doesn't download one. |
| **About 3 GB of free disk space** | Python packages (about 1 GB) and local models (about 1.6 GB), plus your bookmarks' images. |
| **About 4 GB of free memory** | While the app runs with all local models loaded. |

Check Python with `python --version` (Windows: `py --version`).

## 2. Get the code

Download this repository (green **Code** button → **Download ZIP** on GitHub, then unzip), or:

```bash
git clone <this repository's URL> hindsight
cd hindsight
```

## 3. Install

A virtual environment keeps Hindsight's packages separate from the rest of your system. Recommended:

**Windows (PowerShell)**

```powershell
py -m venv .venv
.venv\Scripts\Activate.ps1
py -m pip install -e ".[all]"
```

If PowerShell refuses to run the activation script, run
`Set-ExecutionPolicy -Scope CurrentUser RemoteSigned` once, or use `.venv\Scripts\python.exe` directly.

**macOS / Linux**

```bash
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -e ".[all]"
```

`".[all]"` installs everything: the app, local meaning search and reranking, image text, Claude
support and X sync. Smaller installs are possible (see [CONFIGURATION.md](CONFIGURATION.md#install-options)).

## 4. Download the models

```bash
hindsight setup
```

This downloads and checks every local model once (meaning search about 1 GB, reranker about 0.6 GB,
image text about 30 MB) and checks that Chrome can be started for syncing. It's safe to run again.
If the `hindsight` command isn't found, use `python -m hindsight setup` (Windows: `py -m hindsight setup`).

## 5. Start the app

```bash
hindsight serve
```

Your browser opens **http://127.0.0.1:8765**. Keep the terminal window open while you use the app;
press **Ctrl+C** in it to stop. On first start, `config.toml` is created from `config.example.toml`.

## 6. Import your bookmarks

1. Open **Settings → Your X bookmarks → Connect X account**. A Chrome window opens: sign in to X
   there yourself (including any two-factor step). It closes by itself once you're in.
2. Press **Full sync**. Keep the Chrome window open (X refuses hidden browsers); you can use the app
   meanwhile. It goes at an X-friendly pace: roughly 10–20 seconds per bookmark that has a thread,
   so a few hundred bookmarks take an hour or two. **Stop sync** ends early and keeps everything
   finished so far.
3. When it finishes, text in your images is read in the background (Status → Image text shows
   progress). Search works straight away.

Later, use **Get new bookmarks** to fetch only what you've saved since.

## 7. Optional: AI answers

Ask can find bookmarks without AI. To have answers written, add a provider in
**Settings → AI answers**: see [HOWTO.md](HOWTO.md#use-claude-for-answers) for Claude, Gemini,
OpenAI-compatible services or a local Ollama model.

## Updating

```bash
git pull                                 # or download the new ZIP over the old folder
python -m pip install -e ".[all]"
hindsight setup
```

Your data (`data/`, `export/`, `config.toml`) is untouched by updates.

## Troubleshooting

| Problem | Fix |
|---|---|
| `hindsight` isn't recognised | Use `python -m hindsight …` (Windows `py -m hindsight …`), or activate the virtual environment first. |
| "port in use" when starting | The app is already running: open http://127.0.0.1:8765. Or start another on a different port: `hindsight serve --port 8766`. |
| Connect or sync says Chrome can't be started | Install Google Chrome, or choose Edge in Settings → X sync. Run `hindsight setup` to re-check. |
| Sync stops with an X error, or finds nothing | X may have rate-limited you (the sync waits and retries) or changed its website. Try again later; everything saved so far is kept. |
| The first search or question is slow | Models load on first use after each start; it's quick afterwards. `hindsight setup` avoids first-time downloads. |
| Status says a model isn't downloaded | Press **Download models** on the Status page, or run `hindsight setup`. |
| Memory is tight | Set Reranking to `none`, or Image text to `none`, in Settings. Each frees roughly 0.5–1 GB. |
| Ask says the AI provider is unavailable | The Status page says why: usually a missing API key or model name. Use **Test chat connection** there. |
