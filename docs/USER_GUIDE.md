# Hindsight user guide

Hindsight has five pages, shown along the top: **Search**, **Ask**, **Authors**, **Status** and
**Settings**. The badge on the right says what the app can do right now:

| Badge | Meaning |
|---|---|
| **Keyword search only** | Meaning search is off or unavailable. Everything else works. |
| **Meaning search on** | Searches find posts by meaning too. AI answers aren't set up. |
| **Meaning search + Ask on** | Everything, including AI answers on the Ask page. |

Click the badge for the Status page, which explains why.

---

## Search

Type in the box at the top; results update as you type. Press **/** anywhere to jump to it.

- **What's searched:** every tweet of each saved thread, the quoted post, X's English translation of
  non-English posts, the author, and the text read from images.
- **Highlights** show where your words matched. A **Similar meaning** badge marks results found by
  meaning rather than by your exact words. An **[Image text]** snippet means the match was inside an image.
- **Keyword + meaning / Keyword only / Meaning only** (above the results) changes how this search runs:
  - *Keyword + meaning* (default) blends both.
  - *Keyword only* finds exact words, which is best for names, codes and rare terms.
  - *Meaning only* finds posts about the same idea in other words or languages.
- **Filters** (left): author, language, date range, has images or video, threads only, quote posts.
  The numbers show how many results each would leave.
- **Sort:** relevance, or bookmarked / newest / oldest.
- **View:** list, or an image grid.
- **No match for every word?** Hindsight shows posts matching most of them and says so.

The address bar keeps your search and filters, so you can bookmark or share a search URL with yourself.

## A bookmark's page

Click a result to see the whole thread in order, with images and video thumbnails, the quoted post,
and:

- **Show original** under translated posts, to see the text before translation.
- **Text in the image** under images whose text was read.
- **Related bookmarks**: others most similar in meaning.
- **More from this author.**
- **Open on X** to see the post on x.com.
- **Delete** removes the bookmark from Hindsight everywhere: search, images, image text and the export
  files. *Get new bookmarks* won't bring it back; a *Full sync* does if it's still bookmarked on X.
  To remove it from X too, un-bookmark it on X.

Click an image to view it full size; use the arrow keys to step through, and Esc to close.

## Ask

Ask answers questions from your bookmarks, step by step:

1. **Search.** Type what to look for and press **Search**. This is the same search as the Search page
   (re-ordered by the reranker when one is set up). No AI is involved yet. **Filters** narrow it by
   author, language or date.
2. **Choose.** The top results are ticked: 8 by default, set in Settings → Ask, which is also the
   most you can send with one question. Untick any, tick others, or **Load more**.
3. **Ask about these results.** Type your question. The answer appears as it's written. Each `[1]`,
   `[2]`… is a link to the bookmark it came from. If the AI cites a number that matches no source,
   it's removed and the answer says so.
4. **Follow up.** Ask further questions in the same conversation; they use the same sources. To bring
   in more, press **Search again to add sources**. New sources continue the numbering.

Under each answer:
- **Written by …** names the AI model. If Claude declined and another Claude model answered, that's
  said too.
- **Show exactly what was sent** shows the complete request: the instructions, earlier turns, sources
  and your question. Nothing else is sent.

Conversations are saved in the left column. Each keeps a copy of its sources, so it still makes sense
after a bookmark is deleted. **×** deletes a conversation.

The AI used is the one in Settings → AI answers. Its instructions are in Settings → Ask, where you
can edit them.

## Authors

Everyone you've saved posts from, with counts. Click a name to search their bookmarks.

## Status

What's on and why, and the tools to fix it:

- **Mode** and the reason for it.
- **Local models:** which are downloaded, with **Download models** if any are missing.
- **Meaning search:** provider, model, how much is embedded, **Test connection**, **Build embeddings**.
- **Reranker** and **Chat (Ask)** provider, with **Test chat connection**.
- **Image text:** how many images have been read. **Read text in images** / **Continue** starts or
  resumes, and **Stop** pauses (progress is kept).
- **Index:** counts, and **Re-ingest export** after a manual export.

## Settings

The top panel syncs with X:

| Button | What it does |
|---|---|
| **Connect X account** | Opens Chrome for you to sign in to X. Done once; the login is kept in `data/x-profile`. |
| **Get new bookmarks** | Fetches only bookmarks you've added since the last sync. |
| **Full sync** | Re-reads your whole list. Removes bookmarks you've un-bookmarked on X, but only after the whole sync succeeds. |
| **Stop sync** | Ends a running sync early. Every bookmark finished so far is saved end to end: images, search, meaning search and image text. A stopped Full sync removes nothing. The next Get new bookmarks carries on from where it stopped. |
| **Disconnect** | Deletes the app's X login. |

**Last synced** shows when, which kind, how many were added and removed, and whether it was stopped early.

Below that are all the settings, grouped by feature. Each says what it does; see
[CONFIGURATION.md](CONFIGURATION.md) for detail. **Save settings** applies them straight away, except
Server and Files, which need a restart. The previous settings are kept as `config.toml.bak`.

## Keyboard

| Key | Does |
|---|---|
| **/** | Jump to the search box |
| **Ctrl+Enter** (Cmd+Enter) | Send the question on the Ask page |
| **← →** | Previous / next image in the viewer |
| **Esc** | Close the image viewer |
