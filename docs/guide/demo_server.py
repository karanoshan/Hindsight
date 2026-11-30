"""Run Hindsight on the demo collection for the user-guide screenshots.

    python docs/guide/demo_server.py <demo root> --port 8770 [--ai]

--ai stands in a scripted AI for Claude so the Ask page can be shown without an API key: it writes an
example answer from the sources it's given, citing them by number. It never calls any service.
Also adds /__demo/sync/<state> to show the sync panel in staged states (running, stopped, idle).
For screenshots only; not part of the app.
"""
from __future__ import annotations

import argparse
import re
import sys
import time
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO))

from hindsight.providers.chat import BaseChat, register_chat  # noqa: E402

SRC_RE = re.compile(r"^\[(\d+)\] (@\S+)[^\n]*\n(.+?)(?=\n\n\[\d+\] @|\n\nAlso relevant|\n\nQuestion:|\Z)", re.S | re.M)


def best_sentence(text: str, question: str) -> str:
    """The sentence of a source that shares the most words with the question (else its first one)."""
    text = re.sub(r"\[English translation\][^\n]*", "", text)
    sents = [s.strip() for s in re.split(r"(?<=[.!?])\s+|\n+", re.sub(r"(^|\n)\d+/ ", r"\1", text)) if len(s.strip()) > 12]
    words = {w for w in re.findall(r"[a-z]{4,}", question.lower())}
    if not sents:
        return text.strip()[:200]
    best = max(sents, key=lambda s: (len(words & set(re.findall(r"[a-z]{4,}", s.lower()))), len(s)))
    return best[:220]


class DemoClaude(BaseChat):
    """Scripted stand-in shown as Claude in the screenshots. Builds its answer from the numbered sources."""
    default_model = "claude-opus-5-5"
    default_key_env = "ANTHROPIC_API_KEY"

    def available(self):
        return True, "ok"

    def request(self, system, messages):
        return {"model": self.model, "max_tokens": 16000,
                "system": [{"type": "text", "text": system, "cache_control": {"type": "ephemeral"}}],
                "messages": messages, "output_config": {"effort": "high"}}

    def _answer(self, messages) -> str:
        user = messages[-1]["content"]
        question = user.rsplit("Question:", 1)[-1].strip()
        srcs = SRC_RE.findall(user) or [s for m in messages[:-1] if m["role"] == "user" for s in SRC_RE.findall(m["content"])]
        if not srcs:
            return "Your bookmarks don't cover this. Try searching again with other words."
        follow = len(messages) > 1
        lines = []
        if follow:
            lines.append(f"Following on from your earlier sources, here's what they say about \"{question.rstrip('?')}\":")
        else:
            lines.append(f"Your bookmarks give a few practical answers to \"{question.rstrip('?')}\".")
        lines.append("")
        lines.append("## What your bookmarks say")
        for n, who, text in srcs[:5]:
            lines.append(f"- **{who}** says: {best_sentence(text, question)} [{n}]")
        lines += ["", "## Beyond your bookmarks",
                  "These tips match common advice: start small, be consistent, and adjust to what works for you."]
        return "\n".join(lines)

    def stream(self, system, messages):
        text = self._answer(messages)
        for i in range(0, len(text), 24):
            yield {"type": "text", "text": text[i:i + 24]}
            time.sleep(0.01)
        yield {"type": "done", "stop_reason": "end_turn", "model": self.model,
               "usage": {"input": 1800, "output": 260}, "refusal": None, "fallback": None}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("root")
    ap.add_argument("--port", type=int, default=8770)
    ap.add_argument("--ai", action="store_true")
    a = ap.parse_args()
    root = Path(a.root).resolve()
    if a.ai:
        register_chat("anthropic")(DemoClaude)
        cfg = root / "config.toml"
        text = cfg.read_text(encoding="utf-8")
        text = re.sub(r"\[chat\][^\[]*", '[chat]\nprovider = "anthropic"\nmodel = "claude-opus-5-5"\n'
                      'api_key_env = "ANTHROPIC_API_KEY"\neffort = "high"\nfallback = true\nmax_tokens = 16000\n\n',
                      text, count=1)
        cfg.write_text(text, encoding="utf-8")
        (root / "data").mkdir(exist_ok=True)
        (root / "data" / "secrets.json").write_text('{"ANTHROPIC_API_KEY": "demo-placeholder"}', encoding="utf-8")

    import uvicorn
    from hindsight import config, db, xsync
    from hindsight.web.app import create_app
    s = config.load(root)
    app = create_app(s)

    @app.post("/__demo/sync/{state}")
    def demo_sync(state: str):
        now = "2026-11-30"
        if state == "running":
            xsync._job.update(state="running", kind="sync-full", phase="export", stopping=False, step="X: chains: 41/310",
                              log=[f"{now} 10:02:11  Opening x.com …",
                                   f"{now} 10:02:19  Export running in the browser window (please leave it open). Stop sync keeps what's done.",
                                   f"{now} 10:02:20  X: loading bookmark list: 310",
                                   f"{now} 10:05:02  X: chains: 40/310 (opened 12)",
                                   f"{now} 10:05:09  X: chains: 41/310 (opened 13)"])
        elif state == "stopped":
            xsync._job.update(state="done", kind="sync-full", phase="save", stopping=False,
                              step="Sync stopped early: 41 bookmark(s) saved.",
                              log=[f"{now} 10:05:12  Stop requested: finishing the bookmark in progress, then saving everything done so far …",
                                   f"{now} 10:05:14  X: done (stopped early): 41 bookmarks, 18 chains, 37 media, 3 translated tweets",
                                   f"{now} 10:05:15  Saved 41 bookmark(s). Downloading media …",
                                   f"{now} 10:05:31  Ingest: 12 added, 29 updated.",
                                   f"{now} 10:05:40  Sync stopped early: 41 bookmark(s) saved. Nothing was removed; run Full sync again to finish."])
            with db.connection(s.db_path) as conn:
                xsync._record(conn, "full", added=12, removed=0, stopped=True)
        else:
            xsync._job.update(state="idle", kind=None, phase=None, step="", log=[], stopping=False)
            with db.connection(s.db_path) as conn:
                xsync._record(conn, "new", added=6, removed=0, stopped=False)
        return {"ok": True}

    uvicorn.run(app, host="127.0.0.1", port=a.port, log_level="warning")


if __name__ == "__main__":
    main()
