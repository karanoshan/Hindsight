# Hindsight

**A private search engine and AI assistant for your saved X (Twitter) bookmarks.**

You save posts on X to read later, and then can't find them again. Hindsight copies your bookmarks
to your own computer (whole threads, images, quoted posts and X's English translations), makes them
searchable by words *and* by meaning in any language, reads the text inside images, and can answer
questions with every point linked to the bookmark it came from.

Everything runs on your machine. It works with no AI at all; AI features are optional and pluggable
(local models, Claude, Gemini, any OpenAI-compatible service, or Ollama).

## What it does

| | |
|---|---|
| **Sync from X** | One click in the app: *Get new bookmarks* or *Full sync*, with a *Stop* button that keeps everything finished so far. Threads, images, quoted posts and English translations come with each bookmark. |
| **Search** | Results as you type, highlighted matches, filters (author, date, language, images, threads, quotes), list or image grid. |
| **Meaning search** | Finds posts by what they mean, in any language ("deworming foods" finds "parasite cleanse"), plus related bookmarks on every page. |
| **Image text** | Text inside images (infographics, screenshots, charts) is read locally and becomes searchable. |
| **Ask** | Search, keep the results you want, ask a question: the answer cites its sources, and follow-ups use the same bookmarks. Conversations are saved. |
| **You stay in control** | The AI's instructions are visible and editable; every answer shows exactly what was sent. Delete any bookmark. |

## Quick start

Needs **Python 3.11+** and **Google Chrome** (or Edge, for syncing). From this folder:

```bash
python -m pip install -e ".[all]"      # Windows: py -m pip install -e ".[all]"
hindsight setup                        # downloads the local models once (about 1.6 GB)
hindsight serve                        # opens http://127.0.0.1:8765
```

Then in the app: **Settings → Your X bookmarks → Connect X account**, sign in to X in the window that
opens, and press **Full sync**. If the `hindsight` command isn't found, use `python -m hindsight`
(Windows: `py -m hindsight`) instead.

Full instructions: **[docs/INSTALL.md](docs/INSTALL.md)**.

## Documentation

| Guide | For |
|---|---|
| [Install](docs/INSTALL.md) | Installing on Windows, macOS or Linux, first sync, troubleshooting |
| [User guide](docs/USER_GUIDE.md) | Every page and button: search, Ask, sync, delete, image text, Status |
| [Illustrated guide (PDF)](docs/Hindsight-User-Guide.pdf) | Setup and every feature, with screenshots and worked examples (fictional demo data) |
| [How-to](docs/HOWTO.md) | Recipes: add Claude or Gemini, switch models, back up, move to a new PC, re-read images… |
| [Configuration](docs/CONFIGURATION.md) | Every setting in `config.toml` and on the Settings page |
| [Architecture](docs/ARCHITECTURE.md) | How it works inside, the data it keeps, and why it's built this way |
| [Contributing](CONTRIBUTING.md) | Running the tests and changing the code |

## Privacy

- Hindsight listens only on `127.0.0.1`: other computers can't reach it.
- Your bookmarks, images, database and the app's X login stay in this folder (`data/`, `export/`),
  which git ignores. Nothing is uploaded anywhere by default.
- Your X password is never seen or stored by Hindsight: you sign in to X yourself in a browser window.
- Only if you switch on an **online** AI provider does anything leave your computer, and then only
  what that feature needs: for Ask, your question, the earlier turns and the bookmarks you ticked;
  for online meaning search, your bookmark text when the index is built. Ollama and the default
  local models keep everything on your machine.

## Use responsibly

Hindsight reads **your own** bookmarks from a browser window you're signed in to, slowly and visibly,
much as you would by scrolling. Automating a browser may still be against X's terms of service: use it
at your own risk, for personal use. X changes its website from time to time; when it does, syncing
may stop working until the export script is updated (everything already saved keeps working).

## Licence

[MIT](LICENSE).
