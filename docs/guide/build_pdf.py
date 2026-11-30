"""Build docs/Hindsight-User-Guide.pdf from the screenshots in docs/images (run capture.py first).

    python docs/guide/build_pdf.py

Uses Playwright with the installed Chrome to print HTML to PDF. If pypdf is installed, a second pass
adds page numbers to the contents list.
"""
from __future__ import annotations

import html
import re
from pathlib import Path

from playwright.sync_api import sync_playwright

DOCS = Path(__file__).resolve().parents[1]
IMG = DOCS / "images"
BUILD = Path(__file__).resolve().parent / "_build"
OUT = DOCS / "Hindsight-User-Guide.pdf"

_figs = [0]


def fig(name: str, caption: str, width: str = "100%") -> str:
    _figs[0] += 1
    src = (IMG / f"{name}.png").as_uri()
    return (f'<figure><img src="{src}" style="max-width:{width}"><figcaption>Figure {_figs[0]}. '
            f'{caption}</figcaption></figure>')


def code(text: str) -> str:
    return f"<pre>{html.escape(text.strip())}</pre>"


SECTIONS: list[tuple[str, str, str]] = []   # (id, title, body)


def section(sid: str, title: str, body: str):
    SECTIONS.append((sid, title, body))


# --------------------------------------------------------------------------------------------- content
section("about", "What Hindsight is", f"""
<p>Hindsight turns your saved X (Twitter) bookmarks into a private library on your own computer. It keeps
whole threads, images, quoted posts and English translations, and lets you:</p>
<ul>
<li><b>Search</b> by exact words or by meaning, in any language, including the text inside images;</li>
<li><b>Browse</b> each bookmark as a full thread, with related bookmarks and more from the same author;</li>
<li><b>Ask</b> questions about the bookmarks you choose and get answers that cite each source, written
by the AI you pick (Claude, Gemini, an OpenAI-compatible service, or a local model through Ollama);</li>
<li><b>Sync</b> new bookmarks from X with one click, and stop a long sync at any time without losing work.</li>
</ul>
<h3>What stays on your computer</h3>
<p>Everything, unless you set up an online AI provider. Your bookmarks, images, the search index, meaning
search, reranking and image reading all run locally. The only times data leaves your computer are:</p>
<table>
<tr><th>When</th><th>What is sent</th><th>Where</th></tr>
<tr><td>Syncing</td><td>Normal page requests while you're signed in</td><td>x.com, in a browser window you can see</td></tr>
<tr><td>Asking a question (if an online AI is set up)</td><td>The instructions, the bookmarks you ticked and your question. <b>Show exactly what was sent</b> shows every word.</td><td>The AI provider you chose</td></tr>
<tr><td>Meaning search with an online provider (optional)</td><td>Bookmark text, to build the index</td><td>Gemini or an OpenAI-compatible service, only if you choose one instead of the local model</td></tr>
</table>
<p>With Ollama for answers and the local meaning-search model, nothing leaves your computer at all.</p>
""")

section("install", "Installing", f"""
<p>Installing takes about 15 minutes, mostly downloads.</p>
<h3>What you need</h3>
<table>
<tr><th>Item</th><th>Notes</th></tr>
<tr><td>Python 3.11 or newer</td><td>From python.org. On Windows, tick <i>Add python.exe to PATH</i> in the installer. Check with <code>py --version</code> (Windows) or <code>python3 --version</code>.</td></tr>
<tr><td>Google Chrome or Microsoft Edge</td><td>Used only for syncing from X. Hindsight drives your installed browser.</td></tr>
<tr><td>About 3 GB of disk space</td><td>Python packages (about 1 GB) and local models (about 1.6 GB), plus your bookmarks' images.</td></tr>
<tr><td>About 4 GB of free memory</td><td>While the app runs with every local model loaded. See <i>Make it lighter</i> in the recipes if memory is tight.</td></tr>
</table>
<h3>1. Get the code</h3>
<p>Download the repository as a ZIP from GitHub (green <b>Code</b> button → <b>Download ZIP</b>) and unzip it,
or clone it:</p>
{code('git clone <repository URL> hindsight' + chr(10) + 'cd hindsight')}
<h3>2. Install</h3>
<p><b>Windows (PowerShell)</b></p>
{code('''py -m venv .venv
.venv\\Scripts\\Activate.ps1
py -m pip install -e ".[all]"''')}
<p>If PowerShell refuses to run the activation script, run
<code>Set-ExecutionPolicy -Scope CurrentUser RemoteSigned</code> once, or call
<code>.venv\\Scripts\\python.exe</code> directly.</p>
<p><b>macOS / Linux</b></p>
{code('''python3 -m venv .venv
source .venv/bin/activate
python -m pip install -e ".[all]"''')}
<p><code>".[all]"</code> installs the app, local meaning search and reranking, image reading, Claude support
and X sync in one go.</p>
<h3>3. Download the models</h3>
{code('hindsight setup')}
<p>This downloads and checks each local model once: meaning search (about 1 GB), the reranker (about
0.6 GB) and image reading (about 30 MB). It also checks that Chrome can be started for syncing. It is safe
to run again at any time. If <code>hindsight</code> isn't found, use <code>python -m hindsight setup</code>
(Windows: <code>py -m hindsight setup</code>).</p>
<h3>4. Start the app</h3>
{code('hindsight serve')}
<p>Your browser opens <b>http://127.0.0.1:8765</b>. Keep the terminal window open while you use the app and
press <b>Ctrl+C</b> in it to stop. On first start, <code>config.toml</code> is created from
<code>config.example.toml</code>.</p>
<h3>Updating later</h3>
{code('''git pull
python -m pip install -e ".[all]"
hindsight setup''')}
<p>Your data (<code>data/</code>, <code>export/</code> and <code>config.toml</code>) is not touched by updates.</p>
""")

section("first-run", "First run: importing your bookmarks", f"""
<p>With no bookmarks yet, the Search page shows how to start.</p>
{fig('01-welcome', 'The welcome page of a new installation.')}
<h3>Connect your X account</h3>
<ol>
<li>Open <b>Settings</b>. The first panel is <b>Your X bookmarks</b>.</li>
<li>Press <b>Connect X account</b>. A Chrome window opens on x.com. Sign in there yourself, including any
two-factor step. Hindsight never sees or stores your password; the login is kept in the app's own browser
profile (<code>data/x-profile</code>), so you only do this once.</li>
<li>The window closes by itself once you're signed in, and the panel shows <b>Account: Connected</b>.</li>
</ol>
{fig('23-settings-sync', 'The sync panel once connected, showing when the last sync ran.')}
<h3>Run the first Full sync</h3>
<p>Press <b>Full sync</b>. Chrome opens X in a visible window (X refuses hidden browsers); leave it open.
You can keep using Hindsight meanwhile. Sync goes at a pace X accepts: roughly 10 to 20 seconds for each
bookmark that has a thread, so a few hundred bookmarks take an hour or two. Progress and a log appear in
the panel.</p>
{fig('24-settings-sync-running', 'A Full sync in progress. The Stop sync button is shown while it runs.')}
<h3>Stop a sync early</h3>
<p>Press <b>Stop sync</b> at any time. Hindsight finishes the bookmark in progress, then saves everything
done so far end to end: images, search, meaning search and image text. A stopped Full sync removes nothing.</p>
{fig('25-settings-sync-stopped', 'After Stop sync: 41 bookmarks were saved and nothing was removed.')}
<h3>Staying up to date</h3>
<table>
<tr><th>Button</th><th>Use it when</th></tr>
<tr><td><b>Get new bookmarks</b></td><td>You've bookmarked more on X. It fetches only new ones and stops as soon as it reaches bookmarks you already have. After a stopped sync, it carries on from where that stopped.</td></tr>
<tr><td><b>Full sync</b></td><td>Now and then, to re-read your whole list. Bookmarks you've removed on X are removed here too, but only once the whole sync has succeeded.</td></tr>
<tr><td><b>Disconnect</b></td><td>To delete the app's X login.</td></tr>
</table>
<p>After a sync, text in new images is read in the background; <b>Status → Image text</b> shows progress.
Search works straight away.</p>
""")

section("search", "Searching", f"""
<p>The Search page lists your bookmarks, newest bookmarked first. Type in the box at the top and results
update as you type. Press <b>/</b> anywhere to jump to the box.</p>
{fig('02-home', 'The Search page with the demonstration collection.')}
<h3>What is searched</h3>
<p>Every tweet of each saved thread, the quoted post, X's English translation of posts in other languages,
the author's name and handle, and the text read from images.</p>
<h3>Exact words</h3>
<p>Matching words are highlighted. A thread shows how many tweets it has.</p>
{fig('03-search-keyword', 'Searching for <i>sourdough</i>.')}
<h3>Search by meaning, across languages</h3>
<p>Meaning search finds posts about the same idea in other words, or in another language. A
<b>Similar meaning</b> badge marks results found this way. If no bookmark has every word you typed, a note
says so and Hindsight shows the closest matches.</p>
{fig('04-search-meaning-crosslang', '<i>easy egg and potato dish</i> finds a Spanish recipe (tortilla de patatas) through its English translation, and a related post by meaning.')}
<h3>Filters</h3>
<p>The <b>Filters</b> column narrows results by: images or video, video only, threads, quote posts, date
range, language and author. The number beside each option is how many results it would leave.</p>
{fig('05-search-filter-language', 'A search limited to posts in Chinese.')}
<h3>Text inside images</h3>
<p>Words inside images are searchable too. A result matched this way shows an <b>[Image text]</b> snippet.</p>
{fig('06-search-image-text', '<i>toothbrush</i> appears only in a packing-list image, yet the post is found.')}
<h3>How the search runs, sort and view</h3>
<table>
<tr><th>Control</th><th>Options</th></tr>
<tr><td>Match (above the results)</td><td><b>Keyword + meaning</b> (default) blends both. <b>Keyword only</b> finds exact words, best for names, codes and rare terms. <b>Meaning only</b> finds the same idea in other words or languages.</td></tr>
<tr><td>Sort</td><td><b>Best match</b>, or by date bookmarked, newest posted or oldest posted.</td></tr>
<tr><td>View</td><td>List, or an image grid (the two buttons on the right).</td></tr>
</table>
{fig('07-grid-view', 'The grid view shows bookmarks by their images.')}
<p>The address bar keeps your search, filters and view, so you can save a search as a browser bookmark.</p>
<h3>Example searches</h3>
<table>
<tr><th>You type</th><th>What you get</th></tr>
<tr><td><code>sourdough</code></td><td>Posts containing the word, highlighted.</td></tr>
<tr><td><code>cheap way to save for retirement</code></td><td>Money posts about an emergency fund and a budget rule, though they use none of these words.</td></tr>
<tr><td><code>Tokyo temples</code></td><td>A post written in Chinese, through meaning search.</td></tr>
<tr><td><code>@garden_notes_demo</code></td><td>Posts from that author.</td></tr>
<tr><td><code>"no special kit"</code> with Keyword only</td><td>The exact phrase.</td></tr>
</table>
""")

section("bookmark", "A bookmark's page", f"""
<p>Click a result, or <b>Open</b> under it, to see the whole bookmark.</p>
{fig('08-bookmark-thread', 'A four-tweet thread with its image, the text read from the image, related bookmarks and more from the same author.', '82%')}
<ul>
<li><b>The thread</b> in order, with images and video thumbnails, and each tweet's time and link.</li>
<li><b>Open on X</b> opens the post on x.com; <b>Profile on X</b> opens the author's profile.</li>
<li><b>Related bookmarks</b> are others closest in meaning. <b>More from</b> lists the author's other bookmarks.</li>
</ul>
<h3>Translations</h3>
<p>Posts in other languages show X's English translation. <b>Show original</b> shows the text as written.</p>
{fig('09-bookmark-translation', 'A Spanish post with its translation, and the original opened.')}
<h3>Text in images</h3>
<p>Under each image whose text was read, <b>Text in the image</b> shows that text, with your search words highlighted.</p>
{fig('10-bookmark-image-text', 'Text read from a gardening chart.', '70%')}
<h3>Image viewer</h3>
<p>Click an image to see it full size. Use the <b>←</b> and <b>→</b> keys to move between images and
<b>Esc</b> to close.</p>
{fig('11-image-viewer', 'The image viewer.')}
<h3>Related bookmarks and quote posts</h3>
{fig('12-related', 'Related bookmarks for a travel packing post.', '82%')}
{fig('13-quote-post', 'A quote post shows the post it quotes, which is searchable too.')}
<h3>Deleting a bookmark</h3>
<p><b>Delete</b> (top right of the page) removes the bookmark from Hindsight everywhere: search, images,
image text and the export files. <b>Get new bookmarks</b> won't bring it back; a <b>Full sync</b> does if
it's still bookmarked on X. To remove it from X as well, un-bookmark it on X.</p>
""")

section("ask", "Asking questions (Ask)", f"""
<p>Ask answers questions from the bookmarks you choose. It works in four steps, and no AI is involved
until step 3.</p>
{fig('14-ask-start', 'The Ask page, with saved conversations on the left.')}
<h3>1. Search</h3>
<p>Type what to look for and press <b>Search</b>. It is the same search as the Search page, re-ordered by the
reranker when one is set up. <b>Filters</b> narrow it by author, language or date.</p>
<h3>2. Choose the sources</h3>
<p>The top results are ticked: 8 by default (set in Settings → Ask), which is also the most one question
can use. Untick any, tick others, or press <b>Load more</b>.</p>
{fig('15-ask-results', 'Results for <i>sourdough starter</i>: only the sourdough thread is kept ticked, and the question is typed.')}
<h3>3. Ask</h3>
<p>Type your question and press <b>Ask about these results</b> (or <b>Ctrl+Enter</b>). The answer appears as
it is written. Each numbered marker links to the bookmark it came from. If the AI cites a number that
matches no source, the citation is removed and the answer says so.</p>
{fig('16-ask-answer', 'An answer citing its source.')}
<p>Under each answer, <b>Written by</b> names the model. If Claude declined and another Claude model
answered instead, that is said too. <b>Show exactly what was sent</b> shows the full request: the
instructions, earlier turns, the sources and your question. Nothing else is sent.</p>
{fig('17-ask-sent', 'Show exactly what was sent: the complete request, word for word.')}
<h3>4. Follow up</h3>
<p>Ask further questions in the same conversation; they use the same sources.</p>
{fig('18-ask-followup', 'A follow-up question answered from the same source.')}
<p>To bring in more sources, press <b>Search again to add sources</b>, search, tick and ask. New sources
continue the numbering.</p>
{fig('19-ask-search-again', 'Search again to add sources to the conversation.')}
<h3>Conversations</h3>
<p>Conversations are saved in the left column. Each keeps a copy of its sources, so it still makes sense
after a bookmark is deleted. <b>×</b> deletes a conversation; <b>+ New conversation</b> starts again.</p>
<h3>A worked example</h3>
<table>
<tr><th>Step</th><th>What you do</th></tr>
<tr><td>Search</td><td><code>sourdough starter</code></td></tr>
<tr><td>Choose</td><td>Keep the four-tweet sourdough thread ticked; untick the pasta and meal-prep posts.</td></tr>
<tr><td>Ask</td><td><i>How do I start a sourdough starter?</i></td></tr>
<tr><td>Follow up</td><td><i>How should I store it once it's ready?</i></td></tr>
<tr><td>Add sources</td><td>Search again for <code>bread</code> and tick anything new.</td></tr>
</table>
<p>The AI used is the one in <b>Settings → AI answers</b>. Its instructions are in <b>Settings → Ask</b>,
where you can read and edit them.</p>
""")

section("authors-status", "Authors and Status", f"""
<h3>Authors</h3>
<p>Everyone you've saved posts from, with how many. Click a name to search their bookmarks.</p>
{fig('20-authors', 'The Authors page.')}
<h3>Status</h3>
<p>The badge at the top right of every page says what the app can do right now; click it for this page.</p>
<table>
<tr><th>Badge</th><th>Meaning</th></tr>
<tr><td>Keyword search only</td><td>Meaning search is off or unavailable. Everything else works.</td></tr>
<tr><td>Meaning search on</td><td>Searches find posts by meaning too. AI answers aren't set up.</td></tr>
<tr><td>Meaning search + Ask on</td><td>Everything, including AI answers on the Ask page.</td></tr>
</table>
{fig('21-status-top', 'The top of the Status page.')}
<p>The Status page shows, with the tools to fix each:</p>
<ul>
<li><b>Mode</b> and the reason for it;</li>
<li><b>Local models</b>: which are downloaded, with <b>Download models</b> if any are missing;</li>
<li><b>Meaning search</b>: provider, model and how much is embedded, with <b>Test connection</b> and <b>Build embeddings</b>;</li>
<li><b>Reranker</b> and <b>Chat (Ask)</b>, with <b>Test chat connection</b>;</li>
<li><b>Image text</b>: how many images have been read, with <b>Read text in images</b> / <b>Continue</b> and <b>Stop</b> (progress is kept);</li>
<li><b>Index</b>: counts, and <b>Re-ingest export</b> after a manual export.</li>
</ul>
{fig('22-status-panels', 'The full Status page.', '80%')}
""")

section("settings", "Settings", f"""
<p>Below the sync panel, settings are grouped by feature, and each says what it does. <b>Save settings</b>
(at the bottom of the screen) applies them straight away, except <i>Server</i> and <i>Files</i>, which need
a restart. The previous settings are kept as <code>config.toml.bak</code>.</p>
<h3>Meaning search</h3>
<p>The model that turns text into meaning. The default is local and multilingual. After changing the model,
use <b>Status → Build embeddings</b> once; vectors are kept per model, so switching back is instant. Choosing
Gemini or an OpenAI-compatible provider sends bookmark text to that service.</p>
{fig('26-settings-meaning', 'Settings → Meaning search.')}
<h3>Reranking</h3>
<p>A second local model re-orders the top results for accuracy, taking 2 to 3 seconds a query on a laptop.
<b>Use for</b> is <code>ask</code> (the default, so typing in Search stays fast) or <code>search_and_ask</code>;
<b>Results to re-order</b> trades accuracy for speed; <code>none</code> turns it off and frees about 0.7 GB.</p>
{fig('27-settings-rerank', 'Settings → Reranking.')}
<h3>AI answers</h3>
<p>The provider, model and key used by Ask. Keys pasted here are stored in <code>data/secrets.json</code> on
your computer, never in <code>config.toml</code>; an environment variable of the same name takes priority.
<b>Effort</b> and <b>Fallback</b> apply to Claude only. See <i>Setting up an AI provider</i>.</p>
{fig('28-settings-ai', 'Settings → AI answers, set up for Claude.')}
<h3>Ask</h3>
<p>How many results are ticked (and the most one question can use), and the instructions sent with every
question, exactly as written. <b>Reset to default</b> restores the original instructions. <b>Also mention
bookmarks that disagree</b> adds a short "other views" section to answers.</p>
{fig('29-settings-ask', 'Settings → Ask, including the instructions the AI gets.', '90%')}
<h3>Image text</h3>
<p>Whether to read text in images, the model size (<code>mobile</code> is light, <code>server</code> is more
accurate but slower), CPU threads, whether new images are read after each sync, and extra languages. The
main model reads English, Chinese and Japanese; Hindi, Korean and Spanish are added by default as extra
languages.</p>
{fig('30-settings-image-text', 'Settings → Image text.')}
<h3>X sync</h3>
<p>The browser used for syncing (Chrome, Edge or Chromium), whether to keep X's English translation of posts
in other languages, and an optional limit on how many bookmarks one <b>Get new bookmarks</b> fetches
(0 means no limit).</p>
{fig('31-settings-x-sync', 'Settings → X sync.')}
""")

section("providers", "Setting up an AI provider", """
<p>Ask can search and choose bookmarks without any AI. To have answers written, pick one provider in
<b>Settings → AI answers</b>, press <b>Save settings</b>, then <b>Status → Test chat connection</b>.</p>
<h3>Claude (Anthropic)</h3>
<ol>
<li>Get an API key at <b>platform.claude.com</b>: sign in, add credit under <i>Billing</i>, then
<i>API keys → Create key</i>. A Claude chat subscription doesn't include API use.</li>
<li>Set <b>Provider</b> to <code>anthropic</code>. Leave <b>Model</b> empty for the default
(<code>claude-opus-5-5</code>) or enter another Claude model.</li>
<li>Set <b>API key variable</b> to <code>ANTHROPIC_API_KEY</code> and paste the key into <b>API key</b>.</li>
</ol>
<h3>Gemini (Google)</h3>
<ol>
<li>Get an API key from <b>Google AI Studio</b>.</li>
<li>Set <b>Provider</b> to <code>gemini</code> and <b>API key variable</b> to <code>GEMINI_API_KEY</code>, and paste the key.</li>
<li>Press <b>Load models from your account</b>, then click the <b>Model</b> box and pick a model. The list
shows only models your key can use.</li>
</ol>
<h3>OpenAI, OpenRouter, LM Studio, vLLM</h3>
<ol>
<li>Set <b>Provider</b> to <code>openai_compat</code>.</li>
<li><b>Base URL</b>: empty for OpenAI, <code>https://openrouter.ai/api/v1</code> for OpenRouter, or your
server's <code>/v1</code> address.</li>
<li>Set <b>API key variable</b> (for example <code>OPENAI_API_KEY</code>), paste the key, then
<b>Load models from your account</b> and pick one.</li>
</ol>
<h3>Ollama (local, nothing leaves your computer)</h3>
<ol>
<li>Install Ollama from ollama.com and download a model, for example <code>ollama pull qwen2.5:14b</code>.</li>
<li>Set <b>Provider</b> to <code>ollama</code> and <b>Model</b> to <code>qwen2.5:14b</code>. Leave <b>Base URL</b>
empty for <code>http://localhost:11434</code>.</li>
</ol>
<p>Larger local models answer better but need more memory.</p>
""")

section("theme", "Dark theme, phones and keyboard", f"""
<p>The moon button at the top right switches between light and dark themes; your choice is remembered.</p>
{fig('32-dark-theme', 'The dark theme.')}
<p>The layout adapts to narrow windows and phone-sized screens. By default the app accepts connections
only from the computer it runs on.</p>
{fig('33-phone', 'Search at phone width.', '38%')}
<h3>Keyboard</h3>
<table>
<tr><th>Key</th><th>Does</th></tr>
<tr><td><b>/</b></td><td>Jump to the search box</td></tr>
<tr><td><b>Ctrl+Enter</b> (Cmd+Enter on a Mac)</td><td>Send the question on the Ask page</td></tr>
<tr><td><b>←</b> <b>→</b></td><td>Previous or next image in the viewer</td></tr>
<tr><td><b>Esc</b></td><td>Close the image viewer</td></tr>
</table>
""")

section("recipes", "How-to recipes", """
<h3>Make it lighter or faster</h3>
<ul>
<li><b>Reranking → Use for: ask</b> keeps typing fast; the reranker then applies only to Ask.</li>
<li><b>Reranking → Reranker: none</b> frees about 0.7 GB of memory.</li>
<li><b>Meaning search → Model:</b> <code>paraphrase-multilingual-MiniLM-L12-v2</code> is lighter. Then <b>Status → Build embeddings</b>.</li>
<li><b>Image text → CPU threads:</b> fewer makes image reading slower but the computer less busy.</li>
</ul>
<h3>Read text in images, or in another language</h3>
<p><b>Status → Image text → Read text in images</b> reads every image once (about 4 seconds each on a laptop
CPU). <b>Stop</b> at any time; <b>Continue</b> picks up where it left off. To add a language, enter it in
<b>Settings → Image text → Extra languages</b> as <code>language:model</code>, for example
<code>ru:cyrillic</code>. The available models are listed in <code>docs/CONFIGURATION.md</code>.</p>
<h3>Back up, or move to another computer</h3>
<table>
<tr><th>Copy</th><th>Why</th></tr>
<tr><td><code>export/</code></td><td>Your bookmarks, images, translations and image text. Everything else can be rebuilt from this.</td></tr>
<tr><td><code>data/hindsight.db</code></td><td>The search index, conversations and image text. Rebuildable, but faster to copy.</td></tr>
<tr><td><code>config.toml</code></td><td>Your settings.</td></tr>
<tr><td><code>data/secrets.json</code></td><td>API keys saved from Settings. Keep it private.</td></tr>
</table>
<p>On the new computer, install Hindsight, put these in the same places and run <code>hindsight setup</code>.
If you copied only <code>export/</code>, run <code>hindsight ingest</code> to rebuild. The X login is tied to one
computer: press <b>Connect X account</b> again.</p>
<h3>Export by hand, without the app's sync</h3>
<p>Open x.com/home in Chrome while signed in, open DevTools (F12) → Console, paste the contents of
<code>scripts/export_inpage.js</code> and press Enter. The comment at the top of the script explains how to
watch progress and copy the result. Save it as <code>export/raw_manual.json</code>, then run
<code>python finalise.py</code>, <code>hindsight ingest</code> and <code>hindsight ocr</code>.</p>
<h3>Measure search quality, or compare AI providers</h3>
<p>Copy <code>eval/questions.example.toml</code> to <code>eval/questions.toml</code>, write questions about your
own bookmarks with the IDs that should come back, then run <code>hindsight eval</code> (add
<code>--models all</code> or <code>--rerankers all</code> to compare). For answers, copy
<code>eval/answer_questions.example.toml</code> and run <code>hindsight eval-answers --providers …</code>.
Reports are written to the <code>eval/</code> folder.</p>
""")

section("cli", "Command line", f"""
<p>Everything the app does can also be done from a terminal. If <code>hindsight</code> isn't found, use
<code>python -m hindsight</code> (Windows: <code>py -m hindsight</code>).</p>
{code('''hindsight setup                                        # download and check local models
hindsight serve [--port 8766] [--no-browser]           # start the web app
hindsight search sourdough starter                     # keyword + meaning
hindsight search "exact phrase" --match keyword
hindsight search travel --author @someone --since 2026-01-01 --media
hindsight ask --search "index funds" what do my bookmarks say about index funds?
hindsight ask --conversation 3 and what about bonds?   # follow-up in a saved conversation
hindsight related <bookmark id>
hindsight ingest                                       # rebuild the index from export/
hindsight embed                                        # build meaning search
hindsight ocr [--status]                               # read text in images
hindsight stats                                        # what is on, and index size
hindsight test-providers                               # check every provider responds''')}
<p><code>hindsight &lt;command&gt; --help</code> lists every option.</p>
""")

section("faq", "Troubleshooting and questions", """
<table>
<tr><th>Problem</th><th>Fix</th></tr>
<tr><td><code>hindsight</code> isn't recognised</td><td>Use <code>python -m hindsight …</code> (Windows <code>py -m hindsight …</code>), or activate the virtual environment first.</td></tr>
<tr><td>"Port in use" when starting</td><td>The app is already running: open http://127.0.0.1:8765. Or use another port: <code>hindsight serve --port 8766</code>.</td></tr>
<tr><td>Connect or sync says Chrome can't be started</td><td>Install Google Chrome, or choose Edge in Settings → X sync. Run <code>hindsight setup</code> to re-check.</td></tr>
<tr><td>A sync stops with an X error or finds nothing</td><td>X may be limiting requests (the sync waits and retries) or may have changed its website. Try again later; everything saved so far is kept.</td></tr>
<tr><td>I closed the sync window by mistake</td><td>The sync stops and keeps what it finished. Press <b>Get new bookmarks</b> (or <b>Full sync</b> again) to carry on.</td></tr>
<tr><td>The first search or question is slow</td><td>Models load on first use after each start. It's quick afterwards.</td></tr>
<tr><td>Status says a model isn't downloaded</td><td>Press <b>Download models</b> on the Status page, or run <code>hindsight setup</code>.</td></tr>
<tr><td>Memory is tight</td><td>Set Reranking or Image text to <code>none</code> in Settings; each frees roughly 0.5 to 1 GB.</td></tr>
<tr><td>Ask says the AI provider is unavailable</td><td>The Status page says why, usually a missing key or model name. Use <b>Test chat connection</b>.</td></tr>
</table>
<h3>Questions</h3>
<p><b>Does Hindsight post or change anything on X?</b> No. It only reads your bookmarks. Deleting a bookmark
in Hindsight doesn't un-bookmark it on X.</p>
<p><b>Can the AI see all my bookmarks?</b> No. It sees only the bookmarks you ticked for that question, and
<b>Show exactly what was sent</b> shows every word.</p>
<p><b>Do I need an AI provider?</b> No. Search, meaning search, image text, related bookmarks and choosing
sources on the Ask page all work without one.</p>
<p><b>Where is my data?</b> In the Hindsight folder: <code>export/</code> (bookmarks and images),
<code>data/</code> (index, conversations, X login, saved keys) and <code>config.toml</code> (settings).</p>
<p><b>Is it slow with thousands of bookmarks?</b> No. Search stays fast; the first sync and the first image
reading take longest, and later syncs fetch only what's new.</p>
""")


# --------------------------------------------------------------------------------------------- layout
CSS = """
@page { size: A4; margin: 16mm 16mm 18mm 16mm; }
* { box-sizing: border-box; }
body { font-family: 'Segoe UI', system-ui, sans-serif; font-size: 10.5pt; line-height: 1.5; color: #1f2522; margin: 0; }
h1, h2, h3 { color: #14231d; line-height: 1.25; }
h2 { font-size: 20pt; margin: 0 0 6mm; padding-bottom: 2mm; border-bottom: 2px solid #1d6b57; break-before: page; }
h2 .num { color: #1d6b57; margin-right: 3mm; }
h3 { font-size: 12.5pt; margin: 6mm 0 2mm; break-after: avoid; }
p, li { margin: 0 0 2.5mm; }
ul, ol { padding-left: 6mm; margin: 0 0 3mm; }
code { font-family: Consolas, 'Cascadia Mono', monospace; font-size: 9.2pt; background: #eef0ec; padding: 0 1mm; border-radius: 1mm; }
pre { font-family: Consolas, 'Cascadia Mono', monospace; font-size: 9pt; background: #f2f3ef; border: 1px solid #dfe2dc;
      border-left: 3px solid #1d6b57; padding: 3mm 4mm; border-radius: 1.5mm; white-space: pre-wrap; break-inside: avoid; margin: 0 0 3mm; }
table { width: 100%; border-collapse: collapse; margin: 1mm 0 4mm; font-size: 9.8pt; break-inside: avoid; }
th { text-align: left; background: #e7efe9; color: #14231d; }
th, td { border: 1px solid #d7ddd6; padding: 1.6mm 2.4mm; vertical-align: top; }
figure { margin: 3mm 0 5mm; break-inside: avoid; text-align: center; }
figure img { display: block; margin: 0 auto; max-height: 205mm; width: auto; height: auto;
             border: 1px solid #d7ddd6; border-radius: 1.5mm; box-shadow: 0 1mm 3mm rgba(0,0,0,.06); }
figcaption { font-size: 9pt; color: #5b645f; margin-top: 2mm; }
.note { background: #fff8e3; border: 1px solid #ecd9a0; border-radius: 2mm; padding: 3mm 4mm; margin: 4mm 0; font-size: 9.8pt; }
.cover { height: 255mm; display: flex; flex-direction: column; justify-content: center; }
.cover .mark { width: 16mm; height: 22mm; background: #1d6b57; clip-path: polygon(0 0,100% 0,100% 100%,50% 78%,0 100%); margin-bottom: 8mm; }
.cover h1 { font-size: 40pt; margin: 0 0 3mm; }
.cover .sub { font-size: 16pt; color: #3d4a44; margin-bottom: 14mm; }
.cover .meta { font-size: 10pt; color: #5b645f; border-top: 1px solid #d7ddd6; padding-top: 4mm; }
.toc h2 { break-before: page; }
.toc ol { list-style: none; padding: 0; font-size: 12pt; }
.toc li { display: flex; align-items: baseline; margin: 0 0 3.2mm; }
.toc li a { color: #14231d; text-decoration: none; }
.toc li .n { color: #1d6b57; width: 9mm; font-weight: 600; }
.toc li .dots { flex: 1; border-bottom: 1px dotted #b7beb8; margin: 0 2mm; transform: translateY(-1.2mm); }
"""

FOOTER = ('<div style="font-family:Segoe UI,sans-serif;font-size:8px;color:#7a837e;width:100%;padding:0 16mm;'
          'display:flex;justify-content:space-between"><span>Hindsight user guide</span>'
          '<span><span class="pageNumber"></span> / <span class="totalPages"></span></span></div>')


def build_html(pages: dict | None) -> str:
    toc = "".join(
        f'<li><span class="n">{i}</span><a href="#{sid}">{html.escape(title)}</a><span class="dots"></span>'
        f'<span>{(pages or {}).get(sid, "")}</span></li>'
        for i, (sid, title, _) in enumerate(SECTIONS, 1))
    body = "".join(f'<section id="{sid}"><h2><span class="num">{i}</span>{html.escape(title)}</h2>{content}</section>'
                   for i, (sid, title, content) in enumerate(SECTIONS, 1))
    return f"""<!doctype html><html lang="en-GB"><head><meta charset="utf-8"><title>Hindsight user guide</title>
<style>{CSS}</style></head><body>
<div class="cover"><div class="mark"></div><h1>Hindsight</h1>
<div class="sub">User guide: setup, every feature, and worked examples</div>
<div class="meta">Search your saved X bookmarks by words, meaning and image text, and ask questions about them.</div></div>
<div class="toc"><h2>Contents</h2><ol>{toc}</ol></div>
{body}</body></html>"""


def page_numbers(pdf: Path) -> dict:
    try:
        from pypdf import PdfReader
    except ImportError:
        return {}
    found = {}
    reader = PdfReader(str(pdf))
    texts = [(p.extract_text() or "") for p in reader.pages]
    for i, (sid, title, _) in enumerate(SECTIONS, 1):
        pat = re.compile(rf"^\s*{i}\s*{re.escape(title[:18])}", re.M)
        for n, t in enumerate(texts[2:], 3):   # skip cover and contents
            if pat.search(t):
                found[sid] = n
                break
    return found


def render(page, text: str):
    BUILD.mkdir(exist_ok=True)
    f = BUILD / "guide.html"
    f.write_text(text, encoding="utf-8")
    page.goto(f.as_uri())
    page.wait_for_load_state("networkidle")
    page.pdf(path=str(OUT), format="A4", print_background=True, display_header_footer=True,
             header_template="<div></div>", footer_template=FOOTER,
             margin={"top": "16mm", "bottom": "18mm", "left": "16mm", "right": "16mm"})


def main():
    with sync_playwright() as p:
        browser = p.chromium.launch(channel="chrome", headless=True)
        page = browser.new_page()
        render(page, build_html(None))
        nums = page_numbers(OUT)
        if nums:
            render(page, build_html(nums))
        browser.close()
    print(f"wrote {OUT} ({OUT.stat().st_size // 1024} KB); contents page numbers: {len(nums)}/{len(SECTIONS)}")


if __name__ == "__main__":
    main()
