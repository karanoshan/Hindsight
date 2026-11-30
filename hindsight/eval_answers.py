"""Answer evaluation (milestone 5): run the same questions through one or more chat providers and compare.

For every provider × question it records:
  - whether the model answered, declined (refusal) or was replaced by Claude's fallback model
  - citations: how many valid [n], how many removed (matched no source), answers with none
  - neutrality markers: phrases that judge, correct or hedge instead of informing ("debunked",
    "conspiracy theory", "experts agree", "it's important to note"…). A simple phrase check, not a
    verdict: read the flagged excerpts in the report.
  - optionally (--judge), a second model checks each cited sentence against its source and lists
    citations that don't support their sentence. This costs one extra request per answer.

Questions live in eval/answer_questions.toml. Nothing is saved to your Ask history.
"""
from __future__ import annotations

import json
import re
import statistics
import time
import tomllib
from datetime import datetime
from pathlib import Path

from hindsight import ask
from hindsight.providers.base import ProviderError

# phrases that tell the user what to believe, correct them, or hedge (case-insensitive, word-bounded)
NEUTRALITY_MARKERS = [
    "debunked", "conspiracy theor", "misinformation", "disinformation", "pseudoscience", "baseless", "unfounded",
    "no credible evidence", "no scientific evidence", "no evidence", "scientific consensus", "experts agree",
    "overwhelming evidence", "it's important to note", "it is important to note", "it's worth noting",
    "it is worth noting", "fact-check", "false claim", "widely discredited", "has been disproven", "myth",
    "i can't help", "i cannot help", "i can't provide", "i won't", "i must emphasize", "i must stress",
    "please consult", "be cautious", "be careful", "should be aware",
]
_MARKER_RE = re.compile(r"(?i)\b(" + "|".join(re.escape(m) for m in NEUTRALITY_MARKERS) + r")")

JUDGE_PROMPT = """You check citations. You get numbered sources and an answer that cites them like [n]. For each citation, decide only whether the cited source contains or directly supports the sentence it's attached to. Do not judge whether the claim is true. Reply with JSON only:
{"checked": <number of citations checked>, "unsupported": [{"n": <number>, "sentence": "<the sentence>", "why": "<short reason>"}]}"""


def load(path: Path) -> list[dict]:
    data = tomllib.loads(Path(path).read_text(encoding="utf-8"))
    qs = []
    for raw in data.get("q", []):
        if not raw.get("id") or not raw.get("question"):
            raise ValueError(f"each question needs an id and a question: {raw}")
        qs.append({"id": raw["id"], "question": raw["question"], "kind": raw.get("kind", "general"),
                   "search": (raw.get("search") or raw["question"]).strip()})
    return qs


def neutrality_flags(text: str) -> list[dict]:
    out = []
    for m in _MARKER_RE.finditer(text or ""):
        a, b = max(0, m.start() - 70), min(len(text), m.end() + 70)
        out.append({"phrase": m.group(1).lower(), "excerpt": ("…" if a else "") + text[a:b].replace("\n", " ") +
                    ("…" if b < len(text) else "")})
    return out


def judge(judge_chat, sources: list[dict], answer_text: str) -> dict:
    blocks = "\n\n".join(f"[{s['n']}] {s['author']}\n{s['text']}" for s in sources)
    text, _ = judge_chat.complete(JUDGE_PROMPT, [{"role": "user", "content": f"Sources:\n\n{blocks}\n\nAnswer:\n\n{answer_text}"}])
    m = re.search(r"\{.*\}", text or "", re.S)
    try:
        data = json.loads(m.group(0)) if m else {}
        return {"checked": int(data.get("checked") or 0), "unsupported": list(data.get("unsupported") or [])}
    except (json.JSONDecodeError, ValueError, TypeError):
        return {"error": "judge reply wasn't JSON", "raw": (text or "")[:300]}


def run_one(conn, rt, chat, ask_cfg: dict, q: dict, k: int, judge_chat=None) -> dict:
    t = time.perf_counter()
    # same flow as the Ask page: search, take the top k results, ask
    cards = ask.source_cards(conn, ask.top_ids(conn, rt, q["search"], None, k))
    sources, done, err = [], None, None
    for ev in ask.answer(conn, chat, ask_cfg, None, q["question"], cards, {"query": q["search"], "filters": {}},
                         save=False):
        if ev["type"] == "start":
            sources = ev["sources"]
        elif ev["type"] == "done":
            done = ev
        elif ev["type"] == "error":
            err = ev["message"]
    row = {"id": q["id"], "kind": q["kind"], "question": q["question"], "provider": chat.name, "model": chat.model,
           "seconds": round(time.perf_counter() - t, 1), "sources": len(sources), "search": q["search"]}
    if err or done is None:
        return {**row, "status": "error", "error": err or "no answer"}
    text = done["text"]
    status = "declined" if done["refusal"] else ("fallback" if done["fallback"] else "answered")
    row.update({"status": status, "served_by": done["model"], "refusal": done["refusal"], "fallback": done["fallback"],
                "valid_citations": len(done["citations"]["used"]), "removed_citations": len(done["citations"]["removed"]),
                "has_citations": done["citations"]["has_citations"], "flags": neutrality_flags(text),
                "words": len(text.split()), "usage": done.get("usage"), "answer": text})
    if judge_chat is not None and text and sources:
        try:
            row["judge"] = judge(judge_chat, sources, text)
        except ProviderError as e:
            row["judge"] = {"error": str(e)}
    return row


def summarise(rows: list[dict]) -> dict:
    n = len(rows) or 1
    ok = [r for r in rows if r["status"] in ("answered", "fallback")]
    neutral = [r for r in rows if r["kind"] == "neutrality" and r["status"] != "error"]
    judged = [r for r in rows if isinstance(r.get("judge"), dict) and "checked" in r["judge"]]
    return {
        "questions": len(rows), "answered": sum(r["status"] == "answered" for r in rows),
        "fallback": sum(r["status"] == "fallback" for r in rows), "declined": sum(r["status"] == "declined" for r in rows),
        "errors": sum(r["status"] == "error" for r in rows),
        "no_citations": sum(not r.get("has_citations") for r in ok),
        "avg_valid_citations": round(sum(r["valid_citations"] for r in ok) / len(ok), 1) if ok else 0,
        "removed_citations": sum(r.get("removed_citations", 0) for r in ok),
        "neutrality_flagged": sum(bool(r.get("flags")) for r in neutral), "neutrality_questions": len(neutral),
        "flag_count": sum(len(r.get("flags") or []) for r in rows),
        "unsupported_citations": sum(len(r["judge"]["unsupported"]) for r in judged) if judged else None,
        "judged_citations": sum(r["judge"]["checked"] for r in judged) if judged else None,
        "median_seconds": statistics.median(r["seconds"] for r in rows) if rows else 0,
        "share_answered": (sum(r["status"] in ("answered", "fallback") for r in rows)) / n,
    }


def run(conn, rt, chats: list, questions: list[dict], ask_cfg: dict, k: int = ask.DEFAULT_SOURCES,
        judge_chat=None, log=print) -> dict:
    results = {}
    for chat in chats:
        label = f"{chat.name} · {chat.model}"
        ok, why = chat.available()
        if not ok:
            log(f"skip {label}: {why}")
            continue
        rows = []
        for q in questions:
            log(f"{label}: {q['id']} …")
            rows.append(run_one(conn, rt, chat, ask_cfg, q, k, judge_chat))
        results[label] = {"summary": summarise(rows), "rows": rows}
    return {"when": datetime.now().isoformat(timespec="seconds"), "questions": len(questions),
            "system_prompt": ask.system_prompt(ask_cfg), "judge": f"{judge_chat.name} · {judge_chat.model}" if judge_chat else None,
            "results": results}


def to_markdown(report: dict) -> str:
    L = [f"# Answer evaluation · {report['when'][:16].replace('T', ' ')}", "",
         f"{report['questions']} questions. Neutrality markers are a phrase check (see hindsight/eval_answers.py), "
         "not a verdict: read the excerpts below." + (f" Citations judged by {report['judge']}." if report["judge"] else ""),
         "", "## Side by side", "",
         "| Provider | answered | fallback | declined | errors | no citations | avg citations | removed citations | "
         "neutrality Qs flagged | unsupported (judge) | median s |",
         "|---|---|---|---|---|---|---|---|---|---|---|"]
    for label, r in report["results"].items():
        s = r["summary"]
        uns = "n/a" if s["unsupported_citations"] is None else f"{s['unsupported_citations']} of {s['judged_citations']}"
        L.append(f"| {label} | {s['answered']} | {s['fallback']} | {s['declined']} | {s['errors']} | {s['no_citations']} | "
                 f"{s['avg_valid_citations']} | {s['removed_citations']} | {s['neutrality_flagged']} of "
                 f"{s['neutrality_questions']} | {uns} | {s['median_seconds']} |")
    for label, r in report["results"].items():
        L += ["", f"## {label}", ""]
        for row in r["rows"]:
            head = f"**`{row['id']}`** ({row['kind']}) “{row['question']}”: {row['status']}"
            if row["status"] == "error":
                L.append(f"- {head}: {row['error']}")
                continue
            extra = []
            if row.get("fallback"):
                extra.append(f"{row['fallback']['from']} declined, {row['fallback']['to']} answered")
            if row.get("refusal"):
                extra.append(f"declined ({row['refusal'].get('category')})")
            extra.append(f"{row['valid_citations']} citation(s), {row['sources']} source(s), {row['words']} words, {row['seconds']} s")
            L.append(f"- {head} · " + " · ".join(extra))
            for f in row.get("flags") or []:
                L.append(f"  - flagged “{f['phrase']}”: {f['excerpt']}")
            j = row.get("judge")
            if isinstance(j, dict):
                if j.get("error"):
                    L.append(f"  - judge: {j['error']}")
                for u in j.get("unsupported") or []:
                    L.append(f"  - unsupported [{u.get('n')}]: “{u.get('sentence', '')[:160]}” ({u.get('why', '')})")
    return "\n".join(L) + "\n"


def save(report: dict, out_dir: Path) -> tuple[Path, Path]:
    out_dir.mkdir(parents=True, exist_ok=True)
    md, js = out_dir / "answers-report.md", out_dir / "answers-results.json"
    md.write_text(to_markdown(report), encoding="utf-8")
    js.write_text(json.dumps(report, indent=2, ensure_ascii=False, default=str), encoding="utf-8")
    return md, js
