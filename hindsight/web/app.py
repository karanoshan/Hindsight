"""FastAPI web app: server-rendered pages + JSON API, local-only."""
from __future__ import annotations

import sqlite3
from contextlib import asynccontextmanager
from pathlib import Path
from urllib.parse import quote, urlencode

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import HTMLResponse, JSONResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from markupsafe import Markup

from hindsight import __version__, config, db, settings_store, vectors, xsync
from hindsight.ingest import ingest_file
from hindsight.providers import ProviderError
from hindsight.runtime import Runtime
from hindsight.search import MATCHES, SORTS, Filters, authors as list_authors, get_bookmark, related, search, stats
from hindsight.textutil import LANG_NAMES, avatar_hue, fmt_date, initial, parse_terms, render_answer, render_tweet

HERE = Path(__file__).resolve().parent
TRUE = {"1", "true", "on", "yes"}
FLAGS = (("media", "Has images or video"), ("video", "Has video"), ("chains", "Threads (2+ tweets)"),
         ("quotes", "Quote tweets"))
SORT_LABELS = (("relevance", "Best match"), ("bookmarked", "Recently bookmarked"),
               ("newest", "Newest posts"), ("oldest", "Oldest posts"))
MATCH_LABELS = (("hybrid", "Keyword + meaning"), ("keyword", "Keyword only"), ("meaning", "Meaning only"))
# What the app can do right now (top-bar badge, Status page). Deliberately different words from the
# per-search switch (MATCH_LABELS), which only changes how one search runs.
MODE_NAMES = {"A": "Keyword search only", "B": "Meaning search on", "C": "Meaning search + Ask on"}
MODEL_SUGGESTIONS = {
    "embeddings": ["sentence-transformers/paraphrase-multilingual-mpnet-base-v2",
                   "sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2",
                   "intfloat/multilingual-e5-large", "bge-m3", "nomic-embed-text", "text-embedding-3-small"],
    "chat": ["claude-opus-5-5", "claude-sonnet-5-5", "claude-haiku-5-5", "claude-fable-5-2"],
    "rerank": ["BAAI/bge-reranker-v2-m3-int8", "jinaai/jina-reranker-v2-base-multilingual", "BAAI/bge-reranker-v2-m3"],
}


class QueryState:
    """Search + filter state parsed from the URL, able to rebuild URLs with changes."""

    def __init__(self, q: str, f: Filters, sort: str | None, view: str, page: int, match: str | None = None):
        self.q, self.f, self.sort, self.view, self.page, self.match = q, f, sort, view, page, match

    @classmethod
    def from_request(cls, request: Request) -> "QueryState":
        qp = request.query_params

        def flag(k):
            return (qp.get(k) or "").lower() in TRUE

        f = Filters(authors=[a for a in qp.getlist("author") if a.strip()],
                    langs=[l for l in qp.getlist("lang") if l.strip()],
                    since=qp.get("since") or None, until=qp.get("until") or None,
                    media=flag("media"), video=flag("video"), chains=flag("chains"), quotes=flag("quotes"))
        sort = qp.get("sort") if qp.get("sort") in SORTS else None
        match = qp.get("match") if qp.get("match") in MATCHES and qp.get("match") != "hybrid" else None
        view = "grid" if qp.get("view") == "grid" else "list"
        try:
            page = max(1, int(qp.get("page") or 1))
        except ValueError:
            page = 1
        return cls((qp.get("q") or "").strip(), f, sort, view, page, match)

    def items(self, page: int | None = None, drop: tuple | None = None) -> list[tuple[str, str]]:
        out: list[tuple[str, str]] = []
        if self.q:
            out.append(("q", self.q))
        out += [("author", a) for a in self.f.authors]
        out += [("lang", l) for l in self.f.langs]
        if self.f.since:
            out.append(("since", self.f.since))
        if self.f.until:
            out.append(("until", self.f.until))
        out += [(k, "1") for k, _ in FLAGS if getattr(self.f, k)]
        if self.sort:
            out.append(("sort", self.sort))
        if self.match:
            out.append(("match", self.match))
        if self.view == "grid":
            out.append(("view", "grid"))
        if page and page > 1:
            out.append(("page", str(page)))
        if drop:
            k, v = drop
            out = [(a, b) for a, b in out if not (a == k and (v is None or b == v))]
        return out

    def url(self, path: str = "/", page: int | None = None, drop: tuple | None = None) -> str:
        qs = urlencode(self.items(page, drop))
        return path + ("?" + qs if qs else "")

    def chips(self) -> list[tuple[str, str]]:
        chips = [(a if a.startswith("@") else "@" + a, self.url(drop=("author", a))) for a in self.f.authors]
        chips += [(LANG_NAMES.get(l, l), self.url(drop=("lang", l))) for l in self.f.langs]
        if self.f.since:
            chips.append((f"From {fmt_date(self.f.since + 'T12:00:00')}", self.url(drop=("since", None))))
        if self.f.until:
            chips.append((f"To {fmt_date(self.f.until + 'T12:00:00')}", self.url(drop=("until", None))))
        chips += [(label, self.url(drop=(k, None))) for k, label in FLAGS if getattr(self.f, k)]
        return chips

    def active_count(self) -> int:
        f = self.f
        return len(f.authors) + len(f.langs) + bool(f.since) + bool(f.until) + sum(bool(getattr(f, k)) for k, _ in FLAGS)


def create_app(settings: config.Settings | None = None) -> FastAPI:
    settings = settings or config.load()
    rt = Runtime(settings)

    @asynccontextmanager
    async def lifespan(_app):
        rt.warm_up()          # load the embedding model in the background
        try:                  # keep export/image_text.json in step with the database's image text
            from hindsight import ocr as _ocr
            with db.connection(settings.db_path) as conn:
                _ocr.load_cache_file(conn, settings.export_file.parent)
                if conn.execute("SELECT COUNT(*) FROM ocr_cache").fetchone()[0]:
                    _ocr.save_cache_file(conn, settings.export_file.parent)
        except Exception:     # never block start-up over this
            pass
        yield

    app = FastAPI(title="Hindsight", version=__version__, docs_url="/api/docs", redoc_url=None, lifespan=lifespan)
    app.state.runtime = rt
    templates = Jinja2Templates(directory=str(HERE / "templates"))
    env = templates.env
    env.filters["date"] = fmt_date
    env.filters["datetime"] = lambda s: fmt_date(s, True)
    env.filters["tweet"] = lambda text, terms=(): Markup(render_tweet(text, terms))
    env.filters["urlq"] = lambda s: quote(s or "", safe="")
    env.filters["initial"] = initial
    env.globals.update(hue=avatar_hue, lang_names=LANG_NAMES, flags=FLAGS, sort_labels=SORT_LABELS,
                       match_labels=MATCH_LABELS)

    app.mount("/static", StaticFiles(directory=str(HERE / "static")), name="static")
    settings.media_dir.mkdir(parents=True, exist_ok=True)
    app.mount("/media", StaticFiles(directory=str(settings.media_dir)), name="media")

    # cache-buster for /static: changes whenever a CSS/JS file changes
    asset_v = f"{__version__}-{max(int(p.stat().st_mtime) for p in (HERE / 'static').iterdir())}"

    def ctx(request: Request, conn: sqlite3.Connection, **kw) -> dict:
        mode, reason = rt.mode(conn)
        name = MODE_NAMES[mode]
        if mode == "C" and "found by keyword" in reason:      # Ask on, but meaning search isn't
            name = "Ask on (keyword search)"
        return {"request": request, "mode": mode, "mode_name": name,
                "mode_reason": reason, "v": asset_v, **kw}

    def run_search(conn, qs: QueryState, page: int = 1, page_size: int | None = None,
                   rerank: bool = True) -> tuple[dict, bool]:
        sem, _ = rt.semantic(conn)
        kw = {"page_size": page_size} if page_size else {}
        r = search(conn, qs.q, qs.f, qs.sort, page=page, semantic=sem, match=qs.match or "hybrid",
                   reranker=rt.search_reranker() if rerank else None, **kw)
        if r["semantic_error"]:
            rt.mark_unavailable(r["semantic_error"])
        return r, sem is not None

    def results_ctx(request: Request, conn, qs: QueryState, r: dict, semantic_on: bool) -> dict:
        sel_authors = {("@" + a.strip().lstrip("@")).lower() for a in qs.f.authors}
        return ctx(request, conn, qs=qs, r=r, active="search", chips=qs.chips(), active_count=qs.active_count(),
                   sel_authors=sel_authors, semantic_on=semantic_on,
                   clear_url=("/?" + urlencode({"q": qs.q})) if qs.q else "/",
                   more_url=qs.url("/partials/results", page=r["page"] + 1) + "&only=items",
                   hl=("?hl=" + quote(qs.q)) if qs.q else "")

    def embed_now(conn) -> dict | None:
        ok, reason = rt.embedder_status(refresh=True)
        if not ok:
            return {"ok": False, "reason": reason}
        try:
            return {"ok": True, **vectors.embed_missing(conn, rt.embedder)}
        except ProviderError as e:
            rt.mark_unavailable(str(e))
            return {"ok": False, "reason": str(e)}

    def require_local_post(request: Request):
        # A custom header can't be sent cross-site without a CORS preflight (which we don't allow),
        # so other websites can't trigger these actions through your browser.
        if request.headers.get("x-requested-with") != "hindsight":
            raise HTTPException(403, "Missing X-Requested-With header")

    # ------------------------------------------------------------------ pages
    @app.get("/", response_class=HTMLResponse)
    def index(request: Request):
        qs = QueryState.from_request(request)
        with db.connection(settings.db_path) as conn:
            total_indexed = conn.execute("SELECT COUNT(*) FROM bookmarks").fetchone()[0]
            r, sem_on = run_search(conn, qs)
            c = results_ctx(request, conn, qs, r, sem_on)
        return templates.TemplateResponse(request, "index.html", {**c, "total_indexed": total_indexed})

    @app.get("/partials/results", response_class=HTMLResponse)
    def results_partial(request: Request, only: str | None = None):
        qs = QueryState.from_request(request)
        with db.connection(settings.db_path) as conn:
            r, sem_on = run_search(conn, qs, page=qs.page if only == "items" else 1)
            c = results_ctx(request, conn, qs, r, sem_on)
        return templates.TemplateResponse(request, "_items.html" if only == "items" else "_region.html", c)

    @app.get("/b/{bid}", response_class=HTMLResponse)
    def bookmark_page(request: Request, bid: str, hl: str = ""):
        with db.connection(settings.db_path) as conn:
            b = get_bookmark(conn, bid)
            if not b:
                from hindsight.delete import deleted_ids
                return templates.TemplateResponse(request, "404.html", ctx(
                    request, conn, active="", was_deleted=bid in deleted_ids(settings.export_file.parent)),
                    status_code=404)
            sem, _ = rt.semantic(conn)
            rel = related(conn, bid, sem)
            c = ctx(request, conn, b=b, related=rel, semantic_on=sem is not None, terms=parse_terms(hl), active="search")
        if b["quote"]:
            parts = (b["quote"]["url"] or "").split("/")
            b["quote"]["author"] = "@" + parts[3] if len(parts) > 3 else ""
        return templates.TemplateResponse(request, "bookmark.html", c)

    @app.get("/authors", response_class=HTMLResponse)
    def authors_page(request: Request):
        with db.connection(settings.db_path) as conn:
            c = ctx(request, conn, authors=list_authors(conn), active="authors")
        return templates.TemplateResponse(request, "authors.html", c)

    @app.get("/status", response_class=HTMLResponse)
    def status_page(request: Request):
        with db.connection(settings.db_path) as conn:
            emb_ok, emb_reason = rt.embedder_status()
            cov = vectors.coverage(conn, rt.embedder.key) if rt.embedder else None
            backend = rt.index_backend if rt.index_backend != "sqlite-vec" or db.has_vec(conn) else "numpy"
            c = ctx(request, conn, st=stats(conn), s=settings, active="status", embedder=rt.embedder,
                    emb_ok=emb_ok, emb_reason=emb_reason, emb_config_error=rt.embed_config_error, cov=cov,
                    index_backend=backend, index_fallback=backend != rt.index_backend,
                    reranker=rt.reranker, rerank_error=rt.rerank_error, chat=rt.chat,
                    chat_ok=rt.chat_status()[0], chat_reason=rt.chat_status()[1], ocr=ocr_state(conn),
                    models=setupmod.status(settings), setup_job=setupmod.job())
        return templates.TemplateResponse(request, "status.html", c)

    from hindsight import setup as setupmod

    @app.get("/api/setup")
    def api_setup_status():
        return {"models": setupmod.status(settings), "job": setupmod.job()}

    @app.post("/api/setup/start")
    def api_setup_start(request: Request):
        """Download any local model that isn't on this computer yet (same as `hindsight setup`)."""
        require_local_post(request)
        ok, why = setupmod.start(settings, on_done=rt.warm_up)
        return JSONResponse({"ok": ok, "message": why, "job": setupmod.job()}, status_code=200 if ok else 409)

    # ------------------------------------------------------------------ JSON API
    @app.get("/api/search")
    def api_search(request: Request):
        qs = QueryState.from_request(request)
        with db.connection(settings.db_path) as conn:
            r, _ = run_search(conn, qs, page=qs.page)
        return r

    @app.get("/api/facets")
    def api_facets(request: Request):
        qs = QueryState.from_request(request)
        with db.connection(settings.db_path) as conn:
            r, _ = run_search(conn, qs, page=1, page_size=1, rerank=False)   # counts only
        return {"total": r["total"], "facets": r["facets"]}

    @app.get("/api/bookmarks/{bid}")
    def api_bookmark(bid: str):
        with db.connection(settings.db_path) as conn:
            b = get_bookmark(conn, bid)
        if not b:
            raise HTTPException(404, "Bookmark not found")
        return b

    @app.post("/api/bookmarks/{bid}/delete")
    def api_delete_bookmark(request: Request, bid: str):
        """Delete a bookmark from the app everywhere (see hindsight/delete.py)."""
        require_local_post(request)
        from hindsight.delete import delete_bookmark
        if xsync.job()["state"] == "running":
            raise HTTPException(409, "A sync is running. Delete once it has finished.")
        with db.connection(settings.db_path) as conn:
            r = delete_bookmark(conn, bid, settings.export_file, settings.media_dir)
        if r is None:
            raise HTTPException(404, "Bookmark not found")
        return {"ok": True, **r}

    @app.get("/api/related/{bid}")
    def api_related(bid: str, limit: int = 6):
        with db.connection(settings.db_path) as conn:
            sem, why = rt.semantic(conn)
            if sem is None:
                return JSONResponse({"detail": why, "results": []}, status_code=409)
            return {"results": related(conn, bid, sem, top=max(1, min(limit, 50)))}

    @app.get("/api/authors")
    def api_authors():
        with db.connection(settings.db_path) as conn:
            return list_authors(conn)

    @app.get("/api/status")
    def api_status():
        with db.connection(settings.db_path) as conn:
            mode, reason = rt.mode(conn)
            st = stats(conn)
            cov = vectors.coverage(conn, rt.embedder.key) if rt.embedder else None
        ok, why = rt.embedder_status()
        return {"mode": mode, "mode_name": MODE_NAMES[mode], "reason": reason, "version": __version__,
                "providers": {"chat": settings.chat, "embeddings": settings.embeddings, "ocr": settings.ocr},
                "embeddings": {"configured": rt.embedder is not None, "available": ok, "reason": why,
                               "model_key": rt.embedder.key if rt.embedder else None, "coverage": cov},
                "stats": st}

    @app.post("/api/providers/test")
    def api_test(request: Request):
        require_local_post(request)
        if rt.embedder is None:
            return {"embeddings": {"ok": False, "reason": rt.embed_config_error or "No embeddings provider configured."}}
        result = rt.embedder.test()
        rt.embedder_status(refresh=True)
        return {"embeddings": result}

    @app.post("/api/embed")
    def api_embed(request: Request):
        require_local_post(request)
        if rt.embedder is None:
            return JSONResponse({"ok": False, "reason": rt.embed_config_error or "No embeddings provider configured."},
                                status_code=400)
        with db.connection(settings.db_path) as conn:
            r = embed_now(conn)
        return JSONResponse(r, status_code=200 if r["ok"] else 503)

    # ------------------------------------------------------------------ Ask (milestone 5)
    from hindsight import ask as askmod

    def ask_filters(body: dict) -> Filters:
        f = body.get("filters") or {}
        listify = lambda v: [x for x in (v if isinstance(v, list) else [v]) if x] if v else []
        return Filters(authors=listify(f.get("author")), langs=listify(f.get("lang")),
                       since=f.get("since") or None, until=f.get("until") or None)

    def ask_chat():
        """Ask always uses the provider and model set in Settings → AI answers."""
        if rt.chat is None:
            raise HTTPException(409, "Ask needs a chat provider. Choose one in Settings → AI answers.")
        ok, why = rt.chat_status()
        if not ok:
            raise HTTPException(409, why)
        return rt.chat

    def sources_by_n(messages: list[dict]) -> dict[int, dict]:
        return {s["n"]: s for m in messages for s in (m.get("sources") or []) if "n" in s}

    def render_turns(messages: list[dict]) -> list[dict]:
        by_n = sources_by_n(messages)
        turns = []
        for m in messages:
            if m["role"] == "user":
                turns.append({"q": m, "a": None})
            elif turns:
                turns[-1]["a"] = {**m, "html": Markup(render_answer(m["content"], by_n))}
        return turns

    @app.get("/ask", response_class=HTMLResponse)
    def ask_page(request: Request, c: int | None = None):
        with db.connection(settings.db_path) as conn:
            convo = askmod.conversation(conn, c) if c else None
            chat_ok, chat_reason = rt.chat_status()
            ctx_ = ctx(request, conn, active="ask", convos=askmod.conversations(conn), convo=convo,
                       turns=render_turns(convo["messages"]) if convo else [], chat=rt.chat, chat_ok=chat_ok,
                       chat_reason=chat_reason, n_sources=askmod.n_sources(settings.ask),
                       langs=stats(conn)["langs"], reranker=rt.reranker)
        if c and not convo:
            return templates.TemplateResponse(request, "404.html", ctx_, status_code=404)
        return templates.TemplateResponse(request, "ask.html", ctx_)

    @app.post("/api/ask/search")
    async def api_ask_search(request: Request):
        """Step 1: search, like the Search page (reranked when a reranker is set up). No AI involved."""
        require_local_post(request)
        body = await request.json()
        query = (body.get("query") or "").strip()
        if not query:
            raise HTTPException(400, "Type what to search for.")
        page = max(1, int(body.get("page") or 1))
        with db.connection(settings.db_path) as conn:
            r = askmod.find_results(conn, rt, query, ask_filters(body), page=page)
        return {"query": query, "page": r["page"], "total": r["total"], "has_more": r["has_more"],
                "relaxed": r["relaxed"], "match": r["match"], "reranked": r["reranked"],
                "notes": [n for n in (r["semantic_error"] and f"Meaning search failed ({r['semantic_error']}); "
                                      "showing keyword results.", r["rerank_error"] and
                                      f"Reranker failed ({r['rerank_error']}); kept search order.") if n],
                "results": [{k: x[k] for k in ("id", "author", "author_name", "created", "thread_length", "lang",
                                               "media_count", "has_quote", "snippet_html", "match", "thumbs")}
                            for x in r["results"]]}

    @app.post("/api/ask/answer")
    async def api_ask_answer(request: Request):
        """Step 2: stream the answer as newline-delimited JSON events, then save the turn."""
        require_local_post(request)
        body = await request.json()
        question = (body.get("question") or "").strip()
        ids = list(dict.fromkeys(str(i) for i in body.get("source_ids") or []))
        conv_id = body.get("conversation_id") or None
        limit = askmod.n_sources(settings.ask)
        if not question:
            raise HTTPException(400, "Type a question first.")
        if len(ids) > limit:
            raise HTTPException(400, f"Tick at most {limit} results (Settings → Ask → results ticked by default).")
        if not ids and not conv_id:
            raise HTTPException(400, "Tick at least one result to ask about.")
        chat = ask_chat()
        search_info = {"query": (body.get("query") or "").strip(), "filters": body.get("filters") or {}}

        def gen():
            import json as _json
            with db.connection(settings.db_path) as conn:
                cards = askmod.source_cards(conn, ids)
                for ev in askmod.answer(conn, chat, settings.ask, conv_id, question, cards, search_info):
                    if ev["type"] == "done":     # render with every source in the conversation so all [n] link
                        convo = askmod.conversation(conn, ev["conversation_id"])
                        ev = {**ev, "html": render_answer(ev["text"], sources_by_n(convo["messages"]))}
                    yield _json.dumps(ev, ensure_ascii=False, default=str) + "\n"
        return StreamingResponse(gen(), media_type="application/x-ndjson",
                                 headers={"Cache-Control": "no-store", "X-Accel-Buffering": "no"})

    @app.get("/api/ask/conversations")
    def api_conversations():
        with db.connection(settings.db_path) as conn:
            return askmod.conversations(conn)

    @app.get("/api/ask/conversations/{cid}")
    def api_conversation(cid: int):
        with db.connection(settings.db_path) as conn:
            c = askmod.conversation(conn, cid)
        if not c:
            raise HTTPException(404, "Conversation not found")
        return c

    @app.delete("/api/ask/conversations/{cid}")
    def api_delete_conversation(request: Request, cid: int):
        require_local_post(request)
        with db.connection(settings.db_path) as conn:
            if not askmod.delete_conversation(conn, cid):
                raise HTTPException(404, "Conversation not found")
        return {"ok": True}

    @app.post("/api/models")
    async def api_models(request: Request):
        """List the models a provider offers for this key (Settings → Load models from your account).
        Uses the key typed on the page if there is one (it isn't saved here), else the saved one."""
        require_local_post(request)
        from hindsight.providers import create_chat, create_embedder
        body = await request.json()
        section = body.get("section")
        cfg = {k: v for k, v in {"provider": body.get("provider"), "base_url": (body.get("base_url") or "").strip(),
                                 "api_key_env": (body.get("api_key_env") or "").strip()}.items() if v}
        try:
            prov = (create_chat if section == "chat" else create_embedder)(cfg, settings.root)
        except ProviderError as e:
            raise HTTPException(400, str(e))
        if prov is None or not hasattr(prov, "list_models"):
            raise HTTPException(400, "This provider can't list its models here.")
        typed = (body.get("api_key") or "").strip()
        if typed:
            prov._key = lambda: typed          # use the key typed on the page for this lookup only
        try:
            models = prov.list_models()
        except ProviderError as e:
            raise HTTPException(502, str(e))
        return {"models": models}

    @app.post("/api/chat/test")
    def api_chat_test(request: Request):
        require_local_post(request)
        if rt.chat is None:
            return {"chat": {"ok": False, "reason": rt.chat_config_error or "No chat provider configured."}}
        ok, why = rt.chat_status(refresh=True)
        return {"chat": rt.chat.test() if ok else {"ok": False, "reason": why}}

    # ------------------------------------------------------------------ image text (OCR)
    from hindsight import ocr as ocrmod

    def ocr_state(conn) -> dict:
        ok, why = ocrmod.status()
        return {"job": ocrmod.job(), "coverage": ocrmod.coverage(conn, settings.ocr.get("model_type", "mobile")),
                "enabled": settings.ocr.get("provider", "none") != "none", "installed": ok, "reason": why}

    @app.get("/api/ocr")
    def api_ocr():
        with db.connection(settings.db_path) as conn:
            return ocr_state(conn)

    @app.post("/api/ocr/{action}")
    def api_ocr_action(request: Request, action: str):
        require_local_post(request)
        if action == "start":
            ok, why = ocrmod.start(settings, rt)
        elif action == "stop":
            ocrmod.stop()
            ok, why = True, "Stopping after the current image. Progress is saved."
        else:
            raise HTTPException(404, "Unknown action")
        return JSONResponse({"ok": ok, "message": why, "job": ocrmod.job()}, status_code=200 if ok else 409)

    # ------------------------------------------------------------------ settings + X sync
    def reload_settings() -> None:
        """Re-read config.toml into the live app (paths/server changes need a restart)."""
        fresh = config.load(settings.root)
        settings.__dict__.update(fresh.__dict__)
        rt.__init__(settings)
        rt.warm_up()

    def settings_ctx() -> dict:
        cfg = settings_store.current(settings.root)
        values = {sec: {k: cfg.get(sec, {}).get(k, spec[1]) for k, spec in fields.items()}
                  for sec, fields in settings_store.SCHEMA.items()}
        keys = {sec: settings_store.secret_status(settings.root, values[sec].get("api_key_env"))
                for sec in ("embeddings", "chat")}
        pw_ok, pw_why = xsync.playwright_status()
        schema = {sec: {k: (spec[0], spec[1], spec[2], spec[3], settings_store.options_for(sec, k))
                        for k, spec in fields.items()} for sec, fields in settings_store.SCHEMA.items()}
        return {"schema": schema, "titles": settings_store.SECTION_TITLES, "values": values,
                "key_status": keys, "x_connected": xsync.is_connected(settings), "pw_ok": pw_ok, "pw_why": pw_why,
                "job": xsync.job(), "model_suggestions": MODEL_SUGGESTIONS, "only_for": settings_store.ONLY_FOR,
                "defaults_long": settings_store.long_defaults()}

    @app.get("/settings", response_class=HTMLResponse)
    def settings_page(request: Request):
        with db.connection(settings.db_path) as conn:
            c = ctx(request, conn, active="settings", last_sync=xsync.last_sync(conn), **settings_ctx())
        return templates.TemplateResponse(request, "settings.html", c)

    @app.post("/api/settings")
    async def api_settings(request: Request):
        require_local_post(request)
        body = await request.json()
        secrets = body.pop("_secrets", {}) or {}
        try:
            for name, value in secrets.items():
                settings_store.set_secret(settings.root, name, value)
        except ValueError as e:
            return JSONResponse({"ok": False, "errors": [str(e)]}, status_code=400)
        _cfg, errors, restart = settings_store.save(settings.root, body)
        if errors:
            return JSONResponse({"ok": False, "errors": errors}, status_code=400)
        reload_settings()
        with db.connection(settings.db_path) as conn:
            mode, reason = rt.mode(conn)
        return {"ok": True, "restart": restart, "mode": mode, "reason": reason}

    @app.get("/api/sync")
    def api_sync_status():
        ok, why = xsync.playwright_status()
        with db.connection(settings.db_path) as conn:
            last = xsync.last_sync(conn)
        return {"job": xsync.job(), "connected": xsync.is_connected(settings), "playwright": ok, "reason": why,
                "last_sync": last}

    @app.post("/api/sync/{action}")
    def api_sync_action(request: Request, action: str):
        require_local_post(request)
        if action == "connect":
            ok, why = xsync.start_connect(settings)
        elif action in xsync.MODES:
            ok, why = xsync.start_sync(settings, rt, action)
        elif action == "stop":
            ok, why = xsync.request_stop()
        elif action == "disconnect":
            try:
                xsync.disconnect(settings)
                ok, why = True, "Disconnected: the app's X login was deleted."
            except RuntimeError as e:
                ok, why = False, str(e)
        else:
            raise HTTPException(404, "Unknown action")
        return JSONResponse({"ok": ok, "message": why, "job": xsync.job()}, status_code=200 if ok else 409)

    @app.post("/api/ingest")
    def api_ingest(request: Request):
        require_local_post(request)
        try:
            with db.connection(settings.db_path) as conn:
                r = ingest_file(conn, settings.export_file)
                if rt.embedder is not None:
                    r["embeddings"] = embed_now(conn)
                return r
        except (FileNotFoundError, ValueError) as e:
            return JSONResponse({"detail": str(e)}, status_code=400)

    return app
