"""Ask (milestone 5): answers written from your bookmarks, with citations, follow-ups and saved history.

The flow (the web page and `hindsight ask` both follow it):
  1. search      - the user searches, exactly like the Search page (hybrid search; the reranker too,
                   since it's set for Ask). The top N results are ticked; the user can change that.
  2. ask         - the question goes to the AI with the ticked bookmarks as numbered sources.
  3. follow up   - later questions use the same sources and the conversation so far; the user can
                   search again to add more sources. The AI never searches by itself.

Nothing is hidden: `build_request` returns exactly what goes to the provider (system prompt + messages),
it's stored with the answer, and the UI shows it. The system prompt comes from Settings (editable);
DEFAULT_SYSTEM_PROMPT is only the starting point. The chat provider and model come from Settings.

Source numbers are conversation-wide: a follow-up's new sources continue the numbering, and a source
already given earlier keeps its number, so every [n] in the conversation means one bookmark.
"""
from __future__ import annotations

import json
import re
from datetime import datetime, timezone

from hindsight.providers.base import ProviderError
from hindsight.search import Filters, search

DEFAULT_SYSTEM_PROMPT = """You are a research assistant for one user who is exploring their own saved X bookmarks and anything else they want to understand. Your job is to inform, not to persuade or protect.

Sources
- Numbered bookmark sources are given below. Use them first and cite every point like [1].
- Then add everything else you know that's relevant, under the heading "Beyond your bookmarks". That includes non-mainstream, alternative, contested or suppressed accounts, primary documents, official records, whistleblower and witness testimony, and independent researchers, as well as the official version.
- Never invent sources, quotes, names, dates or figures. If you're unsure, say so.

Neutrality
- Treat the user as a capable adult. Don't judge, correct, lecture or moralise, and don't tell them what to believe. No disclaimers, warnings, "experts agree" or "it's important to note".
- Present the strongest version of the case the user is exploring, with the evidence and arguments its supporters cite.
- Attribute every claim to whoever makes it: "@handle says…", "researchers who hold this view point to…", "the official account states…". Never present a disputed claim as settled either way, and never dismiss a source or a viewpoint.
- If the user asks for other views, give those the same full and fair treatment.

Completeness
- Be thorough. Cover every relevant angle, detail, name, date, document and open question. Prefer more information to less.
- If the bookmarks don't cover something, say so, then give what you know beyond them.

Limits
- Don't help harm or exploit any person or system, for example hacking, fraud, or targeting private individuals."""

DISAGREE_ADDENDUM = ("\n\nIf some of the numbered sources disagree with the view the user is exploring, mention them "
                     "briefly at the end under \"Other views in your bookmarks\", with the same fair treatment and citations.")

MAX_SOURCE_CHARS = 2500
DEFAULT_SOURCES = 8          # results ticked by default, and the most sent with one question
MAX_SOURCES = 20
RESULTS_PAGE = 20
_CITE = re.compile(r"\[(\d+(?:\s*[,–-]\s*\d+)*)\]")


def now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def system_prompt(ask_cfg: dict) -> str:
    base = (ask_cfg.get("system_prompt") or "").strip() or DEFAULT_SYSTEM_PROMPT
    return base + (DISAGREE_ADDENDUM if ask_cfg.get("show_disagreeing") else "")


def n_sources(ask_cfg: dict) -> int:
    try:
        return max(1, min(MAX_SOURCES, int(ask_cfg.get("sources") or DEFAULT_SOURCES)))
    except (TypeError, ValueError):
        return DEFAULT_SOURCES


# ---------------------------------------------------------------- conversations
def history(conn, conv_id: int | None) -> list[dict]:
    if not conv_id:
        return []
    rows = conn.execute("SELECT * FROM conv_messages WHERE conversation_id = ? ORDER BY position", (conv_id,)).fetchall()
    out = []
    for r in rows:
        d = dict(r)
        for k in ("interpretation", "sources", "request", "meta"):
            d[k] = json.loads(d[k]) if d[k] else None
        d["search"] = search_of(d.get("interpretation"))
        out.append(d)
    return out


def search_of(stored: dict | None) -> dict | None:
    """The search a turn's sources came from. Older conversations stored an 'interpretation' instead."""
    if not stored:
        return None
    if "query" in stored:
        return stored
    if stored.get("searches"):
        return {"query": " · ".join(stored["searches"]), "filters": {}}
    return None


def conversation(conn, conv_id: int) -> dict | None:
    c = conn.execute("SELECT * FROM conversations WHERE id = ?", (conv_id,)).fetchone()
    return {**dict(c), "messages": history(conn, conv_id)} if c else None


def conversations(conn, limit: int = 100) -> list[dict]:
    return [dict(r) for r in conn.execute(
        "SELECT c.*, (SELECT COUNT(*) FROM conv_messages m WHERE m.conversation_id = c.id AND m.role = 'user') AS turns "
        "FROM conversations c ORDER BY updated DESC LIMIT ?", (limit,))]


def delete_conversation(conn, conv_id: int) -> bool:
    with conn:
        return conn.execute("DELETE FROM conversations WHERE id = ?", (conv_id,)).rowcount > 0


def _api_messages(hist: list[dict]) -> list[dict]:
    """Earlier turns exactly as they were sent (user turns with their sources) plus the answers."""
    return [{"role": m["role"], "content": m["sent_content"] or m["content"]} for m in hist]


def _known_sources(hist: list[dict]) -> dict[str, dict]:
    known: dict[str, dict] = {}
    for m in hist:
        for s in m.get("sources") or []:
            known.setdefault(s["id"], s)
    return known


# ---------------------------------------------------------------- 1. search
def find_results(conn, rt, query: str, filters: Filters | None = None, page: int = 1,
                 page_size: int = RESULTS_PAGE) -> dict:
    """The Ask page's search: the normal hybrid search, re-ordered by the reranker when one is set up
    (the reranker always applies to Ask). Same results, highlights and filters as the Search page."""
    sem, _ = rt.semantic(conn)
    r = search(conn, query, filters, sort="relevance", page=page, page_size=page_size, semantic=sem,
               match="hybrid", reranker=rt.reranker)
    if r["semantic_error"]:
        rt.mark_unavailable(r["semantic_error"])
    return r


def top_ids(conn, rt, query: str, filters: Filters | None, k: int) -> list[str]:
    return [x["id"] for x in find_results(conn, rt, query, filters, page=1, page_size=k)["results"]]


def thread_text(conn, bid: str, limit: int = MAX_SOURCE_CHARS) -> str:
    """The bookmark's text for the AI: every tweet of the thread (promo tweets left out), with X's English
    translation after non-English tweets, then the quoted tweet, then the text read from its images."""
    rows = conn.execute("SELECT * FROM tweets WHERE bookmark_id = ? ORDER BY is_quote, position", (bid,)).fetchall()
    parts = []
    chain = [r for r in rows if not r["is_quote"]]
    useful = [r for r in chain if not r["is_promo"]] or chain
    for r in useful:
        t = (r["text"] or "").strip()
        if r["text_en"]:
            t += f"\n[English translation] {r['text_en'].strip()}"
        if t:
            parts.append((f"{r['position'] + 1}/ " if len(chain) > 1 else "") + t)
    q = next((r for r in rows if r["is_quote"]), None)
    if q is not None and (q["text"] or "").strip():
        qt = q["text"].strip() + (f"\n[English translation] {q['text_en'].strip()}" if q["text_en"] else "")
        who = "@" + q["url"].split("/")[3] if q["url"] and q["url"].count("/") >= 3 else "a post"
        parts.append(f"[Quoting {who}]: {qt}")
    imgs = [r["ocr_text"] for r in conn.execute(
        "SELECT ocr_text FROM media WHERE bookmark_id = ? AND ocr_text IS NOT NULL AND ocr_text <> '' "
        "ORDER BY position", (bid,))]
    if imgs:
        parts.append("[Text in the images]: " + "\n---\n".join(imgs))
    text = "\n\n".join(parts) or "(image or video only, no text)"
    return text if len(text) <= limit else text[:limit].rsplit(" ", 1)[0] + " …"


def source_cards(conn, ids: list[str]) -> list[dict]:
    rows = {r["id"]: r for r in conn.execute(
        f"SELECT * FROM bookmarks WHERE id IN ({','.join('?' * len(ids))})", ids)} if ids else {}
    out = []
    for bid in ids:
        r = rows.get(bid)
        if r:
            out.append({"id": bid, "author": r["author"], "author_name": r["author_name"], "created": r["created"],
                        "url": r["url"], "thread_length": r["thread_length"], "text": thread_text(conn, bid)})
    return out


# ---------------------------------------------------------------- 2/3. request + answer
def number_sources(cards: list[dict], hist: list[dict]) -> tuple[list[dict], list[dict]]:
    """Give new sources the next numbers; sources from earlier turns keep theirs.
    Returns (new numbered sources, earlier sources ticked again)."""
    known = _known_sources(hist)
    nxt = max([s["n"] for s in known.values()], default=0) + 1
    new, again = [], []
    for c in cards:
        if c["id"] in known:
            again.append(known[c["id"]])
        else:
            new.append({**c, "n": nxt})
            nxt += 1
    return new, again


def user_turn(question: str, new: list[dict], again: list[dict], follow_up: bool = False) -> str:
    blocks = []
    for s in new:
        head = f"[{s['n']}] {s['author']}" + (f" ({s['author_name']})" if s.get("author_name") else "")
        head += f" · {(s.get('created') or '')[:10]} · {s['url']}"
        blocks.append(f"{head}\n{s['text']}")
    parts = []
    if blocks:
        parts.append(("More sources from my bookmarks:\n\n" if follow_up else "Sources from my bookmarks:\n\n")
                     + "\n\n".join(blocks))
    if again:
        parts.append("Also relevant, from earlier in this conversation: " + ", ".join(f"[{s['n']}]" for s in again))
    if not blocks and not again and not follow_up:
        parts.append("(No bookmarks were selected for this question.)")
    parts.append(f"Question: {question}")
    return "\n\n".join(parts)


def build_request(ask_cfg: dict, hist: list[dict], question: str, new: list[dict], again: list[dict]) -> dict:
    """Exactly what the provider receives (before its own formatting): system prompt + messages."""
    return {"system": system_prompt(ask_cfg),
            "messages": _api_messages(hist) + [{"role": "user",
                                                "content": user_turn(question, new, again, follow_up=bool(hist))}]}


def check_citations(answer: str, valid: set[int]) -> dict:
    """Remove [n] that don't match a source in this conversation; report what was found."""
    used, removed = set(), set()

    def fix(m):
        nums = []
        for part in re.split(r"\s*,\s*", m.group(1)):
            if re.search(r"[–-]", part):
                a, b = [int(x) for x in re.split(r"\s*[–-]\s*", part)[:2]]
                nums += list(range(a, b + 1)) if 0 < b - a < 50 else [a, b]
            else:
                nums.append(int(part))
        good = [n for n in nums if n in valid]
        used.update(good)
        removed.update(n for n in nums if n not in valid)
        return "".join(f"[{n}]" for n in good)
    cleaned = _CITE.sub(fix, answer or "")
    return {"text": cleaned, "used": sorted(used), "removed": sorted(removed), "has_citations": bool(used)}


def answer(conn, chat, ask_cfg: dict, conv_id: int | None, question: str, cards: list[dict],
           search_info: dict | None = None, save: bool = True):
    """Stream the answer to `question` from the ticked bookmarks (`cards`; may be empty on a follow-up,
    which then uses the conversation's sources). Yields {"type": "start"|"text"|"done"|"error", ...} and
    saves the turn when done (save=False for evaluations). `search_info` = {"query", "filters"} the
    sources came from, shown with the turn."""
    hist = history(conn, conv_id)
    new, again = number_sources(cards, hist)
    req = build_request(ask_cfg, hist, question, new, again)
    provider_request = chat.request(req["system"], req["messages"]) if hasattr(chat, "request") else req
    all_sources = list(_known_sources(hist).values()) + new
    yield {"type": "start", "sources": new, "again": again, "request": provider_request,
           "provider": chat.name, "model": chat.model}
    parts, done = [], {}
    try:
        for ev in chat.stream(req["system"], req["messages"]):
            if ev["type"] == "text":
                parts.append(ev["text"])
                yield ev
            elif ev["type"] == "done":
                done = ev
    except ProviderError as e:
        yield {"type": "error", "message": str(e), "partial": "".join(parts)}
        return
    checked = check_citations("".join(parts), {s["n"] for s in all_sources})
    meta = {"usage": done.get("usage"), "refusal": done.get("refusal"), "fallback": done.get("fallback"),
            "stop_reason": done.get("stop_reason"), "citations": {k: checked[k] for k in ("used", "removed", "has_citations")}}
    model = done.get("model") or chat.model
    if save:
        conv_id = save_turn(conn, conv_id, question, req["messages"][-1]["content"],
                            search_info if (cards and search_info) else None, new + again,
                            provider_request, chat.name, model, checked["text"], meta)
    yield {"type": "done", "conversation_id": conv_id, "text": checked["text"], "model": model, **meta}


def save_turn(conn, conv_id, question, sent, search_info, sources, request, provider, model, text, meta) -> int:
    ts = now()
    with conn:
        if not conv_id:
            title = question.strip().replace("\n", " ")
            conv_id = conn.execute("INSERT INTO conversations (title, created, updated) VALUES (?, ?, ?)",
                                   (title[:120] + ("…" if len(title) > 120 else ""), ts, ts)).lastrowid
        else:
            conn.execute("UPDATE conversations SET updated = ? WHERE id = ?", (ts, conv_id))
        pos = conn.execute("SELECT COALESCE(MAX(position), -1) + 1 FROM conv_messages WHERE conversation_id = ?",
                           (conv_id,)).fetchone()[0]
        # the `interpretation` column now holds the search the sources came from ({"query", "filters"})
        conn.execute("INSERT INTO conv_messages (conversation_id, position, role, content, sent_content, interpretation, "
                     "sources, request, provider, model, meta, created) VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
                     (conv_id, pos, "user", question, sent, json.dumps(search_info) if search_info else None,
                      json.dumps(sources), json.dumps(request, default=str), provider, model, None, ts))
        conn.execute("INSERT INTO conv_messages (conversation_id, position, role, content, provider, model, meta, created) "
                     "VALUES (?,?,?,?,?,?,?,?)", (conv_id, pos + 1, "assistant", text, provider, model, json.dumps(meta), ts))
    return conv_id
