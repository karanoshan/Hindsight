"""Search-quality evaluation (milestone 4).

Runs every question in eval/questions.toml through keyword, meaning and hybrid search for one or
more embedding models, and reports:
  hit@k      - share of questions with at least one correct bookmark in the top k
  MRR        - mean reciprocal rank of the first correct bookmark (top 10)
  recall@10  - share of a question's correct bookmarks found in the top 10
plus per-category hit@5, the misses, latency, and similarity statistics used to set the floor.
"""
from __future__ import annotations

import json
import sqlite3
import statistics
import time
import tomllib
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path

from hindsight import vectors
from hindsight.providers import BaseEmbedder, ProviderError, create_embedder, create_reranker
from hindsight.runtime import Semantic
from hindsight.search import search

CATEGORIES = ("keyword", "paraphrase", "cross_lang", "non_english", "question", "topic")
DEPTH = 10

CANDIDATE_MODELS = [
    {"provider": "fastembed", "model": "sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2"},
    {"provider": "fastembed", "model": "sentence-transformers/paraphrase-multilingual-mpnet-base-v2"},
    {"provider": "fastembed", "model": "intfloat/multilingual-e5-large"},
]
CANDIDATE_RERANKERS = [
    {"provider": "fastembed", "model": "jinaai/jina-reranker-v2-base-multilingual"},
    {"provider": "fastembed", "model": "BAAI/bge-reranker-v2-m3-int8"},
]


@dataclass
class Question:
    id: str
    category: str
    query: str
    expected: list[str]


@dataclass
class ConfigResult:
    label: str
    match: str
    model: str | None
    per_question: list[dict] = field(default_factory=list)

    def summary(self) -> dict:
        pq = self.per_question
        n = len(pq) or 1
        out = {
            "label": self.label, "match": self.match, "model": self.model, "questions": len(pq),
            "hit@1": sum(q["hit@1"] for q in pq) / n, "hit@5": sum(q["hit@5"] for q in pq) / n,
            "hit@10": sum(q["hit@10"] for q in pq) / n, "mrr": sum(q["rr"] for q in pq) / n,
            "recall@10": sum(q["recall@10"] for q in pq) / n,
            "ms": statistics.median(q["ms"] for q in pq) if pq else 0,
            "by_category": {},
        }
        for cat in CATEGORIES:
            sub = [q for q in pq if q["category"] == cat]
            if sub:
                out["by_category"][cat] = sum(q["hit@5"] for q in sub) / len(sub)
        return out


def load_questions(path: Path) -> list[Question]:
    data = tomllib.loads(Path(path).read_text(encoding="utf-8"))
    qs, seen = [], set()
    for raw in data.get("q", []):
        q = Question(id=raw["id"], category=raw["category"], query=raw["query"], expected=[str(e) for e in raw["expected"]])
        if q.id in seen:
            raise ValueError(f"duplicate question id {q.id}")
        if q.category not in CATEGORIES:
            raise ValueError(f"{q.id}: unknown category {q.category!r}")
        if not q.expected:
            raise ValueError(f"{q.id}: no expected bookmarks")
        seen.add(q.id)
        qs.append(q)
    return qs


def missing_expected(conn: sqlite3.Connection, questions: list[Question]) -> dict[str, list[str]]:
    have = {r[0] for r in conn.execute("SELECT id FROM bookmarks")}
    return {q.id: [e for e in q.expected if e not in have] for q in questions if any(e not in have for e in q.expected)}


def score(result_ids: list[str], expected: list[str]) -> dict:
    exp = set(expected)
    first = next((i + 1 for i, r in enumerate(result_ids[:DEPTH]) if r in exp), None)
    found = len(exp & set(result_ids[:DEPTH]))
    return {"first_rank": first, "hit@1": int(first == 1), "hit@5": int(first is not None and first <= 5),
            "hit@10": int(first is not None), "rr": (1.0 / first) if first else 0.0,
            "recall@10": found / min(len(exp), DEPTH)}


def evaluate(conn: sqlite3.Connection, questions: list[Question], semantic: Semantic | None, match: str,
             label: str, reranker=None) -> ConfigResult:
    res = ConfigResult(label=label, match=match, model=semantic.embedder.key if semantic else None)
    for q in questions:
        t = time.perf_counter()
        r = search(conn, q.query, sort="relevance", page=1, page_size=DEPTH, semantic=semantic, match=match,
                   reranker=reranker)
        if reranker is not None and r["rerank_error"]:
            raise ProviderError(r["rerank_error"])
        ms = (time.perf_counter() - t) * 1000
        ids = [x["id"] for x in r["results"]]
        res.per_question.append({"id": q.id, "category": q.category, "query": q.query, "ms": ms,
                                 "results": ids, **score(ids, q.expected)})
    return res


def similarity_stats(semantic: Semantic, questions: list[Question]) -> dict:
    """Similarity of the best correct bookmark per question vs. the 10th-best overall, floor ignored."""
    best_rel, tenth = [], []
    for q in questions:
        hits = semantic.index.search(semantic.embedder.embed_query(q.query), top=300, floor=-1.0)
        rel = [s for bid, s, _ in hits if bid in set(q.expected)]
        if rel:
            best_rel.append(rel[0])
        if len(hits) >= 10:
            tenth.append(hits[9][1])
    pct = lambda xs, p: sorted(xs)[max(0, int(len(xs) * p) - 1)] if xs else None
    return {"best_relevant_median": statistics.median(best_rel) if best_rel else None,
            "best_relevant_p10": pct(best_rel, 0.10), "best_relevant_min": min(best_rel) if best_rel else None,
            "rank10_median": statistics.median(tenth) if tenth else None,
            "suggested_floor": round(pct(best_rel, 0.10) - 0.02, 2) if best_rel else None,
            "configured_floor": semantic.embedder.min_similarity}


def run(conn: sqlite3.Connection, db_key: str, root: Path, questions: list[Question],
        model_cfgs: list[dict], build: bool = True, log=print, rerank_cfgs: list[dict] | None = None,
        index: str = "sqlite-vec") -> dict:
    """rerank_cfgs: rerankers to try on top of hybrid search with each embedding model."""
    missing = missing_expected(conn, questions)
    if missing:
        raise ValueError(f"expected bookmarks not in the database: {missing}")
    results: list[ConfigResult] = [evaluate(conn, questions, None, "keyword", "keyword only (mode A)")]
    sims: dict[str, dict] = {}
    embed_times: dict[str, float] = {}
    for cfg in model_cfgs:
        try:
            emb: BaseEmbedder = create_embedder(cfg, root)
            ok, why = emb.available()
            if not ok:
                log(f"skip {cfg.get('model')}: {why}")
                continue
            if build:
                log(f"embedding with {emb.describe()} …")
                r = vectors.embed_missing(conn, emb)
                embed_times[emb.key] = r["seconds"]
                log(f"  {r['embedded']} chunk(s) in {r['seconds']}s ({r['total_vectors']} vectors)")
            idx = vectors.get_index(conn, db_key, emb.key, index)
            if idx is None:
                log(f"skip {emb.key}: no vectors (run without --no-build)")
                continue
            sem = Semantic(emb, idx)
            short = emb.model.split("/")[-1]
            results.append(evaluate(conn, questions, sem, "meaning", f"meaning · {short}"))
            results.append(evaluate(conn, questions, sem, "hybrid", f"hybrid · {short}"))
            sims[emb.key] = similarity_stats(sem, questions)
            for rcfg in rerank_cfgs or []:
                try:
                    rr = create_reranker(rcfg, root)
                    ok, why = rr.available()
                    if not ok:
                        log(f"skip reranker {rcfg.get('model')}: {why}")
                        continue
                    log(f"reranking with {rr.describe()} (top {rr.top_n}) …")
                    rshort = rr.model.split("/")[-1]
                    results.append(evaluate(conn, questions, sem, "hybrid", f"hybrid · {short} + rerank {rshort}",
                                            reranker=rr))
                except ProviderError as e:
                    log(f"skip reranker {rcfg.get('model')}: {e}")
        except ProviderError as e:
            log(f"skip {cfg.get('model')}: {e}")
    return {"when": datetime.now().isoformat(timespec="seconds"), "questions": len(questions),
            "categories": {c: sum(q.category == c for q in questions) for c in CATEGORIES},
            "summaries": [r.summary() for r in results],
            "per_question": {r.label: r.per_question for r in results},
            "similarity": sims, "embed_seconds": embed_times}


def _pct(x: float) -> str:
    return f"{x * 100:.0f}%"


def to_markdown(report: dict, questions: list[Question]) -> str:
    qmap = {q.id: q for q in questions}
    L = [f"# Search evaluation · {report['when'][:16].replace('T', ' ')}", "",
         f"{report['questions']} questions: " + ", ".join(f"{c} {n}" for c, n in report["categories"].items() if n) + ".",
         "", "## Overall", "",
         "| Configuration | hit@1 | hit@5 | hit@10 | MRR | recall@10 | median ms |",
         "|---|---|---|---|---|---|---|"]
    for s in report["summaries"]:
        L.append(f"| {s['label']} | {_pct(s['hit@1'])} | {_pct(s['hit@5'])} | {_pct(s['hit@10'])} | "
                 f"{s['mrr']:.2f} | {_pct(s['recall@10'])} | {s['ms']:.0f} |")
    cats = [c for c in CATEGORIES if report["categories"].get(c)]
    L += ["", "## hit@5 by category", "", "| Configuration | " + " | ".join(cats) + " |",
          "|---|" + "---|" * len(cats)]
    for s in report["summaries"]:
        L.append(f"| {s['label']} | " + " | ".join(_pct(s["by_category"].get(c, 0)) for c in cats) + " |")
    if report["similarity"]:
        L += ["", "## Similarity (meaning search, floor ignored)", "",
              "| Model | best correct: median | p10 | min | 10th result: median | configured floor | suggested floor |",
              "|---|---|---|---|---|---|---|"]
        for key, st in report["similarity"].items():
            f = lambda v: "n/a" if v is None else f"{v:.2f}"
            L.append(f"| {key.split(':', 1)[1]} | {f(st['best_relevant_median'])} | {f(st['best_relevant_p10'])} | "
                     f"{f(st['best_relevant_min'])} | {f(st['rank10_median'])} | {f(st['configured_floor'])} | "
                     f"{f(st['suggested_floor'])} |")
    if report["embed_seconds"]:
        L += ["", "Embedding time for new vectors: " +
              ", ".join(f"{k.split(':', 1)[1]} {v}s" for k, v in report["embed_seconds"].items()) + "."]
    L += ["", "## Misses (no correct bookmark in the top 5)", ""]
    for label, pq in report["per_question"].items():
        misses = [q for q in pq if not q["hit@5"]]
        L.append(f"**{label}**: {len(misses)} miss(es)")
        for q in misses:
            where = f"first correct at #{q['first_rank']}" if q["first_rank"] else "not in top 10"
            L.append(f"- `{q['id']}` “{qmap[q['id']].query}”: {where}")
        L.append("")
    return "\n".join(L)


def save(report: dict, questions: list[Question], out_dir: Path) -> tuple[Path, Path]:
    out_dir.mkdir(parents=True, exist_ok=True)
    md = out_dir / "report.md"
    js = out_dir / "results.json"
    md.write_text(to_markdown(report, questions), encoding="utf-8")
    js.write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8")
    return md, js
