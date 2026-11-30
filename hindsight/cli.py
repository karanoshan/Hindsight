"""Command line: `py -m hindsight <command>` (or `hindsight <command>` after `pip install -e .`)."""
from __future__ import annotations

import argparse
import html
import json
import re
import sys
import webbrowser
from pathlib import Path

from hindsight import config, db, vectors
from hindsight.ingest import ingest_file
from hindsight.providers import ProviderError
from hindsight.runtime import Runtime
from hindsight.search import MATCHES, SORTS, Filters, authors, related, search, stats

_TAG = re.compile(r"</?mark>")


def _plain(snippet_html: str) -> str:
    return html.unescape(_TAG.sub("**", snippet_html))


def _progress(done: int, total: int) -> None:
    print(f"\r  embedding {done}/{total} chunks", end="" if done < total else "\n", flush=True)


def _embed(conn, rt: Runtime, rebuild: bool = False) -> None:
    ok, reason = rt.embedder_status(refresh=True)
    if not ok:
        print(f"Embeddings skipped: {reason}")
        return
    print(f"Embeddings: {rt.embedder.describe()}")
    try:
        r = vectors.embed_missing(conn, rt.embedder, rebuild=rebuild, progress=_progress)
    except ProviderError as e:
        print(f"\nEmbeddings failed: {e}")
        return
    print(f"  {r['embedded']} chunk(s) embedded in {r['seconds']}s; {r['total_vectors']} vectors stored"
          + (f" (dim {r['dim']})" if r["dim"] else ""))


def cmd_ingest(args, s: config.Settings) -> int:
    path = Path(args.file) if args.file else s.export_file
    with db.connection(s.db_path) as conn:
        r = ingest_file(conn, path, prune=args.prune)
        print(f"Ingested {path}: {r['added']} added, {r['updated']} updated, {r['unchanged']} unchanged, "
              f"{r['removed']} removed, {r['skipped']} skipped -> {r['total']} bookmarks")
        if not args.no_embed:
            rt = Runtime(s)
            if rt.embedder is not None or rt.embed_config_error:
                _embed(conn, rt)
    return 0


def cmd_embed(args, s: config.Settings) -> int:
    rt = Runtime(s)
    if rt.embedder is None:
        print(rt.embed_config_error or "No embeddings provider configured in config.toml ([embeddings] provider).")
        return 1
    with db.connection(s.db_path) as conn:
        _embed(conn, rt, rebuild=args.rebuild)
    return 0


def cmd_search(args, s: config.Settings) -> int:
    rt = Runtime(s)
    f = Filters(authors=args.author or [], langs=args.lang or [], since=args.since, until=args.until,
                media=args.media, video=args.video, chains=args.chains, quotes=args.quotes)
    with db.connection(s.db_path) as conn:
        sem, why = rt.semantic(conn)
        if args.match in ("hybrid", "meaning") and sem is None and args.query:
            print(f"(meaning search unavailable: {why})\n")
        r = search(conn, " ".join(args.query), f, sort=args.sort, page=1, page_size=args.limit,
                   semantic=sem, match=args.match, reranker=rt.reranker if args.rerank else rt.search_reranker())
    if args.json:
        print(json.dumps(r, ensure_ascii=False, indent=2))
        return 0
    if r["semantic_error"]:
        print(f"(meaning search failed, showing keyword results: {r['semantic_error']})\n")
    note = " (no bookmark has every word; showing partial matches)" if r["relaxed"] else ""
    print(f"{r['total']} result(s) [{r['match']}]{note}\n")
    for i, x in enumerate(r["results"], 1):
        badges = []
        if x["match"] == "meaning":
            badges.append(f"similar meaning {x['similarity']:.2f}")
        elif x["match"] == "both":
            badges.append("keyword + meaning")
        if x["thread_length"] > 1:
            badges.append(f"{x['thread_length']}-tweet thread")
        if x["media_count"]:
            badges.append(f"{x['media_count']} media")
        if x["has_quote"]:
            badges.append("quote")
        print(f"{i}. {x['author']} · {(x['created'] or '')[:10]}" + (f"  [{', '.join(badges)}]" if badges else ""))
        print(f"   {_plain(x['snippet_html'])}")
        print(f"   {x['url']}\n")
    return 0


def cmd_related(args, s: config.Settings) -> int:
    rt = Runtime(s)
    with db.connection(s.db_path) as conn:
        sem, why = rt.semantic(conn)
        if sem is None:
            print(f"Related bookmarks need meaning search: {why}")
            return 1
        rel = related(conn, args.id, sem, top=args.limit)
    if not rel:
        print("No related bookmarks found (unknown id, or nothing above the similarity floor).")
    for i, x in enumerate(rel, 1):
        print(f"{i}. {x['author']} · {(x['created'] or '')[:10]} · similarity {x['similarity']:.2f}")
        print(f"   {_plain(x['snippet_html'])}")
        print(f"   https://x.com/{x['author'][1:]}/status/{x['id']}\n")
    return 0


def cmd_stats(args, s: config.Settings) -> int:
    rt = Runtime(s)
    with db.connection(s.db_path) as conn:
        mode, reason = rt.mode(conn)
        st = stats(conn)
        top = authors(conn)[:5]
        cov = vectors.coverage(conn, rt.embedder.key) if rt.embedder else None
    print(f"Mode {mode}: {reason}")
    print(f"Database: {s.db_path}")
    for k in ("bookmarks", "chains", "tweets", "quotes", "promo_tweets", "media", "photos", "videos",
              "chunks", "authors"):
        print(f"  {k:13} {st[k]}")
    if cov:
        print(f"  {'vectors':13} {cov['vectors']}/{cov['chunks']} ({rt.embedder.key})")
    print(f"  date range    {(st['earliest'] or '')[:10]} to {(st['latest'] or '')[:10]}")
    print("  languages     " + ", ".join(f"{l['name']} {l['count']}" for l in st["langs"]))
    print("  top authors   " + ", ".join(f"{a['author']} {a['count']}" for a in top))
    print(f"  last ingest   {st['last_ingest']}")
    return 0


def cmd_test(args, s: config.Settings) -> int:
    rt = Runtime(s)
    if rt.embedder is None:
        print("Embeddings: " + (rt.embed_config_error or "none configured"))
    else:
        r = rt.embedder.test()
        status = f"OK · dim {r['dim']} · {r['ms']} ms" if r["ok"] else f"FAILED · {r['reason']}"
        print(f"Embeddings ({rt.embedder.describe()}): {status}")
    if rt.reranker is not None:
        import time
        t = time.perf_counter()
        try:
            rt.reranker.score("test", ["test document"])
            print(f"Reranker ({rt.reranker.describe()}): OK · {int((time.perf_counter() - t) * 1000)} ms")
        except ProviderError as e:
            print(f"Reranker ({rt.reranker.describe()}): FAILED · {e}")
    else:
        print("Reranker: " + (rt.rerank_error or "none configured"))
    if rt.chat is None:
        print("Chat: " + (rt.chat_config_error or "none configured"))
    else:
        ok, why = rt.chat.available()
        if not ok:
            print(f"Chat ({rt.chat.describe()}): UNAVAILABLE · {why}")
        else:
            r = rt.chat.test()
            print(f"Chat ({rt.chat.describe()}): " + (f"OK · {r['ms']} ms · replied '{r['reply']}'" if r["ok"]
                                                      else f"FAILED · {r['reason']}"))
    return 0


def cmd_ask(args, s: config.Settings) -> int:
    from hindsight import ask
    rt = Runtime(s)
    question = " ".join(args.question)
    f = Filters(authors=args.author or [], langs=args.lang or [], since=args.since, until=args.until)
    # Same flow as the Ask page: search first (the --search words, or the question itself for a new
    # conversation), take the top results as sources, then ask. A follow-up (--conversation) without
    # --search uses the conversation's sources.
    query = (args.search or ("" if args.conversation else question)).strip()
    with db.connection(s.db_path) as conn:
        cards = []
        if query:
            ids = ask.top_ids(conn, rt, query, f, ask.n_sources(s.ask))
            cards = ask.source_cards(conn, ids)
            print(f"Search “{query}”: {len(cards)} source(s){' (reranked)' if rt.reranker else ''}:")
            for c in cards:
                print(f"  {c['author']} · {(c['created'] or '')[:10]} · {c['url']}")
            if not cards and not args.conversation:
                print("No bookmarks matched, so there is nothing to ask about. Try --search with other words.")
                return 1
        else:
            print("Follow-up, using the sources already in this conversation.")
        if args.sources_only:
            return 0
        chat = rt.chat
        if chat is None:
            print("Ask needs a chat provider: set it in Settings → AI answers (or [chat] in config.toml).")
            return 1
        ok, why = rt.chat_status(refresh=True)
        if not ok:
            print(f"Chat provider unavailable: {why}")
            return 1
        print()
        for ev in ask.answer(conn, chat, s.ask, args.conversation, question, cards,
                             {"query": query, "filters": {}} if query else None):
            if ev["type"] == "start" and args.show_request:
                print(json.dumps(ev["request"], ensure_ascii=False, indent=2), "\n")
            elif ev["type"] == "text":
                print(ev["text"], end="", flush=True)
            elif ev["type"] == "error":
                print(f"\n\nFailed: {ev['message']}")
                return 1
            elif ev["type"] == "done":
                print("\n")
                if ev["refusal"]:
                    print(f"(The model declined: {ev['refusal']})")
                if ev["fallback"]:
                    print(f"({ev['fallback']['from']} declined; {ev['fallback']['to']} answered)")
                c = ev["citations"]
                if c["removed"]:
                    print(f"(removed citations that matched no source: {c['removed']})")
                if not c["has_citations"]:
                    print("(no valid citations in this answer)")
                print(f"Model: {ev['model']} · conversation {ev['conversation_id']} "
                      f"(follow up with --conversation {ev['conversation_id']})")
    return 0


def cmd_ocr(args, s: config.Settings) -> int:
    from hindsight import ocr
    ok, why = ocr.status()
    if not ok:
        print(why)
        return 1
    cfg = dict(s.ocr)
    if args.threads:
        cfg["threads"] = args.threads
    if cfg.get("provider", "none") == "none":
        cfg["provider"] = "rapidocr"
    engine = ocr.create(cfg)
    with db.connection(s.db_path) as conn:
        todo = len(ocr.pending(conn, engine))
        cov = ocr.coverage(conn, engine.model_type)
        print(f"{engine.describe()}: {cov['read']} of {cov['images']} images already read; {todo} to go.")
        if args.status or not todo:
            return 0
        t0 = __import__("time").perf_counter()

        def progress(done, total, note):
            el = __import__("time").perf_counter() - t0
            eta = el / done * (total - done) if done else 0
            print(f"\r  {done}/{total} images · {el / 60:.0f} min so far · about {eta / 60:.0f} min left   ",
                  end="" if done < total else "\n", flush=True)
            if note:
                print(f"\n  {note}")
        try:
            r = ocr.run(conn, engine, s.media_dir, progress)
        except KeyboardInterrupt:
            print("\nStopped. Progress is saved; run again to continue.")
            return 0
        print(f"Done: {r['with_text']} of {r['read']} images had text; {r['bookmarks_updated']} bookmarks updated"
              + (f"; {r['missing_files']} image file(s) missing" if r["missing_files"] else "")
              + (f"; {r['failed']} failed" if r["failed"] else "") + ".")
        if not args.no_embed:
            rt = Runtime(s)
            if rt.embedder is not None:
                _embed(conn, rt)
    return 0


def cmd_eval_answers(args, s: config.Settings) -> int:
    from hindsight import ask, eval_answers
    rt = Runtime(s)
    if args.providers == "config":
        chats = [rt.chat] if rt.chat else []
    else:
        chats = []
        for spec in args.providers.split(","):
            prov, _, model = spec.strip().partition(":")
            try:
                chats.append(rt.chat_for(prov, model or None))
            except ProviderError as e:
                print(e)
                return 1
    if not chats:
        print("No chat provider: configure one in Settings, or pass --providers anthropic:claude-opus-5-5,ollama:qwen2.5:14b")
        return 1
    judge = None
    if args.judge:
        prov, _, model = args.judge.partition(":")
        judge = rt.chat_for(prov, model or None)
    qfile = _question_file(args.questions, s.root / "eval" / "answer_questions.toml")
    if qfile is None:
        return 1
    questions = eval_answers.load(qfile)
    if args.only:
        questions = [q for q in questions if q["id"] in set(args.only.split(","))]
    with db.connection(s.db_path) as conn:
        report = eval_answers.run(conn, rt, chats, questions, s.ask, k=ask.n_sources(s.ask),
                                  judge_chat=judge)
    md, js = eval_answers.save(report, s.root / "eval")
    print("\n" + eval_answers.to_markdown(report).split("\n## ", 2)[1].split("\n", 1)[1].strip())
    print(f"\nFull report: {md}\nRaw results: {js}")
    return 0


def cmd_setup(args, s: config.Settings) -> int:
    from hindsight import setup
    print("Hindsight setup: downloading and checking the local models (first time: about 1.6 GB).\n")
    res = setup.run(s, browser=not args.skip_browser)
    failed = {k: v for k, v in res.items() if v != "ok"}
    print()
    if failed:
        print("Some parts aren't ready:")
        for k, v in failed.items():
            print(f"  - {k}: {v}")
        print("\nEverything else works; fix the above and run `hindsight setup` again.")
        return 1
    print("All set. Start the app with:  hindsight serve   (or: py -m hindsight serve)")
    return 0


def _question_file(given: str | None, default: Path) -> Path | None:
    """The questions file to use; explains how to create one from the shipped example if it's missing."""
    path = Path(given) if given else default
    if path.exists():
        return path
    example = default.with_name(default.stem + ".example.toml")
    print(f"No questions file at {path}.\nCopy {example} to {default.name} in the same folder and write "
          "questions about your own bookmarks (the file explains the format).")
    return None


def cmd_eval(args, s: config.Settings) -> int:
    from hindsight import evaluate

    qfile = _question_file(args.questions, s.root / "eval" / "questions.toml")
    if qfile is None:
        return 1
    questions = evaluate.load_questions(qfile)
    if args.models == "config":
        cfgs = [s.embeddings] if s.embeddings.get("provider", "none") != "none" else []
    elif args.models == "all":
        cfgs = evaluate.CANDIDATE_MODELS
    else:
        cfgs = [{"provider": "fastembed", "model": m.strip()} for m in args.models.split(",") if m.strip()]
    # keep the configured cache/floor settings for candidates of the same provider
    cfgs = [{**{k: v for k, v in s.embeddings.items() if k in ("cache_dir",)}, **c} for c in cfgs]
    if args.rerankers == "config":
        rcfgs = [s.rerank] if s.rerank.get("provider", "none") != "none" else []
    elif args.rerankers == "all":
        rcfgs = evaluate.CANDIDATE_RERANKERS
    elif args.rerankers == "none":
        rcfgs = []
    else:
        rcfgs = [{"provider": "fastembed", "model": m.strip()} for m in args.rerankers.split(",") if m.strip()]
    with db.connection(s.db_path) as conn:
        report = evaluate.run(conn, str(s.db_path), s.root, questions, cfgs, build=not args.no_build,
                              rerank_cfgs=rcfgs, index=s.embeddings.get("index", "sqlite-vec"))
    md, js = evaluate.save(report, questions, s.root / "eval")
    print()
    print("\n".join(evaluate.to_markdown(report, questions).split("\n## hit@5")[0].split("\n")[4:]))
    print(f"\nFull report: {md}\nRaw results: {js}")
    return 0


def cmd_serve(args, s: config.Settings) -> int:
    import uvicorn
    from hindsight.web.app import create_app

    host = args.host or s.host
    port = args.port or s.port
    url = f"http://{host}:{port}/"
    print(f"Serving on {url}  (Ctrl+C to stop)")
    if not args.no_browser:
        webbrowser.open(url)
    uvicorn.run(create_app(s), host=host, port=port, log_level="warning")
    return 0


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="hindsight", description="Search and browse your X bookmarks.")
    p.add_argument("--root", help="project folder (default: the folder containing bm/)")
    sub = p.add_subparsers(dest="cmd", required=True)

    pi = sub.add_parser("ingest", help="load export/bookmarks.json into the database (then embed new chunks)")
    pi.add_argument("--file", help="export file (default from config.toml)")
    pi.add_argument("--prune", action="store_true", help="remove bookmarks missing from the export")
    pi.add_argument("--no-embed", action="store_true", help="skip embedding new chunks")
    pi.set_defaults(func=cmd_ingest)

    pe = sub.add_parser("embed", help="build/refresh meaning-search vectors with the configured provider")
    pe.add_argument("--rebuild", action="store_true", help="discard this model's vectors and re-embed everything")
    pe.set_defaults(func=cmd_embed)

    ps = sub.add_parser("search", help="search (keyword, plus meaning when embeddings are available)")
    ps.add_argument("query", nargs="*", help="search words; use quotes for phrases")
    ps.add_argument("--match", choices=MATCHES, default="hybrid", help="hybrid (default), keyword or meaning")
    ps.add_argument("--author", action="append", help="@handle (repeatable)")
    ps.add_argument("--lang", action="append", help="language code, e.g. en, zh, hi (repeatable)")
    ps.add_argument("--since", help="YYYY-MM-DD")
    ps.add_argument("--until", help="YYYY-MM-DD")
    ps.add_argument("--media", action="store_true", help="only bookmarks with images/videos")
    ps.add_argument("--video", action="store_true", help="only bookmarks with videos")
    ps.add_argument("--chains", action="store_true", help="only threads (2+ tweets)")
    ps.add_argument("--quotes", action="store_true", help="only quote tweets")
    ps.add_argument("--sort", choices=SORTS)
    ps.add_argument("--rerank", action="store_true", help="re-order the top results with the configured reranker")
    ps.add_argument("--limit", type=int, default=10)
    ps.add_argument("--json", action="store_true")
    ps.set_defaults(func=cmd_search)

    pr = sub.add_parser("related", help="bookmarks most similar to one bookmark (needs embeddings)")
    pr.add_argument("id", help="bookmark (tweet) id")
    pr.add_argument("--limit", type=int, default=6)
    pr.set_defaults(func=cmd_related)

    pa = sub.add_parser("ask", help="answer a question from your bookmarks, with citations (needs a chat provider)")
    pa.add_argument("question", nargs="+")
    pa.add_argument("--search", help="what to search for (default: the question itself, for a new conversation)")
    pa.add_argument("--conversation", type=int, help="continue a saved conversation (follow-up question)")
    pa.add_argument("--author", action="append", help="limit sources to @handle (repeatable)")
    pa.add_argument("--lang", action="append", help="limit sources to a language code (repeatable)")
    pa.add_argument("--since", help="YYYY-MM-DD")
    pa.add_argument("--until", help="YYYY-MM-DD")
    pa.add_argument("--sources-only", action="store_true", help="show the sources and stop (no AI answer)")
    pa.add_argument("--show-request", action="store_true", help="print exactly what is sent to the AI")
    pa.set_defaults(func=cmd_ask)

    pst = sub.add_parser("stats", help="show mode and index statistics")
    pst.set_defaults(func=cmd_stats)

    pt = sub.add_parser("test-providers", help="check the configured AI providers respond")
    pt.set_defaults(func=cmd_test)

    pev = sub.add_parser("eval", help="measure search quality on eval/questions.toml")
    pev.add_argument("--models", default="config",
                     help="'config' (configured model), 'all' (candidate models) or comma-separated fastembed model names")
    pev.add_argument("--rerankers", default="config",
                     help="'config', 'all' (candidate rerankers), 'none' or comma-separated fastembed reranker names")
    pev.add_argument("--questions", help="questions file (default eval/questions.toml)")
    pev.add_argument("--no-build", action="store_true", help="don't embed; only evaluate models that already have vectors")
    pev.set_defaults(func=cmd_eval)

    pset = sub.add_parser("setup", help="download and check every local model (run once after installing)")
    pset.add_argument("--skip-browser", action="store_true", help="don't check the browser used for syncing")
    pset.set_defaults(func=cmd_setup)

    po = sub.add_parser("ocr", help="read the text in your bookmarks' images (local RapidOCR) and index it")
    po.add_argument("--status", action="store_true", help="only show how many images are done")
    po.add_argument("--threads", type=int, help="CPU threads for this run (default from config.toml)")
    po.add_argument("--no-embed", action="store_true", help="don't embed the new image text afterwards")
    po.set_defaults(func=cmd_ocr)

    pea = sub.add_parser("eval-answers", help="compare chat providers on eval/answer_questions.toml "
                                              "(citations, refusals, neutrality)")
    pea.add_argument("--providers", default="config",
                     help="'config', or comma-separated provider:model, e.g. anthropic:claude-opus-5-5,ollama:qwen2.5:14b")
    pea.add_argument("--judge", help="provider:model that checks each citation supports its sentence (one extra request per answer)")
    pea.add_argument("--questions", help="questions file (default eval/answer_questions.toml)")
    pea.add_argument("--only", help="comma-separated question ids")
    pea.set_defaults(func=cmd_eval_answers)

    pv = sub.add_parser("serve", help="start the web UI")
    pv.add_argument("--host")
    pv.add_argument("--port", type=int)
    pv.add_argument("--no-browser", action="store_true")
    pv.set_defaults(func=cmd_serve)
    return p


def main(argv: list[str] | None = None) -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    args = build_parser().parse_args(argv)
    s = config.load(args.root)
    try:
        return args.func(args, s)
    except FileNotFoundError as e:
        print(e, file=sys.stderr)
        return 1
